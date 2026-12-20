"""
任務詳細資料卡測試（Spec 2026-11-23 第四／五輪）：
build_task_detail_html 的結構（gr.HTML 卡片，不再是會被 cleandoc 吃壞的 Markdown）、
「使用模型」獨立段（MSS 顯示名轉易讀、舊紀錄無模型 → 提示未保存）、全部生成參數
（bool→是/否、清單串列、路徑取檔名、超長截斷、空值佔位）、多輸出檔案全列、
提示詞／負向提示詞區塊與 HTML 跳脫；歷史頁完成／失敗兩路徑與管理頁都走這張卡。
"""
from types import SimpleNamespace

from core.task_display import (
    build_task_detail_html,
    format_elapsed,
    format_param_value,
    readable_model_name,
    split_params,
)
from components.history_gallery import on_select_history_item
from task_manager import task_manager


def _task(**kw):
    base = dict(task_id="task_x", task_type="ANIMA", device_id="dev_x", status="completed",
                message="", created_at=0, elapsed=75.4, step=0, total_steps=0,
                prompt="a cat", params={}, video_path=None, output_paths=[])
    base.update(kw)
    return SimpleNamespace(**base)


class TestValueFormatting:
    def test_bools_lists_paths_and_truncation(self):
        assert format_param_value("turbo", True) == "是"
        assert format_param_value("ensemble", False) == "否"
        assert format_param_value("weights", [1.0, 0.5]) == "1.0、0.5"
        assert format_param_value("audio", "F:\\in\\song.wav") == "song.wav"
        assert format_param_value("seed", "") == "—"
        assert format_param_value("weights", []) == "—"
        long = format_param_value("x", "y" * 300)
        assert long.endswith("…") and len(long) == 161

    def test_readable_model_name(self):
        assert readable_model_name("[vocal/vocal_instrumental_dual] becruily_deux.ckpt") == \
            "becruily_deux.ckpt [vocal/vocal_instrumental_dual]"
        assert readable_model_name("bs_polarformer") == "bs_polarformer"
        assert readable_model_name("sub/dir/model.safetensors") == "model.safetensors"

    def test_elapsed(self):
        assert format_elapsed(7.6) == "8秒"
        assert format_elapsed(75) == "1分15秒"
        assert format_elapsed(3725) == "1小時2分5秒"

    def test_split_params_models_first_in_fixed_order(self):
        models, others = split_params({"seed": 1, "clip": "c", "unet": "u", "prompt": "p", "negative": "n"})
        assert [k for k, _ in models] == ["unet", "clip"]
        assert [k for k, _ in others] == ["seed"]  # prompt/negative 有專屬區塊


