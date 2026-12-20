"""
Base administrator tab class providing shared maintenance, hardware monitoring, and IP whitelisting.
Follows Template Method and OOP inheritance pattern.
"""
from typing import Optional, Any
import gradio as gr
from core.admin_manager import AdminManager
from ui_text import (
    ADMIN_ACCESS_NOTE_MD,
    ADMIN_CANCEL_SHUTDOWN_BTN,
    ADMIN_DEVICE_LIST_DESC_MD,
    ADMIN_DEVICE_ADD_BTN,
    ADMIN_DEVICE_ADD_LABEL,
    ADMIN_DEVICE_ADD_PLACEHOLDER,
    ADMIN_DEVICE_REMOVE_BTN,
    ADMIN_DEVICE_REMOVE_LABEL,
    ADMIN_PAGE_HEADING_MD,
    ADMIN_POWER_DESC_MD,
    ADMIN_REFRESH_DEVICES_BTN,
    ADMIN_REFRESH_HW_BTN,
    ADMIN_SECTION_DEVICES_MD,
    ADMIN_SECTION_HW_MD,
    ADMIN_SECTION_DEVICE_LIST_MD,
    ADMIN_SECTION_POWER_MD,
    ADMIN_SECTION_STATUS_MD,
    ADMIN_SECTION_THRESHOLDS_MD,
    ADMIN_SHUTDOWN_BTN,
    ADMIN_SLIDER_MAX_GPU_LABEL,
    ADMIN_SLIDER_MIN_RAM_LABEL,
    ADMIN_SLIDER_MIN_VRAM_LABEL,
    ADMIN_TAB_TITLE_DEFAULT,
    ADMIN_THRESHOLDS_DESC_MD,
    ADMIN_THRESHOLDS_SAVE_BTN,
    ADMIN_TOGGLE_TO_MAINT_BTN,
)


