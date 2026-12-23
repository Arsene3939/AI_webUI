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
    COMFY_MSS_PLAYER_NO_VOCAL,
    COMFY_MSS_HISTORY_PLAYER_IDLE,
    COMFY_MSS_HISTORY_MISSING,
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


class TestMssDownloadFilenames:
    """下載連結檔名：前綴（[vocal] / [inst] / 特定樂器軌）＋原始檔名主幹＋輸出副檔名。"""

    def test_download_filename_uses_original_stem_and_output_ext(self, monkeypatch):
        vw = _wire(monkeypatch)
        from task_manager import Task
        t = Task(
            task_id="t_dl1",
            task_type="MSS",
            prompt="x",
            params={"source_filename": "夜に駆ける.flac", "inst_stem": "Instrumental"},
        )
        t.output_paths = ["F:/outputs/1766000000_mss_vocal.mp3", "F:/outputs/1766000000_mss_inst.mp3"]
        html = vw.build_mss_player_html(t)
        assert 'download="[vocal] 夜に駆ける.mp3"' in html
        assert 'download="[inst] 夜に駆ける.mp3"' in html

    def test_custom_non_inst_stem_uses_stem_prefix(self, monkeypatch):
        vw = _wire(monkeypatch)
        from task_manager import Task
        t = Task(
            task_id="t_dl2",
            task_type="MSS",
            prompt="x",
            params={"source_filename": "My Song.wav", "inst_stem": "Drums"},
        )
        t.output_paths = ["F:/outputs/mss_vocal.flac", "F:/outputs/mss_inst.flac"]
        html = vw.build_mss_player_html(t)
        assert 'download="[vocal] My Song.flac"' in html
        assert 'download="[drums] My Song.flac"' in html

    def test_single_track_vocal_only_has_prefixed_download(self, monkeypatch):
        vw = _wire(monkeypatch)
        from task_manager import Task
        t = Task(
            task_id="t_dl3",
            task_type="MSS",
            prompt="x",
            params={"source_filename": "solo_track.wav"},
        )
        t.video_path = "F:/outputs/1766000000_mss_vocal.mp3"
        html = vw.build_mss_player_html(t)
        assert 'download="[vocal] solo_track.mp3"' in html

    def test_legacy_task_fallback(self, monkeypatch):
        vw = _wire(monkeypatch)
        from task_manager import Task
        # 舊任務沒有 source_filename 且 audio 已是歸檔內部檔名 → 退回輸出檔 basename
        t_archived = Task(
            task_id="t_old1",
            task_type="MSS",
            prompt="x",
            params={"audio": "F:/outputs/inputs/task_1766000000_ab12cd_audio.wav"},
        )
        t_archived.output_paths = ["F:/outputs/mss_vocal.wav", "F:/outputs/mss_inst.wav"]
        html = vw.build_mss_player_html(t_archived)
        assert 'download="mss_vocal.wav"' in html
        assert 'download="mss_inst.wav"' in html

        # 舊任務 audio 保留原始路徑 → 仍可抽出原檔名
        t_raw = Task(
            task_id="t_old2",
            task_type="MSS",
            prompt="x",
            params={"audio": r"C:\Music\demo_song.wav"},
        )
        t_raw.output_paths = ["F:/outputs/mss_vocal.mp3", "F:/outputs/mss_inst.mp3"]
        html2 = vw.build_mss_player_html(t_raw)
        assert 'download="[vocal] demo_song.mp3"' in html2
        assert 'download="[inst] demo_song.mp3"' in html2

    def test_sanitizes_illegal_chars_and_escapes_html(self, monkeypatch):
        vw = _wire(monkeypatch)
        from task_manager import Task
        t = Task(
            task_id="t_dl4",
            task_type="MSS",
            prompt="x",
            params={"source_filename": 'A&B "Live":<test>.wav'},
        )
        t.output_paths = ["F:/outputs/mss_vocal.mp3", "F:/outputs/mss_inst.mp3"]
        html = vw.build_mss_player_html(t)
        assert 'download="[vocal] A&amp;B _Live_test_.mp3"' in html
        assert 'download="[inst] A&amp;B _Live_test_.mp3"' in html

    def test_generate_preserves_source_filename_and_does_not_archive_it(self, monkeypatch, tmp_path):
        vw = _wire(monkeypatch, scan=_models(M1))
        captured = _capture_start(monkeypatch)
        song = tmp_path / "my_favorite_song.wav"
        song.write_bytes(b"RIFF$\x00\x00\x00WAVEfmt ")
        # 即使 CWD 剛好存在同名檔，create_task 也不應把 source_filename 改寫成歸檔路徑
        monkeypatch.chdir(tmp_path)
        out = list(vw.handle_mss_generate(str(song), ["becruily_deux"], **GEN_ARGS))
        assert captured["task"].params["source_filename"] == "my_favorite_song.wav"
        player = out[-1][1]
        assert 'download="[vocal] my_favorite_song.wav"' in player
        assert 'download="[inst] my_favorite_song.wav"' in player

    def test_edge_cases_multi_dot_no_ext_empty_traversal_and_generic_inst(self, monkeypatch):
        vw = _wire(monkeypatch)
        from task_manager import Task
        # 多副檔名
        t1 = Task(task_id="t_e1", task_type="MSS", prompt="x",
                  params={"source_filename": "track.v2.flac", "inst_stem": "accompaniment"})
        assert vw._mss_download_filename(t1, "F:/outputs/mss_vocal.mp3", "vocal") == "[vocal] track.v2.mp3"
        assert vw._mss_download_filename(t1, "F:/outputs/mss_inst.mp3", "inst") == "[inst] track.v2.mp3"
        # 無副檔名 + 泛用伴奏名
        t2 = Task(task_id="t_e2", task_type="MSS", prompt="x",
                  params={"source_filename": "my_song", "inst_stem": "伴奏"})
        assert vw._mss_download_filename(t2, "F:/outputs/mss_vocal.mp3", "vocal") == "[vocal] my_song.mp3"
        assert vw._mss_download_filename(t2, "F:/outputs/mss_inst.mp3", "inst") == "[inst] my_song.mp3"
        # 清洗後為空（純點號／空白）→ 退回輸出檔 basename
        for blank_name in ("...", " . . .wav"):
            t3 = Task(task_id="t_e3", task_type="MSS", prompt="x",
                      params={"source_filename": blank_name})
            assert vw._mss_download_filename(t3, "F:/outputs/mss_vocal.mp3", "vocal") == "mss_vocal.mp3"
        # 含路徑遍歷字元 → 剝除路徑只留檔名
        t4 = Task(task_id="t_e4", task_type="MSS", prompt="x",
                  params={"source_filename": "../../song.wav", "inst_stem": "no_vocals"})
        assert vw._mss_download_filename(t4, "F:/outputs/mss_vocal.mp3", "vocal") == "[vocal] song.mp3"
        assert vw._mss_download_filename(t4, "F:/outputs/mss_inst.mp3", "inst") == "[inst] song.mp3"

    def test_history_downloads_html_for_completed_and_non_completed(self, monkeypatch, tmp_path):
        vw = _wire(monkeypatch)
        vocal_f = tmp_path / "1766000000_mss_vocal.mp3"
        inst_f = tmp_path / "1766000000_mss_inst.mp3"
        vocal_f.write_bytes(b"ID3")
        inst_f.write_bytes(b"ID3")

        t = task_manager.create_task(
            task_type="MSS",
            module="comfy_mss",
            prompt="test",
            params={"source_filename": "History Song.wav", "inst_stem": "Instrumental"},
            device_id="dev_hist",
        )
        t.status = "completed"
        t.output_paths = [str(vocal_f), str(inst_f)]
        t.video_path = str(vocal_f)

        html = vw.build_mss_history_downloads_html(t.task_id, "dev_hist")
        assert 'download="[vocal] History Song.mp3"' in html
        assert 'download="[inst] History Song.mp3"' in html
        # 裝置隔離與未完成任務應回空字串
        assert vw.build_mss_history_downloads_html(t.task_id, "dev_other") == ""
        assert vw.build_mss_history_downloads_html("", "dev_hist") == ""
        t.status = "failed"
        assert vw.build_mss_history_downloads_html(t.task_id, "dev_hist") == ""

    def test_history_downloads_preserves_inst_slot_when_vocal_missing(self, monkeypatch, tmp_path):
        vw = _wire(monkeypatch)
        missing_vocal = tmp_path / "gone_mss_vocal.mp3"
        inst_f = tmp_path / "1766000000_mss_inst.mp3"
        inst_f.write_bytes(b"ID3")

        t = task_manager.create_task(
            task_type="MSS",
            module="comfy_mss",
            prompt="test",
            params={"source_filename": "Only Inst Left.wav", "inst_stem": "Instrumental"},
            device_id="dev_slot",
        )
        t.status = "completed"
        t.output_paths = [str(missing_vocal), str(inst_f)]
        t.video_path = str(missing_vocal)

        html = vw.build_mss_history_downloads_html(t.task_id, "dev_slot")
        assert 'download="[inst] Only Inst Left.mp3"' in html
        assert "[vocal]" not in html
        assert vw.COMFY_MSS_DL_VOCAL not in html
        assert vw.COMFY_MSS_DL_INST in html

    def test_inst_stem_prefix_sanitizes_brackets_and_illegal_chars(self, monkeypatch):
        vw = _wire(monkeypatch)
        from task_manager import Task
        t = Task(task_id="t_stem", task_type="MSS", prompt="x",
                 params={"source_filename": "song.wav", "inst_stem": "[Drums?]"})
        assert vw._mss_download_filename(t, "F:/outputs/mss_inst.mp3", "inst") == "[drums_] song.mp3"

    def test_history_mix_player_wired_to_refresh_select_and_delete(self, monkeypatch):
        vw = _wire(monkeypatch, scan=_models(M1))
        from core.session_context import SessionContext
        with gr.Blocks() as demo:
            ctx = SessionContext().render()
            view = vw.MssSeparationView()
            view.render(ctx)
            view.register_events(ctx)

        assert not hasattr(view, "history_downloads")
        preview_id = view.history_gallery.video_preview._id
        wired = [
            fn for fn in demo.fns.values()
            if preview_id in (getattr(fn, "outputs", []) or [])
            or any(getattr(o, "_id", None) == preview_id for o in (getattr(fn, "outputs", []) or []))
        ]
        # refresh_btn / dropdown / delete_btn 各更新一次 history_gallery.video_preview（不再有重複下載區塊）
        assert len(wired) == 3

    def test_history_mix_player_dual_single_missing_and_lifecycle(self, monkeypatch, tmp_path):
        from components.history_gallery import on_select_history_item, on_delete_history_item
        vw = _wire(monkeypatch)
        preview_fn = lambda task: vw.build_mss_player_html(task, check_exists=True)

        vocal_a = tmp_path / "song_a_vocal.mp3"
        inst_a = tmp_path / "song_a_inst.mp3"
        vocal_b = tmp_path / "song_b_vocal.mp3"
        inst_c = tmp_path / "song_c_inst.mp3"
        for f in (vocal_a, inst_a, vocal_b, inst_c):
            f.write_bytes(b"ID3")

        def _mk(tid, paths, status="completed", dev="dev_mix_hist"):
            t = task_manager.create_task(
                task_type="MSS",
                module="comfy_mss",
                prompt=f"prompt {tid}",
                params={"source_filename": f"{tid}.wav", "inst_stem": "Instrumental"},
                device_id=dev,
            )
            t.status = status
            t.output_paths = paths
            t.video_path = paths[0] if paths else None
            return t

        t_dual = _mk("dual", [str(vocal_a), str(inst_a)])
        t_vocal_only = _mk("vocal_only", [str(vocal_b)])
        t_inst_only = _mk("inst_only", [str(tmp_path / "gone_vocal.mp3"), str(inst_c)])
        t_missing = _mk("missing", [str(tmp_path / "gone1.mp3"), str(tmp_path / "gone2.mp3")])
        t_failed = _mk("failed", [], status="failed")

        # 雙軌：回傳混音播放器 + 單組雙軌下載連結
        html_dual, info_dual = on_select_history_item(
            t_dual.task_id, "dev_mix_hist",
            missing_msg=COMFY_MSS_HISTORY_MISSING,
            preview_html_fn=preview_fn,
            preview_empty_html=COMFY_MSS_HISTORY_PLAYER_IDLE,
        )
        assert "data-mss-player" in html_dual
        assert 'class="mss-mix"' in html_dual
        assert html_dual.count('class="mss-dl"') == 1
        assert 'download="[vocal] dual.mp3"' in html_dual
        assert 'download="[inst] dual.mp3"' in html_dual
        assert "dual" in info_dual

        # 單軌（僅人聲）：退回 <audio> + 人聲下載 + 無伴奏提示
        html_v, _ = on_select_history_item(
            t_vocal_only.task_id, "dev_mix_hist",
            missing_msg=COMFY_MSS_HISTORY_MISSING,
            preview_html_fn=preview_fn,
            preview_empty_html=COMFY_MSS_HISTORY_PLAYER_IDLE,
        )
        assert "data-mss-player" not in html_v
        assert "<audio" in html_v
        assert COMFY_MSS_PLAYER_NO_INST in html_v
        assert 'download="[vocal] vocal_only.mp3"' in html_v
        assert "[inst]" not in html_v

        # 單軌（人聲遺失、僅存伴奏）：退回 <audio> + 保留 slot 1 的 [inst] 下載 + 無人聲提示
        html_i, _ = on_select_history_item(
            t_inst_only.task_id, "dev_mix_hist",
            missing_msg=COMFY_MSS_HISTORY_MISSING,
            preview_html_fn=preview_fn,
            preview_empty_html=COMFY_MSS_HISTORY_PLAYER_IDLE,
        )
        assert "data-mss-player" not in html_i
        assert "<audio" in html_i
        assert COMFY_MSS_PLAYER_NO_VOCAL in html_i
        assert 'download="[inst] inst_only.mp3"' in html_i
        assert f"/api/comfy_mss/download/{t_inst_only.task_id}/1" in html_i
        assert "[vocal]" not in html_i

        # 兩軌皆缺檔：回到空白提示 + 缺檔訊息
        html_m, info_m = on_select_history_item(
            t_missing.task_id, "dev_mix_hist",
            missing_msg=COMFY_MSS_HISTORY_MISSING,
            preview_html_fn=preview_fn,
            preview_empty_html=COMFY_MSS_HISTORY_PLAYER_IDLE,
        )
        assert html_m == COMFY_MSS_HISTORY_PLAYER_IDLE
        assert info_m == COMFY_MSS_HISTORY_MISSING

        # 未選取任務／失敗任務：不殘留舊播放器 HTML
        html_empty, _ = on_select_history_item(
            "", "dev_mix_hist",
            missing_msg=COMFY_MSS_HISTORY_MISSING,
            preview_html_fn=preview_fn,
            preview_empty_html=COMFY_MSS_HISTORY_PLAYER_IDLE,
        )
        assert html_empty == COMFY_MSS_HISTORY_PLAYER_IDLE

        html_fail, _ = on_select_history_item(
            t_failed.task_id, "dev_mix_hist",
            missing_msg=COMFY_MSS_HISTORY_MISSING,
            preview_html_fn=preview_fn,
            preview_empty_html=COMFY_MSS_HISTORY_PLAYER_IDLE,
        )
        assert html_fail == COMFY_MSS_HISTORY_PLAYER_IDLE

        # 刪除後自動切回下一筆任務並更新播放器 HTML（不會殘留已刪除任務）
        upd, next_html, _ = on_delete_history_item(
            t_failed.task_id, "dev_mix_hist",
            module="comfy_mss",
            missing_msg=COMFY_MSS_HISTORY_MISSING,
            preview_html_fn=preview_fn,
            preview_empty_html=COMFY_MSS_HISTORY_PLAYER_IDLE,
        )
        assert upd["value"] != t_failed.task_id
        assert next_html is not None

        # 刪除所有任務後回到空白 idle 文案
        for tid in (t_dual.task_id, t_vocal_only.task_id, t_inst_only.task_id, t_missing.task_id):
            upd_last, last_html, _ = on_delete_history_item(
                tid, "dev_mix_hist",
                module="comfy_mss",
                missing_msg=COMFY_MSS_HISTORY_MISSING,
                preview_html_fn=preview_fn,
                preview_empty_html=COMFY_MSS_HISTORY_PLAYER_IDLE,
            )
        assert upd_last["value"] == ""
        assert last_html == COMFY_MSS_HISTORY_PLAYER_IDLE

    def test_history_refresh_select_delete_handlers_sync_player(self, monkeypatch, tmp_path):
        vw = _wire(monkeypatch, scan=_models(M1))
        from core.session_context import SessionContext
        vocal = tmp_path / "sync_vocal.mp3"
        inst = tmp_path / "sync_inst.mp3"
        vocal.write_bytes(b"ID3")
        inst.write_bytes(b"ID3")

        t = task_manager.create_task(
            task_type="MSS",
            module="comfy_mss",
            prompt="sync test",
            params={"source_filename": "sync.wav", "inst_stem": "Instrumental"},
            device_id="dev_sync_hist",
        )
        t.status = "completed"
        t.output_paths = [str(vocal), str(inst)]
        t.video_path = str(vocal)

        with gr.Blocks() as demo:
            ctx = SessionContext().render()
            view = vw.MssSeparationView()
            view.render(ctx)
            view.register_events(ctx)

        preview_id = view.history_gallery.video_preview._id
        by_name = {
            getattr(fn.fn, "__name__", ""): fn.fn
            for fn in demo.fns.values()
            if preview_id in (getattr(fn, "outputs", []) or [])
            or any(getattr(o, "_id", None) == preview_id for o in (getattr(fn, "outputs", []) or []))
        }
        assert {"handle_refresh", "handle_select", "handle_delete"} <= set(by_name)

        # refresh 選中已完成雙軌任務 → 輸出混音播放器 HTML
        _dd, ref_html, _info = by_name["handle_refresh"]("dev_sync_hist")
        assert "data-mss-player" in ref_html and 'download="[vocal] sync.mp3"' in ref_html

        # select 選中同一任務 → 輸出混音播放器 HTML
        sel_html, _info = by_name["handle_select"](t.task_id, "dev_sync_hist")
        assert "data-mss-player" in sel_html and 'download="[inst] sync.mp3"' in sel_html

        # delete 移除最後一筆 → 回到空白 idle 文案
        dd_after, del_html, _info = by_name["handle_delete"](t.task_id, "dev_sync_hist")
        assert dd_after["value"] == ""
        assert del_html == COMFY_MSS_HISTORY_PLAYER_IDLE

    def test_mss_mix_player_js_multi_instance_guards(self):
        from components.styles import CUSTOM_HEAD_JS
        assert "activePlayers" in CUSTOM_HEAD_JS
        assert "activePlaying" in CUSTOM_HEAD_JS
        assert "attributeFilter" in CUSTOM_HEAD_JS
        assert "removeEventListener" in CUSTOM_HEAD_JS
        assert "isStale" in CUSTOM_HEAD_JS
        assert "activePlaying.pause()" in CUSTOM_HEAD_JS
        assert "function dispose()" in CUSTOM_HEAD_JS
        assert "function syncPlayers()" in CUSTOM_HEAD_JS
        assert "if (isStale()) { dispose(); return; }" in CUSTOM_HEAD_JS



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


