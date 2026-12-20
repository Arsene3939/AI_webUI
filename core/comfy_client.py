"""
ComfyUI API client for managing uploads, prompt submission, WebSocket progress,
and output retrieval.
"""
import os
import hashlib
import re
from urllib.parse import urlparse
import json
import shutil
import uuid
import time
import subprocess
import requests
import asyncio
import websockets
from typing import Optional, Tuple, Generator, Dict, Any
try:
    import psutil
except ImportError:
    psutil = None
from config import (
    COMFY_SERVER_URL,
    COMFY_WS_URL,
    OUTPUT_DIR,
    get_system_thresholds,
)
from ui_text import (
    BACKEND_CLEAR_FAIL_MSG,
    BACKEND_CLEAR_OK_MSG,
    BACKEND_CLEAR_STATUS_MSG,
    BACKEND_FREE_FAIL_MSG,
    BACKEND_FREE_OK_MSG,
    BACKEND_FREE_STATUS_MSG,
    BACKEND_MON_FAILED_MSG,
    BACKEND_MON_QUEUED,
    BACKEND_MON_SAVING,
    BACKEND_MON_SAMPLING,
    BACKEND_MON_SUBMITTING,
    BACKEND_MON_SUBMIT_FAILED,
    BACKEND_MON_SUCCESS,
    BACKEND_MON_WAITING,
    BACKEND_MSG_FILE_MISSING,
    BACKEND_MSG_QUEUE_REJECT,
    BACKEND_MSG_UNKNOWN_ERROR,
    BACKEND_RES_FAIL_PREFIX,
    BACKEND_RES_REASON_GPU_UTIL,
    BACKEND_RES_REASON_RAM,
    BACKEND_RES_REASON_VRAM,
    BACKEND_SERVER_BAD_STATUS_MSG,
    BACKEND_SERVER_OFFLINE_MSG,
    BACKEND_SERVER_ONLINE_MSG,
    BACKEND_START_ALREADY_MSG,
    BACKEND_START_LOADING_MSG,
    BACKEND_START_NO_MAIN_MSG,
    BACKEND_START_NO_PY_MSG,
    BACKEND_START_READY_MSG,
    BACKEND_START_SPAWN_FAIL_MSG,
    BACKEND_STOP_ALREADY_OFF_MSG,
    BACKEND_STOP_FAIL_MSG,
    BACKEND_STOP_OK_MSG,
    BACKEND_TIME_HMS,
    BACKEND_TIME_MS,
    BACKEND_TIME_S,
)
from utils.logger import get_logger

logger = get_logger("ComfyClient")

COMFY_ROOT = r"F:\program_file\Comfy-Desktop\ComfyUI-Installs\ComfyUI\ComfyUI"
COMFY_PYTHON = r"F:\program_file\Comfy-Desktop\ComfyUI-Installs\ComfyUI\ComfyUI\.venv\Scripts\python.exe"

_COMFY_PROCESS: Optional[subprocess.Popen] = None


def check_server(server_url: Optional[str] = None) -> Tuple[bool, str]:
    """Check if the ComfyUI server is reachable."""
    server_url = server_url or COMFY_SERVER_URL
    try:
        resp = requests.get(f"{server_url}/system_stats", timeout=3)
        if resp.status_code == 200:
            return True, BACKEND_SERVER_ONLINE_MSG
        return False, BACKEND_SERVER_BAD_STATUS_MSG.format(resp.status_code)
    except Exception:
        return False, BACKEND_SERVER_OFFLINE_MSG


