"""
/comfy_image 頁測試（Spec 2026-11-21）：提交 handler 的各條路徑
（維護中／沒寫提示詞／後端離線／turbo 沒 LoRA／預設模型缺席／成功建 ANIMA 任務）、
LoRA 退回鏈在 view 端的行為、UI 建置結構（模型摺疊區與 turbo LoRA 預設隱藏、
紀錄簿為圖片預覽）。全部 mock，不打真的 ComfyUI。
"""
import gradio as gr

import config
from task_manager import task_manager
from ui_text import (
    COMFY_IMAGE_MSG_SERVER_UPDATING,
    COMFY_IMAGE_MSG_NO_PROMPT,
    COMFY_IMAGE_MSG_SERVER_OFFLINE,
    COMFY_IMAGE_MSG_NO_LORA,
    COMFY_IMAGE_MSG_MISSING_DEFAULT,
)

GEN_ARGS = dict(
    negative_prompt="",
    aspect_ratio="1:1 (正方形)",
    quality_level="5 (1.0 MP - 標準推薦)",
    seed_val=-1,
    turbo=False,
    lora=None,
    unet=None,
    clip=None,
    vae=None,
    is_admin=False,
    device_id="dev_imgtest",
)


def _wire(monkeypatch, loras=None, drop_default=False):
    """把 view 模組的伺服器檢查與模型掃描全部導到假清單。"""
    import views.comfy_image.view as vw
    monkeypatch.setattr(vw, "get_server_status", lambda: config.SERVER_STATUS_OK)
    monkeypatch.setattr(vw, "check_server", lambda: (True, ""))

    def scan(kind, preferred=None):
        table = {
            "unet": [] if drop_default else [config.DEFAULT_ANIMA_UNET],
            "clip": [] if drop_default else [config.DEFAULT_ANIMA_CLIP],
            "vae": [] if drop_default else [config.DEFAULT_ANIMA_VAE],
            "lora": list(loras or []),
        }
        return list(table.get(kind, []))

    monkeypatch.setattr(vw, "list_comfy_models", scan)
    monkeypatch.setattr(config, "list_comfy_models", scan)
    return vw


def _capture_start(monkeypatch):
    """start_background_task 換成假啟動：記下 graph、直接把任務標完成，讓輪詢立刻結束。"""
    captured = {}

    def fake_start(task, prompt_graph):
        captured["task"] = task
        captured["graph"] = prompt_graph
        task.status = "completed"
        task.video_path = "F:/outputs/Anima_00001_.png"

    monkeypatch.setattr(task_manager, "start_background_task", fake_start)
    return captured


class TestAnimaGenerateHandler:
    def test_updating_status_blocks_submit(self, monkeypatch):
        import views.comfy_image.view as vw
        monkeypatch.setattr(vw, "get_server_status", lambda: config.SERVER_STATUS_UPDATING)
        out = list(vw.handle_anima_generate(positive_prompt="a cat", **GEN_ARGS))
        assert COMFY_IMAGE_MSG_SERVER_UPDATING in out[-1][0]
        assert task_manager.get_all_tasks() == []

    def test_empty_prompt_rejected(self, monkeypatch):
        vw = _wire(monkeypatch)
        out = list(vw.handle_anima_generate(positive_prompt="   ", **GEN_ARGS))
        assert COMFY_IMAGE_MSG_NO_PROMPT in out[-1][0]

    def test_server_offline_reported(self, monkeypatch):
        vw = _wire(monkeypatch)
        monkeypatch.setattr(vw, "check_server", lambda: (False, "connection refused"))
        out = list(vw.handle_anima_generate(positive_prompt="a cat", **GEN_ARGS))
        assert COMFY_IMAGE_MSG_SERVER_OFFLINE.format("connection refused") in out[-1][0]

    def test_turbo_without_lora_file_blocks(self, monkeypatch):
        vw = _wire(monkeypatch, loras=[])  # 本輪狀態：turbo LoRA 尚未下載
        args = dict(GEN_ARGS, turbo=True, lora=None)
        out = list(vw.handle_anima_generate(positive_prompt="a cat", **args))
        assert COMFY_IMAGE_MSG_NO_LORA in out[-1][0]
        assert task_manager.get_all_tasks() == []

    def test_missing_default_model_reported_before_submit(self, monkeypatch):
        vw = _wire(monkeypatch, drop_default=True)  # 預設模型檔不在 Disk 上
        out = list(vw.handle_anima_generate(positive_prompt="a cat", **GEN_ARGS))
        assert COMFY_IMAGE_MSG_MISSING_DEFAULT.format(config.DEFAULT_ANIMA_UNET) in out[-1][0]
        assert task_manager.get_all_tasks() == []

    def test_successful_submit_creates_anima_task(self, monkeypatch):
        vw = _wire(monkeypatch)
        captured = _capture_start(monkeypatch)
        out = list(vw.handle_anima_generate(positive_prompt="a cat", **GEN_ARGS))
        task = captured["task"]
        assert task.task_type == "ANIMA"
        assert task.module == "comfy_image"
        assert task.params["width"] % 16 == 0 and task.params["height"] % 16 == 0
        assert task.params["seed"] > 0  # -1 → 亂數種子
        # graph 是給後端的 API 格式（節點 46 = SaveImage）
        assert captured["graph"]["46"]["class_type"] == "SaveImage"
        # 輪詢最後一筆：完成狀態＋圖片路徑帶回輸出欄
        assert out[-1][1] == "F:/outputs/Anima_00001_.png"
        assert out[-1][2] == task.task_id

    def test_turbo_with_lora_present_inserts_lora_node(self, monkeypatch):
        vw = _wire(monkeypatch, loras=[config.DEFAULT_ANIMA_LORA])
        captured = _capture_start(monkeypatch)
        args = dict(GEN_ARGS, turbo=True, lora=None, is_admin=False)
        list(vw.handle_anima_generate(positive_prompt="a cat", **args))
        assert captured["graph"]["83"]["class_type"] == "LoraLoaderModelOnly"
        assert captured["task"].params["turbo"] is True


class TestComfyImagePageUI:
    def test_view_renders_generate_history_admin_widgets(self):
        from core.session_context import SessionContext
        from views.comfy_image.view import ComfyImageView
        with gr.Blocks():
            ctx = SessionContext().render()
            view = ComfyImageView()
            view.render(ctx)
            view.register_events(ctx)

            assert view.positive_prompt is not None and view.negative_prompt is not None
            assert view.output_image is not None and isinstance(view.output_image, gr.Image)
            assert view.turbo_toggle is not None
            # turbo LoRA 與管理模型摺疊區都應預設隱藏（load 時才按身分顯示）
            assert view.turbo_lora.visible is False
            assert view.admin_models_accordion.visible is False
            assert view.stop_btn.visible is False
            # 紀錄簿：圖片預覽（不是 gr.Video）
            assert view.history_gallery.video_preview is not None
            assert isinstance(view.history_gallery.video_preview, gr.Image)
            assert view.admin_tab.scan_btn is not None

    def test_page_wrapper_is_registered(self):
        from webapp import pages_comfy_image
        assert pages_comfy_image.PAGE.module_key == "comfy_image"
        assert pages_comfy_image.PAGE.comfy_image_view is not None
        assert "圖片生成" in pages_comfy_image.PAGE.blocks.title
