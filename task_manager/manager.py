"""
TaskManager: in-memory task registry, device/module-scoped queries, the FIFO
serial dispatcher (one GPU = one workflow at a time), interrupt/delete controls,
and the resident singleton instance.

Heavy lifting lives in sibling submodules (models / history_store / media_archive /
server_sync / comfy_progress); this class keeps the public *and* private method
surface intact (tests patch and call _monitor_worker / _save_history directly).
"""
import os
import threading
import time
import uuid
from collections import deque
from typing import Any, Dict, List, Optional

import task_manager as _pkg  # late-bound constants & patch surface (HISTORY_FILE etc.)
from config import OUTPUT_DIR, COMFY_SERVER_URL
from ui_text import (
    ADMIN_FILTER_ACTIVE,
    ADMIN_FILTER_ALL_DEVICES,
    ADMIN_FILTER_ALL_STATUS,
    ADMIN_FILTER_DONE,
    ADMIN_FILTER_FAILED,
    TASK_MSG_INTERRUPTED_BY_USER,
    TASK_MSG_INTERRUPTED_SINGLE,
    TASK_MSG_PREPROCESS,
    TASK_MSG_QUEUED_AHEAD,
    TASK_MSG_QUEUED_SOON,
    TASK_MSG_WORKER_ERROR,
)
from utils.logger import get_logger

from . import comfy_progress, history_store, media_archive, server_sync
from .models import Task, _is_same_device

logger = get_logger("TaskManager")

# Plain filename metadata keys that must never be archived by create_task
_NON_ARCHIVE_PARAM_KEYS = frozenset({"source_filename"})