class TestDetailCard:
    def test_html_structure_not_markdown(self):
        html = build_task_detail_html(_task())
        assert html.startswith('<div class="task-detail">') and html.endswith("</div>")
        assert "```" not in html and "* **" not in html  # 不再是 Markdown 原始字

    def test_models_section_and_params(self):
        t = _task(params={
            "positive": "a cat", "negative": "blurry", "seed": 42, "turbo": True,
            "unet": "anima.safetensors", "clip": "qwen.safetensors", "vae": "vae.safetensors",
            "lora": None, "aspect_ratio": "1:1",
        })
        html = build_task_detail_html(t)
        assert "🧠 使用模型" in html
        assert "<dt>UNet 模型</dt><dd><code>anima.safetensors</code></dd>" in html
        assert "<dt>LoRA 模型</dt><dd>—</dd>" in html
        assert "<dt>隨機種子</dt><dd>42</dd>" in html
        assert "<dt>Turbo 模式</dt><dd>是</dd>" in html
        assert "<dt>長寬比</dt><dd>1:1</dd>" in html
        # 正/負向提示詞各自成區塊，不混進參數表
        assert "📝 提示詞" in html and "🚫 負向提示詞" in html
        assert "<dt>負向提示詞</dt>" not in html and "<dt>positive</dt>" not in html
        assert "<dt>生成耗時</dt><dd>1分15秒</dd>" in html

    def test_mss_models_readable_and_both_tracks_listed(self):
        t = _task(task_type="MSS", params={
            "models": ["[vocal/vocal_instrumental_dual] becruily_deux.ckpt", "bs_polarformer"],
            "format": "mp3", "ensemble": True, "audio": "F:/up/song.wav",
        }, output_paths=["F:/out/mss_vocal.mp3", "F:/out/mss_inst.mp3"])
        html = build_task_detail_html(t)
        assert "<code>becruily_deux.ckpt [vocal/vocal_instrumental_dual]</code><br><code>bs_polarformer</code>" in html
        assert "<dt>分離模型</dt>" in html
        assert "<dt>輸入音訊檔</dt><dd>song.wav</dd>" in html
        assert "<li><code>mss_vocal.mp3</code></li><li><code>mss_inst.mp3</code></li>" in html

    def test_old_record_without_models_says_unrecorded(self):
        html = build_task_detail_html(_task(task_type="T2V", params={"seed": 1, "steps": 20}))
        assert "此紀錄未保存模型資訊" in html
        assert "<dt>推論步數</dt><dd>20</dd>" in html

    def test_user_text_is_escaped(self):
        html = build_task_detail_html(_task(prompt="<script>alert(1)</script>",
                                            params={"seed": "<b>x</b>"}))
        assert "<script>" not in html and "&lt;script&gt;" in html
        assert "&lt;b&gt;x&lt;/b&gt;" in html

    def test_failed_status_progress_and_message(self):
        html = build_task_detail_html(_task(status="failed", message="boom", step=3, total_steps=10, elapsed=0))
        assert "<dt>狀態</dt><dd>失敗（進行到 3/10 步）</dd>" in html
        assert "<dt>說明</dt><dd>boom</dd>" in html
        assert "生成耗時" not in html

    def test_admin_variant_has_ids_and_custom_status(self):
        html = build_task_detail_html(_task(message="ok"), admin=True, status_text="已完成")
        assert "管理員檢視" in html
        assert "<dt>任務代碼</dt><dd><code>task_x</code></dd>" in html
        assert "<dt>所屬裝置</dt><dd><code>dev_x</code></dd>" in html
        assert "<dt>說明</dt><dd>ok</dd>" in html  # 管理頁說明一律顯示


class TestHistoryUsesCard:
    def test_completed_lists_models_params_and_tracks(self, tmp_path):
        f1 = tmp_path / "mss_vocal.mp3"
        f2 = tmp_path / "mss_inst.mp3"
        f1.write_bytes(b"x")
        f2.write_bytes(b"y")
        t = task_manager.create_task(
            "MSS", "分離 song", {"format": "mp3", "models": ["deux"], "ensemble": False},
            device_id="dev_histp",
        )
        t.status = "completed"
        t.video_path = str(f1)
        t.output_paths = [str(f1), str(f2)]
        preview, info = on_select_history_item(t.task_id, "dev_histp")
        assert preview == str(f1)
        assert '<div class="task-detail">' in info
        assert "<dt>輸出格式</dt><dd>mp3</dd>" in info
        assert "<dt>分離模型</dt><dd><code>deux</code></dd>" in info
        assert "<dt>集成模式</dt><dd>否</dd>" in info
        assert "mss_vocal.mp3" in info and "mss_inst.mp3" in info

    def test_failed_still_shows_params(self):
        t = task_manager.create_task(
            "ANIMA", "pic", {"seed": 7, "aspect_ratio": "1:1"}, device_id="dev_histf",
        )
        t.status = "failed"
        t.message = "boom"
        t.step, t.total_steps = 3, 10
        preview, info = on_select_history_item(t.task_id, "dev_histf")
        assert preview is None
        assert "進行到 3/10 步" in info
        assert "<dt>隨機種子</dt><dd>7</dd>" in info
        assert "<dt>長寬比</dt><dd>1:1</dd>" in info

    def test_gallery_panel_is_html_component(self):
        import gradio as gr
        from components.history_gallery import HistoryGalleryComponent
        with gr.Blocks():
            comp = HistoryGalleryComponent(module="minimax").render()
        assert isinstance(comp.task_info, gr.HTML)
