"""
本機 yt-dlp 音檔下載工具（供 /comfy_mss 頁面直接貼上影片連結下載音訊後分離）。

設計與安全考量：
- 僅接受公開的 http:// 或 https:// 網址，阻擋 file://、本機迴環、私有網段、link-local 等 SSRF 目標，
  並在啟動 yt-dlp 前以不讀 body 的方式檢查 HTTP 3xx 重新導向鏈的每一跳目標 IP。
  （註：呼叫外部 yt-dlp CLI 時，應用層預檢無法完全取代網路層 egress 防火牆對極短 TTL DNS rebinding
  與 HLS/DASH 分段 URL 的防護；對外開放環境仍建議搭配主機 egress 隔離。）
- 一律以 subprocess.Popen(..., shell=False) 執行本機 yt-dlp（獨立 process group），強制帶入
  --no-config、--no-playlist、--playlist-items 1、--no-exec、
  --match-filter "!is_live & !is_upcoming"、--max-filesize、--socket-timeout 與 -- 分隔符。
- 以全域 Semaphore 限制同時下載數，支援外部 cancel_event 即時中止整個子行程樹（含 ffmpeg），
  並於失敗／逾時／取消時清理暫存子目錄。
- 每次下載寫入 OUTPUT_DIR/yt_downloads/<job_id>/ 獨立子目錄（位於 Gradio allowed_paths 內），
  並驗證輸出檔真實路徑不逃逸該子目錄（防 symlink 與目錄穿越）。
"""
import http.client
import ipaddress
import os
import shutil
import signal
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import uuid
from typing import Dict, Optional, Set
from urllib.parse import urljoin, urlparse

from config import OUTPUT_DIR
from utils.logger import get_logger

logger = get_logger("AudioDownloader")

YTDLP_SUBDIR = "yt_downloads"
YTDLP_DEFAULT_TIMEOUT_S = 300
YTDLP_DEFAULT_MAX_FILESIZE = "200M"
YTDLP_CLEANUP_TTL_S = 24 * 3600
YTDLP_DEFAULT_MAX_CONCURRENT = 2
_MAX_REDIRECT_HOPS = 5
_REDIRECT_PROBE_TIMEOUT_S = 8

_BLOCKED_HOSTNAMES = frozenset({"localhost", "localhost.localdomain"})
_BLOCKED_SUFFIXES = (".localhost", ".local", ".internal")
_TEMP_FILE_SUFFIXES = (".part", ".ytdl", ".temp", ".tmp")
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_NAT64_NETWORKS = (
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("64:ff9b:1::/48"),
)


def _init_concurrency_limit() -> int:
    try:
        val = int(os.environ.get("YTDLP_MAX_CONCURRENT", str(YTDLP_DEFAULT_MAX_CONCURRENT)))
        return max(1, val)
    except ValueError:
        return YTDLP_DEFAULT_MAX_CONCURRENT


_DOWNLOAD_SEMAPHORE = threading.BoundedSemaphore(_init_concurrency_limit())
_CANCEL_LOCK = threading.Lock()
_ACTIVE_DEVICE_CANCELS: Dict[tuple, Set[threading.Event]] = {}


class AudioDownloadError(Exception):
    """yt-dlp 音檔下載結構化錯誤（code 供 UI 層映射 ui_text 文案）。"""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


def register_device_download_cancel(device_id: Optional[str], scope: str = "generate") -> threading.Event:
    """為指定裝置與作用域（'generate' 或 'manual'）註冊一個可中斷的下載取消事件。"""
    ev = threading.Event()
    if not device_id:
        return ev
    key = (device_id, scope)
    with _CANCEL_LOCK:
        _ACTIVE_DEVICE_CANCELS.setdefault(key, set()).add(ev)
    return ev


def unregister_device_download_cancel(
    device_id: Optional[str],
    ev: threading.Event,
    scope: str = "generate",
) -> None:
    """移除已結束下載的取消事件。"""
    if not device_id:
        return
    key = (device_id, scope)
    with _CANCEL_LOCK:
        bucket = _ACTIVE_DEVICE_CANCELS.get(key)
        if bucket is not None:
            bucket.discard(ev)
            if not bucket:
                _ACTIVE_DEVICE_CANCELS.pop(key, None)


