"""
/comfy_mss 頁測試（Spec 2026-11-21）：提交 handler 各條路徑（維護中／沒音訊／
沒勾模型／後端離線／模型在送出前被移走）、單模型選軌與集成模式的 graph／任務參數、
勾選聯動（單模型→音軌下拉；多模型→集成演算法＋權重滑桿＋超過 3 個的提示）、
UI 建置結構。全部 mock，不打真的 ComfyUI。
"""
import gradio as gr

import config
from task_manager import task_manager
from ui_text import (
    COMFY_MSS_MSG_SERVER_UPDATING,
    COMFY_MSS_MSG_NO_AUDIO,
    COMFY_MSS_MSG_NO_MODEL,
    COMFY_MSS_MSG_SERVER_OFFLINE,
    COMFY_MSS_MSG_MODEL_MISSING,
    COMFY_MSS_WEIGHTS_EXTRA_INFO,
    COMFY_MSS_WEIGHT_LABEL_TEMPLATE,
)

M1 = {"name": "becruily_deux", "kind": "catalog", "model_type": "mel_band_roformer",
      "stems": ["Vocals", "Instrumental"]}
M2 = {"name": "bs_polarformer", "kind": "custom", "model_type": "bs_roformer",
      "stems": ["vocals", "other"]}
OUT_OPTS = {"format": "wav", "sample_rate": "44100", "wav_bit_depth": "FLOAT",
            "flac_bit_depth": "PCM_24", "mp3_bit_rate": "320k"}
PARAMS = {"batch_size": 1, "overlap_size": "Default", "chunk_size": "Default",
          "normalize": False, "enable_tta": False, "standardize": False}

GEN_ARGS = dict(
    stem_choice=None,
    ensemble_type="avg_wave",
    weights=[1.0, 1.0, 1.0],
    output_opts=dict(OUT_OPTS),
    params=dict(PARAMS),
    device_id="dev_msstest",
)


def _models(*infos):
    """每呼一次回一份新副本（handler 會往 info 塞 stem_index，不能共用同一份）。"""
    return lambda: [dict(m) for m in infos]


def _wire(monkeypatch, scan=lambda: []):
    import views.comfy_mss.view as vw
    monkeypatch.setattr(vw, "get_server_status", lambda: config.SERVER_STATUS_OK)
    monkeypatch.setattr(vw, "check_server", lambda: (True, ""))
    monkeypatch.setattr(vw, "list_pymss_models", scan)
    monkeypatch.setattr(vw, "upload_media_file", lambda path: "input/uploaded_song.wav")
    return vw


def _capture_start(monkeypatch):
    captured = {}

    def fake_start(task, prompt_graph):
        captured["task"] = task
        captured["graph"] = prompt_graph
        task.status = "completed"
        task.video_path = "F:/outputs/mss_Vocals.wav"

    monkeypatch.setattr(task_manager, "start_background_task", fake_start)
    return captured


class TestMssGenerateHandler:
    def test_updating_status_blocks_submit(self, monkeypatch, dummy_audio_file):
        import views.comfy_mss.view as vw
        monkeypatch.setattr(vw, "get_server_status", lambda: config.SERVER_STATUS_UPDATING)
        out = list(vw.handle_mss_generate(dummy_audio_file, ["becruily_deux"], **GEN_ARGS))
        assert COMFY_MSS_MSG_SERVER_UPDATING in out[-1][0]
        assert task_manager.get_all_tasks() == []

    def test_missing_audio_or_models_rejected(self, monkeypatch, dummy_audio_file):
        vw = _wire(monkeypatch)
        out = list(vw.handle_mss_generate(None, ["becruily_deux"], **GEN_ARGS))
        assert COMFY_MSS_MSG_NO_AUDIO in out[-1][0]
        out2 = list(vw.handle_mss_generate(dummy_audio_file, [], **GEN_ARGS))
        assert COMFY_MSS_MSG_NO_MODEL in out2[-1][0]

    def test_server_offline_reported(self, monkeypatch, dummy_audio_file):
        vw = _wire(monkeypatch)
        monkeypatch.setattr(vw, "check_server", lambda: (False, "refused"))
        out = list(vw.handle_mss_generate(dummy_audio_file, ["becruily_deux"], **GEN_ARGS))
        assert COMFY_MSS_MSG_SERVER_OFFLINE.format("refused") in out[-1][0]

    def test_model_vanished_before_submit_blocks(self, monkeypatch, dummy_audio_file):
        vw = _wire(monkeypatch, scan=_models())  # 送出時已不在 Disk 上
        out = list(vw.handle_mss_generate(dummy_audio_file, ["becruily_deux"], **GEN_ARGS))
        assert COMFY_MSS_MSG_MODEL_MISSING.format("becruily_deux") in out[-1][0]
        assert task_manager.get_all_tasks() == []

    def test_single_model_stem_choice_maps_to_slot(self, monkeypatch, dummy_audio_file):
        vw = _wire(monkeypatch, scan=_models(M1))
        captured = _capture_start(monkeypatch)
        args = dict(GEN_ARGS, stem_choice="Instrumental")
        out = list(vw.handle_mss_generate(dummy_audio_file, ["becruily_deux"], **args))
        task = captured["task"]
        assert task.task_type == "MSS" and task.module == "comfy_mss"
        g = captured["graph"]
        assert g["1"]["inputs"]["audio"] == "input/uploaded_song.wav"  # 上傳檔名送進去
        assert g["95"]["inputs"]["audio"] == ["10", 2]  # Instrumental＝第 1 軌→槽 2
        assert g["95"]["inputs"]["filename"] == "mss_Instrumental"
        assert "90" not in g
        assert out[-1][1] == "F:/outputs/mss_Vocals.wav"

    def test_single_model_defaults_to_vocal_stem(self, monkeypatch, dummy_audio_file):
        vw = _wire(monkeypatch, scan=_models(M1))
        captured = _capture_start(monkeypatch)
        list(vw.handle_mss_generate(dummy_audio_file, ["becruily_deux"], **GEN_ARGS))
        assert captured["graph"]["95"]["inputs"]["filename"] == "mss_Vocals"

    def test_ensemble_mode_two_models_with_weights(self, monkeypatch, dummy_audio_file):
        vw = _wire(monkeypatch, scan=_models(M1, M2))
        captured = _capture_start(monkeypatch)
        args = dict(GEN_ARGS, weights=[2.0, 0.5, 1.0], ensemble_type="avg_fft")
        list(vw.handle_mss_generate(dummy_audio_file, ["becruily_deux", "bs_polarformer"], **args))
        task, g = captured["task"], captured["graph"]
        assert "集成" in task.prompt
        ens = g["90"]["inputs"]
        assert ens["input_count"] == "2" and ens["ensemble_type"] == "avg_fft"
        assert ens["audio_1"] == ["10", 0] and ens["audio_2"] == ["11", 0]
        assert ens["weight_1"] == 2.0 and ens["weight_2"] == 0.5
        assert g["11"]["class_type"] == "pymss_custom_mss_separate"
        assert g["95"]["inputs"]["audio"] == ["90", 0]
        assert g["95"]["inputs"]["filename"] == "mss_ensemble"
        assert task.params["ensemble"] is True and task.params["ensemble_type"] == "avg_fft"

    def test_custom_model_gets_model_type_passed(self, monkeypatch, dummy_audio_file):
        vw = _wire(monkeypatch, scan=_models(M2))
        captured = _capture_start(monkeypatch)
        list(vw.handle_mss_generate(dummy_audio_file, ["bs_polarformer"], **GEN_ARGS))
        sep = captured["graph"]["10"]
        assert sep["class_type"] == "pymss_custom_mss_separate"
        assert sep["inputs"]["model_type"] == "bs_roformer"


