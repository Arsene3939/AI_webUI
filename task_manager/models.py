"""
Task data model for the WebUI task system (Spec 2026-10-31 task-manager modularization).

Pure data + device-matching helper only: no I/O, no ComfyUI calls. Kept import-light
so every other submodule (and the tests) can depend on it without cycles.
"""
import threading
import time
from typing import Any, Dict, Optional


class Task:
    MODULE_UPSCALER = "upscaler"
    MODULE_STRATA = "strata"
    MODULE_MINIMAX = "minimax"
    MODULE_COMFY_IMAGE = "comfy_image"   # comfy 生圖（Anima，Spec 2026-11-21）
    MODULE_COMFY_MSS = "comfy_mss"       # comfy-mss 音訊分離（Spec 2026-11-21）

    @staticmethod
    def derive_module(task_type: Optional[str]) -> str:
        """Infers owning module from task_type for legacy history records without an explicit module."""
        t = (task_type or "").upper()
        if t == "UPSCALER":
            return Task.MODULE_UPSCALER
        if t == "STRATA":
            return Task.MODULE_STRATA
        if t == "ANIMA":
            return Task.MODULE_COMFY_IMAGE
        if t == "MSS":
            return Task.MODULE_COMFY_MSS
        return Task.MODULE_MINIMAX

    def __init__(
        self,
        task_id: str,
        task_type: str,
        prompt: str,
        params: Dict[str, Any],
        device_id: str = "default",
        module: Optional[str] = None,
    ):
        self.task_id = task_id
        self.task_type = task_type  # 'I2V', 'T2V', 'R2V', 'UPSCALER'
        self.module = module or Task.derive_module(task_type)  # 'minimax' | 'upscaler' | 'strata'
        self.prompt = prompt
        self.params = params or {}
        self.device_id = device_id
        self.prompt_id: Optional[str] = None
        self.status = "queued"  # 'queued', 'running', 'completed', 'failed'
        self.progress = 0.05
        self.message = "⚡ 前處理中：任務已建立..."
        self.video_path: Optional[str] = None
        self.created_at = time.time()
        self.completed_at: Optional[float] = None
        self.elapsed: float = 0.0
        self.step: int = 0
        self.total_steps: int = 0
        self.stage: str = "preprocessing"
        self.current_node: str = ""
        self.cancel_event: threading.Event = threading.Event()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "task_type": self.task_type,
            "module": self.module,
            "prompt": self.prompt,
            "params": self.params,
            "device_id": self.device_id,
            "prompt_id": self.prompt_id,
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "video_path": self.video_path,
            "created_at": self.created_at,
            "completed_at": self.completed_at,
            "elapsed": self.elapsed,
            "step": self.step,
            "total_steps": self.total_steps,
            "stage": self.stage,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Task":
        t = cls(
            task_id=data["task_id"],
            task_type=data.get("task_type", "I2V"),
            prompt=data.get("prompt", ""),
            params=data.get("params", {}),
            device_id=data.get("device_id", "default"),
            module=data.get("module"),  # Legacy records without module are derived from task_type
        )
        t.prompt_id = data.get("prompt_id")
        t.status = data.get("status", "completed")
        t.progress = data.get("progress", 1.0)
        t.message = data.get("message", "")
        t.video_path = data.get("video_path")
        t.created_at = data.get("created_at", time.time())
        t.completed_at = data.get("completed_at")
        t.elapsed = data.get("elapsed", 0.0)
        t.step = data.get("step", 0)
        t.total_steps = data.get("total_steps", 0)
        t.stage = data.get("stage", "")
        return t


# 完成輸出的副檔名白名單：影片（minimax/upscaler）、圖片（comfy_image）、
# 音訊（comfy_mss）。Task.video_path 欄位沿用原名，實存其中任一種媒體檔。
OUTPUT_VIDEO_EXTS = (".mp4", ".webm", ".mkv")
OUTPUT_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
OUTPUT_AUDIO_EXTS = (".wav", ".flac", ".mp3")
OUTPUT_MEDIA_EXTS = OUTPUT_VIDEO_EXTS + OUTPUT_IMAGE_EXTS + OUTPUT_AUDIO_EXTS


def extract_completed_output(outputs: dict) -> Optional[dict]:
    """
    從 ComfyUI /history 的 outputs 段落抽出一筆「已完成輸出」的取回線索：
      {"mode": "view",  "filename","subfolder","folder_type"}  ← videos/gifs/images/audios 條目（經 /view 下載）
      {"mode": "local", "path"}                                ← pymss_save_audio 的 saved_paths（本機絕對路徑，直接複製）
    沒有可用輸出回 None。圖片/音訊與影片同等對待（Spec 2026-11-21 兩頁新增）。
    """
    if not outputs:
        return None
    for _nid, nout in outputs.items():
        if not isinstance(nout, dict):
            continue
        # comfy-mss Save Audio：ui.saved_paths ＝ 本機（同機後端）絕對路徑清單
        saved = nout.get("saved_paths")
        if isinstance(saved, (list, tuple)):
            for p in saved:
                if isinstance(p, str) and p.lower().endswith(OUTPUT_MEDIA_EXTS):
                    return {"mode": "local", "path": p}
        items = nout.get("videos") or nout.get("gifs") or nout.get("images") or nout.get("audios") or []
        for it in items:
            if not isinstance(it, dict):
                continue
            fn = it.get("filename")
            if fn and fn.lower().endswith(OUTPUT_MEDIA_EXTS):
                return {
                    "mode": "view",
                    "filename": fn,
                    "subfolder": it.get("subfolder", ""),
                    "folder_type": it.get("type", "output"),
                }
    return None


def _is_same_device(dev_a: Optional[str], dev_b: Optional[str]) -> bool:
    """Helper to check if two device IDs match, allowing for dev_ prefix variance."""
    if not dev_a or not dev_b:
        return False
    if dev_a == dev_b:
        return True
    if dev_a.startswith("dev_") and dev_a[4:] == dev_b:
        return True
    if dev_b.startswith("dev_") and dev_b[4:] == dev_a:
        return True
    return False