def check_system_resources(
    min_ram_gb: Optional[float] = None,
    max_gpu_util: Optional[float] = None,
    min_vram_gb: Optional[float] = None,
) -> Tuple[bool, str, Dict[str, Any]]:
    """
    Checks if computer resources satisfy backend startup conditions (Spec Task 2):
      - Available RAM > min_ram_gb
      - GPU Utilization < max_gpu_util
      - Available GPU VRAM > min_vram_gb

    未顯式傳入的門檻在「呼叫當下」向 config.get_system_thresholds() 取值
    （env 預設 + 管理員頁面儲存值；Spec 2026-11-01 任務 2 讓管理頁能即時調整，
    不再於 import 期固化）。

    Returns:
      (ok: bool, warning_msg: str, stats: Dict[str, Any])
    """
    if min_ram_gb is None or max_gpu_util is None or min_vram_gb is None:
        _t = get_system_thresholds()
        if min_ram_gb is None:
            min_ram_gb = _t["min_ram_gb"]
        if max_gpu_util is None:
            max_gpu_util = _t["max_gpu_util"]
        if min_vram_gb is None:
            min_vram_gb = _t["min_vram_gb"]

    stats: Dict[str, Any] = {
        "ram_available_gb": None,
        "gpu_util_pct": None,
        "gpu_free_vram_gb": None,
    }
    reasons = []

    # 1. Available RAM check (psutil)
    if psutil is not None:
        try:
            ram_bytes = psutil.virtual_memory().available
            ram_gb = round(ram_bytes / (1024 ** 3), 2)
            stats["ram_available_gb"] = ram_gb
            if ram_gb <= min_ram_gb:
                reasons.append(BACKEND_RES_REASON_RAM.format(ram_gb, min_ram_gb))
        except Exception as e:
            logger.warning("Failed to query system RAM: %s", e)

    # 2. GPU Utilization and Free VRAM check
    gpu_queried = False
    try:
        cmd = "nvidia-smi --query-gpu=utilization.gpu,memory.free --format=csv,noheader,nounits"
        out = subprocess.check_output(cmd, shell=True, text=True, timeout=5)
        lines = out.strip().splitlines()
        if lines:
            parts = [p.strip() for p in lines[0].split(",")]
            util_pct = float(parts[0])
            free_vram_gb = round(float(parts[1]) / 1024.0, 2)
            stats["gpu_util_pct"] = util_pct
            stats["gpu_free_vram_gb"] = free_vram_gb
            gpu_queried = True

            if util_pct >= max_gpu_util:
                reasons.append(BACKEND_RES_REASON_GPU_UTIL.format(util_pct, max_gpu_util))
            if free_vram_gb <= min_vram_gb:
                reasons.append(BACKEND_RES_REASON_VRAM.format(free_vram_gb, min_vram_gb))
    except Exception as e:
        logger.debug("nvidia-smi query unavailable: %s", e)

    # Fallback via torch.cuda if nvidia-smi failed
    if not gpu_queried:
        try:
            import torch
            if torch.cuda.is_available():
                free_bytes, _ = torch.cuda.mem_get_info()
                free_vram_gb = round(free_bytes / (1024 ** 3), 2)
                stats["gpu_free_vram_gb"] = free_vram_gb
                stats["gpu_util_pct"] = 0.0
                if free_vram_gb <= min_vram_gb:
                    reasons.append(BACKEND_RES_REASON_VRAM.format(free_vram_gb, min_vram_gb))
        except Exception as e:
            logger.debug("torch.cuda query failed: %s", e)

    if reasons:
        msg = BACKEND_RES_FAIL_PREFIX + "；".join(reasons)
        logger.warning("Resource check failed: %s", msg)
        return False, msg, stats

    logger.info("Resource check passed: RAM=%.2f GB, GPU Util=%s%%, Free VRAM=%s GB",
                stats.get("ram_available_gb", 0), stats.get("gpu_util_pct"), stats.get("gpu_free_vram_gb"))
    return True, "", stats