class TaskManager:
    def __init__(self):
        self._lock = threading.Lock()
        self._tasks: Dict[str, Task] = {}
        # --- Serial execution dispatcher (Spec: cross-module task queueing) ---
        # One GPU backend -> one workflow at a time. Tasks are held in a FIFO queue
        # and only submitted to ComfyUI by a single dispatcher thread when idle,
        # so minimax and upscaler jobs no longer preempt/step on each other.
        self._dispatch_cond = threading.Condition(self._lock)
        self._dispatch_queue: deque = deque()  # entries: (task_id, prompt_graph, server_url)
        self._dispatcher_started = False
        self._executing_task_id: Optional[str] = None
        # 裝置→IP 連線登記表（Spec 2026-10-31 任務 1）：由帶 gr.Request 的頁面
        # load／裝置切換事件寫入。屬即時連線狀態，刻意不寫入任務歷史檔（重啟後
        # 由使用者重新載入頁面自然重建，也避免把訪客 IP 長期落地）。
        self._device_ips: Dict[str, Dict[str, Any]] = {}
        self._load_history()

    def _load_history(self):
        demoted = history_store.load_history(self._tasks)
        if demoted:
            self._save_history()

    def _save_history(self):
        history_store.save_history(self._tasks, self._lock)

    def _archive_file(self, file_path: Optional[str], task_id: str, prefix: str) -> Optional[str]:
        return media_archive.archive_file(file_path, task_id, prefix)

    def create_task(
        self,
        task_type: str,
        prompt: str,
        params: Dict[str, Any],
        device_id: str = "default",
        module: Optional[str] = None,
    ) -> Task:
        task_id = f"task_{int(time.time())}_{uuid.uuid4().hex[:6]}"

        # Archive media files so they persist for later restoration
        # (exclude plain filename metadata keys like source_filename so a coincidental
        #  same-named file in CWD never gets archived over the recorded display name)
        saved_params = dict(params)
        for k, v in list(saved_params.items()):
            if k not in _NON_ARCHIVE_PARAM_KEYS and isinstance(v, str) and os.path.isfile(v):
                saved_params[k] = self._archive_file(v, task_id, k)

        task = Task(task_id, task_type, prompt, saved_params, device_id=device_id, module=module)
        task.total_steps = int(saved_params.get("steps", 0))
        task.stage = "preprocessing"
        task.message = TASK_MSG_PREPROCESS
        with self._lock:
            self._tasks[task_id] = task
        self._save_history()
        logger.info("[Task %s] Created [%s] for device '%s' (Prompt: '%s')", task_id, task_type, device_id, prompt[:50])
        return task

    def sync_task_with_server(self, task: Optional[Task], server_url: str = COMFY_SERVER_URL) -> Optional[Task]:
        """
        Synchronizes a task's state with ComfyUI.
        If the task finished in the background or during standby/restart,
        automatically downloads the completed video and updates task status.
        """
        return server_sync.sync_task_with_server(task, server_url, save=self._save_history)

    def get_task(self, task_id: Optional[str], device_id: Optional[str] = None, module: Optional[str] = None) -> Optional[Task]:
        if not task_id:
            return None
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return None
            if device_id and not _is_same_device(task.device_id, device_id):
                # Strictly isolate from other devices!
                return None
            if module and task.module != module:
                # Module-scoped views must never see other modules' tasks.
                return None

        # Synchronize with ComfyUI if task is missing video
        if task and task.prompt_id and (not task.video_path or not os.path.exists(task.video_path)):
            self.sync_task_with_server(task)

        return task

    def get_latest_task_for_device(self, device_id: Optional[str], module: Optional[str] = None) -> Optional[Task]:
        if not device_id:
            return None
        with self._lock:
            matching = [t for t in self._tasks.values() if _is_same_device(t.device_id, device_id)]
            if module:
                matching = [t for t in matching if t.module == module]
            if not matching:
                return None
            task = max(matching, key=lambda x: x.created_at)

        # Synchronize with ComfyUI if task is missing video
        if task and task.prompt_id and (not task.video_path or not os.path.exists(task.video_path)):
            self.sync_task_with_server(task)

        return task

    def get_completed_tasks_for_device(self, device_id: Optional[str], module: Optional[str] = None) -> List[Task]:
        if not device_id:
            return []
        with self._lock:
            candidates = [t for t in self._tasks.values() if _is_same_device(t.device_id, device_id)]
            if module:
                candidates = [t for t in candidates if t.module == module]

        for t in candidates:
            if t.prompt_id and (not t.video_path or not os.path.exists(t.video_path)):
                self.sync_task_with_server(t)

        with self._lock:
            tasks = [
                t for t in self._tasks.values()
                if _is_same_device(t.device_id, device_id) and t.status == "completed" and t.video_path and os.path.exists(t.video_path)
                and (not module or t.module == module)
            ]
            return sorted(tasks, key=lambda x: x.created_at, reverse=True)

    def get_active_task_for_device(self, device_id: Optional[str], module: Optional[str] = None) -> Optional[Task]:
        """Returns the active (queued or running) task for the specified device and module, if any."""
        if not device_id:
            return None
        with self._lock:
            for t in self._tasks.values():
                if _is_same_device(t.device_id, device_id) and t.status in ("queued", "running"):
                    if module and t.module != module:
                        continue
                    return t
            return None

    def get_active_tasks_overview(self) -> List[Task]:
        """Returns ALL queued/running tasks across every device and module (backend-shutdown guard)."""
        with self._lock:
            return [t for t in self._tasks.values() if t.status in ("queued", "running")]

    def get_unfinished_tasks_for_device(self, device_id: Optional[str], module: Optional[str] = None) -> List[Task]:
        """Returns failed/interrupted tasks for the device (user-visible history, newest first)."""
        if not device_id:
            return []
        with self._lock:
            tasks = [
                t for t in self._tasks.values()
                if _is_same_device(t.device_id, device_id)
                and t.status in ("failed", "interrupted")
                and (not module or t.module == module)
            ]
        return sorted(tasks, key=lambda x: x.created_at, reverse=True)

    def _prompt_alive_on_server(self, prompt_id: str, server_url: str = COMFY_SERVER_URL) -> bool:
        """True if the prompt still exists in ComfyUI (history outputs or queue entries). False on any
        connection failure — a dead/unreachable backend means the in-flight job is gone."""
        return server_sync.prompt_alive_on_server(prompt_id, server_url)

    def reconcile_orphaned_tasks(self, server_url: Optional[str] = None) -> int:
        """
        WebUI-startup reconciliation (Spec 2026-10-31 task 2): tasks reloaded as queued/running were
        tracked by a monitor worker that no longer exists. Verify each one against ComfyUI once:
        still queued/running there, or outputs already produced -> keep (polling sync will finish it);
        otherwise the job died with the backend -> demote to interrupted so the device UI frees up
        and the record becomes visible in history. Returns the number of demoted tasks.
        """
        return server_sync.reconcile_orphaned_tasks(
            self._tasks, self._lock, server_url=server_url, save=self._save_history
        )

    def get_active_task_count(self) -> int:
        """Number of generation jobs still queued or running anywhere (backend-shutdown guard)."""
        return len(self.get_active_tasks_overview())

    def _purge_dispatch_queue_locked(self, task_ids: List[str]):
        """Removes not-yet-dispatched queue entries for the given task ids. Caller must hold _lock."""
        if not self._dispatch_queue or not task_ids:
            return
        doomed = set(task_ids)
        self._dispatch_queue = deque([e for e in self._dispatch_queue if e[0] not in doomed])

    def interrupt_device_tasks(
        self,
        device_id: Optional[str] = None,
        server_url: Optional[str] = None,
        module: Optional[str] = None,
    ) -> List[str]:
        """
        Interrupts queued/running tasks for the specified device (or all devices if None).
        When `module` is provided ("minimax"/"upscaler"), ONLY that module's tasks are
        interrupted — other modules' tasks keep running/queued (no cross-module friendly fire).
        Immediately notifies ComfyUI to abort the running execution and remove pending prompts.
        Returns a list of interrupted task_ids.
        """
        from core.comfy_client import interrupt_execution
        interrupted_ids = []
        prompts_to_cancel = []
        with self._lock:
            for t in self._tasks.values():
                if t.status in ("queued", "running"):
                    if module and t.module != module:
                        continue
                    if not device_id or _is_same_device(t.device_id, device_id):
                        t.cancel_event.set()
                        t.status = "interrupted"
                        t.stage = "interrupted"
                        t.message = TASK_MSG_INTERRUPTED_BY_USER
                        interrupted_ids.append(t.task_id)
                        if t.prompt_id:
                            prompts_to_cancel.append(t.prompt_id)
            # Drop interrupted tasks that were still waiting in the WebUI dispatch queue
            self._purge_dispatch_queue_locked(interrupted_ids)
            self._dispatch_cond.notify_all()

        # Signal ComfyUI to cancel targeted jobs
        for pid in prompts_to_cancel:
            interrupt_execution(prompt_id=pid, server_url=server_url)
        if not device_id:
            interrupt_execution(server_url=server_url)

        if interrupted_ids:
            self._save_history()
            logger.info("Interrupted %d active task(s) for device '%s': %s",
                        len(interrupted_ids), device_id or "all", interrupted_ids)
        return interrupted_ids

    def interrupt_task(self, task_id: str, server_url: Optional[str] = None) -> bool:
        """Interrupts a specific task by task_id."""
        from core.comfy_client import interrupt_execution
        prompt_id = None
        with self._lock:
            t = self._tasks.get(task_id)
            if not t or t.status not in ("queued", "running"):
                return False
            t.cancel_event.set()
            t.status = "interrupted"
            t.stage = "interrupted"
            t.message = TASK_MSG_INTERRUPTED_SINGLE
            prompt_id = t.prompt_id
            # Remove from the WebUI dispatch queue if it never got dispatched yet
            self._purge_dispatch_queue_locked([task_id])
            self._dispatch_cond.notify_all()

        # Only cancel THIS task's job. Never fire a general /interrupt: under the serial
        # dispatcher the one running ComfyUI job is this task itself, and the targeted
        # cancel below handles it; a general interrupt would kill unrelated work.
        if prompt_id:
            interrupt_execution(prompt_id=prompt_id, server_url=server_url)
        self._save_history()
        logger.info("Task %s explicitly interrupted.", task_id)
        return True

    def delete_task(self, task_id: Optional[str], device_id: Optional[str] = None, is_admin: bool = False) -> bool:
        """
        Deletes a task from history, memory, and removes its output video from disk.
        Strictly verifies device ownership unless is_admin is True or device_id is omitted.
        Returns True if task was found and deleted, False otherwise.
        """
        if not task_id:
            return False

        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return False
            if not is_admin and device_id and not _is_same_device(task.device_id, device_id):
                logger.warning("[TaskManager] Unauthorized delete attempt for task %s (task device: %s, caller device: %s)",
                               task_id, task.device_id, device_id)
                return False

            # If task is currently running/queued, cancel it and drop it from
            # the WebUI dispatch queue so the dispatcher never picks it up.
            if task.status in ("queued", "running"):
                task.cancel_event.set()
                task.status = "interrupted"
                self._purge_dispatch_queue_locked([task_id])
                self._dispatch_cond.notify_all()

            # Remove output media from disk if present（多軌任務：comfy-mss 人聲＋伴奏都要清掉）
            output_files = []
            for p in [task.video_path] + list(task.output_paths or []):
                if p and p not in output_files:
                    output_files.append(p)
            for path in output_files:
                if os.path.exists(path):
                    try:
                        os.remove(path)
                        logger.info("[TaskManager] Deleted output file: %s", path)
                        try:
                            parent_dir = os.path.realpath(os.path.dirname(path))
                            out_root = os.path.realpath(OUTPUT_DIR)
                            if (
                                parent_dir != out_root
                                and os.path.commonpath([out_root, parent_dir]) == out_root
                                and os.path.isdir(parent_dir)
                                and not os.listdir(parent_dir)
                            ):
                                os.rmdir(parent_dir)
                        except (ValueError, OSError):
                            pass
                    except Exception as e:
                        logger.warning("[TaskManager] Failed to delete output file %s: %s", path, e)

            # Remove archived input media (uploaded frames/videos) belonging to this task
            media_archive.remove_task_archives(task_id)

            # Remove task from in-memory tracking
            del self._tasks[task_id]

        # Atomically persist updated task history
        self._save_history()
        logger.info("[TaskManager] Task '%s' successfully deleted (device: %s, is_admin: %s)", task_id, device_id, is_admin)
        return True

    def get_all_tasks(
        self,
        device_id_filter: Optional[str] = None,
        status_filter: Optional[str] = None,
    ) -> List[Task]:
        """
        Returns all tasks across all devices, sorted newest first.
        Supports optional filtering by device_id and status.
        """
        with self._lock:
            tasks = list(self._tasks.values())

        if device_id_filter and device_id_filter != ADMIN_FILTER_ALL_DEVICES:
            tasks = [t for t in tasks if t.device_id == device_id_filter]

        if status_filter and status_filter != ADMIN_FILTER_ALL_STATUS:
            if status_filter == ADMIN_FILTER_DONE:
                tasks = [t for t in tasks if t.status == "completed"]
            elif status_filter == ADMIN_FILTER_ACTIVE:
                tasks = [t for t in tasks if t.status in ("running", "queued")]
            elif status_filter == ADMIN_FILTER_FAILED:
                tasks = [t for t in tasks if t.status in ("failed", "interrupted")]

        tasks.sort(key=lambda t: t.created_at, reverse=True)
        return tasks

    def delete_failed_and_interrupted_tasks(self) -> int:
        """Deletes all tasks with failed or interrupted status across all devices."""
        with self._lock:
            target_ids = [tid for tid, t in self._tasks.items() if t.status in ("failed", "interrupted")]
        count = 0
        for tid in target_ids:
            if self.delete_task(tid, is_admin=True):
                count += 1
        return count

    def record_device_ip(self, device_id: Optional[str], ip: Optional[str]):
        """Registers/refreshes the latest seen IP for a device (connection-state only)."""
        if not device_id or not ip:
            return
        d = str(device_id)
        clean_ip = str(ip).strip()
        # gradio often reports IPv4-mapped IPv6 hosts; keep the readable IPv4 form.
        if clean_ip.startswith("::ffff:"):
            clean_ip = clean_ip[len("::ffff:"):]
        if not clean_ip:
            return
        with self._lock:
            self._device_ips[d] = {"ip": clean_ip, "last_seen": time.time()}

    def get_device_ip(self, device_id: Optional[str]) -> Optional[str]:
        if not device_id:
            return None
        with self._lock:
            info = self._device_ips.get(str(device_id))
            return info["ip"] if info else None

    def get_connected_devices_summary(self) -> List[Dict[str, Any]]:
        """Returns aggregated summary of all known devices from task history,
        merged with the live device→IP connection registry (任務 1)."""
        device_map: Dict[str, Dict[str, Any]] = {}
        with self._lock:
            for t in self._tasks.values():
                d = t.device_id or "default"
                if d not in device_map:
                    device_map[d] = {
                        "device_id": d,
                        "short_id": d.split("_")[-1][:6] if "_" in d else d[:6],
                        "task_count": 0,
                        "completed_count": 0,
                        "last_active": t.created_at,
                        "ip": "",
                    }
                device_map[d]["task_count"] += 1
                if t.status == "completed":
                    device_map[d]["completed_count"] += 1
                if t.created_at > device_map[d]["last_active"]:
                    device_map[d]["last_active"] = t.created_at

            # Devices currently browsing (load 記錄到 IP) but with no tasks yet
            # still belong in the 連線裝置總覽 — that's what "連線裝置" means.
            for d, info in self._device_ips.items():
                if d not in device_map:
                    device_map[d] = {
                        "device_id": d,
                        "short_id": d.split("_")[-1][:6] if "_" in d else d[:6],
                        "task_count": 0,
                        "completed_count": 0,
                        "last_active": info["last_seen"],
                    }
                device_map[d]["ip"] = info["ip"]
                if info["last_seen"] > device_map[d]["last_active"]:
                    device_map[d]["last_active"] = info["last_seen"]

        summary_list = list(device_map.values())
        summary_list.sort(key=lambda x: x["last_active"], reverse=True)
        return summary_list

    def start_background_task(self, task: Task, prompt_graph: Dict[str, Any], server_url: Optional[str] = None):
        """
        Enqueues the task into the global FIFO dispatch queue (does NOT submit immediately).
        A single dispatcher thread submits workflows to ComfyUI strictly one-at-a-time,
        so tasks from different modules queue politely instead of preempting each other.
        """
        server_url = server_url or COMFY_SERVER_URL
        with self._dispatch_cond:
            if task.cancel_event.is_set() or task.status == "interrupted":
                logger.info("[Task %s] Interrupted before enqueueing; skipped.", task.task_id)
                return
            ahead = len(self._dispatch_queue) + (1 if self._executing_task_id else 0)
            task.status = "queued"
            task.stage = "pending"
            if ahead > 0:
                task.message = TASK_MSG_QUEUED_AHEAD.format(ahead)
            else:
                task.message = TASK_MSG_QUEUED_SOON
            self._dispatch_queue.append((task.task_id, prompt_graph, server_url))
            self._ensure_dispatcher_locked()
            self._dispatch_cond.notify_all()
        self._save_history()
        logger.info("[Task %s] Enqueued for serial dispatch (queue position: %d).", task.task_id, ahead + 1)

    def _ensure_dispatcher_locked(self):
        """Lazily starts the resident dispatcher thread. Caller must hold _lock/_dispatch_cond."""
        if self._dispatcher_started:
            return
        self._dispatcher_started = True
        threading.Thread(target=self._dispatcher_loop, daemon=True, name="TaskDispatcher").start()
        logger.info("Serial task dispatcher thread started.")

    def _dispatcher_loop(self):
        """Resident worker: pops the next non-cancelled task FIFO and runs its monitor worker serially."""
        while True:
            with self._dispatch_cond:
                entry = None
                while entry is None:
                    while not self._dispatch_queue:
                        self._dispatch_cond.wait()
                    candidate = self._dispatch_queue.popleft()
                    cand_task = self._tasks.get(candidate[0])
                    if cand_task and not cand_task.cancel_event.is_set() and cand_task.status in ("queued", "running"):
                        entry = candidate
                task = self._tasks[entry[0]]
                prompt_graph, server_url = entry[1], entry[2]
                self._executing_task_id = task.task_id
            logger.info("[Task %s] Dispatcher handing task to worker (serial slot acquired).", task.task_id)
            try:
                self._monitor_worker(task, prompt_graph, server_url)
            except Exception as e:
                logger.error("[Task %s] Dispatcher worker crashed: %s", task.task_id, e)
                task.status = "failed"
                task.stage = "failed"
                task.message = f"❌ 任務執行異常: {str(e)}"
                self._save_history()
            finally:
                with self._dispatch_cond:
                    self._executing_task_id = None
                    self._dispatch_cond.notify_all()

    def _ws_listener(self, ws_url: str, client_id: str, prompt_id: str, task: Task, prompt_graph: Optional[Dict[str, Any]], stop_event: threading.Event):
        """Listens to ComfyUI websocket for real-time progress steps and executing node names."""
        comfy_progress.ws_listener(ws_url, client_id, prompt_id, task, prompt_graph, stop_event)

    def _monitor_worker(self, task: Task, prompt_graph: Dict[str, Any], server_url: str):
        """Submits the workflow to ComfyUI and polls it to completion (see comfy_progress)."""
        comfy_progress.monitor_worker(task, prompt_graph, server_url, save=self._save_history)


# Global singleton instance
task_manager = TaskManager()
