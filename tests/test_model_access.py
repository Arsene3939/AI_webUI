"""
Tests for admin-only model selection (Spec 2026-11-02):
folder scanning (list_comfy_models), enforcement gate (resolve_model_names),
and the admin model-select UI markers in the shared params card.
"""
import os
import gradio as gr
import pytest

import config
from config import (
    list_comfy_models,
    resolve_model_names,
    DEFAULT_UNET,
    DEFAULT_CLIP,
    DEFAULT_VIDEO_VAE,
    DEFAULT_AUDIO_VAE,
)
from components.video_params import VideoParamsComponent


@pytest.fixture()
def fake_models_root(tmp_path, monkeypatch):
    """Fake F:/Comfy_models tree mirroring extra_model_paths.yaml layout."""
    root = tmp_path / "models"

    def mk(rel):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")

    mk("diffusion_models/minimax_unet.safetensors")
    mk("diffusion_models/sub/seedvr2.safetensors")     # subfolder -> relative-name format
    mk("unet/minimax_unet.safetensors")                # duplicate across roots
    mk("unet/old_weights.pt")
    mk("text_encoders/qwen3vl.safetensors")
    mk("clip/legacy_clip.safetensors")
    mk("vae/video_vae.safetensors")
    mk("vae/not_a_model.txt")                          # must be filtered out
    monkeypatch.setattr(config, "COMFY_MODELS_DIR", str(root))
    return root


class TestModelScanning:
    def test_multi_root_scan_with_subfolders_and_dedupe(self, fake_models_root):
        models = list_comfy_models("unet")
        assert "minimax_unet.safetensors" in models
        assert "sub/seedvr2.safetensors" in models      # ComfyUI relative format
        assert "old_weights.pt" in models
        assert models.count("minimax_unet.safetensors") == 1  # deduped across roots
        assert models == sorted(models)

    def test_preferred_model_sorted_first(self, fake_models_root):
        models = list_comfy_models("unet", preferred="sub/seedvr2.safetensors")
        assert models[0] == "sub/seedvr2.safetensors"

    def test_clip_and_vae_roots(self, fake_models_root):
        clips = list_comfy_models("clip")
        assert "qwen3vl.safetensors" in clips and "legacy_clip.safetensors" in clips
        vaes = list_comfy_models("vae")
        assert vaes == ["video_vae.safetensors"]  # .txt filtered

    def test_missing_folder_returns_empty(self, monkeypatch):
        monkeypatch.setattr(config, "COMFY_MODELS_DIR", r"Z:\does\not\exist")
        assert list_comfy_models("unet") == []


class TestModelAccessEnforcement:
    def test_non_admin_always_gets_defaults(self, fake_models_root):
        # even valid filenames are ignored for non-admins -> hardcoded defaults
        got = resolve_model_names("sub/seedvr2.safetensors", "qwen3vl.safetensors",
                                  "video_vae.safetensors", "video_vae.safetensors",
                                  is_admin=False)
        assert got == {"unet": DEFAULT_UNET, "clip": DEFAULT_CLIP,
                       "video_vae": DEFAULT_VIDEO_VAE, "audio_vae": DEFAULT_AUDIO_VAE}

    def test_admin_valid_choice_passes_through(self, fake_models_root):
        got = resolve_model_names("sub/seedvr2.safetensors", "qwen3vl.safetensors",
                                  "video_vae.safetensors", "video_vae.safetensors",
                                  is_admin=True)
        assert got == {"unet": "sub/seedvr2.safetensors", "clip": "qwen3vl.safetensors",
                       "video_vae": "video_vae.safetensors", "audio_vae": "video_vae.safetensors"}

    def test_admin_invalid_or_injected_value_rejected(self, fake_models_root):
        got = resolve_model_names("../../etc/passwd", "not_scanned.safetensors",
                                  None, "", is_admin=True)
        assert got == {"unet": DEFAULT_UNET, "clip": DEFAULT_CLIP,
                       "video_vae": DEFAULT_VIDEO_VAE, "audio_vae": DEFAULT_AUDIO_VAE}

    def test_real_comfy_models_dir_finds_current_defaults(self):
        """On machines where the real model root exists, it must contain the pinned defaults."""
        if not os.path.isdir(config.COMFY_MODELS_DIR):
            pytest.skip(f"Local ComfyUI models directory not present: {config.COMFY_MODELS_DIR}")
        assert DEFAULT_UNET in list_comfy_models("unet", preferred=DEFAULT_UNET)
        assert DEFAULT_CLIP in list_comfy_models("clip", preferred=DEFAULT_CLIP)
        assert DEFAULT_VIDEO_VAE in list_comfy_models("vae", preferred=DEFAULT_VIDEO_VAE)
        assert DEFAULT_AUDIO_VAE in list_comfy_models("vae", preferred=DEFAULT_AUDIO_VAE)