def start_comfyui_backend(server_url: Optional[str] = None, skip_resource_check: bool = False) -> Tuple[bool, str]:
    """Starts the ComfyUI backend server in an independent process if not running."""
    global _COMFY_PROCESS
    server_url = server_url or COMFY_SERVER_URL
    is_ok, _ = check_server(server_url)
    if is_ok:
        logger.info("ComfyUI backend already running at %s", server_url)
        return True, BACKEND_START_ALREADY_MSG

    if not skip_resource_check:
        res_ok, res_msg, _ = check_system_resources()
        if not res_ok:
            return False, res_msg

    main_py = os.path.join(COMFY_ROOT, "main.py")
    if not os.path.exists(main_py):
        logger.error("ComfyUI main script missing: %s", main_py)
        return False, BACKEND_START_NO_MAIN_MSG.format(main_py)
    if not os.path.exists(COMFY_PYTHON):
        logger.error("ComfyUI Python venv missing: %s", COMFY_PYTHON)
        return False, BACKEND_START_NO_PY_MSG.format(COMFY_PYTHON)

    cmd = [
        COMFY_PYTHON,
        main_py,
        "--listen", "0.0.0.0",
        "--port", "8188",
        "--output-directory", r"F:\program_file\Comfy-Desktop\ComfyUI-Shared\output",
        "--input-directory", r"F:\program_file\Comfy-Desktop\ComfyUI-Shared\input",
    ]

    try:
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010)
        logger.info("Spawning ComfyUI backend process: %s", " ".join(cmd))
        _COMFY_PROCESS = subprocess.Popen(cmd, cwd=COMFY_ROOT, creationflags=flags)
    except Exception as e:
        logger.error("Failed to spawn ComfyUI process: %s", e)
        return False, BACKEND_START_SPAWN_FAIL_MSG.format(str(e))

    # Wait and verify up to 15 seconds
    for _ in range(15):
        time.sleep(1)
        ok, _ = check_server(server_url)
        if ok:
            logger.info("ComfyUI backend verified online at %s", server_url)
            return True, BACKEND_START_READY_MSG

    logger.info("ComfyUI start command sent; still loading in background")
    return True, BACKEND_START_LOADING_MSG


def stop_comfyui_backend(server_url: Optional[str] = None) -> Tuple[bool, str]:
    """Stops the ComfyUI backend process."""
    global _COMFY_PROCESS
    server_url = server_url or COMFY_SERVER_URL
    is_ok, _ = check_server(server_url)
    if not is_ok and _COMFY_PROCESS is None:
        logger.info("ComfyUI backend already offline")
        return False, BACKEND_STOP_ALREADY_OFF_MSG

    logger.info("Stopping ComfyUI backend (server_url: %s)...", server_url)
    # 1. Terminate tracked subprocess if available
    if _COMFY_PROCESS is not None:
        try:
            _COMFY_PROCESS.terminate()
            _COMFY_PROCESS.kill()
        except Exception:
            pass
        _COMFY_PROCESS = None

    # 2. Terminate any process bound to the server port (default 8188)
    try:
        parsed = urlparse(server_url if "://" in str(server_url) else f"http://{server_url}")
        port_int = parsed.port if parsed.port is not None else 8188
        if not (1 <= int(port_int) <= 65535):
            raise ValueError(f"Invalid ComfyUI server port: {port_int!r}")

        # Look up owning PID via PowerShell on Windows without shell=True
        ps_cmd = [
            "powershell",
            "-NoProfile",
            "-Command",
            f"(Get-NetTCPConnection -LocalPort {int(port_int)} -ErrorAction SilentlyContinue).OwningProcess",
        ]
        out = subprocess.check_output(ps_cmd, shell=False, timeout=10).decode(errors="replace").strip()
        for line in out.splitlines():
            pid = line.strip()
            if pid and pid.isdigit() and int(pid) > 0:
                logger.info("Terminating process PID %s on port %s", pid, port_int)
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(int(pid)), "/T"],
                    shell=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                )
    except Exception as e:
        logger.warning("Error stopping port processes: %s", e)

    time.sleep(1)
    is_ok, _ = check_server(server_url)
    if not is_ok:
        logger.info("ComfyUI backend stopped successfully.")
        return True, BACKEND_STOP_OK_MSG
    else:
        logger.warning("ComfyUI backend failed to terminate completely.")
        return False, BACKEND_STOP_FAIL_MSG