class TestSelectionLinkage:
    def _view(self, monkeypatch):
        vw = _wire(monkeypatch, scan=_models(M1, M2))
        from core.session_context import SessionContext
        with gr.Blocks():
            ctx = SessionContext().render()
            view = vw.MssSeparationView()
            view.render(ctx)
        return view

    def test_single_model_shows_stem_dropdown_with_vocal_default(self, monkeypatch):
        view = self._view(monkeypatch)
        stem, ens, row, note = view._selection_updates(["becruily_deux"])[:4]
        assert stem["visible"] is True
        assert stem["choices"] == ["Vocals", "Instrumental"]
        assert stem["value"] == "Vocals"
        assert ens["visible"] is False and row["visible"] is False

    def test_two_models_show_ensemble_weights_renamed(self, monkeypatch):
        view = self._view(monkeypatch)
        updates = view._selection_updates(["becruily_deux", "bs_polarformer"])
        stem, ens, row, note = updates[:4]
        assert stem["visible"] is False
        assert ens["visible"] is True and row["visible"] is True
        assert note["visible"] is False
        assert "becruily_deux" in updates[4]["label"]  # 滑桿照勾選順序改名

    def test_more_than_slider_count_shows_extra_note(self, monkeypatch):
        view = self._view(monkeypatch)
        note = view._selection_updates(["a", "b", "c", "d"])[3]
        assert note["visible"] is True
        assert COMFY_MSS_WEIGHTS_EXTRA_INFO.format(3) == note["value"]

    def test_refresh_keeps_still_available_selection(self, monkeypatch):
        view = self._view(monkeypatch)
        upd = view.refresh_choices_update(["becruily_deux", "gone_model"])
        assert upd["value"] == ["becruily_deux"]  # 被移走的自動從勾選剔除
        assert [c[1] for c in upd["choices"]] == ["becruily_deux", "bs_polarformer"]


class TestComfyMssPageUI:
    def test_view_renders_separate_history_admin_widgets(self, monkeypatch):
        vw = _wire(monkeypatch, scan=_models(M1, M2))
        from core.session_context import SessionContext
        with gr.Blocks():
            ctx = SessionContext().render()
            view = vw.MssSeparationView()
            view.render(ctx)
            view.register_events(ctx)

            assert view.input_audio is not None and isinstance(view.input_audio, gr.Audio)
            assert view.model_group is not None and len(view.model_group.choices) == 2
            assert view.stem_select.visible is False
            assert view.ensemble_type.visible is False
            assert view.weights_row.visible is False
            assert len(view.weight_sliders) == vw.N_WEIGHT_SLIDERS
            assert view.output_audio is not None and isinstance(view.output_audio, gr.Audio)
            # 紀錄簿：音訊預覽
            assert view.history_gallery.video_preview is not None
            assert isinstance(view.history_gallery.video_preview, gr.Audio)
            assert view.admin_tab.scan_btn is not None

    def test_page_wrapper_is_registered(self):
        from webapp import pages_comfy_mss
        assert pages_comfy_mss.PAGE.module_key == "comfy_mss"
        assert pages_comfy_mss.PAGE.comfy_mss_view is not None
        assert "音訊分離" in pages_comfy_mss.PAGE.blocks.title