def cancel_device_downloads(device_id: Optional[str], scope: Optional[str] = None) -> int:
    """中斷該裝置進行中的 yt-dlp 下載（可依 scope 篩選），回傳觸發的取消事件數量。"""
    if not device_id:
        return 0
    with _CANCEL_LOCK:
        if scope is not None:
            events = list(_ACTIVE_DEVICE_CANCELS.get((device_id, scope)) or ())
        else:
            events = [
                ev
                for (dev, _sc), bucket in _ACTIVE_DEVICE_CANCELS.items()
                if dev == device_id
                for ev in bucket
            ]
    for ev in events:
        ev.set()
    return len(events)


def has_active_device_download(device_id: Optional[str], scope: Optional[str] = None) -> bool:
    """回傳該裝置目前是否有指定作用域進行中的 yt-dlp 下載（供 poll_progress 避免競態覆蓋 UI）。"""
    if not device_id:
        return False
    with _CANCEL_LOCK:
        if scope is not None:
            return bool(_ACTIVE_DEVICE_CANCELS.get((device_id, scope)))
        return any(dev == device_id and bucket for (dev, _sc), bucket in _ACTIVE_DEVICE_CANCELS.items())


def _is_forbidden_ip(ip_obj: ipaddress._BaseAddress) -> bool:
    """回傳該 IP 是否為非公網位址（涵蓋內網、CGNAT 100.64.0.0/10、NAT64、迴環、link-local、多播與保留位址）。"""
    if isinstance(ip_obj, ipaddress.IPv6Address):
        if ip_obj.ipv4_mapped is not None:
            ip_obj = ip_obj.ipv4_mapped
        elif any(ip_obj in net for net in _NAT64_NETWORKS):
            return True
    return not ip_obj.is_global or ip_obj.is_multicast


def validate_media_url(url: Optional[str]) -> str:
    """
    驗證影片連結是否為合法且非內網的 http(s) URL。
    成功回傳清理後的 URL 字串；失敗拋出 AudioDownloadError。
    """
    raw = str(url or "").strip()
    if not raw:
        raise AudioDownloadError("EMPTY_URL")
    if any(ch in raw for ch in ("\r", "\n", "\x00", "\\")) or any(ch.isspace() for ch in raw):
        raise AudioDownloadError("INVALID_URL", "URL contains whitespace, backslash, or control characters")
    if raw.startswith("-"):
        raise AudioDownloadError("INVALID_URL", "URL must not start with '-'")

    parsed = urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise AudioDownloadError("INVALID_URL", "Only http:// and https:// URLs are supported")
    if parsed.username is not None or parsed.password is not None:
        raise AudioDownloadError("INVALID_URL", "URLs with embedded credentials are not supported")

    host = parsed.hostname.strip().lower().rstrip(".")
    if not host or host in _BLOCKED_HOSTNAMES or host.endswith(_BLOCKED_SUFFIXES):
        raise AudioDownloadError("BLOCKED_HOST", f"Blocked host: {host}")

    # 若 hostname 本身即為 IP 位址，直接檢查
    try:
        ip_literal = ipaddress.ip_address(host)
    except ValueError:
        ip_literal = None

    try:
        parsed_port = parsed.port
    except ValueError as e:
        raise AudioDownloadError("INVALID_URL", f"Invalid URL port: {e}") from e
    if parsed_port is not None and parsed_port == 0:
        raise AudioDownloadError("INVALID_URL", "Invalid URL port: 0")

    if ip_literal is not None:
        if _is_forbidden_ip(ip_literal):
            raise AudioDownloadError("BLOCKED_HOST", f"Blocked IP: {host}")
        return raw

    # 解析網域所有 IP，只要任一解析結果指向內網/本機即阻擋
    port = parsed_port or (443 if parsed.scheme.lower() == "https" else 80)
    try:
        addr_infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as e:
        raise AudioDownloadError("BLOCKED_HOST", f"DNS resolution failed: {e}")

    if not addr_infos:
        raise AudioDownloadError("BLOCKED_HOST", "No DNS records returned")

    for info in addr_infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        try:
            resolved_ip = ipaddress.ip_address(sockaddr[0])
        except ValueError:
            continue
        if _is_forbidden_ip(resolved_ip):
            raise AudioDownloadError("BLOCKED_HOST", f"Host resolves to private/loopback IP: {host}")

    return raw