_MAX_UPLOAD_FILENAME_BYTES = 240


def _file_content_hash(file_path: str, length: int = 12) -> str:
    """Computes a short SHA-256 hex digest of a file's contents in chunks."""
    digest = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()[:length]


def _build_hashed_upload_filename(
    orig_filename: str,
    content_hash: str,
    max_bytes: int = _MAX_UPLOAD_FILENAME_BYTES,
) -> str:
    """Builds `{hash}_{orig_filename}` while keeping UTF-8 byte length within filesystem limits."""
    prefix = f"{content_hash}_"
    candidate = f"{prefix}{orig_filename}"
    if len(candidate.encode("utf-8")) <= max_bytes:
        return candidate

    stem, ext = os.path.splitext(orig_filename)
    ext_bytes = ext.encode("utf-8")
    prefix_bytes = prefix.encode("utf-8")
    if len(prefix_bytes) + len(ext_bytes) >= max_bytes:
        # Pathological extension length: keep prefix + truncated raw name
        budget = max(1, max_bytes - len(prefix_bytes))
        return prefix + orig_filename.encode("utf-8")[:budget].decode("utf-8", errors="ignore")

    stem_budget = max(0, max_bytes - len(prefix_bytes) - len(ext_bytes))
    truncated_stem = stem.encode("utf-8")[:stem_budget].decode("utf-8", errors="ignore")
    return f"{prefix}{truncated_stem}{ext}"


def upload_media_file(file_path: str, server_url: Optional[str] = None) -> str:
    """Uploads an image, video, or audio file to ComfyUI's input directory.
    Prefixes the uploaded filename with a 12-char SHA-256 content hash so
    same-name/different-content files never collide in ComfyUI's cache or queue,
    while identical content still benefits from caching."""
    server_url = server_url or COMFY_SERVER_URL
    if not file_path or not os.path.exists(file_path):
        logger.error("Upload failed: file not found: %s", file_path)
        raise FileNotFoundError(BACKEND_MSG_FILE_MISSING.format(file_path))

    orig_filename = os.path.basename(file_path)
    upload_filename = _build_hashed_upload_filename(orig_filename, _file_content_hash(file_path))
    file_size = os.path.getsize(file_path)
    url = f"{server_url}/upload/image"
    logger.info("Uploading media file '%s' as '%s' (%d bytes) to %s...",
                orig_filename, upload_filename, file_size, url)

    with open(file_path, "rb") as f:
        files = {"image": (upload_filename, f)}
        data = {"overwrite": "true", "type": "input"}
        response = requests.post(url, files=files, data=data, timeout=60)
        response.raise_for_status()
        result = response.json()
        uploaded_name = result.get("name", upload_filename)
        logger.info("Media file uploaded successfully as '%s'", uploaded_name)
        return uploaded_name


def queue_prompt(prompt_graph: Dict[str, Any], client_id: str, server_url: Optional[str] = None) -> str:
    """Submits a prompt graph to ComfyUI."""
    server_url = server_url or COMFY_SERVER_URL
    url = f"{server_url}/prompt"
    payload = {"prompt": prompt_graph, "client_id": client_id}
    logger.info("Submitting prompt graph (%d nodes, client_id: %s) to %s...", len(prompt_graph), client_id[:8], url)
    response = requests.post(url, json=payload, timeout=30)
    response.raise_for_status()
    data = response.json()
    if "prompt_id" not in data:
        error_msg = data.get("error", BACKEND_MSG_UNKNOWN_ERROR)
        node_errors = data.get("node_errors", {})
        logger.error("ComfyUI rejected prompt execution: %s (%s)", error_msg, node_errors)
        raise RuntimeError(BACKEND_MSG_QUEUE_REJECT.format(error_msg, json.dumps(node_errors, ensure_ascii=False)))
    prompt_id = data["prompt_id"]
    logger.info("ComfyUI accepted prompt! Assigned prompt_id: %s", prompt_id)
    return prompt_id


