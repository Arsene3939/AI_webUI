"""
comfy 生圖管理分頁：沿用 ComfyUIAdminTab（後端／佇列／資源），
加上本模組的模型檔案掃描狀態顯示（放好新檔按重新掃描即生效）。
"""
from typing import Any, Optional
import gradio as gr
from core.comfy_admin_tab import ComfyUIAdminTab
from config import (
    list_comfy_models,
    DEFAULT_ANIMA_UNET,
    DEFAULT_ANIMA_CLIP,
    DEFAULT_ANIMA_VAE,
)
from ui_text import (
    COMFY_IMAGE_ADMIN_TAB_TITLE,
    COMFY_IMAGE_ADMIN_SECTION_MD,
    COMFY_IMAGE_ADMIN_DESC_MD,
    COMFY_IMAGE_ADMIN_SCAN_TEMPLATE,
    COMFY_IMAGE_ADMIN_LORA_MISSING,
    COMFY_IMAGE_ADMIN_REFRESH_BTN,
    COMFY_IMAGE_ADMIN_DEFAULTS_MD,
)


class ComfyImageAdminTab(ComfyUIAdminTab):

    def __init__(self):
        super().__init__(tab_title=COMFY_IMAGE_ADMIN_TAB_TITLE)
        self.scan_msg: Optional[gr.Markdown] = None
        self.scan_btn: Optional[gr.Button] = None

    @staticmethod
    def build_scan_markdown() -> str:
        unets = list_comfy_models("unet")
        clips = list_comfy_models("clip")
        vaes = list_comfy_models("vae")
        loras = list_comfy_models("lora")
        md = COMFY_IMAGE_ADMIN_SCAN_TEMPLATE.format(len(unets), len(clips), len(vaes), len(loras))
        if not loras:
            md += "\n\n" + COMFY_IMAGE_ADMIN_LORA_MISSING
        return md

    def render_comfy_content(self, session_ctx: Any) -> None:
        gr.Markdown(COMFY_IMAGE_ADMIN_SECTION_MD)
        gr.Markdown(COMFY_IMAGE_ADMIN_DESC_MD)
        gr.Markdown(COMFY_IMAGE_ADMIN_DEFAULTS_MD.format(
            DEFAULT_ANIMA_UNET, DEFAULT_ANIMA_CLIP, DEFAULT_ANIMA_VAE))
        self.scan_msg = gr.Markdown(self.build_scan_markdown(), elem_classes=["backend-status-box"])
        self.scan_btn = gr.Button(COMFY_IMAGE_ADMIN_REFRESH_BTN, variant="secondary")

    def register_comfy_events(self, session_ctx: Any) -> None:
        # 管理頁自己的掃描狀態文字（生成頁下拉的刷新由 view.register_events 掛同一顆按鈕）
        self.scan_btn.click(
            ComfyImageAdminTab.build_scan_markdown,
            outputs=[self.scan_msg],
        )
