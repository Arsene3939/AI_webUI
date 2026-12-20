"""
MiniMax-H3 administrator tab with global cross-device task history management.
Inherits ComfyUIAdminTab.
"""
from typing import Optional, Any
import gradio as gr
from core.comfy_admin_tab import ComfyUIAdminTab
from core.admin_manager import AdminManager
from core.director_builder import load_director_system_prompt, save_director_system_prompt
from components.director_block import warn_html
from ui_text import (
    ADMIN_CLEAN_FAILED_BTN,
    ADMIN_FILTER_ACTIVE,
    ADMIN_FILTER_ALL_DEVICES,
    ADMIN_FILTER_ALL_STATUS,
    ADMIN_FILTER_DONE,
    ADMIN_FILTER_FAILED,
    ADMIN_DELETE_TASK_BTN,
    ADMIN_DIRECTOR_PROMPT_LABEL,
    ADMIN_DIRECTOR_RELOAD_BTN,
    ADMIN_DIRECTOR_RELOAD_OK_HTML,
    ADMIN_DIRECTOR_SAVE_BTN,
    ADMIN_DIRECTOR_SAVED_OK_HTML,
    ADMIN_DIRECTOR_SECTION_MD,
    ADMIN_FILTER_DEVICE_LABEL,
    ADMIN_FILTER_STATUS_LABEL,
    ADMIN_MINIMAX_SECTION_HISTORY_MD,
    ADMIN_MINIMAX_TAB_TITLE,
    ADMIN_REFRESH_TASKS_BTN,
    ADMIN_TASK_DETAIL_INIT_MD,
    ADMIN_TASK_PICK_DD_LABEL,
    ADMIN_VIDEO_PREVIEW_LABEL,
)


