"""
任務詳細資料卡（HTML）建置器——歷史分頁與管理頁共用（Spec 2026-11-23 第四／五輪）。

為什麼是 HTML 而不是 Markdown：gr.Markdown 會先 inspect.cleandoc 去共同縮排，
動態插入的段落縮排一旦對不齊就被當成「縮排程式碼區塊」，整段顯示成原始字；
長提示詞放在 ``` 區塊裡手機上還會橫向捲動。改成 gr.HTML 卡片＋CSS grid
（樣式在 components/styles.py 的 .task-detail，≤640px 自動單欄堆疊），所有值 html.escape。

放在 core 底層是故意的：admin_manager → components 套件 __init__ 會拉回
comfy_toolbar → admin_manager 形成循環，故此模組只依賴 os/html/time 與 ui_text。
"""
import html
import os
import time
from typing import Any, Iterable, List, Optional, Tuple

from ui_text import (
    ADMIN_STATUS_QUEUED_LABEL,
    ADMIN_STATUS_RUNNING_LABEL,
    TASK_DETAIL_MODELS_UNRECORDED,
    TASK_DETAIL_ROW_CREATED,
    TASK_DETAIL_ROW_DEVICE,
    TASK_DETAIL_ROW_ELAPSED,
    TASK_DETAIL_ROW_MESSAGE,
    TASK_DETAIL_ROW_STATUS,
    TASK_DETAIL_ROW_TASK_ID,
    TASK_DETAIL_ROW_TYPE,
    TASK_DETAIL_SECTION_MODELS,
    TASK_DETAIL_SECTION_NEGATIVE,
    TASK_DETAIL_SECTION_OUTPUTS,
    TASK_DETAIL_SECTION_PARAMS,
    TASK_DETAIL_SECTION_PROMPT,
    TASK_DETAIL_STATUS_PROGRESS,
    TASK_DETAIL_TITLE,
    TASK_DETAIL_TITLE_ADMIN,
    TASK_MODEL_LABELS,
    TASK_PARAM_BOOL_NO,
    TASK_PARAM_BOOL_YES,
    TASK_PARAM_EMPTY,
    TASK_PARAM_LABELS,
    TASK_PARAM_LIST_JOINER,
    TASK_STATUS_LABEL_DONE,
    TASK_STATUS_LABEL_FAILED,
    TASK_STATUS_LABEL_INTERRUPTED,
    TASK_TIME_HMS,
    TASK_TIME_MS,
    TASK_TIME_S,
)

# 已有專屬區塊顯示的鍵（提示詞／負向提示詞），不在參數表重複列
_TEXT_KEYS = ("prompt", "positive", "negative")
# 上傳檔路徑鍵只顯示檔名
_PATH_KEYS = {
    "audio", "video", "first_frame", "last_frame",
    "ref_img_1", "ref_img_2", "ref_img_3", "ref_img_4", "ref_video", "ref_audio",
}
_VALUE_MAX_LEN = 160


def _basename(path: Any) -> str:
    s = str(path).replace("\\", "/").rstrip("/")
    return os.path.basename(s) or s


def readable_model_name(name: Any) -> str:
    """comfy-mss 顯示名「[主分類/次分類] 檔名.ckpt」→「檔名.ckpt [主分類/次分類]」，
    其他模型名（含路徑者取檔名）原樣。"""
    s = str(name or "").strip()
    if s.startswith("[") and "] " in s:
        bracket, _, base = s.partition("] ")
        return f"{base} {bracket}]"
    return _basename(s) if ("/" in s or "\\" in s) else s


def format_param_value(key: str, value: Any) -> str:
    """單一參數值 → 純文字（bool→是/否、清單頓號串、路徑取檔名、超長截斷）；未跳脫。"""
    if value is None or value == "" or (isinstance(value, (list, tuple)) and not value):
        return TASK_PARAM_EMPTY
    if isinstance(value, bool):
        return TASK_PARAM_BOOL_YES if value else TASK_PARAM_BOOL_NO
    if isinstance(value, (list, tuple)):
        return TASK_PARAM_LIST_JOINER.join(str(v) for v in value) or TASK_PARAM_EMPTY
    s = _basename(value) if key in _PATH_KEYS else str(value).strip()
    if len(s) > _VALUE_MAX_LEN:
        s = s[:_VALUE_MAX_LEN] + "…"
    return s or TASK_PARAM_EMPTY


def format_elapsed(seconds: Any) -> str:
    try:
        total = int(round(float(seconds or 0)))
    except (TypeError, ValueError):
        return TASK_PARAM_EMPTY
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs:
        return TASK_TIME_HMS.format(hrs, mins, secs)
    if mins:
        return TASK_TIME_MS.format(mins, secs)
    return TASK_TIME_S.format(secs)


def split_params(params: Optional[dict]) -> Tuple[List[Tuple[str, Any]], List[Tuple[str, Any]]]:
    """params → (模型項目, 其他參數項目)；模型項目依 TASK_MODEL_LABELS 順序。"""
    params = params or {}
    models = [(k, params[k]) for k in TASK_MODEL_LABELS if k in params]
    others = [(k, v) for k, v in params.items() if k not in TASK_MODEL_LABELS and k not in _TEXT_KEYS]
    return models, others