class TestModelCategoryFilter:
    """MSS 模型分類篩選：依 primary_category / custom 分組、跨分類保留勾選與重新掃描同步。"""

    M_VOC = {
        "name": "[vocal/vocal_instrumental_dual] becruily_deux.ckpt",
        "kind": "catalog",
        "primary_category": "vocal",
        "secondary_category": "vocal_instrumental_dual",
        "model_type": "mel_band_roformer",
        "stems": ["Vocals", "Instrumental"],
    }
    M_KAR = {
        "name": "[karaoke] bs_roformer_karaoke_frazer_becruily.ckpt",
        "kind": "catalog",
        "primary_category": "karaoke",
        "secondary_category": "",
        "model_type": "bs_roformer",
        "stems": ["Vocals"],
    }
    M_CUST = {
        "name": "karaoke_bs_roformer_anvuew",
        "kind": "custom",
        "primary_category": "custom",
        "secondary_category": "",
        "model_type": "bs_roformer",
        "stems": ["Vocals", "Instrumental"],
    }

    def test_model_category_extraction_and_fallbacks(self):
        import views.comfy_mss.view as vw
        assert vw._model_category(self.M_VOC) == "vocal"
        assert vw._model_category(self.M_KAR) == "karaoke"
        assert vw._model_category(self.M_CUST) == "custom"
        # 未帶 primary_category 時，能從 [分類/子分類] 顯示名與 kind 推斷
        assert vw._model_category(M1_DISP) == "vocal"
        assert vw._model_category(M2) == "custom"
        assert vw._model_category(M1) == "other"

    def test_category_choices_order_counts_and_unknown_category(self):
        import views.comfy_mss.view as vw
        m_unknown = {"name": "[guitar] g1.ckpt", "kind": "catalog", "primary_category": "guitar", "stems": ["guitar"]}
        choices = vw._category_choices([self.M_CUST, self.M_KAR, self.M_VOC, m_unknown])
        keys = [c[1] for c in choices]
        labels = [c[0] for c in choices]
        assert keys == [vw.CATEGORY_ALL, "vocal", "karaoke", "custom", "guitar"]
        assert labels[0].endswith("(4)")
        assert "vocal" in labels[1] and labels[1].endswith("(1)")
        assert "karaoke" in labels[2] and labels[2].endswith("(1)")
        assert "custom" in labels[3] and labels[3].endswith("(1)")
        assert "guitar" in labels[4] and labels[4].endswith("(1)")

    def test_cross_category_selection_persists_and_triggers_ensemble(self, monkeypatch):
        vw = _wire(monkeypatch, scan=_models(self.M_CUST, self.M_KAR, self.M_VOC))
        from core.session_context import SessionContext
        with gr.Blocks():
            ctx = SessionContext().render()
            view = vw.MssSeparationView()
            view.render(ctx)
            view.register_events(ctx)

        # 初始 render：有 3 個分類 → 顯示分類篩選，且「全部」下依分類排序
        assert view.model_category is not None and view.model_category.visible is True
        assert [c[1] for c in view.model_group.choices] == [
            self.M_VOC["name"],
            self.M_KAR["name"],
            self.M_CUST["name"],
        ]
        assert view.selected_models_state.value == [self.M_VOC["name"]]

        # 切換到 karaoke 分類：僅顯示 karaoke 模型，隱藏的 vocal 勾選透過摘要提示
        grp_upd, sum_upd = view._on_category_change("karaoke", [self.M_VOC["name"]])
        assert [c[1] for c in grp_upd["choices"]] == [self.M_KAR["name"]]
        assert grp_upd["value"] == []
        assert sum_upd["visible"] is True
        assert "`becruily_deux.ckpt`" in sum_upd["value"]

        # 在 karaoke 分類下勾選 karaoke 模型 → 與隱藏的 vocal 合併成 2 模型集成模式
        res = view._on_model_group_change([self.M_KAR["name"]], "karaoke", [self.M_VOC["name"]])
        merged, sum_upd2, stem_upd, ens_upd, row_upd = res[:5]
        assert merged == [self.M_VOC["name"], self.M_KAR["name"]]
        assert sum_upd2["visible"] is True
        assert stem_upd["visible"] is False
        assert ens_upd["visible"] is True and row_upd["visible"] is True

        # 取消勾選 karaoke 模型 → 回到單一 vocal 模型
        res2 = view._on_model_group_change([], "karaoke", merged)
        merged2, _sum3, stem_upd2, ens_upd2, row_upd2 = res2[:5]
        assert merged2 == [self.M_VOC["name"]]
        assert stem_upd2["visible"] is True and stem_upd2["value"] == "Instrumental"
        assert ens_upd2["visible"] is False and row_upd2["visible"] is False

    def test_refresh_prunes_vanished_category_and_hides_single_category_filter(self, monkeypatch):
        current_models = [dict(self.M_VOC), dict(self.M_KAR)]
        vw = _wire(monkeypatch, scan=lambda: [dict(m) for m in current_models])
        from core.session_context import SessionContext
        with gr.Blocks():
            ctx = SessionContext().render()
            view = vw.MssSeparationView()
            view.render(ctx)

        assert view.model_category.visible is True

        # 模擬 karaoke 模型被移除，只剩 vocal 一個分類
        current_models[:] = [dict(self.M_VOC)]
        cat_upd, grp_upd, keep_all, sum_upd, stem_upd = view._on_refresh_models(
            "karaoke", [self.M_VOC["name"], self.M_KAR["name"]]
        )[:5]
        assert cat_upd["value"] == vw.CATEGORY_ALL
        assert cat_upd["visible"] is False
        assert keep_all == [self.M_VOC["name"]]
        assert grp_upd["value"] == [self.M_VOC["name"]]
        assert sum_upd["visible"] is False
        assert stem_upd["visible"] is True

    def test_generate_api_signature_preserves_selected_models_param(self, monkeypatch):
        """確認 /handle_mss_generate 維持 20 參數簽章且索引 1 為 selected_models（E2E 相容）。"""
        vw = _wire(monkeypatch, scan=_models(self.M_VOC, self.M_KAR))
        from core.session_context import SessionContext
        with gr.Blocks() as demo:
            ctx = SessionContext().render()
            view = vw.MssSeparationView()
            view.render(ctx)
            view.register_events(ctx)

        params = demo.get_api_info()["named_endpoints"]["/handle_mss_generate"]["parameters"]
        assert len(params) == 21
        assert params[0]["parameter_name"] == "audio_file"
        assert params[1]["parameter_name"] == "selected_models"
        assert params[2]["parameter_name"] == "inst_choice"
        assert params[20]["parameter_name"] == "video_url"
        assert params[20]["parameter_has_default"] is True

    def test_category_and_group_bind_input_not_change_and_scan_once(self, monkeypatch):
        """確認分類與勾選改綁 .input 避免連鎖觸發，且單次異動只掃描一次磁碟。"""
        scan_calls = []

        def counting_scan():
            scan_calls.append(1)
            return [dict(self.M_VOC), dict(self.M_KAR)]

        vw = _wire(monkeypatch, scan=counting_scan)
        from core.session_context import SessionContext
        with gr.Blocks() as demo:
            ctx = SessionContext().render()
            view = vw.MssSeparationView()
            view.render(ctx)
            view.register_events(ctx)

        cat_id = view.model_category._id
        grp_id = view.model_group._id
        cat_triggers = [t[1] for fn in demo.fns.values() for t in fn.targets if t[0] == cat_id]
        grp_triggers = [t[1] for fn in demo.fns.values() for t in fn.targets if t[0] == grp_id]
        assert cat_triggers == ["input"]
        assert grp_triggers == ["input"]

        scan_calls.clear()
        view._on_model_group_change([self.M_KAR["name"]], "karaoke", [self.M_VOC["name"]])
        assert len(scan_calls) == 1
        scan_calls.clear()
        view._on_refresh_models("karaoke", [self.M_VOC["name"]])
        assert len(scan_calls) == 1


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
            # 紀錄簿：混音播放器（gr.HTML，取代單軌 gr.Audio）
            assert view.history_gallery.video_preview is not None
            assert isinstance(view.history_gallery.video_preview, gr.HTML)
            assert view.history_gallery.video_preview.value == COMFY_MSS_HISTORY_PLAYER_IDLE
            assert not hasattr(view, "history_downloads")
            assert view.admin_tab.scan_btn is not None

    def test_page_wrapper_is_registered(self):
        from webapp import pages_comfy_mss
        assert pages_comfy_mss.PAGE.module_key == "comfy_mss"
        assert pages_comfy_mss.PAGE.comfy_mss_view is not None
        assert "音訊分離" in pages_comfy_mss.PAGE.blocks.title

    def test_rename_mss_outputs_moves_files_to_prefixed_names_and_delete_cleans_dir(self, tmp_path, monkeypatch):
        import os
        from pathlib import Path
        from task_manager import Task, manager as tm_mgr_mod
        from task_manager.mss_naming import rename_mss_outputs

        out_root = tmp_path / "outputs"
        out_root.mkdir()
        raw_v = out_root / "1766200000_vocals_00001_.flac"
        raw_i = out_root / "1766200000_inst_00001_.flac"
        raw_v.write_bytes(b"VOCAL_DATA")
        raw_i.write_bytes(b"INST_DATA")

        task = Task(
            "t_rename_01",
            "MSS",
            "分離",
            {"source_filename": "周杰倫 - 晴天.mp3"},
            module=Task.MODULE_COMFY_MSS,
        )
        renamed = rename_mss_outputs(task, [str(raw_v), str(raw_i)], output_dir=str(out_root))
        assert len(renamed) == 2
        assert os.path.basename(renamed[0]) == "[vocal] 周杰倫 - 晴天.flac"
        assert os.path.basename(renamed[1]) == "[inst] 周杰倫 - 晴天.flac"
        assert os.path.dirname(renamed[0]) == str(out_root / "t_rename_01")
        assert Path(renamed[0]).read_bytes() == b"VOCAL_DATA"
        assert Path(renamed[1]).read_bytes() == b"INST_DATA"
        assert not raw_v.exists()
        assert not raw_i.exists()

        # delete_task 應連同空的 task_id 子目錄一起清理
        monkeypatch.setattr(tm_mgr_mod, "OUTPUT_DIR", str(out_root))
        tm = tm_mgr_mod.TaskManager()
        task.output_paths = renamed
        task.video_path = renamed[0]
        task.status = "completed"
        tm._tasks[task.task_id] = task
        assert tm.delete_task(task.task_id, is_admin=True) is True
        assert not (out_root / "t_rename_01").exists()

    def test_download_endpoint_sets_attachment_content_disposition(self, tmp_path, monkeypatch):
        from urllib.parse import unquote
        from fastapi.testclient import TestClient
        import webapp.server as srv_mod
        from task_manager import Task, task_manager as global_tm

        out_root = tmp_path / "outputs"
        out_root.mkdir()
        # 模擬舊任務（硬碟上仍為舊檔名）也能透過專屬端點拿到正確前綴下載檔名
        legacy_v = out_root / "1766200000_vocals_00001_.flac"
        legacy_i = out_root / "1766200000_inst_00001_.flac"
        legacy_v.write_bytes(b"FLAC_V")
        legacy_i.write_bytes(b"FLAC_I")

        task = Task(
            "t_dl_ep_01",
            "MSS",
            "分離",
            {"source_filename": "晴天.wav"},
            module=Task.MODULE_COMFY_MSS,
        )
        task.status = "completed"
        task.output_paths = [str(legacy_v), str(legacy_i)]
        task.video_path = str(legacy_v)

        monkeypatch.setattr(srv_mod, "OUTPUT_DIR", str(out_root))
        monkeypatch.setitem(global_tm._tasks, task.task_id, task)

        app = srv_mod.create_asgi_app()
        client = TestClient(app)

        r0 = client.get(f"/api/comfy_mss/download/{task.task_id}/0")
        assert r0.status_code == 200
        assert r0.content == b"FLAC_V"
        cd0 = unquote(r0.headers.get("content-disposition", ""))
        assert cd0.startswith("attachment;")
        assert "[vocal] 晴天.flac" in cd0

        r1 = client.get(f"/api/comfy_mss/download/{task.task_id}/1")
        assert r1.status_code == 200
        assert r1.content == b"FLAC_I"
        cd1 = unquote(r1.headers.get("content-disposition", ""))
        assert cd1.startswith("attachment;")
        assert "[inst] 晴天.flac" in cd1

        # 越界軌位回 404
        assert client.get(f"/api/comfy_mss/download/{task.task_id}/2").status_code == 404
        assert client.get(f"/api/comfy_mss/download/{task.task_id}/-1").status_code == 404

        # 路徑在 OUTPUT_DIR 外應回 404（防路徑穿越）
        outside = tmp_path / "secret.flac"
        outside.write_bytes(b"SECRET")
        task_escape = Task("t_dl_escape", "MSS", "分離", {"source_filename": "x.wav"}, module=Task.MODULE_COMFY_MSS)
        task_escape.status = "completed"
        task_escape.output_paths = [str(outside)]
        monkeypatch.setitem(global_tm._tasks, task_escape.task_id, task_escape)
        assert client.get(f"/api/comfy_mss/download/{task_escape.task_id}/0").status_code == 404

    def test_custom_head_js_valid_syntax_and_preload_switch_behavior(self):
        """使用 Node.js 驗證 CUSTOM_HEAD_JS 無語法錯誤，並實測預載就緒、播放與原地切歌停播。"""
        import os
        import re as _re
        import shutil
        import subprocess
        import tempfile
        from components.styles import CUSTOM_HEAD_JS

        node_bin = shutil.which("node")
        if not node_bin:
            pytest.skip("node not installed")

        scripts = _re.findall(r"<script>([\s\S]*?)</script>", CUSTOM_HEAD_JS)
        assert scripts, "CUSTOM_HEAD_JS must contain a <script> block"
        for script in scripts:
            with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as f:
                f.write(script)
                js_path = f.name
            try:
                chk = subprocess.run([node_bin, "--check", js_path], capture_output=True, text=True)
                assert chk.returncode == 0, f"JS syntax error: {chk.stderr}"
            finally:
                os.unlink(js_path)

        harness = r"""
const script = process.env.MSS_HEAD_SCRIPT;
const m = script.match(/\(function \(\) \{\s*if \(window\.__mssPlayerBoot\)[\s\S]*?\}\)\(\);/);
if (!m) throw new Error("MSS player IIFE not found");

let observerCb = null;
class FakeClassList {
  constructor(init) { this.set = new Set(init || []); }
  add(c) { this.set.add(c); }
  remove(c) { this.set.delete(c); }
  contains(c) { return this.set.has(c); }
}
class FakeEl {
  constructor(attrs = {}) {
    this.attrs = { ...attrs };
    this.listeners = {};
    this.isConnected = true;
    this.textContent = "";
    this.value = "50";
    this.disabled = true;
    this.classList = new FakeClassList(["mss-player", "mss-loading"]);
    this.children = {};
  }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  setAttribute(k, v) { this.attrs[k] = v; }
  hasAttribute(k) { return k in this.attrs; }
  removeAttribute(k) { delete this.attrs[k]; }
  querySelector(sel) { return this.children[sel] || null; }
  addEventListener(e, fn) { (this.listeners[e] = this.listeners[e] || []).push(fn); }
  removeEventListener(e, fn) { this.listeners[e] = (this.listeners[e] || []).filter(f => f !== fn); }
  dispatch(e) { (this.listeners[e] || []).slice().forEach(fn => fn()); }
}

const playBtn = new FakeEl();
const seek = new FakeEl();
const timeEl = new FakeEl();
const mix = new FakeEl();
const root = new FakeEl({
  "data-mss-player": "",
  "data-vocal-url": "/api/songA_v.flac",
  "data-inst-url": "/api/songA_i.flac",
});
root.children = { ".mss-play": playBtn, ".mss-seek": seek, ".mss-time": timeEl, ".mss-mix": mix };

const startedNodes = [];
const fetchedUrls = [];
const pendingResolvers = [];

global.window = {};
global.document = {
  readyState: "complete",
  body: {},
  querySelectorAll(sel) {
    return sel === "[data-mss-player]" && root.isConnected && root.hasAttribute("data-mss-player") ? [root] : [];
  },
};
global.MutationObserver = class {
  constructor(cb) { observerCb = cb; }
  observe(target, opts) {
    if (!opts.attributes) throw new Error("MutationObserver must observe attributes");
  }
};
global.requestAnimationFrame = () => {};
global.fetch = (url) => {
  fetchedUrls.push(url);
  return new Promise((resolve) => {
    pendingResolvers.push(() => resolve({ ok: true, arrayBuffer: async () => new ArrayBuffer(8) }));
  });
};
global.window.AudioContext = class {
  constructor() { this.state = "suspended"; this.currentTime = 0; this.destination = {}; }
  resume() { this.state = "running"; return Promise.resolve(); }
  createGain() { return { gain: { setTargetAtTime() {} }, connect() {}, disconnect() {} }; }
  decodeAudioData() { return Promise.resolve({ duration: 125 }); }
  createBufferSource() {
    const node = { stopped: false, connect() {}, start() { startedNodes.push(node); }, stop() { node.stopped = true; }, disconnect() {} };
    return node;
  }
};

eval(m[0]);

(async () => {
  // 1. On mount: immediately starts preloading Song A while controls remain disabled
  if (!playBtn.disabled || !root.classList.contains("mss-loading")) {
    throw new Error("Expected player to be disabled/loading before preload completes");
  }
  if (fetchedUrls.length !== 2) throw new Error("Expected immediate preload of 2 tracks, got " + fetchedUrls.length);

  // Resolve Song A preload -> UI becomes ready with formatted duration
  pendingResolvers.splice(0).forEach(fn => fn());
  await new Promise(r => setTimeout(r, 20));
  if (playBtn.disabled || root.classList.contains("mss-loading")) {
    throw new Error("Expected player to become ready/enabled after preload");
  }
  if (!timeEl.textContent.includes("2:05")) throw new Error("Expected duration 2:05, got " + timeEl.textContent);

  // 2. Click play -> awaits resume() Promise and starts Song A from cached buffers (no extra fetch)
  playBtn.dispatch("click");
  await new Promise(r => setTimeout(r, 10));
  if (startedNodes.length !== 2) throw new Error("Expected immediate playback of 2 nodes, got " + startedNodes.length);
  if (fetchedUrls.length !== 2) throw new Error("Expected no redundant fetch on play");

  // 3. In-place Gradio DOM morph to Song B -> immediately stops Song A and enters loading for Song B
  root.setAttribute("data-vocal-url", "/api/songB_v.flac");
  root.setAttribute("data-inst-url", "/api/songB_i.flac");
  observerCb();
  if (!startedNodes[0].stopped || !startedNodes[1].stopped) {
    throw new Error("Song A was not stopped on in-place track switch");
  }
  if (!playBtn.disabled || !root.classList.contains("mss-loading")) {
    throw new Error("Expected loading state while preloading Song B");
  }
  if ((playBtn.listeners["click"] || []).length !== 1) {
    throw new Error("Duplicate click listeners detected");
  }

  // Resolve Song B preload -> ready -> click play plays Song B
  pendingResolvers.splice(0).forEach(fn => fn());
  await new Promise(r => setTimeout(r, 20));
  if (playBtn.disabled) throw new Error("Expected Song B ready after preload");
  playBtn.dispatch("click");
  await new Promise(r => setTimeout(r, 10));
  if (startedNodes.length !== 4) throw new Error("Expected Song B playback nodes, got " + startedNodes.length);
  if (!fetchedUrls.includes("/api/songB_v.flac") || !fetchedUrls.includes("/api/songB_i.flac")) {
    throw new Error("Expected Song B URLs fetched");
  }
})();
"""
        env = dict(os.environ, MSS_HEAD_SCRIPT=scripts[0])
        res = subprocess.run([node_bin, "-e", harness], env=env, capture_output=True, text=True)
        assert res.returncode == 0, f"Node harness failed: {res.stderr}"