def _probe_redirect_status_and_location(url: str, timeout: int = _REDIRECT_PROBE_TIMEOUT_S):
    """對單一已驗證 URL 發送只讀標頭的 GET (Range: bytes=0-0，不跟隨重導向)，回傳 (status, location)。"""
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    host = parsed.hostname
    port = parsed.port or (443 if scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"

    conn = None
    try:
        if scheme == "https":
            conn = http.client.HTTPSConnection(
                host, port, timeout=timeout, context=ssl.create_default_context()
            )
        else:
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
        conn.request(
            "GET",
            path,
            headers={
                "User-Agent": "Mozilla/5.0",
                "Accept": "*/*",
                "Range": "bytes=0-0",
                "Connection": "close",
            },
        )
        resp = conn.getresponse()
        return resp.status, resp.getheader("Location")
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def validate_redirect_chain(
    url: Optional[str],
    max_hops: int = _MAX_REDIRECT_HOPS,
    cancel_event: Optional[threading.Event] = None,
) -> str:
    """
    對初始 URL 追蹤最多 max_hops 層 HTTP 3xx 重新導向，
    每一跳皆執行 validate_media_url 阻擋跳轉至內網／本機／非 http(s) 目標。
    超過 max_hops 仍持續重導向時直接拒絕，避免跳轉鏈末端繞過驗證；
    若遠端主機預檢異常或離線測試環境無外網，則安全保留目前最後一個已驗證 URL。
    """
    current = validate_media_url(url)
    for _ in range(max_hops):
        if cancel_event is not None and cancel_event.is_set():
            raise AudioDownloadError("CANCELLED", "Download cancelled during URL check")
        try:
            status, location = _probe_redirect_status_and_location(current)
        except Exception as e:
            # 部分平台阻擋預檢或離線測試環境無外網：至少初始 URL 已通過 validate_media_url
            logger.debug("[AudioDownloader] Redirect probe skipped for %s: %s", current, e)
            return current
        if status not in _REDIRECT_STATUSES or not location:
            return current
        next_url = urljoin(current, location.strip())
        current = validate_media_url(next_url)
    # 超過 max_hops 後若仍為重導向或無法驗證終點，改採 fail-closed 拒絕
    if cancel_event is not None and cancel_event.is_set():
        raise AudioDownloadError("CANCELLED", "Download cancelled during URL check")
    try:
        status, location = _probe_redirect_status_and_location(current)
    except Exception as e:
        raise AudioDownloadError("INVALID_URL", f"Too many redirects (final check failed: {e})") from e
    if status in _REDIRECT_STATUSES and location:
        raise AudioDownloadError("INVALID_URL", "Too many redirects")
    return current


def find_ytdlp_executable() -> Optional[str]:
    """尋找本機 yt-dlp 執行檔（優先讀取環境變數 YTDLP_BIN，否則走 PATH）。"""
    env_bin = os.environ.get("YTDLP_BIN", "").strip()
    if env_bin:
        if os.path.isfile(env_bin):
            if os.name != "nt" and not os.access(env_bin, os.X_OK):
                return None
            return env_bin
        resolved = shutil.which(env_bin)
        if resolved:
            return resolved
        return None
    return shutil.which("yt-dlp")


def _downloads_base_dir(output_root: Optional[str] = None) -> str:
    base = output_root if output_root is not None else os.path.join(OUTPUT_DIR, YTDLP_SUBDIR)
    os.makedirs(base, exist_ok=True)
    return base


def cleanup_old_downloads(base_dir: str, ttl_seconds: int = YTDLP_CLEANUP_TTL_S) -> None:
    """清理超過 TTL 的舊 yt-dlp 下載子目錄，避免 outputs/yt_downloads 無限增長。"""
    if ttl_seconds <= 0 or not os.path.isdir(base_dir):
        return
    cutoff = time.time() - ttl_seconds
    try:
        for entry in os.scandir(base_dir):
            if not entry.is_dir(follow_symlinks=False):
                continue
            try:
                if entry.stat(follow_symlinks=False).st_mtime < cutoff:
                    shutil.rmtree(entry.path, ignore_errors=True)
            except OSError:
                continue
    except OSError:
        pass


def _extract_error_summary(stderr: str, stdout: str = "") -> str:
    """從 yt-dlp 輸出擷取最後一行可讀錯誤摘要並截斷長度。"""
    text = (stderr or "").strip() or (stdout or "").strip()
    if not text:
        return "unknown error"
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    chosen = next((ln for ln in reversed(lines) if "ERROR:" in ln), lines[-1])
    if "ERROR:" in chosen:
        chosen = chosen.split("ERROR:", 1)[1].strip()
    return chosen[:200]


def _resolve_downloaded_file(job_dir: str, stdout: str) -> Optional[str]:
    """從 yt-dlp 的 after_move:filepath 輸出或 job_dir 內容找出安全範圍內的最終音檔。"""
    real_job_dir = os.path.realpath(job_dir)

    def _is_safe_file(candidate: str) -> Optional[str]:
        if not candidate:
            return None
        # 拒絕符號連結直接逃逸
        if os.path.islink(candidate):
            return None
        real_path = os.path.realpath(candidate)
        try:
            if os.path.commonpath([real_job_dir, real_path]) != real_job_dir:
                return None
        except ValueError:
            return None
        if not os.path.isfile(real_path):
            return None
        try:
            if os.path.getsize(real_path) <= 0:
                return None
        except OSError:
            return None
        return real_path

    # 1. 優先採用 --print after_move:filepath 的輸出
    for line in reversed((stdout or "").splitlines()):
        cleaned = line.strip()
        if not cleaned:
            continue
        safe = _is_safe_file(cleaned)
        if safe:
            return safe

    # 2. Fallback：掃描本次專屬 job_dir 內非暫存檔
    try:
        candidates = []
        for entry in os.scandir(real_job_dir):
            if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                continue
            if entry.name.lower().endswith(_TEMP_FILE_SUFFIXES):
                continue
            safe = _is_safe_file(entry.path)
            if safe:
                candidates.append(safe)
        if candidates:
            candidates.sort(key=lambda p: os.path.getmtime(p), reverse=True)
            return candidates[0]
    except OSError:
        pass

    return None


def _terminate_process_tree(proc: subprocess.Popen) -> None:
    """終止 yt-dlp 及其子行程樹（例如轉檔中的 ffmpeg），避免逾時或取消後殘留孤兒行程。"""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                shell=False,
            )
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    else:
        try:
            pgid = os.getpgid(proc.pid)
            os.killpg(pgid, signal.SIGTERM)
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass
            # 無論父行程是否已退出，對仍存活的同群組子行程（如 ffmpeg）補送 SIGKILL
            try:
                os.killpg(pgid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        except ProcessLookupError:
            pass
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    try:
        proc.wait(timeout=2.0)
    except Exception:
        pass


def _run_ytdlp_process(
    cmd: list,
    timeout: int,
    cancel_event: Optional[threading.Event] = None,
) -> subprocess.CompletedProcess:
    """
    以獨立 process group 執行 yt-dlp，支援 timeout 與 cancel_event 即時終止子行程樹。
    使用暫存檔承接 stdout/stderr，避免 pipe buffer 塞滿或 killpg 後 communicate 卡死。
    """
    popen_kwargs = {
        "shell": False,
        "stdin": subprocess.DEVNULL,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kwargs["start_new_session"] = True

    with tempfile.TemporaryFile(mode="w+b") as out_f, tempfile.TemporaryFile(mode="w+b") as err_f:
        proc = subprocess.Popen(cmd, stdout=out_f, stderr=err_f, **popen_kwargs)
        deadline = time.monotonic() + timeout
        while True:
            rc = proc.poll()
            if rc is not None:
                break
            if cancel_event is not None and cancel_event.is_set():
                _terminate_process_tree(proc)
                raise AudioDownloadError("CANCELLED", "Download cancelled by user")
            if time.monotonic() >= deadline:
                _terminate_process_tree(proc)
                raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)
            time.sleep(0.1)

        out_f.seek(0)
        err_f.seek(0)
        stdout_text = out_f.read().decode("utf-8", errors="replace")
        stderr_text = err_f.read().decode("utf-8", errors="replace")
        return subprocess.CompletedProcess(cmd, rc, stdout=stdout_text, stderr=stderr_text)


def download_audio_from_url(
    url: Optional[str],
    *,
    output_root: Optional[str] = None,
    timeout: Optional[int] = None,
    cancel_event: Optional[threading.Event] = None,
) -> str:
    """
    透過本機 yt-dlp 下載影片音檔至 OUTPUT_DIR/yt_downloads/<job_id>/ 並回傳本地音檔路徑。
    若系統具備 ffmpeg，會自動轉存為高品質 mp3；否則直接下載最佳純音訊軌。
    """
    if cancel_event is not None and cancel_event.is_set():
        raise AudioDownloadError("CANCELLED", "Download cancelled before start")

    clean_url = validate_redirect_chain(url, cancel_event=cancel_event)

    ytdlp_exe = find_ytdlp_executable()
    if not ytdlp_exe:
        raise AudioDownloadError("YTDLP_NOT_FOUND", "yt-dlp executable not found in PATH")

    if cancel_event is not None and cancel_event.is_set():
        raise AudioDownloadError("CANCELLED", "Download cancelled before start")

    if not _DOWNLOAD_SEMAPHORE.acquire(blocking=False):
        raise AudioDownloadError("BUSY", "Too many concurrent yt-dlp downloads")

    job_dir = ""
    succeeded = False
    try:
        base_dir = _downloads_base_dir(output_root)
        cleanup_old_downloads(base_dir)

        job_dir = os.path.join(base_dir, uuid.uuid4().hex[:12])
        os.makedirs(job_dir, exist_ok=True)

        try:
            effective_timeout = int(
                timeout if timeout is not None else os.environ.get("YTDLP_TIMEOUT_S", str(YTDLP_DEFAULT_TIMEOUT_S))
            )
        except ValueError:
            effective_timeout = YTDLP_DEFAULT_TIMEOUT_S
        effective_timeout = max(10, effective_timeout)

        max_filesize = (
            os.environ.get("YTDLP_MAX_FILESIZE", YTDLP_DEFAULT_MAX_FILESIZE).strip()
            or YTDLP_DEFAULT_MAX_FILESIZE
        )

        cmd = [
            ytdlp_exe,
            "--no-config",
            "--no-playlist",
            "--playlist-items", "1",
            "--no-exec",
            "--no-overwrites",
            "--no-progress",
            "--match-filter", "!is_live & !is_upcoming",
            "--break-on-reject",
            "--socket-timeout", "30",
            "--max-filesize", max_filesize,
            "--windows-filenames",
            "-P", job_dir,
            "-o", "%(title).120B.%(ext)s",
            "--print", "after_move:filepath",
        ]
        if shutil.which("ffmpeg"):
            cmd.extend(["-x", "--audio-format", "mp3", "--audio-quality", "0"])
        else:
            cmd.extend(["-f", "bestaudio[ext=m4a]/bestaudio[ext=mp3]/bestaudio[ext=webm]/bestaudio"])
        cmd.extend(["--", clean_url])

        logger.info("[AudioDownloader] Downloading audio via yt-dlp -> %s", job_dir)
        try:
            result = _run_ytdlp_process(cmd, timeout=effective_timeout, cancel_event=cancel_event)
        except AudioDownloadError:
            shutil.rmtree(job_dir, ignore_errors=True)
            raise
        except subprocess.TimeoutExpired as e:
            shutil.rmtree(job_dir, ignore_errors=True)
            logger.warning("[AudioDownloader] yt-dlp timed out after %ss", effective_timeout)
            raise AudioDownloadError("TIMEOUT", f"Timed out after {effective_timeout}s") from e
        except OSError as e:
            shutil.rmtree(job_dir, ignore_errors=True)
            logger.error("[AudioDownloader] Failed to launch yt-dlp: %s", e)
            raise AudioDownloadError("DOWNLOAD_FAILED", str(e)[:200]) from e

        if result.returncode != 0:
            shutil.rmtree(job_dir, ignore_errors=True)
            summary = _extract_error_summary(result.stderr, result.stdout)
            logger.warning("[AudioDownloader] yt-dlp exited %s: %s", result.returncode, summary)
            raise AudioDownloadError("DOWNLOAD_FAILED", summary)

        downloaded = _resolve_downloaded_file(job_dir, result.stdout)
        if not downloaded:
            shutil.rmtree(job_dir, ignore_errors=True)
            logger.warning("[AudioDownloader] yt-dlp succeeded but no valid audio file found in %s", job_dir)
            raise AudioDownloadError("NO_OUTPUT_FILE", "yt-dlp produced no audio file")

        succeeded = True
        logger.info("[AudioDownloader] Downloaded audio -> %s", os.path.basename(downloaded))
        return downloaded
    finally:
        if not succeeded and job_dir:
            shutil.rmtree(job_dir, ignore_errors=True)
        _DOWNLOAD_SEMAPHORE.release()
