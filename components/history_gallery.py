"""
History gallery UI component with device-isolated historical tasks, video player, and details.
"""
import os
import time
from typing import Any, Callable, List, Tuple, Optional
import gradio as gr
from core.task_display import build_task_detail_html
from task_manager import task_manager
from ui_text import (
    TASK_HISTORY_DEFAULT_INFO,
    TASK_HISTORY_DELETE_BTN,
    TASK_HISTORY_DROPDOWN_LABEL,
    TASK_HISTORY_EMPTY_CHOICE,
    TASK_HISTORY_ICON_FAILED,
    TASK_HISTORY_ICON_INTERRUPTED,
    TASK_HISTORY_LABEL_MARKED_TEMPLATE,
    TASK_HISTORY_LABEL_TEMPLATE,
    TASK_HISTORY_REFRESH_BTN,
    TASK_HISTORY_SELECT_HINT,
    TASK_HISTORY_VIDEO_LABEL,
    TASK_HISTORY_VIDEO_MISSING,
)


def get_history_dropdown_choices(
    device_id: Optional[str],
    task_type: Optional[str] = None,
    module: Optional[str] = None,
) -> List[Tuple[str, str]]:
    """Returns dropdown choices for completed tasks belonging to the specified device.
    Filters by owning module ('minimax'/'upscaler') when given, so each module's gallery
    never shows other modules' records; single task_type filter kept for compatibility.
    Failed/interrupted records (newest 15) are also listed with ❌/⚠️ markers so a job that
    died (backend offline, manual stop, backend restart) never silently disappears from view."""
    if not device_id:
        return [(TASK_HISTORY_EMPTY_CHOICE, "")]
    completed = task_manager.get_completed_tasks_for_device(device_id, module=module)
    if task_type:
        completed = [t for t in completed if t.task_type == task_type]
    unfinished = task_manager.get_unfinished_tasks_for_device(device_id, module=module)
    if task_type:
        unfinished = [t for t in unfinished if t.task_type == task_type]
    unfinished = unfinished[:15]
    if not completed and not unfinished:
        return [(TASK_HISTORY_EMPTY_CHOICE, "")]
    choices = []
    for t in completed:
        t_str = time.strftime("%m/%d %H:%M", time.localtime(t.created_at))
        short_prompt = (t.prompt[:30] + "...") if len(t.prompt) > 30 else t.prompt
        label = TASK_HISTORY_LABEL_TEMPLATE.format(t.task_type, t_str, short_prompt)
        choices.append((label, t.task_id))
    for t in unfinished:
        t_str = time.strftime("%m/%d %H:%M", time.localtime(t.created_at))
        short_prompt = (t.prompt[:30] + "...") if len(t.prompt) > 30 else t.prompt
        icon = TASK_HISTORY_ICON_INTERRUPTED if t.status == "interrupted" else TASK_HISTORY_ICON_FAILED
        label = TASK_HISTORY_LABEL_MARKED_TEMPLATE.format(icon, t.task_type, t_str, short_prompt)
        choices.append((label, t.task_id))
    return choices


