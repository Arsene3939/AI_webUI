"""
utils/audio_downloader.py 單元測試：
驗證 URL 安全性（scheme、控制字元、SSRF 內網/迴環/IPv4-mapped IPv6/DNS 失敗、HTTP 30x Redirect SSRF）、
yt-dlp 呼叫參數（shell=False、--no-config、--no-playlist、--playlist-items 1、--no-exec、
--match-filter、--、有無 ffmpeg 分支）、
輸出檔路徑邊界防護（真實 symlink 逃逸 / 目錄外路徑 / 空檔）、
併發上限、cancel_event 與逾時子行程樹終止清理、YTDLP_BIN 執行權限檢查、以及過期目錄清理。
"""
import os
import socket
import stat
import subprocess
import sys
import threading
import time

import pytest

from utils import audio_downloader as ad
from utils.audio_downloader import (
    AudioDownloadError,
    _run_ytdlp_process,
    cleanup_old_downloads,
    download_audio_from_url,
    find_ytdlp_executable,
    validate_media_url,
    validate_redirect_chain,
)


def _fake_dns(ip: str):
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    return lambda host, port, type=0: [(family, socket.SOCK_STREAM, 6, "", (ip, port))]


class TestValidateMediaUrl:
    def test_empty_url_raises(self):
        with pytest.raises(AudioDownloadError) as exc:
            validate_media_url("   ")
        assert exc.value.code == "EMPTY_URL"

    @pytest.mark.parametrize(
        "bad_url",
        [
            "file:///etc/passwd",
            "ftp://example.com/a.mp3",
            "javascript:alert(1)",
            "-o/tmp/pwn",
            "https://example.com/watch?v=1\n--exec=id",
            "https://example.com/a b",
            "not-a-url",
            "http://example.com:99999/video",
            "http://93.184.216.34:99999/video",
            "http://93.184.216.34:0/video",
            "http://127.0.0.1\\@93.184.216.34/video",
            "https://user:pass@example.com/video",
        ],
    )
    def test_invalid_scheme_or_chars_rejected(self, bad_url):
        with pytest.raises(AudioDownloadError) as exc:
            validate_media_url(bad_url)
        assert exc.value.code == "INVALID_URL"

    @pytest.mark.parametrize(
        "blocked_url",
        [
            "http://localhost/video",
            "https://sub.localhost/video",
            "http://printer.local/video",
            "http://metadata.internal/latest",
            "http://127.0.0.1:8188/api",
            "http://10.0.0.1/media",
            "http://192.168.1.50/media",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::1]/video",
            "http://[::ffff:127.0.0.1]/video",
            "http://0.0.0.0/video",
            "http://100.64.0.1/video",
            "http://100.100.100.200/latest/meta-data/",
            "http://[64:ff9b::127.0.0.1]/video",
            "http://[64:ff9b:1::10.0.0.1]/video",
        ],
    )
    def test_private_and_loopback_hosts_blocked(self, blocked_url):
        with pytest.raises(AudioDownloadError) as exc:
            validate_media_url(blocked_url)
        assert exc.value.code == "BLOCKED_HOST"

    def test_dns_resolving_to_private_ip_blocked(self, monkeypatch):
        monkeypatch.setattr(socket, "getaddrinfo", _fake_dns("192.168.0.10"))
        with pytest.raises(AudioDownloadError) as exc:
            validate_media_url("https://rebind.example.com/watch?v=1")
        assert exc.value.code == "BLOCKED_HOST"

    def test_dns_failure_blocked(self, monkeypatch):
        def fail_dns(*args, **kwargs):
            raise socket.gaierror("name not resolved")

        monkeypatch.setattr(socket, "getaddrinfo", fail_dns)
        with pytest.raises(AudioDownloadError) as exc:
            validate_media_url("https://nonexistent.invalid/watch?v=1")
        assert exc.value.code == "BLOCKED_HOST"

    def test_public_url_accepted(self, monkeypatch):
        monkeypatch.setattr(socket, "getaddrinfo", _fake_dns("93.184.216.34"))
        cleaned = validate_media_url("  https://www.youtube.com/watch?v=dQw4w9WgXcQ  ")
        assert cleaned == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    def test_redirect_to_loopback_blocked(self, monkeypatch):
        monkeypatch.setattr(socket, "getaddrinfo", _fake_dns("93.184.216.34"))
        monkeypatch.setattr(
            ad,
            "_probe_redirect_status_and_location",
            lambda url: (302, "http://127.0.0.1:8188/prompt"),
        )
        with pytest.raises(AudioDownloadError) as exc:
            validate_redirect_chain("https://short.example.com/abc")
        assert exc.value.code == "BLOCKED_HOST"

    def test_redirect_to_public_host_followed(self, monkeypatch):
        monkeypatch.setattr(socket, "getaddrinfo", _fake_dns("93.184.216.34"))
        responses = iter([
            (301, "https://cdn.example.com/final"),
            (200, None),
        ])
        monkeypatch.setattr(ad, "_probe_redirect_status_and_location", lambda url: next(responses))
        final_url = validate_redirect_chain("https://short.example.com/abc")
        assert final_url == "https://cdn.example.com/final"

    def test_redirect_to_file_scheme_blocked(self, monkeypatch):
        monkeypatch.setattr(socket, "getaddrinfo", _fake_dns("93.184.216.34"))
        monkeypatch.setattr(
            ad,
            "_probe_redirect_status_and_location",
            lambda url: (302, "file:///etc/passwd"),
        )
        with pytest.raises(AudioDownloadError) as exc:
            validate_redirect_chain("https://short.example.com/file")
        assert exc.value.code == "INVALID_URL"

    def test_redirect_exceeding_max_hops_rejected(self, monkeypatch):
        monkeypatch.setattr(socket, "getaddrinfo", _fake_dns("93.184.216.34"))
        hop = {"n": 0}

        def endless_redirect(url):
            hop["n"] += 1
            return (302, f"https://cdn.example.com/hop/{hop['n']}")

        monkeypatch.setattr(ad, "_probe_redirect_status_and_location", endless_redirect)
        with pytest.raises(AudioDownloadError) as exc:
            validate_redirect_chain("https://short.example.com/loop", max_hops=3)
        assert exc.value.code == "INVALID_URL"


