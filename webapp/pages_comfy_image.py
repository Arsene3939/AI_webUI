"""
comfy 生圖模組頁面（掛在 /comfy_image；分頁：generate、history、admin
— 見 shell.TAB_SEGMENTS）。
"""
import gradio as gr

from core.admin_manager import AdminManager
from views.comfy_image.view import ComfyImageView
from ui_text import CHROME_HEADER_TITLE_COMFY_IMAGE, CHROME_PAGE_TITLE_COMFY_IMAGE

from .shell import WebPageScaffold


class ComfyImagePage(WebPageScaffold):
    module_key = "comfy_image"

    def __init__(self):
        super().__init__(
            title=CHROME_PAGE_TITLE_COMFY_IMAGE,                  # 瀏覽器分頁標題
            header_title=CHROME_HEADER_TITLE_COMFY_IMAGE,         # 頁內 header 主標
        )
        self.comfy_image_view: ComfyImageView | None = None
        self.build()
        self._build_page()
        self.blocks.queue(default_concurrency_limit=None)

    def _build_page(self):
        with self.blocks:
            self.comfy_image_view = ComfyImageView()
            self.comfy_image_view.render(self.session_ctx)

            self.comfy_image_view.register_events(self.session_ctx, poll_timer=self.task_poll_timer)

            # 手動切換裝置 ID（通用版）
            self.wire_generic_device_switch()

            # 裝置 ID 徽章/生成/IP 記錄 + 維護可見性閘門
            self.wire_maintenance_gate(
                [self.comfy_image_view.container, self.toolbar_comp.row, self.dashboard_comp.sidebar],
                own_header=True,
            )

            # Super User 動態可見性：管理分頁 ＋ 生成頁的模型選擇摺疊區（IP 或裝置 ID 任一命中）
            def update_admin_visibility(device_id: str, request: gr.Request):
                is_admin = AdminManager.is_super_user(request, device_id)
                # 單一輸出 → 必須直接回 update dict（見 pages_upscaler 同款註解）
                return [gr.update(visible=is_admin), gr.update(visible=is_admin)]

            self.blocks.load(
                update_admin_visibility,
                inputs=[self.device_id_state],
                outputs=[
                    self.comfy_image_view.admin_tab.tab,
                    self.comfy_image_view.admin_models_accordion,
                ],
                api_name=False,
            )

            # 資源門檻滑桿：每次開頁從檔案重抓現值
            self.comfy_image_view.admin_tab.wire_page_load(self.blocks)


PAGE = ComfyImagePage()