class BaseAdminTab:
    """
    Abstract base admin tab for all functional views.
    Encapsulates universally shared administrator features:
    - Server status toggle (Normal / Maintenance)
    - Hardware resource dashboard (RAM, GPU util, VRAM, Disk)
    - Connected devices overview
    - Admin device-ID list management (Add / Remove)
    """

    def __init__(self, tab_title: str = ADMIN_TAB_TITLE_DEFAULT):
        self.tab_title = tab_title
        self.tab: Optional[gr.Tab] = None
        self.status_badge: Optional[gr.HTML] = None
        self.toggle_status_btn: Optional[gr.Button] = None
        self.op_msg: Optional[gr.Markdown] = None

        self.hw_dashboard_html: Optional[gr.HTML] = None
        self.refresh_hw_btn: Optional[gr.Button] = None

        self.devices_html: Optional[gr.HTML] = None
        self.refresh_devices_btn: Optional[gr.Button] = None

        # Auto-refresh heartbeat for volatile admin panels (Spec 2026-10-31 round 2 task 3):
        # hardware dashboard + devices overview every 5s; super-user-guarded so regular
        # sessions pay only a cheap IP check per tick.
        self.auto_refresh_timer: Optional[gr.Timer] = None

        self.device_list_html: Optional[gr.HTML] = None
        self.new_device_input: Optional[gr.Textbox] = None
        self.add_device_btn: Optional[gr.Button] = None
        self.remove_device_dropdown: Optional[gr.Dropdown] = None
        self.remove_device_btn: Optional[gr.Button] = None

        # Startup resource thresholds (Spec 2026-11-01 round 3 task 2)
        self.threshold_min_ram: Optional[gr.Slider] = None
        self.threshold_max_gpu: Optional[gr.Slider] = None
        self.threshold_min_vram: Optional[gr.Slider] = None
        self.thresholds_save_btn: Optional[gr.Button] = None
        self.thresholds_status: Optional[gr.Markdown] = None

        # PC power controls (Spec 2026-11-02 第 2 輪任務 1)
        self.shutdown_pc_btn: Optional[gr.Button] = None
        self.cancel_shutdown_btn: Optional[gr.Button] = None
        self.pc_power_status: Optional[gr.Markdown] = None

    def render(self, session_ctx: Any) -> gr.Tab:
        """Renders the common admin interface and calls subclass custom render hooks."""
        with gr.Tab(self.tab_title, visible=False) as self.tab:
            gr.Markdown(ADMIN_PAGE_HEADING_MD.format(self.tab_title))
            gr.Markdown(ADMIN_ACCESS_NOTE_MD)

            # 1. Server Service Status Toggle
            gr.Markdown(ADMIN_SECTION_STATUS_MD)
            with gr.Row():
                self.status_badge = gr.HTML(AdminManager.build_admin_status_badge(), scale=4)
                self.toggle_status_btn = gr.Button(ADMIN_TOGGLE_TO_MAINT_BTN, variant="stop", scale=2)
            self.op_msg = gr.Markdown("", elem_classes=["backend-status-box"])

            self.auto_refresh_timer = gr.Timer(value=5.0)

            # 2. Hardware Resource Dashboard
            gr.Markdown(ADMIN_SECTION_HW_MD)
            self.hw_dashboard_html = gr.HTML(AdminManager.build_admin_hw_dashboard_html())
            self.refresh_hw_btn = gr.Button(ADMIN_REFRESH_HW_BTN, variant="secondary")

            # 3. Subclass Custom Content Hook (Inserted before device and IP sections)
            self.render_custom_content(session_ctx)

            # 4. Connected Devices Overview
            gr.Markdown(ADMIN_SECTION_DEVICES_MD)
            self.devices_html = gr.HTML(AdminManager.build_admin_devices_html())
            self.refresh_devices_btn = gr.Button(ADMIN_REFRESH_DEVICES_BTN, variant="secondary")

            # 5. Backend Startup Resource Thresholds
            from config import get_system_thresholds
            _t = get_system_thresholds()
            gr.Markdown(ADMIN_SECTION_THRESHOLDS_MD)
            gr.Markdown(ADMIN_THRESHOLDS_DESC_MD)
            with gr.Row():
                self.threshold_min_ram = gr.Slider(
                    minimum=0, maximum=128, step=1, value=_t["min_ram_gb"],
                    label=ADMIN_SLIDER_MIN_RAM_LABEL, scale=3,
                )
                self.threshold_max_gpu = gr.Slider(
                    minimum=0, maximum=100, step=5, value=_t["max_gpu_util"],
                    label=ADMIN_SLIDER_MAX_GPU_LABEL, scale=3,
                )
                self.threshold_min_vram = gr.Slider(
                    minimum=0, maximum=24, step=0.5, value=_t["min_vram_gb"],
                    label=ADMIN_SLIDER_MIN_VRAM_LABEL, scale=3,
                )
            with gr.Row():
                self.thresholds_save_btn = gr.Button(ADMIN_THRESHOLDS_SAVE_BTN, variant="primary", scale=2)
                self.thresholds_status = gr.Markdown("")

            # 6. Admin device-ID list（本機 IP 自動管理；其他裝置一律以裝置 ID 授權）
            gr.Markdown(ADMIN_SECTION_DEVICE_LIST_MD)
            gr.Markdown(ADMIN_DEVICE_LIST_DESC_MD)
            self.device_list_html = gr.HTML(AdminManager.build_admin_device_list_html())
            with gr.Row():
                self.new_device_input = gr.Textbox(
                    label=ADMIN_DEVICE_ADD_LABEL,
                    placeholder=ADMIN_DEVICE_ADD_PLACEHOLDER,
                    scale=7,
                )
                self.add_device_btn = gr.Button(ADMIN_DEVICE_ADD_BTN, variant="primary", scale=2)
            with gr.Row():
                _rem_choices = AdminManager.get_admin_device_remove_choices()
                self.remove_device_dropdown = gr.Dropdown(
                    choices=_rem_choices,
                    value=_rem_choices[0] if _rem_choices else "",
                    label=ADMIN_DEVICE_REMOVE_LABEL,
                    filterable=False,
                    scale=7,
                )
                self.remove_device_btn = gr.Button(ADMIN_DEVICE_REMOVE_BTN, variant="stop", scale=2)

            # 7. PC Power (Spec 2026-11-02 第 2 輪任務 1)
            gr.Markdown(ADMIN_SECTION_POWER_MD)
            gr.Markdown(ADMIN_POWER_DESC_MD)
            with gr.Row():
                self.shutdown_pc_btn = gr.Button(ADMIN_SHUTDOWN_BTN, variant="stop", scale=2)
                self.cancel_shutdown_btn = gr.Button(ADMIN_CANCEL_SHUTDOWN_BTN, variant="secondary", scale=2)
            self.pc_power_status = gr.Markdown("")

        return self.tab

    def render_custom_content(self, session_ctx: Any) -> None:
        """Hook for subclasses to inject module-specific admin UI controls."""
        pass

    def register_events(self, session_ctx: Any) -> None:
        """Registers events for universally shared controls and calls subclass hook.
        所有 super-user 門護同時帶 request（IP）與自己的 device_id_state（裝置 ID 白名單）。"""
        device_state = session_ctx.device_id_state
        self.toggle_status_btn.click(
            AdminManager.on_toggle_server_status,
            inputs=[device_state],
            outputs=[self.status_badge, self.toggle_status_btn, self.op_msg],
        )
        self.refresh_hw_btn.click(
            AdminManager.build_admin_hw_dashboard_html,
            outputs=[self.hw_dashboard_html],
        )
        self.refresh_devices_btn.click(
            AdminManager.build_admin_devices_html,
            outputs=[self.devices_html],
        )

        # Auto-refresh: hardware dashboard + connected devices every 5 seconds
        # (psutil reads + in-memory scan: microseconds, zero impact on the GPU job).
        if self.auto_refresh_timer is not None:
            def auto_admin_refresh(device_id, req: gr.Request = None):
                if not AdminManager.is_super_user(req, device_id):
                    return gr.update(), gr.update()
                return (
                    AdminManager.build_admin_hw_dashboard_html(),
                    AdminManager.build_admin_devices_html(),
                )

            self.auto_refresh_timer.tick(
                auto_admin_refresh,
                inputs=[device_state],
                outputs=[self.hw_dashboard_html, self.devices_html],
            )

        def add_device_and_clear(new_device, device_id, req: gr.Request):
            html, rem_upd, msg = AdminManager.on_add_admin_device(new_device, device_id, req)
            return html, rem_upd, msg, ""

        self.add_device_btn.click(
            add_device_and_clear,
            inputs=[self.new_device_input, device_state],
            outputs=[self.device_list_html, self.remove_device_dropdown, self.op_msg, self.new_device_input],
        )
        self.new_device_input.submit(
            add_device_and_clear,
            inputs=[self.new_device_input, device_state],
            outputs=[self.device_list_html, self.remove_device_dropdown, self.op_msg, self.new_device_input],
        )
        self.remove_device_btn.click(
            AdminManager.on_remove_admin_device,
            inputs=[self.remove_device_dropdown, device_state],
            outputs=[self.device_list_html, self.remove_device_dropdown, self.op_msg],
        )

        # Resource threshold save (Spec 2026-11-01 round 3 task 2)
        self.thresholds_save_btn.click(
            AdminManager.on_save_system_thresholds,
            inputs=[self.threshold_min_ram, self.threshold_max_gpu, self.threshold_min_vram, device_state],
            outputs=[self.thresholds_status],
        )

        # PC power controls (Spec 2026-11-02 第 2 輪任務 1)：super-user 門護在 AdminManager 內
        self.shutdown_pc_btn.click(
            AdminManager.on_shutdown_pc,
            inputs=[device_state],
            outputs=[self.pc_power_status],
        )
        self.cancel_shutdown_btn.click(
            AdminManager.on_cancel_shutdown,
            inputs=[device_state],
            outputs=[self.pc_power_status],
        )

        # Subclass custom events hook
        self.register_custom_events(session_ctx)

    def wire_page_load(self, blocks: gr.Blocks) -> None:
        """每次開頁從檔案重抓門檻現值（規避 PAGE 單例建置期快照，同 admin prompt 編輯器教訓）。"""
        blocks.load(
            AdminManager.reload_system_thresholds,
            outputs=[self.threshold_min_ram, self.threshold_max_gpu, self.threshold_min_vram],
            api_name=False,
        )

    def register_custom_events(self, session_ctx: Any) -> None:
        """Hook for subclasses to register their own event listeners."""
        pass