class TestDownloadAudioFromUrl:
    def _mock_network(self, monkeypatch):
        monkeypatch.setattr(socket, "getaddrinfo", _fake_dns("93.184.216.34"))
        monkeypatch.setattr(ad, "_probe_redirect_status_and_location", lambda url: (200, None))

    def test_missing_ytdlp_raises(self, monkeypatch, tmp_path):
        self._mock_network(monkeypatch)
        monkeypatch.delenv("YTDLP_BIN", raising=False)
        monkeypatch.setattr(ad.shutil, "which", lambda name: None)
        with pytest.raises(AudioDownloadError) as exc:
            download_audio_from_url("https://example.com/v", output_root=str(tmp_path))
        assert exc.value.code == "YTDLP_NOT_FOUND"

    def test_success_with_ffmpeg_uses_mp3_and_safe_flags(self, monkeypatch, tmp_path):
        self._mock_network(monkeypatch)
        monkeypatch.delenv("YTDLP_BIN", raising=False)
        monkeypatch.setattr(ad.shutil, "which", lambda name: f"/usr/bin/{name}")

        captured = {}

        def fake_run(cmd, timeout, cancel_event=None):
            captured["cmd"] = cmd
            captured["timeout"] = timeout
            job_dir = cmd[cmd.index("-P") + 1]
            out_file = os.path.join(job_dir, "Test Song.mp3")
            with open(out_file, "wb") as f:
                f.write(b"ID3fake-mp3-data")
            return subprocess.CompletedProcess(cmd, 0, stdout=out_file + "\n", stderr="")

        monkeypatch.setattr(ad, "_run_ytdlp_process", fake_run)

        result_path = download_audio_from_url("https://example.com/watch?v=123", output_root=str(tmp_path / "dl"))
        assert os.path.isfile(result_path)
        assert os.path.basename(result_path) == "Test Song.mp3"

        cmd = captured["cmd"]
        assert "--no-config" in cmd
        assert "--no-playlist" in cmd
        assert "--playlist-items" in cmd and "1" in cmd
        assert "--no-exec" in cmd
        assert "--match-filter" in cmd and "!is_live & !is_upcoming" in cmd
        assert "--break-on-reject" in cmd
        assert "--max-filesize" in cmd
        assert "-x" in cmd and "--audio-format" in cmd and "mp3" in cmd
        assert cmd[-2:] == ["--", "https://example.com/watch?v=123"]

    def test_generated_cmd_accepted_by_real_ytdlp_parser(self, monkeypatch, tmp_path):
        """若環境有安裝 yt_dlp，直接以 yt_dlp.options.create_parser() 驗證所有組裝出的 CLI 參數皆合法。"""
        yt_dlp_options = pytest.importorskip("yt_dlp.options")
        self._mock_network(monkeypatch)
        monkeypatch.delenv("YTDLP_BIN", raising=False)

        for has_ffmpeg in (True, False):
            monkeypatch.setattr(
                ad.shutil,
                "which",
                lambda name, ff=has_ffmpeg: f"/usr/bin/{name}" if (name == "yt-dlp" or ff) else None,
            )
            captured = {}

            def fake_run(cmd, timeout, cancel_event=None):
                captured["cmd"] = cmd
                job_dir = cmd[cmd.index("-P") + 1]
                out_file = os.path.join(job_dir, "ok.mp3")
                with open(out_file, "wb") as f:
                    f.write(b"ok")
                return subprocess.CompletedProcess(cmd, 0, stdout=out_file + "\n", stderr="")

            monkeypatch.setattr(ad, "_run_ytdlp_process", fake_run)
            download_audio_from_url("https://example.com/watch?v=parse", output_root=str(tmp_path / f"dl_{has_ffmpeg}"))
            parser = yt_dlp_options.create_parser()
            opts, args = parser.parse_args(captured["cmd"][1:])
            assert args == ["https://example.com/watch?v=parse"]
            assert opts.noplaylist is True

    def test_success_without_ffmpeg_uses_audio_only_formats(self, monkeypatch, tmp_path):
        self._mock_network(monkeypatch)
        monkeypatch.delenv("YTDLP_BIN", raising=False)
        monkeypatch.setattr(ad.shutil, "which", lambda name: "/usr/bin/yt-dlp" if name == "yt-dlp" else None)

        captured = {}

        def fake_run(cmd, timeout, cancel_event=None):
            captured["cmd"] = cmd
            job_dir = cmd[cmd.index("-P") + 1]
            out_file = os.path.join(job_dir, "Clip.m4a")
            with open(out_file, "wb") as f:
                f.write(b"fake-m4a")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")  # 測試目錄掃描 fallback

        monkeypatch.setattr(ad, "_run_ytdlp_process", fake_run)

        result_path = download_audio_from_url("https://example.com/watch?v=456", output_root=str(tmp_path / "dl"))
        assert os.path.basename(result_path) == "Clip.m4a"
        assert "-x" not in captured["cmd"]
        fmt_val = captured["cmd"][captured["cmd"].index("-f") + 1]
        assert not fmt_val.endswith("/best")
        assert "bestaudio" in fmt_val

    def test_nonzero_exit_cleans_job_dir_and_extracts_error(self, monkeypatch, tmp_path):
        self._mock_network(monkeypatch)
        monkeypatch.setattr(ad.shutil, "which", lambda name: "/usr/bin/yt-dlp")

        def fake_run(cmd, timeout, cancel_event=None):
            return subprocess.CompletedProcess(
                cmd, 1, stdout="", stderr="WARNING: slow\nERROR: Video unavailable\n"
            )

        monkeypatch.setattr(ad, "_run_ytdlp_process", fake_run)

        dl_root = tmp_path / "dl_err"
        with pytest.raises(AudioDownloadError) as exc:
            download_audio_from_url("https://example.com/watch?v=bad", output_root=str(dl_root))
        assert exc.value.code == "DOWNLOAD_FAILED"
        assert "Video unavailable" in exc.value.detail
        assert list(dl_root.iterdir()) == []

    def test_timeout_cleans_job_dir(self, monkeypatch, tmp_path):
        self._mock_network(monkeypatch)
        monkeypatch.setattr(ad.shutil, "which", lambda name: "/usr/bin/yt-dlp")

        def fake_run(cmd, timeout, cancel_event=None):
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=15)

        monkeypatch.setattr(ad, "_run_ytdlp_process", fake_run)

        dl_root = tmp_path / "dl_timeout"
        with pytest.raises(AudioDownloadError) as exc:
            download_audio_from_url("https://example.com/watch?v=slow", output_root=str(dl_root), timeout=15)
        assert exc.value.code == "TIMEOUT"
        assert list(dl_root.iterdir()) == []

    def test_output_outside_job_dir_rejected(self, monkeypatch, tmp_path):
        self._mock_network(monkeypatch)
        monkeypatch.setattr(ad.shutil, "which", lambda name: "/usr/bin/yt-dlp")

        outside_file = tmp_path / "secret.mp3"
        outside_file.write_bytes(b"secret")
        dl_root = tmp_path / "downloads"

        def fake_run(cmd, timeout, cancel_event=None):
            return subprocess.CompletedProcess(cmd, 0, stdout=str(outside_file) + "\n", stderr="")

        monkeypatch.setattr(ad, "_run_ytdlp_process", fake_run)

        with pytest.raises(AudioDownloadError) as exc:
            download_audio_from_url("https://example.com/watch?v=escape", output_root=str(dl_root))
        assert exc.value.code == "NO_OUTPUT_FILE"

    def test_symlink_inside_job_dir_pointing_outside_rejected(self, monkeypatch, tmp_path):
        self._mock_network(monkeypatch)
        monkeypatch.setattr(ad.shutil, "which", lambda name: "/usr/bin/yt-dlp")

        outside_file = tmp_path / "outside_secret.mp3"
        outside_file.write_bytes(b"secret-audio-bytes")
        dl_root = tmp_path / "downloads_symlink"

        def fake_run(cmd, timeout, cancel_event=None):
            job_dir = cmd[cmd.index("-P") + 1]
            link_path = os.path.join(job_dir, "evil.mp3")
            os.symlink(str(outside_file), link_path)
            return subprocess.CompletedProcess(cmd, 0, stdout=link_path + "\n", stderr="")

        monkeypatch.setattr(ad, "_run_ytdlp_process", fake_run)

        with pytest.raises(AudioDownloadError) as exc:
            download_audio_from_url("https://example.com/watch?v=symlink", output_root=str(dl_root))
        assert exc.value.code == "NO_OUTPUT_FILE"

    def test_concurrency_limit_raises_busy(self, monkeypatch, tmp_path):
        self._mock_network(monkeypatch)
        monkeypatch.setattr(ad.shutil, "which", lambda name: "/usr/bin/yt-dlp")
        monkeypatch.setattr(ad, "_DOWNLOAD_SEMAPHORE", threading.BoundedSemaphore(1))

        ad._DOWNLOAD_SEMAPHORE.acquire()
        try:
            with pytest.raises(AudioDownloadError) as exc:
                download_audio_from_url("https://example.com/watch?v=busy", output_root=str(tmp_path / "dl_busy"))
            assert exc.value.code == "BUSY"
        finally:
            ad._DOWNLOAD_SEMAPHORE.release()

    def test_run_ytdlp_process_respects_cancel_event(self):
        cancel_ev = threading.Event()
        timer = threading.Timer(0.25, cancel_ev.set)
        timer.start()
        try:
            with pytest.raises(AudioDownloadError) as exc:
                _run_ytdlp_process(
                    [sys.executable, "-c", "import time; time.sleep(10)"],
                    timeout=10,
                    cancel_event=cancel_ev,
                )
            assert exc.value.code == "CANCELLED"
        finally:
            timer.cancel()

    def test_cleanup_old_downloads_removes_expired_only(self, tmp_path):
        old_dir = tmp_path / "old_job"
        new_dir = tmp_path / "new_job"
        old_dir.mkdir()
        new_dir.mkdir()
        old_time = time.time() - 7200
        os.utime(old_dir, (old_time, old_time))

        cleanup_old_downloads(str(tmp_path), ttl_seconds=3600)
        assert not old_dir.exists()
        assert new_dir.exists()

    def test_find_ytdlp_executable_respects_env_and_exec_bit(self, monkeypatch, tmp_path):
        fake_bin = tmp_path / "yt-dlp-custom"
        fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
        # 不可執行時在 POSIX 上應視為找不到
        if os.name != "nt":
            os.chmod(fake_bin, 0o644)
            monkeypatch.setenv("YTDLP_BIN", str(fake_bin))
            assert find_ytdlp_executable() is None

        os.chmod(fake_bin, os.stat(fake_bin).st_mode | stat.S_IXUSR)
        monkeypatch.setenv("YTDLP_BIN", str(fake_bin))
        assert find_ytdlp_executable() == str(fake_bin)