def interrupt_execution(prompt_id: Optional[str] = None, server_url: Optional[str] = None) -> bool:
    """
    Interrupts current execution on ComfyUI and dequeues the given prompt_id if pending.
    Returns True if an interrupt or delete request succeeded, False otherwise.
    """
    server_url = server_url or COMFY_SERVER_URL
    success = False

    # 1. If prompt_id is specified, dequeue from pending queue or cancel job
    if prompt_id:
        # Try modern job cancel endpoint
        try:
            cancel_resp = requests.post(f"{server_url}/api/jobs/{prompt_id}/cancel", timeout=3)
            if cancel_resp.status_code == 200:
                logger.info("ComfyUI cancelled job %s via /api/jobs/{id}/cancel", prompt_id)
                success = True
        except Exception:
            pass

        # Dequeue from pending queue
        try:
            del_resp = requests.post(f"{server_url}/queue", json={"delete": [prompt_id]}, timeout=3)
            if del_resp.status_code == 200:
                logger.info("ComfyUI deleted prompt %s from queue", prompt_id)
                success = True
        except Exception:
            pass

        # Targeted interrupt
        try:
            int_resp = requests.post(f"{server_url}/interrupt", json={"prompt_id": prompt_id}, timeout=3)
            if int_resp.status_code == 200:
                logger.info("ComfyUI interrupted prompt %s via /interrupt", prompt_id)
                success = True
        except Exception:
            pass

    else:
        # 2. General interrupt for any currently executing prompt only if prompt_id is None
        try:
            gen_resp = requests.post(f"{server_url}/interrupt", json={}, timeout=3)
            if gen_resp.status_code == 200:
                logger.info("ComfyUI general /interrupt sent successfully")
                success = True
        except Exception as e:
            logger.debug("ComfyUI general interrupt exception: %s", e)

    return success


_ILLEGAL_OUTPUT_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def _safe_output_path(raw_filename: str, output_dir: Optional[str] = None) -> str:
    """Sanitizes an output filename to a strict basename inside OUTPUT_DIR (blocks path traversal)."""
    base_dir = os.path.realpath(output_dir or OUTPUT_DIR)
    os.makedirs(base_dir, exist_ok=True)
    base_name = os.path.basename(str(raw_filename or "").replace("\\", "/").rstrip("/"))
    safe_name = _ILLEGAL_OUTPUT_FILENAME_RE.sub("_", base_name).strip(" .")
    if not safe_name or safe_name in (".", ".."):
        raise ValueError(f"Invalid output filename: {raw_filename!r}")
    local_filename = f"{int(time.time())}_{safe_name}"
    target = os.path.realpath(os.path.join(base_dir, local_filename))
    if os.path.commonpath([base_dir, target]) != base_dir or target == base_dir:
        raise ValueError(f"Output path escapes OUTPUT_DIR: {raw_filename!r}")
    return target


def download_output_file(
    filename: str,
    subfolder: str = "",
    folder_type: str = "output",
    server_url: Optional[str] = None,
) -> str:
    """Downloads an output file from ComfyUI to local output directory."""
    server_url = server_url or COMFY_SERVER_URL
    local_path = _safe_output_path(filename)
    params = {"filename": filename, "subfolder": subfolder, "type": folder_type}
    view_url = f"{server_url}/view"
    logger.info("Downloading output file '%s' from %s...", filename, view_url)
    resp = requests.get(view_url, params=params, stream=True, timeout=120)
    resp.raise_for_status()

    with open(local_path, "wb") as f:
        for chunk in resp.iter_content(chunk_size=1024 * 1024):
            if chunk:
                f.write(chunk)

    file_size = os.path.getsize(local_path)
    logger.info("Downloaded output file saved to %s (%d bytes)", local_path, file_size)
    return local_path


