"""
comfy-mss 音訊分離管理分頁：沿用 ComfyUIAdminTab，加上 pymss 模型目錄的
就緒／缺檔清單（目錄與自訂模型掃描見 config.list_pymss_models）。
"""
from typing import Any, Optional
import gradio as gr
from core.comfy_admin_tab import ComfyUIAdminTab
from config import COMFY_MSS_MODEL_DIR, list_pymss_models, pymss_expected_missing
from ui_text import (
    COMFY_MSS_ADMIN_TAB_TITLE,
    COMFY_MSS_ADMIN_SECTION_MD,
    COMFY_MSS_ADMIN_DIR_MD,
    COMFY_MSS_ADMIN_READY_TEMPLATE,
    COMFY_MSS_ADMIN_MISSING_TEMPLATE,
    COMFY_MSS_ADMIN_REFRESH_BTN,
    COMFY_MSS_ADMIN_SCAN_FAIL,
)


class ComfyMssAdminTab(ComfyUIAdminTab):

    def __init__(self):
        super().__init__(tab_title=COMFY_MSS_ADMIN_TAB_TITLE)
        self.scan_msg: Optional[gr.Markdown] = None
        self.scan_btn: Optional[gr.Button] = None

    @staticmethod
    def build_scan_markdown() -> str:
        models = list_pymss_models()
        if models is None:
            return COMFY_MSS_ADMIN_SCAN_FAIL
        ready_lines = "\n".join(
            f"* `{m['name']}`（{'、'.join(m['stems']) or '?'}）" for m in models
        )
        md = COMFY_MSS_ADMIN_READY_TEMPLATE.format(len(models), ready_lines or "—")
        # 就緒清單的 name 是 comfy-mss 顯示名（"[分類/子分類] 檔名"）；比對邏輯見
        # config.pymss_expected_missing（裸名／帶前綴都算有）
        missing = pymss_expected_missing(models)
        if missing:
            missing_lines = "\n".join(f"* `{n}`" for n in missing)
            md += COMFY_MSS_ADMIN_MISSING_TEMPLATE.format(len(missing), missing_lines)
        return md

    def render_comfy_content(self, session_ctx: Any) -> None:
        gr.Markdown(COMFY_MSS_ADMIN_SECTION_MD)
        gr.Markdown(COMFY_MSS_ADMIN_DIR_MD.format(COMFY_MSS_MODEL_DIR))
        self.scan_msg = gr.Markdown(self.build_scan_markdown(), elem_classes=["backend-status-box"])
        self.scan_btn = gr.Button(COMFY_MSS_ADMIN_REFRESH_BTN, variant="secondary")

    def register_comfy_events(self, session_ctx: Any) -> None:
        # 生成頁模型清單的刷新由 view.register_events 掛同一顆按鈕
        self.scan_btn.click(
            ComfyMssAdminTab.build_scan_markdown,
            outputs=[self.scan_msg],
        )