def on_select_history_item(
    selected_task_id: str,
    device_id: Optional[str],
    missing_msg: Optional[str] = None,
    preview_html_fn: Optional[Callable[[Any], str]] = None,
    preview_empty_html: str = "",
) -> Tuple[Optional[str], str]:
    """Loads media path (or custom preview HTML) and the detail-card HTML for the selected historical task.
    `missing_msg`：輸出檔不存在時的提示（圖片/音訊頁傳自己的文案，預設＝影片原文案）。
    `preview_html_fn`：可選自訂預覽 HTML 產生器（例如 MSS 雙軌混音播放器）；有提供時
    無任務／失敗／缺檔回傳 `preview_empty_html`，避免保留舊播放器畫面。"""
    missing_msg = missing_msg or TASK_HISTORY_VIDEO_MISSING
    empty_preview = preview_empty_html if preview_html_fn is not None else None
    if not selected_task_id:
        return empty_preview, TASK_HISTORY_SELECT_HINT
    task = task_manager.get_task(selected_task_id, device_id=device_id)
    if not task:
        return empty_preview, missing_msg

    # Failed/interrupted job: no media to show, but surface the record, its stop reason
    # and every parameter instead of pretending the entry doesn't exist (Spec 2026-10-31 task 2).
    if task.status in ("failed", "interrupted"):
        return empty_preview, build_task_detail_html(task)

    if preview_html_fn is not None:
        html_preview = preview_html_fn(task)
        if not html_preview:
            return empty_preview, missing_msg
        return html_preview, build_task_detail_html(task)

    if not task.video_path or not os.path.exists(task.video_path):
        return None, missing_msg
    # 詳細資料卡：基本資訊＋使用模型＋全部生成參數＋產出檔案＋提示詞（Spec 2026-11-23）
    return task.video_path, build_task_detail_html(task)


def on_delete_history_item(
    selected_task_id: str,
    device_id: Optional[str],
    task_type: Optional[str] = None,
    module: Optional[str] = None,
    missing_msg: Optional[str] = None,
    preview_html_fn: Optional[Callable[[Any], str]] = None,
    preview_empty_html: str = "",
):
    """Deletes the selected historical task, cleans up storage, and refreshes the gallery."""
    empty_preview = preview_empty_html if preview_html_fn is not None else None
    if not selected_task_id:
        choices = get_history_dropdown_choices(device_id, task_type=task_type, module=module)
        return gr.update(choices=choices), empty_preview, TASK_HISTORY_DEFAULT_INFO

    task_manager.delete_task(selected_task_id, device_id=device_id)
    choices = get_history_dropdown_choices(device_id, task_type=task_type, module=module)
    new_value = choices[0][1] if choices and choices[0][1] else ""

    if new_value:
        new_video, new_info = on_select_history_item(
            new_value,
            device_id,
            missing_msg=missing_msg,
            preview_html_fn=preview_html_fn,
            preview_empty_html=preview_empty_html,
        )
        return gr.update(choices=choices, value=new_value), new_video, new_info
    else:
        return gr.update(choices=choices, value=""), empty_preview, TASK_HISTORY_DEFAULT_INFO


def _make_preview_component(kind: str, label: str, empty_html: str = ""):
    """依 output_kind 建立輸出預覽元件（影片／圖片／音訊／自訂 HTML）。"""
    if kind == "html":
        return gr.HTML(value=empty_html)
    if kind == "image":
        return gr.Image(label=label, type="filepath", interactive=False)
    if kind == "audio":
        return gr.Audio(label=label, type="filepath", interactive=False)
    return gr.Video(label=label, autoplay=False)