def save_local_output(src_path: str) -> str:
    """把「同機 ComfyUI」已直接寫在硬碟上的輸出檔（絕對路徑，如 comfy-mss
    Save Audio 的 saved_paths）複製進 WebUI 的 OUTPUT_DIR；命名與落檔規則同
    download_output_file（時間前綴防衝撞）。"""
    if not src_path or not os.path.exists(src_path):
        raise FileNotFoundError(BACKEND_MSG_FILE_MISSING.format(src_path))
    filename = os.path.basename(str(src_path).replace("\\", "/"))
    file_size = os.path.getsize(src_path)
    local_path = _safe_output_path(filename)
    logger.info("Copying local backend output file '%s' (%d bytes) to %s...", filename, file_size, local_path)
    shutil.copyfile(src_path, local_path)
    logger.info("Local output copy saved to %s (%d bytes)", local_path, os.path.getsize(local_path))
    return local_path


async def _listen_websocket_progress(
    ws_url: str,
    client_id: str,
    prompt_id: str,
    progress_queue: asyncio.Queue,
):
    """Listens to ComfyUI WebSocket messages for execution progress."""
    full_ws_url = f"{ws_url}/ws?clientId={client_id}"
    try:
        async with websockets.connect(full_ws_url, max_size=100 * 1024 * 1024) as ws:
            while True:
                msg = await ws.recv()
                if isinstance(msg, str):
                    event = json.loads(msg)
                    event_type = event.get("type")
                    data = event.get("data", {})

                    if event_type == "status":
                        exec_info = data.get("status", {}).get("exec_info", {})
                        queue_remaining = exec_info.get("queue_remaining", 0)
                        await progress_queue.put({"type": "queue", "remaining": queue_remaining})

                    elif event_type == "progress":
                        val = data.get("value", 0)
                        max_val = data.get("max", 1)
                        node = data.get("node")
                        await progress_queue.put({"type": "progress", "val": val, "max": max_val, "node": node})

                    elif event_type == "executing":
                        node = data.get("node")
                        p_id = data.get("prompt_id")
                        if node is None and p_id == prompt_id:
                            # Prompt execution finished!
                            await progress_queue.put({"type": "done"})
                            break
                        else:
                            await progress_queue.put({"type": "executing", "node": node})

                    elif event_type == "executed":
                        p_id = data.get("prompt_id")
                        if p_id == prompt_id:
                            output_data = data.get("output", {})
                            await progress_queue.put({"type": "executed", "output": output_data})
    except Exception as e:
        await progress_queue.put({"type": "ws_error", "error": str(e)})