class TestMssUrlDownload:
    @staticmethod
    def _status_val(update_obj):
        return update_obj["value"] if isinstance(update_obj, dict) else update_obj

    def test_url_download_updating_blocked(self, monkeypatch):
        import views.comfy_mss.view as vw
        from ui_text import COMFY_MSS_MSG_SERVER_UPDATING

        monkeypatch.setattr(vw, "get_server_status", lambda: config.SERVER_STATUS_UPDATING)
        out = list(vw.handle_mss_url_download("https://example.com/watch?v=1"))
        assert COMFY_MSS_MSG_SERVER_UPDATING in self._status_val(out[-1][1])

    def test_url_download_empty_rejected(self, monkeypatch):
        import views.comfy_mss.view as vw
        from ui_text import COMFY_MSS_MSG_URL_EMPTY

        monkeypatch.setattr(vw, "get_server_status", lambda: config.SERVER_STATUS_OK)
        out = list(vw.handle_mss_url_download("   "))
        assert COMFY_MSS_MSG_URL_EMPTY in self._status_val(out[-1][1])

    def test_url_download_success_populates_audio_and_escapes_filename(self, monkeypatch, tmp_path):
        import views.comfy_mss.view as vw
        from ui_text import COMFY_MSS_MSG_URL_DOWNLOADING

        monkeypatch.setattr(vw, "get_server_status", lambda: config.SERVER_STATUS_OK)
        dl_path = tmp_path / "Song <img src=x>.mp3"
        dl_path.write_bytes(b"mp3")
        monkeypatch.setattr(vw, "download_audio_from_url", lambda url, cancel_event=None: str(dl_path))

        out = list(vw.handle_mss_url_download("https://example.com/watch?v=1"))
        assert len(out) == 2
        assert COMFY_MSS_MSG_URL_DOWNLOADING in self._status_val(out[0][1])
        assert out[1][0] == str(dl_path)
        final_html = self._status_val(out[1][1])
        assert "<img" not in final_html
        assert "&lt;img" in final_html

    def test_url_download_structured_errors_and_escaping(self, monkeypatch):
        import views.comfy_mss.view as vw
        from utils.audio_downloader import AudioDownloadError
        from ui_text import (
            COMFY_MSS_MSG_URL_BLOCKED,
            COMFY_MSS_MSG_URL_BUSY,
            COMFY_MSS_MSG_YTDLP_MISSING,
            COMFY_MSS_MSG_URL_TIMEOUT,
        )

        monkeypatch.setattr(vw, "get_server_status", lambda: config.SERVER_STATUS_OK)

        for code, expected in (
            ("BLOCKED_HOST", COMFY_MSS_MSG_URL_BLOCKED),
            ("YTDLP_NOT_FOUND", COMFY_MSS_MSG_YTDLP_MISSING),
            ("TIMEOUT", COMFY_MSS_MSG_URL_TIMEOUT),
            ("BUSY", COMFY_MSS_MSG_URL_BUSY),
        ):
            def _raise(url, cancel_event=None, c=code):
                raise AudioDownloadError(c, "detail")

            monkeypatch.setattr(vw, "download_audio_from_url", _raise)
            out = list(vw.handle_mss_url_download("https://example.com/v"))
            assert expected in self._status_val(out[-1][1])

        def _raise_xss(url, cancel_event=None):
            raise AudioDownloadError("DOWNLOAD_FAILED", "<img src=x onerror=alert(1)>")

        monkeypatch.setattr(vw, "download_audio_from_url", _raise_xss)
        out = list(vw.handle_mss_url_download("https://example.com/v"))
        final_html = self._status_val(out[-1][1])
        assert "<img" not in final_html
        assert "&lt;img" in final_html

    def test_generate_auto_downloads_when_only_video_url_provided(self, monkeypatch, dummy_audio_file):
        import os

        vw = _wire(monkeypatch, scan=_models(M1))
        captured = _capture_start(monkeypatch)
        called_urls = []

        def fake_dl(url, cancel_event=None):
            called_urls.append(url)
            return dummy_audio_file

        monkeypatch.setattr(vw, "download_audio_from_url", fake_dl)

        out = list(
            vw.handle_mss_generate(
                None,
                ["becruily_deux"],
                video_url="https://example.com/watch?v=abc",
                **GEN_ARGS,
            )
        )
        assert called_urls == ["https://example.com/watch?v=abc"]
        assert "task" in captured
        assert captured["task"].params["source_filename"] == os.path.basename(dummy_audio_file)
        assert "data-mss-player" in out[-1][1]

    def test_generate_does_not_download_when_audio_file_already_present(self, monkeypatch, dummy_audio_file):
        vw = _wire(monkeypatch, scan=_models(M1))
        _capture_start(monkeypatch)

        def fail_dl(url, cancel_event=None):
            raise AssertionError("Should not invoke yt-dlp when audio_file is already provided")

        monkeypatch.setattr(vw, "download_audio_from_url", fail_dl)

        out = list(
            vw.handle_mss_generate(
                dummy_audio_file,
                ["becruily_deux"],
                video_url="https://example.com/watch?v=abc",
                **GEN_ARGS,
            )
        )
        assert "data-mss-player" in out[-1][1]

    def test_generate_checks_server_before_downloading_url(self, monkeypatch):
        vw = _wire(monkeypatch, scan=_models(M1))
        monkeypatch.setattr(vw, "check_server", lambda: (False, "offline"))

        def fail_dl(url, cancel_event=None):
            raise AssertionError("Should not download when ComfyUI server is offline")

        monkeypatch.setattr(vw, "download_audio_from_url", fail_dl)

        out = list(
            vw.handle_mss_generate(
                None,
                ["becruily_deux"],
                video_url="https://example.com/watch?v=abc",
                **GEN_ARGS,
            )
        )
        assert COMFY_MSS_MSG_SERVER_OFFLINE.format("offline") in out[-1][0]

    def test_generate_cancel_during_auto_download_prevents_upload_and_task(self, monkeypatch):
        import views.comfy_mss.view as vw
        from utils.audio_downloader import AudioDownloadError, cancel_device_downloads
        from ui_text import COMFY_MSS_MSG_STOPPED

        vw = _wire(monkeypatch, scan=_models(M1))
        uploaded = []
        monkeypatch.setattr(vw, "upload_media_file", lambda path: uploaded.append(path))

        def fake_dl(url, cancel_event=None):
            assert cancel_event is not None
            assert cancel_device_downloads("dev_msstest") == 1
            assert cancel_event.is_set()
            raise AudioDownloadError("CANCELLED", "cancelled")

        monkeypatch.setattr(vw, "download_audio_from_url", fake_dl)

        out = list(
            vw.handle_mss_generate(
                None,
                ["becruily_deux"],
                video_url="https://example.com/watch?v=cancel",
                **GEN_ARGS,
            )
        )
        assert COMFY_MSS_MSG_STOPPED in out[-1][0]
        assert uploaded == []
        assert task_manager.get_all_tasks() == []

    def test_view_renders_url_components_and_isolates_url_status_from_poll_timer(self, monkeypatch):
        import views.comfy_mss.view as vw
        from core.session_context import SessionContext

        monkeypatch.setattr(vw, "list_pymss_models", _models(M1))
        with gr.Blocks() as demo:
            ctx = SessionContext()
            ctx.render()
            timer = gr.Timer(value=1.0)
            view = vw.MssSeparationView()
            view.render(ctx)
            view.register_events(ctx, poll_timer=timer)
            assert view.video_url_input is not None
            assert view.download_url_btn is not None
            assert view.url_status is not None
            # 確認 poll_timer 綁定的輸出不包含 url_status（不會覆蓋下載進度/錯誤訊息）
            timer_deps = [d for d in demo.fns.values() if any(t[0] == timer._id for t in d.targets)]
            assert timer_deps
            for dep in timer_deps:
                assert view.url_status._id not in [b._id for b in dep.outputs]

    def test_manual_url_download_can_be_cancelled(self, monkeypatch):
        import views.comfy_mss.view as vw
        from utils.audio_downloader import AudioDownloadError, cancel_device_downloads
        from ui_text import COMFY_MSS_MSG_URL_CANCELLED

        monkeypatch.setattr(vw, "get_server_status", lambda: config.SERVER_STATUS_OK)

        def fake_dl(url, cancel_event=None):
            assert cancel_event is not None
            assert cancel_device_downloads("dev_manual_cancel", scope="manual") == 1
            assert cancel_event.is_set()
            raise AudioDownloadError("CANCELLED", "cancelled")

        monkeypatch.setattr(vw, "download_audio_from_url", fake_dl)
        out = list(vw.handle_mss_url_download("https://example.com/v", device_id="dev_manual_cancel"))
        assert COMFY_MSS_MSG_URL_CANCELLED in self._status_val(out[-1][1])

    def test_poll_progress_returns_idle_during_active_download(self, monkeypatch):
        import views.comfy_mss.view as vw
        from core.session_context import SessionContext
        from utils.audio_downloader import (
            register_device_download_cancel,
            unregister_device_download_cancel,
        )

        monkeypatch.setattr(vw, "list_pymss_models", _models(M1))
        # 先建立一筆已完成舊任務，模擬 poll_progress 原本會回填舊狀態的情境
        old_task = task_manager.create_task(
            task_type="MSS",
            module="comfy_mss",
            prompt="old",
            params={},
            device_id="dev_poll_dl",
        )
        old_task.status = "completed"

        with gr.Blocks() as demo:
            ctx = SessionContext()
            ctx.render()
            timer = gr.Timer(value=1.0)
            view = vw.MssSeparationView()
            view.render(ctx)
            view.register_events(ctx, poll_timer=timer)
            timer_dep = next(d for d in demo.fns.values() if any(t[0] == timer._id for t in d.targets))
            poll_fn = timer_dep.fn

            assert view.cancel_url_btn is not None
            # 1) 自動下載（scope="generate"）期間，poll_progress 應回傳 idle 避免覆蓋 status/stop_btn
            ev_gen = register_device_download_cancel("dev_poll_dl", scope="generate")
            try:
                res = poll_fn("dev_poll_dl", old_task.task_id, old_task.task_id)
                for item in res:
                    assert isinstance(item, dict) and item.get("value") is None and "visible" not in item
            finally:
                unregister_device_download_cancel("dev_poll_dl", ev_gen, scope="generate")

            # 2) 手動下載（scope="manual"）期間，poll_progress 不應被凍結，仍正常回報分離任務狀態
            ev_man = register_device_download_cancel("dev_poll_dl", scope="manual")
            try:
                res2 = poll_fn("dev_poll_dl", old_task.task_id, old_task.task_id)
                assert isinstance(res2[0], str)  # build_progress_html(old_task)
            finally:
                unregister_device_download_cancel("dev_poll_dl", ev_man, scope="manual")
