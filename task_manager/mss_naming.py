"""
MSS (comfy_mss) 音訊輸出命名與落檔工具。

統一負責：
- 依音軌種類與模型參數決定前綴（[vocal]、[inst] 或特定樂器如 [drums]）
- 組合下載與落檔檔名：「[vocal] 原始檔名.ext」並清洗非法字元與限制 UTF-8 byte 長度
- 任務完成落檔後將 MSS 輸出檔重命名至 OUTPUT_DIR/<task_id>/[prefix] 原始檔名.ext，
  確保 Gradio FileResponse 的 Content-Disposition 與 gr.Audio 內建下載按鈕皆使用前綴檔名。
"""
import os
import re
import shutil
from typing import Any, List, Optional

from config import OUTPUT_DIR
from utils.logger import get_logger

from .models import Task

logger = get_logger("TaskManager")

# 泛用伴奏軌名稱統一對應 [inst]；其餘特定軌（如 drums / bass / other）保留各自的 [<stem>] 前綴
_INST_GENERIC_STEMS = frozenset({
    "instrumental", "inst", "accompaniment", "backing", "no_vocals", "no_vocal", "伴奏",
})
_ARCHIVED_INPUT_RE = re.compile(r"^task_\d+_[0-9a-f]+_audio(?:\.[^.]+)?$", re.IGNORECASE)
_ILLEGAL_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_MAX_OUTPUT_FILENAME_BYTES = 240


def basename_any_os(path: Any) -> str:
    """跨平台取檔名（同時支援 Windows 反斜線與 POSIX 斜線）。"""
    return os.path.basename(str(path or "").replace("\\", "/").rstrip("/"))


def mss_track_prefix(task: Task, track_kind: str) -> str:
    """音軌下載前綴：人聲固定 [vocal]；伴奏預設 [inst]，單模型指定特定樂器軌（如 drums）則用 [drums]。"""
    if track_kind == "vocal":
        return "[vocal]"
    if track_kind != "inst":
        cleaned_kind = _ILLEGAL_FILENAME_CHARS_RE.sub("_", str(track_kind).strip("[] ")).strip(" .").lower()
        return f"[{cleaned_kind}]" if cleaned_kind else "[track]"
    inst_stem = str((task.params or {}).get("inst_stem") or "").strip()
    if not inst_stem or inst_stem.lower() in _INST_GENERIC_STEMS:
        return "[inst]"
    cleaned = _ILLEGAL_FILENAME_CHARS_RE.sub("_", inst_stem.strip("[] ")).strip(" .").lower()
    return f"[{cleaned}]" if cleaned else "[inst]"


def _truncate_utf8_filename(prefix: str, stem: str, ext: str, max_bytes: int = _MAX_OUTPUT_FILENAME_BYTES) -> str:
    candidate = f"{prefix}{stem}{ext}"
    if len(candidate.encode("utf-8")) <= max_bytes:
        return candidate
    prefix_bytes = prefix.encode("utf-8")
    ext_bytes = ext.encode("utf-8")
    budget = max(1, max_bytes - len(prefix_bytes) - len(ext_bytes))
    truncated_stem = stem.encode("utf-8")[:budget].decode("utf-8", errors="ignore").strip(" .")
    return f"{prefix}{truncated_stem}{ext}" if truncated_stem else f"{prefix.strip()}{ext}"


def mss_download_filename(task: Task, output_path: str, track_kind: str) -> str:
    """組合下載檔名：「[vocal] 原始檔名.副檔名」／「[inst] 原始檔名.副檔名」。
    原始檔名缺失（舊任務紀錄）或清洗後為空時，退回輸出檔原始 basename。"""
    out_base = basename_any_os(output_path)
    out_ext = os.path.splitext(out_base)[1]
    params = task.params or {}

    raw_src = str(params.get("source_filename") or "").strip()
    if not raw_src:
        cand = basename_any_os(params.get("audio"))
        if cand and not _ARCHIVED_INPUT_RE.match(cand):
            raw_src = cand

    orig_stem = os.path.splitext(basename_any_os(raw_src))[0]
    orig_stem = _ILLEGAL_FILENAME_CHARS_RE.sub("_", orig_stem).strip(" .")
    if not orig_stem:
        return out_base

    prefix = f"{mss_track_prefix(task, track_kind)} "
    return _truncate_utf8_filename(prefix, orig_stem, out_ext)


def rename_mss_outputs(
    task: Task,
    local_paths: List[str],
    output_dir: Optional[str] = None,
) -> List[str]:
    """將已完成之 comfy_mss 輸出檔搬移至 OUTPUT_DIR/<task_id>/[vocal|inst] 原始檔名.ext。
    僅處理位於 output_dir 內的既有檔案；若搬移失敗則安全保留原路徑。"""
    if not task or task.module != Task.MODULE_COMFY_MSS or not local_paths:
        return local_paths

    base_dir = os.path.realpath(output_dir or OUTPUT_DIR)
    safe_task_dir = _ILLEGAL_FILENAME_CHARS_RE.sub("_", str(task.task_id or "mss")).strip(" .") or "mss"
    target_dir = os.path.join(base_dir, safe_task_dir)

    renamed: List[str] = []
    used_names = set()
    for idx, src in enumerate(local_paths):
        if not src or not os.path.exists(src):
            renamed.append(src)
            continue
        abs_src = os.path.realpath(src)
        try:
            if os.path.commonpath([base_dir, abs_src]) != base_dir:
                renamed.append(src)
                continue
        except ValueError:
            renamed.append(src)
            continue

        track_kind = "vocal" if idx == 0 else ("inst" if idx == 1 else f"track{idx + 1}")
        target_name = mss_download_filename(task, abs_src, track_kind)
        if not target_name:
            renamed.append(src)
            continue

        if target_name.casefold() in used_names:
            stem, ext = os.path.splitext(target_name)
            target_name = _truncate_utf8_filename("", f"{stem}_{idx + 1}", ext)
        used_names.add(target_name.casefold())

        try:
            os.makedirs(target_dir, exist_ok=True)
            dst = os.path.join(target_dir, target_name)
            if os.path.abspath(dst) != abs_src:
                shutil.move(abs_src, dst)
            renamed.append(dst)
        except Exception as e:
            logger.warning("[Task %s] Failed to rename MSS output %s -> %s: %s", task.task_id, src, target_name, e)
            renamed.append(src)

    return renamed
