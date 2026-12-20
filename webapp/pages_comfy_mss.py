"""
comfy-mss 音訊分離模組頁面（掛在 /comfy_mss；分頁：separate、history、admin
— 見 shell.TAB_SEGMENTS）。
"""
import gradio as gr

from core.admin_manager import AdminManager
from views.comfy_mss.view import MssSeparationView
from ui_text import CHROME_HEADER_TITLE_COMFY_MSS, CHROME_PAGE_TITLE_COMFY_MSS

from .shell import WebPageScaffold


class ComfyMssPage(WebPageScaffold):
    module_key = "comfy_mss"

    def __init__(self):
        super().__init__(
            title=CHROME_PAGE_TITLE_COMFY_MSS,                    # 瀏覽器分頁標題
            header_title=CHROME_HEADER_TITLE_COMFY_MSS,           # 頁內 header 主標
        )
        self.comfy_mss_view: MssSeparationView | None = None
        self.build()
        self._build_page()
        self.blocks.queue(default_concurrency_limit=None)

    def _build_page(self):
        with self.blocks:
            self.comfy_mss_view = MssSeparationView()
            self.comfy_mss_view.render(self.session_ctx)

            self.comfy_mss_view.register_events(self.session_ctx, poll_timer=self.task_poll_timer)

            # 手動切換裝置 ID（通用版）
            self.wire_generic_device_switch()

            # 裝置 ID 徽章/生成/IP 記錄 + 維護可見性閘門
            self.wire_maintenance_gate(
                [self.comfy_mss_view.container, self.toolbar_comp.row, self.dashboard_comp.sidebar],
                own_header=True,
            )

            # Super User 動態可見性（管理分頁；IP 或裝置 ID 白名單任一命中）
            def update_admin_tab_visibility(device_id: str, request: gr.Request):
                is_admin = AdminManager.is_super_user(request, device_id)
                # 單一輸出 → 必須直接回 update dict，不能包成 list
                return gr.update(visible=is_admin)

            self.blocks.load(
                update_admin_tab_visibility,
                inputs=[self.device_id_state],
                outputs=[self.comfy_mss_view.admin_tab.tab],
            )

            # 資源門檻滑桿：每次開頁從檔案重抓現值
            self.comfy_mss_view.admin_tab.wire_page_load(self.blocks)


PAGE = ComfyMssPage()
