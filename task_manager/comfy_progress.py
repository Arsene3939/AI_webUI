"""
ComfyUI job lifecycle for a single task (Spec 2026-10-31 task-manager modularization):
- submit the workflow graph (queue_prompt)
- websocket listener pushing real-time step/node progress onto the Task
- the 0.5s polling loop that derives stage/message from /history + /queue,
  downloads the finished output, and the backend-liveness watchdog
  (Spec 2026-10-31 task 2: consecutive dead probes abort the task as interrupted)

queue_prompt / download_output_file are resolved through the task_manager facade at
call time (_pkg.*) so tests patching task_manager.queue_prompt keep intercepting here.
"""
import asyncio
import json
import threading
import time
import uuid
from typing import Any, Callable, Dict, Optional

import requests
import websockets

import task_manager as _pkg
from ui_text import (
    COMFY_MSS_TASK_MSG_COMPLETED,
    COMFY_MSS_TASK_MSG_COMPOSITING,
    COMFY_MSS_TASK_MSG_SAMPLING_PLAIN,
    COMFY_MSS_TASK_MSG_SAMPLING_PLAIN_ELAPSED,
    COMFY_MSS_TASK_MSG_SAMPLING_STEPS,
    COMFY_MSS_TASK_MSG_SAMPLING_STEPS_ELAPSED,
    COMFY_MSS_TASK_MSG_SAVING,
    TASK_MSG_BACKEND_OFFLINE,
    TASK_MSG_COMPLETED,
    TASK_MSG_COMPOSITING,
    TASK_MSG_GEN_FAILED,
    TASK_MSG_INTERRUPTED_LOOP,
    TASK_MSG_LOADING_MODELS,
    TASK_MSG_QUEUED,
    TASK_MSG_QUEUED_WAITED,
    TASK_MSG_SAVING,
    TASK_MSG_SAMPLING_PLAIN,
    TASK_MSG_SAMPLING_PLAIN_ELAPSED,
    TASK_MSG_SAMPLING_STEPS,
    TASK_MSG_SAMPLING_STEPS_ELAPSED,
    TASK_MSG_SUBMITTING,
    TASK_MSG_SUBMIT_FAILED,
    TASK_TIME_HMS,
    TASK_TIME_MS,
    TASK_TIME_S,
)
from utils.logger import get_logger

from .models import Task, extract_completed_outputs
from .mss_naming import rename_mss_outputs

logger = get_logger("TaskManager")

BACKEND_FAILURE_LIMIT = 10  # consecutive polls where BOTH history and queue requests fail

_DEFAULT_STAGE_MSGS: Dict[str, str] = {
    "sampling_steps": TASK_MSG_SAMPLING_STEPS,
    "sampling_steps_elapsed": TASK_MSG_SAMPLING_STEPS_ELAPSED,
    "sampling_plain": TASK_MSG_SAMPLING_PLAIN,
    "sampling_plain_elapsed": TASK_MSG_SAMPLING_PLAIN_ELAPSED,
    "compositing": TASK_MSG_COMPOSITING,
    "saving": TASK_MSG_SAVING,
    "completed": TASK_MSG_COMPLETED,
}

_MODULE_STAGE_MSGS: Dict[str, Dict[str, str]] = {
    Task.MODULE_COMFY_MSS: {
        "sampling_steps": COMFY_MSS_TASK_MSG_SAMPLING_STEPS,
        "sampling_steps_elapsed": COMFY_MSS_TASK_MSG_SAMPLING_STEPS_ELAPSED,
        "sampling_plain": COMFY_MSS_TASK_MSG_SAMPLING_PLAIN,
        "sampling_plain_elapsed": COMFY_MSS_TASK_MSG_SAMPLING_PLAIN_ELAPSED,
        "compositing": COMFY_MSS_TASK_MSG_COMPOSITING,
        "saving": COMFY_MSS_TASK_MSG_SAVING,
        "completed": COMFY_MSS_TASK_MSG_COMPLETED,
    },
}