def task_output_names(task: Any) -> List[str]:
    """產出檔名（多輸出如 MSS 人聲＋伴奏全部列；無 output_paths 時退回 video_path）。"""
    paths = list(getattr(task, "output_paths", None) or [])
    if not paths and getattr(task, "video_path", None):
        paths = [task.video_path]
    return [_basename(p) for p in paths if p]


def _status_text(task: Any) -> str:
    status = getattr(task, "status", "")
    if status == "completed":
        return TASK_STATUS_LABEL_DONE
    if status == "running":
        return ADMIN_STATUS_RUNNING_LABEL
    if status == "queued":
        return ADMIN_STATUS_QUEUED_LABEL
    label = TASK_STATUS_LABEL_INTERRUPTED if status == "interrupted" else TASK_STATUS_LABEL_FAILED
    return TASK_DETAIL_STATUS_PROGRESS.format(label, getattr(task, "step", 0), getattr(task, "total_steps", 0))


def _e(text: Any) -> str:
    return html.escape(str(text), quote=True)


def _grid(rows: Iterable[Tuple[str, str]]) -> str:
    """rows：(標籤純文字, 值 HTML（呼叫端已跳脫）)。"""
    cells = "".join(f"<dt>{_e(label)}</dt><dd>{value_html}</dd>" for label, value_html in rows)
    return f'<dl class="td-grid">{cells}</dl>'


def _section(title: str, body_html: str) -> str:
    return f'<div class="td-sec">{_e(title)}</div>{body_html}'


def _model_value_html(key: str, value: Any) -> str:
    if isinstance(value, (list, tuple)):
        names = [readable_model_name(v) for v in value if v]
        if not names:
            return _e(TASK_PARAM_EMPTY)
        return "<br>".join(f"<code>{_e(n)}</code>" for n in names)
    if value is None or value == "":
        return _e(TASK_PARAM_EMPTY)
    return f"<code>{_e(readable_model_name(value))}</code>"


def build_task_detail_html(task: Any, admin: bool = False, status_text: Optional[str] = None) -> str:
    """一筆任務 → 詳細資料卡 HTML。admin=True 時多列任務代碼／所屬裝置、說明一律顯示；
    status_text 給定時覆蓋預設狀態字（管理頁沿用自己的狀態標籤）。"""
    status = getattr(task, "status", "")
    message = str(getattr(task, "message", "") or "").strip()
    created = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(getattr(task, "created_at", 0) or 0))

    basic: List[Tuple[str, str]] = []
    if admin:
        basic.append((TASK_DETAIL_ROW_TASK_ID, f"<code>{_e(task.task_id)}</code>"))
        basic.append((TASK_DETAIL_ROW_DEVICE, f"<code>{_e(getattr(task, 'device_id', '') or TASK_PARAM_EMPTY)}</code>"))
    basic.append((TASK_DETAIL_ROW_TYPE, f"<code>{_e(task.task_type)}</code>"))
    basic.append((TASK_DETAIL_ROW_STATUS, _e(status_text or _status_text(task))))
    if message and (admin or status != "completed"):
        basic.append((TASK_DETAIL_ROW_MESSAGE, _e(message)))
    basic.append((TASK_DETAIL_ROW_CREATED, _e(created)))
    if status == "completed" or float(getattr(task, "elapsed", 0) or 0) > 0:
        basic.append((TASK_DETAIL_ROW_ELAPSED, _e(format_elapsed(getattr(task, "elapsed", 0)))))

    params = getattr(task, "params", None) or {}
    model_items, other_items = split_params(params)

    parts = [f'<div class="task-detail"><div class="td-title">{_e(TASK_DETAIL_TITLE_ADMIN if admin else TASK_DETAIL_TITLE)}</div>',
             _grid(basic)]

    if model_items:
        parts.append(_section(TASK_DETAIL_SECTION_MODELS, _grid(
            (TASK_MODEL_LABELS[k], _model_value_html(k, v)) for k, v in model_items)))
    else:
        parts.append(_section(TASK_DETAIL_SECTION_MODELS,
                              f'<div class="td-note">{_e(TASK_DETAIL_MODELS_UNRECORDED)}</div>'))

    if other_items:
        parts.append(_section(TASK_DETAIL_SECTION_PARAMS, _grid(
            (TASK_PARAM_LABELS.get(k) or k.replace("_", " "), _e(format_param_value(k, v)))
            for k, v in other_items)))

    names = task_output_names(task)
    if names:
        items = "".join(f"<li><code>{_e(n)}</code></li>" for n in names)
        parts.append(_section(TASK_DETAIL_SECTION_OUTPUTS, f'<ul class="td-files">{items}</ul>'))

    prompt = str(getattr(task, "prompt", "") or "").strip()
    if prompt:
        parts.append(_section(TASK_DETAIL_SECTION_PROMPT, f'<div class="td-prompt">{_e(prompt)}</div>'))
    negative = str(params.get("negative") or "").strip()
    if negative:
        parts.append(_section(TASK_DETAIL_SECTION_NEGATIVE, f'<div class="td-prompt">{_e(negative)}</div>'))

    parts.append("</div>")
    return "".join(parts)