def run_and_monitor(
    prompt_graph: Dict[str, Any],
    server_url: str = COMFY_SERVER_URL,
    ws_url: str = COMFY_WS_URL,
) -> Generator[Tuple[float, str, Optional[str]], None, None]:
    """
    Submits workflow and yields (progress_percent [0.0 - 1.0], status_text, video_path).
    Compatible with Gradio generator functions.
    """
    is_ok, msg = check_server(server_url)
    if not is_ok:
        yield 0.0, BACKEND_MON_FAILED_MSG.format(msg), None
        return

    client_id = str(uuid.uuid4())
    yield 0.05, BACKEND_MON_SUBMITTING, None

    try:
        prompt_id = queue_prompt(prompt_graph, client_id, server_url)
    except Exception as e:
        yield 0.0, BACKEND_MON_SUBMIT_FAILED.format(str(e)), None
        return

    yield 0.1, BACKEND_MON_QUEUED.format(prompt_id[:8]), None

    # Track progress via polling & history as fallback
    start_time = time.time()
    video_path = None
    last_step = 0
    total_steps = 20

    while True:
        # Check history to see if completed
        try:
            h_resp = requests.get(f"{server_url}/history/{prompt_id}", timeout=5)
            if h_resp.status_code == 200:
                history = h_resp.json().get(prompt_id, {})
                outputs = history.get("outputs", {})
                if outputs:
                    # Look for video output in any node
                    for nid, nout in outputs.items():
                        # SaveVideo or VHS outputs
                        video_items = nout.get("videos") or nout.get("gifs") or nout.get("images") or []
                        for item in video_items:
                            filename = item.get("filename")
                            if filename and (filename.endswith(".mp4") or filename.endswith(".webm") or filename.endswith(".mkv")):
                                subfolder = item.get("subfolder", "")
                                folder_type = item.get("type", "output")
                                yield 0.95, BACKEND_MON_SAVING, None
                                video_path = download_output_file(filename, subfolder, folder_type, server_url)
                                total_elapsed = round(time.time() - start_time, 1)
                                yield 1.0, BACKEND_MON_SUCCESS.format(total_elapsed), video_path
                                return
        except Exception:
            pass

        # Check prompt queue status
        try:
            q_resp = requests.get(f"{server_url}/queue", timeout=5)
            if q_resp.status_code == 200:
                q_data = q_resp.json()
                running = [item[1] for item in q_data.get("queue_running", [])]
                pending = [item[1] for item in q_data.get("queue_pending", [])]

                elapsed = int(time.time() - start_time)
                hrs = int(elapsed // 3600)
                mins = int((elapsed % 3600) // 60)
                secs = int(elapsed % 60)
                if hrs > 0:
                    time_str = BACKEND_TIME_HMS.format(hrs, mins, secs)
                elif mins > 0:
                    time_str = BACKEND_TIME_MS.format(mins, secs)
                else:
                    time_str = BACKEND_TIME_S.format(secs)

                if prompt_id in running:
                    yield 0.3 + min(0.65, elapsed / 1800.0), BACKEND_MON_SAMPLING.format(time_str), None
                elif prompt_id in pending:
                    yield 0.15, BACKEND_MON_WAITING.format(time_str), None
                else:
                    time.sleep(1)
        except Exception:
            pass

        time.sleep(2)


def free_comfyui_memory(server_url: Optional[str] = None) -> Tuple[bool, str]:
    """Calls ComfyUI's /free endpoint to unload models and free PyTorch VRAM."""
    server_url = server_url or COMFY_SERVER_URL
    try:
        resp = requests.post(
            f"{server_url}/free",
            json={"unload_models": True, "free_memory": True},
            timeout=5,
        )
        if resp.status_code == 200:
            logger.info("ComfyUI memory freed successfully via /free endpoint.")
            return True, BACKEND_FREE_OK_MSG
        return False, BACKEND_FREE_STATUS_MSG.format(resp.status_code)
    except Exception as e:
        logger.warning("Failed to call /free on ComfyUI: %s", e)
        return False, BACKEND_FREE_FAIL_MSG.format(str(e))


def clear_comfyui_queue(server_url: Optional[str] = None) -> Tuple[bool, str]:
    """Calls ComfyUI's /queue endpoint to clear all pending prompts."""
    server_url = server_url or COMFY_SERVER_URL
    try:
        resp = requests.post(
            f"{server_url}/queue",
            json={"clear": True},
            timeout=5,
        )
        if resp.status_code == 200:
            logger.info("ComfyUI pending queue cleared successfully.")
            return True, BACKEND_CLEAR_OK_MSG
        return False, BACKEND_CLEAR_STATUS_MSG.format(resp.status_code)
    except Exception as e:
        logger.warning("Failed to call /queue clear on ComfyUI: %s", e)
        return False, BACKEND_CLEAR_FAIL_MSG.format(str(e))


def get_comfyui_queue_status(server_url: Optional[str] = None) -> Dict[str, Any]:
    """Queries ComfyUI /queue and returns structured running and pending list."""
    server_url = server_url or COMFY_SERVER_URL
    try:
        resp = requests.get(f"{server_url}/queue", timeout=3)
        if resp.status_code == 200:
            data = resp.json()
            running = data.get("queue_running", [])
            pending = data.get("queue_pending", [])
            return {
                "online": True,
                "running_count": len(running),
                "pending_count": len(pending),
                "running": running,
                "pending": pending,
            }
    except Exception:
        pass
    return {
        "online": False,
        "running_count": 0,
        "pending_count": 0,
        "running": [],
        "pending": [],
    }


def get_system_dashboard_data() -> Dict[str, Any]:
    """Gathers comprehensive RAM, GPU, Disk, and ComfyUI status for admin dashboard."""
    import shutil
    data: Dict[str, Any] = {
        "ram_total_gb": 0.0,
        "ram_used_gb": 0.0,
        "ram_available_gb": 0.0,
        "ram_percent": 0.0,
        "gpu_util_pct": 0.0,
        "vram_total_gb": 0.0,
        "vram_used_gb": 0.0,
        "vram_free_gb": 0.0,
        "vram_percent": 0.0,
        "disk_total_gb": 0.0,
        "disk_used_gb": 0.0,
        "disk_free_gb": 0.0,
        "disk_percent": 0.0,
        "comfy_online": False,
        "comfy_pid": None,
        "running_count": 0,
        "pending_count": 0,
    }

    # RAM
    if psutil is not None:
        try:
            vm = psutil.virtual_memory()
            data["ram_total_gb"] = round(vm.total / (1024 ** 3), 1)
            data["ram_used_gb"] = round(vm.used / (1024 ** 3), 1)
            data["ram_available_gb"] = round(vm.available / (1024 ** 3), 1)
            data["ram_percent"] = vm.percent
        except Exception:
            pass

    # GPU via nvidia-smi
    gpu_found = False
    try:
        cmd = "nvidia-smi --query-gpu=utilization.gpu,memory.total,memory.used,memory.free --format=csv,noheader,nounits"
        out = subprocess.check_output(cmd, shell=True, text=True, timeout=5)
        lines = out.strip().splitlines()
        if lines:
            parts = [p.strip() for p in lines[0].split(",")]
            data["gpu_util_pct"] = float(parts[0])
            total_mb = float(parts[1])
            used_mb = float(parts[2])
            free_mb = float(parts[3])
            data["vram_total_gb"] = round(total_mb / 1024.0, 1)
            data["vram_used_gb"] = round(used_mb / 1024.0, 1)
            data["vram_free_gb"] = round(free_mb / 1024.0, 1)
            data["vram_percent"] = round((used_mb / total_mb) * 100, 1) if total_mb > 0 else 0.0
            gpu_found = True
    except Exception:
        pass

    # Fallback GPU via torch.cuda
    if not gpu_found:
        try:
            import torch
            if torch.cuda.is_available():
                free_b, total_b = torch.cuda.mem_get_info()
                used_b = total_b - free_b
                data["vram_total_gb"] = round(total_b / (1024 ** 3), 1)
                data["vram_used_gb"] = round(used_b / (1024 ** 3), 1)
                data["vram_free_gb"] = round(free_b / (1024 ** 3), 1)
                data["vram_percent"] = round((used_b / total_b) * 100, 1) if total_b > 0 else 0.0
        except Exception:
            pass

    # Disk (OUTPUT_DIR)
    try:
        usage = shutil.disk_usage(OUTPUT_DIR)
        data["disk_total_gb"] = round(usage.total / (1024 ** 3), 1)
        data["disk_used_gb"] = round(usage.used / (1024 ** 3), 1)
        data["disk_free_gb"] = round(usage.free / (1024 ** 3), 1)
        data["disk_percent"] = round((usage.used / usage.total) * 100, 1) if usage.total > 0 else 0.0
    except Exception:
        pass

    # Comfy status & Queue
    q_status = get_comfyui_queue_status()
    data["comfy_online"] = q_status["online"]
    data["running_count"] = q_status["running_count"]
    data["pending_count"] = q_status["pending_count"]
    if _COMFY_PROCESS and _COMFY_PROCESS.poll() is None:
        data["comfy_pid"] = _COMFY_PROCESS.pid

    return data