class HistoryGalleryComponent:
    """Encapsulates history gallery tab and events.
    `module` ("minimax"/"upscaler"/"comfy_image"/"comfy_mss") scopes the gallery to
    one module's tasks; `task_type` remains for single-type filtering/backward compatibility.
    `output_kind`（"video"|"image"|"audio"|"html"，Spec 2026-11-21）決定預覽元件與
    預覽標籤／缺檔文案（後兩者由呼叫端傳 ui_text 文案，預設＝原影片行為）。
    `preview_html_fn`：可選自訂預覽 HTML 產生器（如 /comfy_mss 雙軌混音播放器）；
    傳入時預覽區自動改用 `gr.HTML` 取代單一媒體元件。"""

    def __init__(
        self,
        task_type: Optional[str] = None,
        module: Optional[str] = None,
        output_kind: str = "video",
        preview_label: Optional[str] = None,
        missing_msg: Optional[str] = None,
        preview_html_fn: Optional[Callable[[Any], str]] = None,
        preview_empty_html: str = "",
    ):
        self.task_type = task_type
        self.module = module
        self.output_kind = output_kind
        self.preview_label = preview_label or TASK_HISTORY_VIDEO_LABEL
        self.missing_msg = missing_msg or TASK_HISTORY_VIDEO_MISSING
        self.preview_html_fn = preview_html_fn
        self.preview_empty_html = preview_empty_html
        self.refresh_btn: Optional[gr.Button] = None
        self.dropdown: Optional[gr.Dropdown] = None
        self.delete_btn: Optional[gr.Button] = None
        self.video_preview: Optional[gr.Component] = None
        self.task_info: Optional[gr.HTML] = None

    def render(self) -> "HistoryGalleryComponent":
        # elem_classes：手機版按鈕列重排用（components/styles.py 的 .history-toolbar）
        with gr.Row(elem_classes=["history-toolbar"]):
            self.refresh_btn = gr.Button(TASK_HISTORY_REFRESH_BTN, variant="secondary", scale=1)
            self.dropdown = gr.Dropdown(
                choices=get_history_dropdown_choices(None, task_type=self.task_type, module=self.module),
                value="",
                label=TASK_HISTORY_DROPDOWN_LABEL,
                scale=6,
                filterable=False,
                allow_custom_value=False,
                elem_classes=["history-dropdown"],
            )
            self.delete_btn = gr.Button(TASK_HISTORY_DELETE_BTN, variant="stop", scale=1)

        preview_kind = "html" if self.preview_html_fn is not None else self.output_kind
        with gr.Row():
            with gr.Column(scale=1):
                self.video_preview = _make_preview_component(
                    preview_kind, self.preview_label, empty_html=self.preview_empty_html,
                )
            with gr.Column(scale=1):
                # gr.HTML（非 Markdown）：詳細資料卡自帶結構與 RWD 樣式，見 core/task_display
                self.task_info = gr.HTML(TASK_HISTORY_DEFAULT_INFO)
        return self

    def register_events(self, device_id_state: gr.BrowserState):
        """Binds history dropdown selection, refresh, and delete handlers."""
        empty_preview = self.preview_empty_html if self.preview_html_fn is not None else None

        def handle_refresh(device_id):
            choices = get_history_dropdown_choices(device_id, task_type=self.task_type, module=self.module)
            val = choices[0][1] if choices and choices[0][1] else ""
            if val:
                vid, info = on_select_history_item(
                    val,
                    device_id,
                    missing_msg=self.missing_msg,
                    preview_html_fn=self.preview_html_fn,
                    preview_empty_html=self.preview_empty_html,
                )
                return gr.update(choices=choices, value=val), vid, info
            return gr.update(choices=choices, value=""), empty_preview, TASK_HISTORY_DEFAULT_INFO

        refresh_evt = self.refresh_btn.click(
            handle_refresh,
            inputs=[device_id_state],
            outputs=[self.dropdown, self.video_preview, self.task_info],
        )

        def handle_select(selected_task_id, device_id):
            return on_select_history_item(
                selected_task_id,
                device_id,
                missing_msg=self.missing_msg,
                preview_html_fn=self.preview_html_fn,
                preview_empty_html=self.preview_empty_html,
            )

        select_evt = self.dropdown.change(
            handle_select,
            inputs=[self.dropdown, device_id_state],
            outputs=[self.video_preview, self.task_info],
        )

        def handle_delete(selected_task_id, device_id):
            return on_delete_history_item(
                selected_task_id,
                device_id,
                task_type=self.task_type,
                module=self.module,
                missing_msg=self.missing_msg,
                preview_html_fn=self.preview_html_fn,
                preview_empty_html=self.preview_empty_html,
            )

        delete_evt = self.delete_btn.click(
            handle_delete,
            inputs=[self.dropdown, device_id_state],
            outputs=[self.dropdown, self.video_preview, self.task_info],
        )
        return refresh_evt, select_evt, delete_evt
