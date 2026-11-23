"""
/comfy_mss 頁測試（Spec 2026-11-21 第二輪）：提交 handler 各條路徑（維護中／沒音訊／
沒勾模型／後端離線／模型在送出前被移走）、單模型伴奏軌選擇與集成模式的 graph／任務參數
（雙 Save Audio＋ensemble 權重為字串）、勾選聯動（單模型→伴奏軌下拉；純人聲模型隱藏；
多模型→集成演算法＋權重滑桿＋超過 3 個的提示）、混音播放器 HTML、UI 建置結構。
全部 mock，不打真的 ComfyUI。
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
    COMFY_MSS_MSG_UPLOADING,
    COMFY_MSS_WEIGHTS_EXTRA_INFO,
    COMFY_MSS_WEIGHT_LABEL_TEMPLATE,
    COMFY_MSS_PLAYER_WAITING,
    COMFY_MSS_PLAYER_IDLE,
    COMFY_MSS_PLAYER_NO_INST,
)

M1 = {"name": "becruily_deux", "kind": "catalog", "model_type": "mel_band_roformer",
      "stems": ["Vocals", "Instrumental"]}
# 真實掃描出來的那筆（config 對上 pymss 條目後 name 已是 comfy-mss 顯示名）
M1_DISP = {"name": "[vocal/vocal_instrumental_dual] becruily_deux.ckpt", "kind": "catalog",
           "model_type": "mel_band_roformer", "stems": ["Vocals", "Instrumental"]}
M2 = {"name": "bs_polarformer", "kind": "custom", "model_type": "bs_roformer",
      "stems": ["vocals", "other"]}
M_VOCONLY = {"name": "hyperacev2", "kind": "catalog", "model_type": "bs_roformer",
             "stems": ["vocals"]}
OUT_OPTS = {"format": "wav", "sample_rate": "44100", "wav_bit_depth": "FLOAT",
            "flac_bit_depth": "PCM_24", "mp3_bit_rate": "320k"}
PARAMS = {"batch_size": 1, "overlap_size": "Default", "chunk_size": "Default",
          "normalize": False, "enable_tta": False, "standardize": False}

GEN_ARGS = dict(
    inst_choice=None,
    ensemble_type="avg_wave",
    weights=[1.0, 1.0, 1.0],
    output_opts=dict(OUT_OPTS),
    params=dict(PARAMS),
    device_id="dev_msstest",
)


def _models(*infos):
    """每呼一次回一份新副本（handler 會拷貝 info，不能共用同一份）。"""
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
        # 模擬雙軌完成（comfy_progress 會填 output_paths，video_path＝第 0 軌）
        task.output_paths = ["F:/outputs/mss_vocal.wav", "F:/outputs/mss_inst.wav"]
        task.video_path = task.output_paths[0]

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

    def test_single_model_dual_save_with_inst_choice(self, monkeypatch, dummy_audio_file):
        vw = _wire(monkeypatch, scan=_models(M1))
        captured = _capture_start(monkeypatch)
        args = dict(GEN_ARGS, inst_choice="Instrumental")
        out = list(vw.handle_mss_generate(dummy_audio_file, ["becruily_deux"], **args))
        task = captured["task"]
        assert task.task_type == "MSS" and task.module == "comfy_mss"
        g = captured["graph"]
        assert g["1"]["inputs"]["audio"] == "input/uploaded_song.wav"  # 上傳檔名送進去
        assert g["95"]["inputs"]["audio"] == ["10", 0] and g["95"]["inputs"]["filename"] == "mss_vocal"
        assert g["96"]["inputs"]["audio"] == ["10", 2] and g["96"]["inputs"]["filename"] == "mss_inst"
        assert "90" not in g and "91" not in g
        assert task.params["inst_stem"] == "Instrumental"
        # 完成後最後一呼：播放器 HTML（雙軌 data-* URL）＋已顯示任務 id
        player = out[-1][1]
        assert "data-mss-player" in player
        assert "mss_vocal.wav" in player and "mss_inst.wav" in player
        assert out[-1][2] == task.task_id and out[-1][3] == task.task_id

    def test_single_model_default_inst_auto(self, monkeypatch, dummy_audio_file):
        vw = _wire(monkeypatch, scan=_models(M1))
        captured = _capture_start(monkeypatch)
        list(vw.handle_mss_generate(dummy_audio_file, ["becruily_deux"], **GEN_ARGS))
        g = captured["graph"]
        assert g["95"]["inputs"]["filename"] == "mss_vocal"
        assert g["96"]["inputs"]["audio"] == ["10", 2]  # 自動挑 Instrumental

    def test_single_model_vocal_only_omits_inst(self, monkeypatch, dummy_audio_file):
        vw = _wire(monkeypatch, scan=_models(M_VOCONLY))
        captured = _capture_start(monkeypatch)
        list(vw.handle_mss_generate(dummy_audio_file, ["hyperacev2"], **GEN_ARGS))
        assert "96" not in captured["graph"]
        assert captured["task"].params["inst_stem"] == ""

    def test_ensemble_mode_dual_ensemble_string_weights(self, monkeypatch, dummy_audio_file):
        vw = _wire(monkeypatch, scan=_models(M1, M2))
        captured = _capture_start(monkeypatch)
        args = dict(GEN_ARGS, weights=[2.0, 0.5, 1.0], ensemble_type="avg_fft")
        list(vw.handle_mss_generate(dummy_audio_file, ["becruily_deux", "bs_polarformer"], **args))
        task, g = captured["task"], captured["graph"]
        assert "集成" in task.prompt
        ens = g["90"]["inputs"]
        assert ens["input_count"] == "2" and ens["ensemble_type"] == "avg_fft"
        assert ens["audio_1"] == ["10", 0] and ens["audio_2"] == ["11", 0]
        # comfy-mss weight_i 是 STRING（float 會 400）
        assert ens["weight_1"] == "2.0" and ens["weight_2"] == "0.5"
        assert g["11"]["class_type"] == "pymss_custom_mss_separate"
        assert g["95"]["inputs"]["audio"] == ["90", 0] and g["95"]["inputs"]["filename"] == "mss_vocal"
        assert g["91"]["inputs"]["audio_1"] == ["10", 2] and g["91"]["inputs"]["audio_2"] == ["11", 2]
        assert g["96"]["inputs"]["audio"] == ["91", 0] and g["96"]["inputs"]["filename"] == "mss_inst"
        assert task.params["ensemble"] is True and task.params["ensemble_type"] == "avg_fft"

    def test_bad_ensemble_type_falls_back(self, monkeypatch, dummy_audio_file):
        vw = _wire(monkeypatch, scan=_models(M1, M2))
        captured = _capture_start(monkeypatch)
        args = dict(GEN_ARGS, ensemble_type="../evil")
        list(vw.handle_mss_generate(dummy_audio_file, ["becruily_deux", "bs_polarformer"], **args))
        assert captured["graph"]["90"]["inputs"]["ensemble_type"] == "avg_wave"

    def test_custom_model_gets_model_type_passed(self, monkeypatch, dummy_audio_file):
        vw = _wire(monkeypatch, scan=_models(M2))
        captured = _capture_start(monkeypatch)
        list(vw.handle_mss_generate(dummy_audio_file, ["bs_polarformer"], **GEN_ARGS))
        sep = captured["graph"]["10"]
        assert sep["class_type"] == "pymss_custom_mss_separate"
        assert sep["inputs"]["model_type"] == "bs_roformer"


class TestMssPlayerHtml:
    def test_file_url_uses_page_file_route(self, monkeypatch):
        vw = _wire(monkeypatch)
        url = vw._mss_file_url("F:/outputs/a b.wav")
        assert url.startswith("/comfy_mss/gradio_api/file=")
        assert "a%20b" in url

    def test_dual_track_player_markup(self, monkeypatch):
        vw = _wire(monkeypatch)
        from task_manager import Task
        t = Task(task_id="t_mss1", task_type="MSS", prompt="x", params={})
        t.output_paths = ["F:/outputs/mss_vocal.wav", "F:/outputs/mss_inst.wav"]
        html = vw.build_mss_player_html(t)
        assert "data-mss-player" in html
        assert 'class="mss-mix"' in html and 'value="50"' in html  # 正中間＝原曲
        assert 'class="mss-seek"' in html and 'class="mss-play"' in html

    def test_single_track_fallback(self, monkeypatch):
        vw = _wire(monkeypatch)
        from task_manager import Task
        t = Task(task_id="t_mss1", task_type="MSS", prompt="x", params={})
        t.video_path = "F:/outputs/mss_vocal.wav"
        html = vw.build_mss_player_html(t)
        assert "data-mss-player" not in html
        assert COMFY_MSS_PLAYER_NO_INST in html
        assert "<audio" in html

    def test_completed_yields_player_waiting_while_running(self, monkeypatch, dummy_audio_file):
        vw = _wire(monkeypatch, scan=_models(M1))
        captured = {}

        def fake_start(task, prompt_graph):
            captured["task"] = task  # 保持 queued：第一呼应是等待文字

        monkeypatch.setattr(task_manager, "start_background_task", fake_start)

        def fake_sleep(_s):
            # 第二呼後輪詢 sleep 時才轉 completed：模擬背景 monitor 的時序
            fake_sleep.n += 1
            if fake_sleep.n == 1:
                captured["task"].status = "completed"
                captured["task"].output_paths = ["F:/outputs/mss_vocal.wav"]
                captured["task"].video_path = "F:/outputs/mss_vocal.wav"

        fake_sleep.n = 0
        monkeypatch.setattr(vw.time, "sleep", fake_sleep)

        gen = vw.handle_mss_generate(dummy_audio_file, ["becruily_deux"], **GEN_ARGS)
        first = next(gen)
        assert COMFY_MSS_MSG_UPLOADING in first[0]
        # 輪詢第一呼：任務還 queued → 播放器欄位是等待文字、shown 清空
        second = next(gen)
        assert second[1] == COMFY_MSS_PLAYER_WAITING and second[2] is None
        # sleep 期間轉完成 → 下一呼出現播放器（只有一軌＝純人聲退回 <audio>）
        last = next(gen)
        assert "<audio" in last[1] and COMFY_MSS_PLAYER_NO_INST in last[1]
        assert last[2] == captured["task"].task_id


class TestChoiceLabels:
    """選項 label＝易讀原名＋[分類]後置＋（音軌）；送後端的 value 仍是顯示名。"""

    def test_catalog_display_name_reordered_readable(self):
        import views.comfy_mss.view as vw
        assert vw._choice_label(M1_DISP) == \
            "becruily_deux.ckpt [vocal/vocal_instrumental_dual]（Vocals/Instrumental）"

    def test_custom_marked_with_bracket(self):
        import views.comfy_mss.view as vw
        assert vw._choice_label(M2) == "bs_polarformer [custom]（vocals/other）"

    def test_bare_name_passthrough(self):
        import views.comfy_mss.view as vw
        assert vw._choice_label(M1) == "becruily_deux（Vocals/Instrumental）"

    def test_default_checked_is_deux(self):
        import views.comfy_mss.view as vw
        assert vw._default_checked([M1_DISP, M2]) == ["[vocal/vocal_instrumental_dual] becruily_deux.ckpt"]
        assert vw._default_checked([M2]) == []  # Deux 不在 → 不預選


class TestSelectionLinkage:
    def _view(self, monkeypatch):
        vw = _wire(monkeypatch, scan=_models(M1, M2))
        from core.session_context import SessionContext
        with gr.Blocks():
            ctx = SessionContext().render()
            view = vw.MssSeparationView()
            view.render(ctx)
        return view

    def test_single_model_shows_inst_dropdown_only(self, monkeypatch):
        view = self._view(monkeypatch)
        stem, ens, row, note = view._selection_updates(["becruily_deux"])[:4]
        assert stem["visible"] is True
        assert stem["choices"] == ["Instrumental"]  # 人聲軌固定輸出，只挑伴奏
        assert stem["value"] == "Instrumental"
        assert ens["visible"] is False and row["visible"] is False

    def test_vocal_only_model_hides_inst_dropdown(self, monkeypatch):
        vw = _wire(monkeypatch, scan=_models(M_VOCONLY))
        from core.session_context import SessionContext
        with gr.Blocks():
            ctx = SessionContext().render()
            view = vw.MssSeparationView()
            view.render(ctx)
        stem = view._selection_updates(["hyperacev2"])[0]
        assert stem["visible"] is False and stem["choices"] == []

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
            assert view.model_group.value == ["becruily_deux"]  # 預設勾 mel-band-roformer Deux
            assert view.output_format.value == "mp3"            # 預設輸出格式 MP3（Spec 2026-11-22）
            assert view.stem_select.visible is False
            assert view.ensemble_type.visible is False
            assert view.weights_row.visible is False
            assert len(view.weight_sliders) == vw.N_WEIGHT_SLIDERS
            # 輸出區＝混音播放器（gr.HTML）＋已顯示任務防重建 State
            assert view.output_player is not None and isinstance(view.output_player, gr.HTML)
            assert isinstance(view.shown_player, gr.State)
            assert view.output_player.value == COMFY_MSS_PLAYER_IDLE
            # 紀錄簿：音訊預覽
            assert view.history_gallery.video_preview is not None
            assert isinstance(view.history_gallery.video_preview, gr.Audio)
            assert view.admin_tab.scan_btn is not None

    def test_page_wrapper_is_registered(self):
        from webapp import pages_comfy_mss
        assert pages_comfy_mss.PAGE.module_key == "comfy_mss"
        assert pages_comfy_mss.PAGE.comfy_mss_view is not None
        assert "音訊分離" in pages_comfy_mss.PAGE.blocks.title