class TestModelSelectorUI:
    def test_params_card_model_widgets_present_and_hidden_at_build(self, fake_models_root):
        with gr.Blocks():
            card = VideoParamsComponent(include_model_selectors=True)
            card.render()
            assert card.model_row is not None
            assert card.model_row.visible is False  # load-time super-user check decides
            for attr, kind in (("model_unet", "unet"), ("model_clip", "clip"),
                               ("model_video_vae", "vae"), ("model_audio_vae", "vae")):
                dd = getattr(card, attr)
                assert isinstance(dd, gr.Dropdown)
                assert kind and dd.value  # build-time default value set
                assert len(dd.choices) >= 1

    def test_default_card_has_no_model_widgets(self):
        with gr.Blocks():
            card = VideoParamsComponent()  # upscaler/strata-style: no selectors
            card.render()
            assert card.model_row is None
            assert card.model_unet is None


class TestGenerateEventWiring:
    """Spec 2026-11-23 第六輪回歸：生成事件 inputs 與 handler 位置參數必須一一對齊。
    曾因 handler 在 device_id 後夾著死參數 custom_w/custom_h，四個管理員模型下拉整體錯位
    （UNet→custom_w … 影片VAE→unet_name），resolve_model_names 靜默退回預設，管理員怎麼選都沒用。"""

    TABS = [
        ("views.minimax.tabs.t2v_tab", "T2VTab", "handle_t2v_generate"),
        ("views.minimax.tabs.i2v_tab", "I2VTab", "handle_i2v_generate"),
        ("views.minimax.tabs.r2v_tab", "R2VTab", "handle_r2v_generate"),
    ]

    @pytest.mark.parametrize("mod_name,cls_name,api_name", TABS)
    def test_model_dropdowns_bind_to_model_params(self, mod_name, cls_name, api_name):
        import importlib
        import inspect
        from core.session_context import SessionContext
        mod = importlib.import_module(mod_name)
        with gr.Blocks() as demo:
            ctx = SessionContext().render()
            tab = getattr(mod, cls_name)().render()
            tab.register_events(ctx.session_task_state, ctx.device_id_state)
        fn = next(f for f in demo.fns.values() if f.api_name == api_name)
        card = tab.params_card
        # 事件的最後四個 input 就是四個模型下拉（順序固定）
        assert fn.inputs[-4:] == [card.model_unet, card.model_clip, card.model_video_vae, card.model_audio_vae]
        # 以 handler 真實簽名綁定：每個 input 的位置對到的參數名
        bound = inspect.signature(getattr(mod, api_name)).bind(*range(len(fn.inputs))).arguments
        by_pos = {v: k for k, v in bound.items()}
        n = len(fn.inputs)
        assert [by_pos[n - 4], by_pos[n - 3], by_pos[n - 2], by_pos[n - 1]] == \
            ["unet_name", "clip_name", "video_vae", "audio_vae"]
        assert by_pos[n - 5] == "device_id"

    def _run_t2v(self, monkeypatch, fake_models_root, is_admin):
        import views.minimax.tabs.t2v_tab as t2v
        from core.admin_manager import AdminManager
        from task_manager import task_manager
        monkeypatch.setattr(AdminManager, "is_super_user", lambda request=None, device_id=None: is_admin)
        monkeypatch.setattr(t2v, "get_server_status", lambda: config.SERVER_STATUS_OK)  # 不受真實維護旗標影響
        captured = {}

        def fake_build(**kw):
            captured["build"] = kw
            return {"graph": True}

        def fake_start(task, graph):
            captured["task"] = task
            task.status = "completed"

        monkeypatch.setattr(t2v, "build_t2v_workflow", fake_build)
        monkeypatch.setattr(task_manager, "start_background_task", fake_start)
        # 與生成事件同樣以「位置參數」呼叫（重現錯位 bug 的呼叫方式）
        list(t2v.handle_t2v_generate(
            "a prompt", "16:9 (橫向風景)", "5 (1.0 MP - 標準推薦)", 2.0, 1, 20, 1.0,
            "res_multistep", "simple", None, "dev_wiring",
            "sub/seedvr2.safetensors", "legacy_clip.safetensors",
            "video_vae.safetensors", "video_vae.safetensors",
        ))
        return captured

    def test_admin_choice_reaches_workflow_and_history(self, monkeypatch, fake_models_root):
        cap = self._run_t2v(monkeypatch, fake_models_root, is_admin=True)
        b = cap["build"]
        assert b["unet_name"] == "sub/seedvr2.safetensors"
        assert b["clip_name"] == "legacy_clip.safetensors"
        assert b["video_vae_name"] == "video_vae.safetensors"
        assert b["audio_vae_name"] == "video_vae.safetensors"
        p = cap["task"].params
        assert (p["unet"], p["clip"]) == ("sub/seedvr2.safetensors", "legacy_clip.safetensors")

    def test_non_admin_choice_still_falls_back(self, monkeypatch, fake_models_root):
        cap = self._run_t2v(monkeypatch, fake_models_root, is_admin=False)
        b = cap["build"]
        assert (b["unet_name"], b["clip_name"]) == (DEFAULT_UNET, DEFAULT_CLIP)
        assert (b["video_vae_name"], b["audio_vae_name"]) == (DEFAULT_VIDEO_VAE, DEFAULT_AUDIO_VAE)