def stage_msg(task: Task, key: str) -> str:
    """依任務所屬模組取得對應階段文案模板（MSS 使用音訊文案，其餘沿用預設）。"""
    return _MODULE_STAGE_MSGS.get(task.module, _DEFAULT_STAGE_MSGS)[key]


def format_elapsed(elapsed: float) -> str:
    """將經過秒數格式化為人類可讀的耗時字串（秒 / 分秒 / 時分秒）。"""
    hrs = int(elapsed // 3600)
    mins = int((elapsed % 3600) // 60)
    secs = int(elapsed % 60)
    if hrs > 0:
        return TASK_TIME_HMS.format(hrs, mins, secs)
    if mins > 0:
        return TASK_TIME_MS.format(mins, secs)
    return TASK_TIME_S.format(secs)


def ws_listener(
    ws_url: str,
    client_id: str,
    prompt_id: str,
    task: Task,
    prompt_graph: Optional[Dict[str, Any]],
    stop_event: threading.Event,
):
    """Listens to ComfyUI websocket for real-time progress steps and executing node names."""
    async def listen():
        full_ws = f"{ws_url}/ws?clientId={client_id}"
        try:
            async with websockets.connect(full_ws, ping_timeout=20, close_timeout=5) as ws:
                logger.debug("[Task %s] WebSocket connected to %s", task.task_id, full_ws)
                while not stop_event.is_set():
                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=1.0)
                    except asyncio.TimeoutError:
                        continue
                    if isinstance(msg, str):
                        event = json.loads(msg)
                        etype = event.get("type")
                        data = event.get("data", {})
                        if etype == "progress":
                            p_id = data.get("prompt_id")
                            if p_id and p_id != prompt_id:
                                continue
                            v = data.get("value", 0)
                            m = data.get("max", 1)
                            if m > 0:
                                task.step = v
                                task.total_steps = m
                                task.progress = min(0.95, max(0.15, 0.15 + (v / m) * 0.77))
                                if v < m:
                                    task.stage = "sampling"
                                else:
                                    task.stage = "postprocessing"
                        elif etype == "executing":
                            node = data.get("node")
                            p_id = data.get("prompt_id")
                            if p_id == prompt_id:
                                if node is None:
                                    task.stage = "completed"
                                else:
                                    task.current_node = str(node)
                                    node_key = str(node)
                                    node_info = prompt_graph.get(node_key, {}) if prompt_graph else {}
                                    class_type = str(node_info.get("class_type", "")).lower()
                                    node_str = f"{node_key} {class_type}".lower()
                                    if any(k in node_str for k in ["vae_decode", "vaedecode", "create_video", "createvideo",
                                                                   "save_video", "savevideo", "save_image", "saveimage",
                                                                   "save_audio", "saveaudio", "audio_ensemble", "audioensemble"]):
                                        task.stage = "postprocessing"
                                    elif any(k in node_str for k in ["sampler", "sampling", "ksampler"]):
                                        task.stage = "sampling"
                                        if task.total_steps > 0:
                                            task.message = stage_msg(task, "sampling_steps").format(task.step, task.total_steps)
                                        else:
                                            task.message = stage_msg(task, "sampling_plain")
                                    elif task.stage not in ("sampling", "postprocessing"):
                                        task.stage = "preprocessing"
        except Exception as e:
            logger.debug("[Task %s] WebSocket closed or unreachable: %s", task.task_id, e)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(listen())
    except Exception:
        pass
    finally:
        loop.close()


def monitor_worker(
    task: Task,
    prompt_graph: Dict[str, Any],
    server_url: str,
    save: Callable[[], None],
):
    """Submits the task's workflow to ComfyUI then polls it to completion/failure."""
    if task.cancel_event.is_set() or task.status == "interrupted":
        logger.info("[Task %s] Interrupted before starting worker.", task.task_id)
        return

    task.status = "running"
    task.stage = "preprocessing"
    task.message = TASK_MSG_SUBMITTING
    task.progress = 0.08
    logger.info("[Task %s] Submitting workflow graph to ComfyUI (%s)...", task.task_id, server_url)

    client_id = str(uuid.uuid4())
    try:
        if task.cancel_event.is_set() or task.status == "interrupted":
            logger.info("[Task %s] Interrupted before queueing prompt.", task.task_id)
            return
        prompt_id = _pkg.queue_prompt(prompt_graph, client_id, server_url)
        task.prompt_id = prompt_id
        task.status = "queued"
        task.stage = "pending"
        task.message = TASK_MSG_QUEUED
        task.progress = 0.15
        logger.info("[Task %s] Prompt queued successfully! Assigned ComfyUI prompt_id: %s", task.task_id, prompt_id)
    except Exception as e:
        if task.cancel_event.is_set() or task.status == "interrupted":
            logger.info("[Task %s] Interrupted during prompt submission: %s", task.task_id, e)
            return
        task.status = "failed"
        task.stage = "failed"
        task.message = TASK_MSG_SUBMIT_FAILED.format(str(e))
        save()
        logger.error("[Task %s] Failed to queue prompt to ComfyUI: %s", task.task_id, e)
        return

    # Start WebSocket progress listener for real-time steps
    stop_ws = threading.Event()
    ws_url = server_url.replace("http://", "ws://").replace("https://", "wss://")
    ws_thread = threading.Thread(
        target=ws_listener,
        args=(ws_url, client_id, task.prompt_id, task, prompt_graph, stop_ws),
        daemon=True,
    )
    ws_thread.start()

    start_time = time.time()
    last_logged_step = -1
    last_logged_stage = task.stage
    backend_failures = 0

    while True:
        if task.status == "completed":
            # 輪詢計時器的 sync_task_with_server 已先把完成輸出取回（雙軌各存一份複製）：
            # worker 别再複製第二份、别覆盖 output_paths（两份落地档案会让播放器/任务对不上）。
            stop_ws.set()
            return
        if task.cancel_event.is_set() or task.status == "interrupted":
            task.status = "interrupted"
            task.stage = "interrupted"
            task.message = TASK_MSG_INTERRUPTED_LOOP
            stop_ws.set()
            save()
            logger.info("[Task %s] Interrupted.", task.task_id)
            return

        elapsed = round(time.time() - start_time, 1)
        task.elapsed = elapsed

        time_str = format_elapsed(elapsed)

        # Log stage changes
        if task.stage != last_logged_stage:
            logger.info("[Task %s] Stage changed -> %s (%s)", task.task_id, task.stage, task.message)
            last_logged_stage = task.stage

        # Log step progress
        if task.stage == "sampling" and task.step != last_logged_step and task.total_steps > 0:
            logger.info("[Task %s] Sampling: %d/%d steps (%d%%, elapsed: %s)",
                        task.task_id, task.step, task.total_steps, int(task.progress * 100), time_str)
            last_logged_step = task.step

        history_ok = False
        queue_ok = False

        # 1. Check if finished or failed in ComfyUI history
        try:
            h_resp = requests.get(f"{server_url}/history/{task.prompt_id}", timeout=5)
            history_ok = True
            if h_resp.status_code == 200:
                history = h_resp.json().get(task.prompt_id, {})
                outputs = history.get("outputs", {})
                # 影片 / 圖片 / 音訊 / saved_paths 一律經同一個抽取器處理
                # （Spec 2026-11-21：comfy_image 輸出 .png、comfy_mss 輸出 .wav/.flac/.mp3）
                found_list = extract_completed_outputs(outputs) if outputs else []
                if found_list:
                    task.stage = "postprocessing"
                    task.message = stage_msg(task, "saving").format(time_str)
                    task.progress = 0.95
                    # 逐筆取回全部輸出（comfy-mss 雙 Save Audio：人聲＋伴奏兩軌都要落地）
                    local_paths = []
                    for found in found_list:
                        if found["mode"] == "local":
                            logger.info("[Task %s] Output detected on backend disk: %s. Copying...", task.task_id, found["path"])
                            local_paths.append(_pkg.save_local_output(found["path"]))
                        else:
                            logger.info("[Task %s] Output detected in ComfyUI: %s. Downloading...", task.task_id, found["filename"])
                            local_paths.append(_pkg.download_output_file(found["filename"], found["subfolder"], found["folder_type"], server_url))
                    local_paths = rename_mss_outputs(task, local_paths)
                    task.output_paths = local_paths
                    task.video_path = local_paths[0]
                    task.status = "completed"
                    task.stage = "completed"
                    task.progress = 1.0
                    task.completed_at = time.time()
                    task.message = stage_msg(task, "completed").format(time_str)
                    stop_ws.set()
                    save()
                    logger.info("[Task %s] Completed! Saved to: %s (Total time: %s)", task.task_id, local_paths, time_str)
                    return

                status_info = history.get("status", {})
                if status_info.get("status_str") == "error":
                    task.status = "failed"
                    task.stage = "failed"
                    task.message = TASK_MSG_GEN_FAILED
                    stop_ws.set()
                    save()
                    logger.error("[Task %s] ComfyUI reported execution error: %s", task.task_id, status_info)
                    return
        except Exception as e:
            logger.debug("[Task %s] History check exception: %s", task.task_id, e)

        # 2. Check queue position / running state
        try:
            q_resp = requests.get(f"{server_url}/queue", timeout=5)
            queue_ok = True
            if q_resp.status_code == 200:
                q_data = q_resp.json()
                running = [item[1] for item in q_data.get("queue_running", [])]
                pending = [item[1] for item in q_data.get("queue_pending", [])]

                if task.total_steps > 0 and task.step >= task.total_steps:
                    task.status = "running"
                    task.stage = "postprocessing"
                    task.message = stage_msg(task, "compositing").format(time_str)
                elif task.stage == "postprocessing":
                    task.status = "running"
                    task.message = stage_msg(task, "compositing").format(time_str)
                elif task.stage == "sampling" or (task.total_steps > 0 and task.step > 0):
                    task.status = "running"
                    task.stage = "sampling"
                    if task.total_steps > 0:
                        task.message = stage_msg(task, "sampling_steps_elapsed").format(task.step, task.total_steps, time_str)
                    else:
                        task.message = stage_msg(task, "sampling_plain_elapsed").format(time_str)
                elif task.prompt_id in running:
                    task.status = "running"
                    task.stage = "preprocessing"
                    task.progress = min(0.95, 0.25 + (elapsed / 1800.0) * 0.70)
                    task.message = TASK_MSG_LOADING_MODELS.format(time_str)
                elif task.prompt_id in pending:
                    task.status = "queued"
                    task.stage = "pending"
                    task.progress = 0.18
                    task.message = TASK_MSG_QUEUED_WAITED.format(time_str)
        except Exception as e:
            logger.debug("[Task %s] Queue poll exception: %s", task.task_id, e)

        # 3. Backend-liveness watchdog: if the ComfyUI server stops answering every probe
        #    (e.g. its terminal was killed mid-generation), abort the task instead of
        #    spinning forever, and persist the record so it shows up in history.
        if not history_ok and not queue_ok:
            backend_failures += 1
            if backend_failures >= BACKEND_FAILURE_LIMIT:
                task.status = "interrupted"
                task.stage = "interrupted"
                task.message = TASK_MSG_BACKEND_OFFLINE
                stop_ws.set()
                save()
                logger.error(
                    "[Task %s] Backend unreachable for %d consecutive polls at step %d/%d "
                    "(elapsed: %s) — aborting task as interrupted.",
                    task.task_id, backend_failures, task.step, task.total_steps, time_str,
                )
                return
        else:
            backend_failures = 0

        time.sleep(0.5)