class MiniMaxAdminTab(ComfyUIAdminTab):
    """
    MiniMax administrator tab.
    Inherits all ComfyUI backend and server management features, and adds:
    - Cross-device task filtering by device and status
    - Global task parameter inspection and preview
    - Task deletion and failed tasks cleanup
    """

    def __init__(self):
        super().__init__(tab_title=ADMIN_MINIMAX_TAB_TITLE)
        self.device_filter: Optional[gr.Dropdown] = None
        self.status_filter: Optional[gr.Dropdown] = None
        self.refresh_all_tasks_btn: Optional[gr.Button] = None
        self.clean_failed_btn: Optional[gr.Button] = None
        self.all_tasks_dropdown: Optional[gr.Dropdown] = None
        self.delete_task_btn: Optional[gr.Button] = None
        self.video_preview: Optional[gr.Video] = None
        self.task_detail: Optional[gr.HTML] = None
        self.director_prompt_editor: Optional[gr.Textbox] = None
        self.director_prompt_reload_btn: Optional[gr.Button] = None
        self.director_prompt_save_btn: Optional[gr.Button] = None
        self.director_prompt_status: Optional[gr.HTML] = None

    def render_comfy_content(self, session_ctx: Any) -> None:
        """Injects cross-device task history management specific to MiniMax-H3."""
        gr.Markdown(ADMIN_MINIMAX_SECTION_HISTORY_MD)
        with gr.Row():
            self.device_filter = gr.Dropdown(
                choices=AdminManager.get_admin_device_filter_choices(),
                value=ADMIN_FILTER_ALL_DEVICES,
                label=ADMIN_FILTER_DEVICE_LABEL,
                filterable=False,
                allow_custom_value=False,
                scale=3,
            )
            self.status_filter = gr.Dropdown(
                choices=[ADMIN_FILTER_ALL_STATUS, ADMIN_FILTER_DONE, ADMIN_FILTER_ACTIVE, ADMIN_FILTER_FAILED],
                value=ADMIN_FILTER_ALL_STATUS,
                label=ADMIN_FILTER_STATUS_LABEL,
                filterable=False,
                allow_custom_value=False,
                scale=3,
            )
            self.refresh_all_tasks_btn = gr.Button(ADMIN_REFRESH_TASKS_BTN, variant="secondary", scale=1)
            self.clean_failed_btn = gr.Button(ADMIN_CLEAN_FAILED_BTN, variant="secondary", scale=2)

        init_choices = AdminManager.get_admin_tasks_dropdown_choices(ADMIN_FILTER_ALL_DEVICES, ADMIN_FILTER_ALL_STATUS)
        with gr.Row():
            self.all_tasks_dropdown = gr.Dropdown(
                choices=init_choices,
                value=init_choices[0][1] if init_choices else "",
                label=ADMIN_TASK_PICK_DD_LABEL,
                filterable=False,
                allow_custom_value=False,
                scale=8,
            )
            self.delete_task_btn = gr.Button(ADMIN_DELETE_TASK_BTN, variant="stop", scale=2)

        with gr.Row():
            with gr.Column(scale=1):
                self.video_preview = gr.Video(label=ADMIN_VIDEO_PREVIEW_LABEL, autoplay=False)
            with gr.Column(scale=1):
                # 詳細資料卡是 HTML（core/task_display），與歷史頁共用樣式
                self.task_detail = gr.HTML(ADMIN_TASK_DETAIL_INIT_MD)

        # 導演系統提示詞維護區（admin tab 本身已是 Super User 限定，不需再另外門控）
        gr.Markdown(ADMIN_DIRECTOR_SECTION_MD)
        self.director_prompt_editor = gr.Textbox(
            value=load_director_system_prompt(),
            label=ADMIN_DIRECTOR_PROMPT_LABEL,
            lines=14,
        )
        with gr.Row():
            self.director_prompt_reload_btn = gr.Button(ADMIN_DIRECTOR_RELOAD_BTN, variant="secondary", scale=1)
            self.director_prompt_save_btn = gr.Button(ADMIN_DIRECTOR_SAVE_BTN, variant="primary", scale=1)
        self.director_prompt_status = gr.HTML("", elem_classes=["backend-status-box"])

    def register_comfy_events(self, session_ctx: Any) -> None:
        """Binds task filtering, selection, and deletion event listeners.
        門護同時帶 request（IP）與 device_id_state（裝置 ID 白名單）。"""
        device_state = session_ctx.device_id_state
        for trigger in [self.device_filter.change, self.status_filter.change, self.refresh_all_tasks_btn.click]:
            trigger(
                AdminManager.apply_task_filter,
                inputs=[self.device_filter, self.status_filter, self.all_tasks_dropdown, device_state],
                outputs=[self.all_tasks_dropdown, self.device_filter],
            )

        self.all_tasks_dropdown.change(
            AdminManager.on_select_admin_task,
            inputs=[self.all_tasks_dropdown, device_state],
            outputs=[self.video_preview, self.task_detail],
        )
        self.delete_task_btn.click(
            AdminManager.on_delete_admin_task,
            inputs=[self.all_tasks_dropdown, self.device_filter, self.status_filter, device_state],
            outputs=[self.all_tasks_dropdown, self.video_preview, self.task_detail, self.device_filter],
        )
        self.clean_failed_btn.click(
            AdminManager.on_clean_failed_tasks,
            inputs=[self.device_filter, self.status_filter, device_state],
            outputs=[self.all_tasks_dropdown, self.video_preview, self.task_detail, self.device_filter],
        )

        # ---- 導演系統提示詞：載入 / 儲存 ----
        def reload_prompt_from_file():
            return (
                gr.update(value=load_director_system_prompt()),
                ADMIN_DIRECTOR_RELOAD_OK_HTML,
            )

        def save_prompt(text):
            ok, msg = save_director_system_prompt(text)
            if ok:
                return ADMIN_DIRECTOR_SAVED_OK_HTML.format(msg)
            return warn_html(msg)

        self.director_prompt_reload_btn.click(
            reload_prompt_from_file,
            outputs=[self.director_prompt_editor, self.director_prompt_status],
            api_name=False,
        )
        self.director_prompt_save_btn.click(
            save_prompt,
            inputs=[self.director_prompt_editor],
            outputs=[self.director_prompt_status],
            api_name=False,
        )
