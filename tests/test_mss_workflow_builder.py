"""
comfy-mss 音訊分離 API graph 產生器測試（Spec 2026-11-21 第二輪）。
節點協定以 comfy-mss 安裝版原始碼為準：
  pymss_mss_separate 的 model_name＝pymss 目錄顯示名（送裸名 validate_prompt 400）；
  固定 16 輸出槽，stem_i(Audio)＝槽 2i；自訂模型走 pymss_custom_mss_separate（model_type 必填）；
  集成走 pymss_audio_ensemble——input_count 與 weight_i 都是 STRING（float 會被 400 拒收）。
雙軌輸出：每支工作流存兩軌——"95" 人聲（mss_vocal）＋"96" 伴奏（mss_inst），
集成時 "90"／"91" 兩顆 ensemble；只出人聲的模型不參與伴奏鏈，
伴奏只剩一個來源→直接存檔、完全沒有→整條省略。
"""
import pytest
from views.comfy_mss.workflow_builder import (
    build_mss_separation_workflow,
    vocal_stem_index,
    inst_stem_index,
    non_vocal_stem_indices,
)

CATALOG = {"name": "[vocal/vocal_instrumental_dual] becruily_deux.ckpt", "kind": "catalog",
           "model_type": "mel_band_roformer", "stems": ["Vocals", "Instrumental"]}
CUSTOM = {"name": "bs_polarformer", "kind": "custom", "model_type": "bs_roformer",
          "stems": ["vocals", "other"]}
VOCAL_ONLY = {"name": "[vocal/vocal_extraction] bs_roformer_voc_hyperacev2.ckpt", "kind": "catalog",
              "model_type": "bs_roformer", "stems": ["vocals"]}
OUT = {"format": "wav", "sample_rate": "44100", "wav_bit_depth": "FLOAT",
       "flac_bit_depth": "PCM_24", "mp3_bit_rate": "320k"}


class TestStemHelpers:
    def test_finds_vocal_case_insensitive(self):
        assert vocal_stem_index(["Vocals", "Instrumental"]) == 0
        assert vocal_stem_index(["drums", "vocal backings", "other"]) == 1

    def test_vocal_cjk(self):
        assert vocal_stem_index(["伴奏", "人聲"]) == 1

    def test_fallback_first_track(self):
        assert vocal_stem_index(["drums", "bass"]) == 0
        assert vocal_stem_index([]) == 0

    def test_inst_stem_prefers_keywords(self):
        assert inst_stem_index(["Vocals", "Instrumental"]) == 1
        assert inst_stem_index(["vocals", "guitar", "other"]) == 2  # other 命中關鍵字，勝过預設第一條

    def test_inst_stem_first_non_vocal_fallback(self):
        assert inst_stem_index(["vocals", "未知軌"]) == 1

    def test_inst_stem_none_for_vocal_only(self):
        assert inst_stem_index(["vocals"]) is None
        assert inst_stem_index(["lead vocal", "backing vocal"]) is None
        assert inst_stem_index([]) is None

    def test_non_vocal_stem_indices(self):
        assert non_vocal_stem_indices(["Vocals", "Instrumental", "other"]) == [1, 2]
        assert non_vocal_stem_indices(["vocals"]) == []


class TestSingleModel:
    def test_catalog_model_graph_two_saves(self):
        graph = build_mss_separation_workflow("input.wav", [dict(CATALOG)], OUT)
        assert graph["1"]["class_type"] == "pymss_load_audio"
        assert graph["1"]["inputs"]["audio"] == "input.wav"
        sep = graph["10"]
        assert sep["class_type"] == "pymss_mss_separate"
        assert sep["inputs"]["audio"] == ["1", 0]
        # 顯示名直通：掃描清單給甚麼就送甚麼，後端列舉認得（400 修正）
        assert sep["inputs"]["model_name"] == "[vocal/vocal_instrumental_dual] becruily_deux.ckpt"
        assert sep["inputs"]["download_missing"] is True
        assert sep["inputs"]["source"] == "huggingface"
        assert "model_type" not in sep["inputs"]
        assert "90" not in graph and "91" not in graph  # 單模型不建集成節點
        save_v, save_i = graph["95"], graph["96"]
        assert save_v["class_type"] == save_i["class_type"] == "pymss_save_audio"
        assert save_v["inputs"]["audio"] == ["10", 0]   # Vocals＝第 0 軌 → 槽 0
        assert save_i["inputs"]["audio"] == ["10", 2]   # Instrumental＝第 1 軌 → 槽 2
        assert save_v["inputs"]["filename"] == "mss_vocal"
        assert save_i["inputs"]["filename"] == "mss_inst"

    def test_inst_choice_honored_and_invalid_ignored(self):
        tri = dict(CATALOG, name="tri", stems=["vocals", "other", "guitar"])
        g = build_mss_separation_workflow("in.wav", [tri], OUT, inst_choice="guitar")
        assert g["96"]["inputs"]["audio"] == ["10", 4]  # 選到第 2 軌 → 槽 4
        # 選到與人聲同軌 → 作廢，退回自動挑（other＝槽 2）
        g2 = build_mss_separation_workflow("in.wav", [tri], OUT, inst_choice="vocals")
        assert g2["96"]["inputs"]["audio"] == ["10", 2]
        # 不在清單的選項也退回自動挑
        g3 = build_mss_separation_workflow("in.wav", [tri], OUT, inst_choice="../evil")
        assert g3["96"]["inputs"]["audio"] == ["10", 2]

    def test_vocal_only_model_omits_inst_chain(self):
        graph = build_mss_separation_workflow("in.wav", [dict(VOCAL_ONLY)], OUT)
        assert graph["95"]["inputs"]["audio"] == ["10", 0]
        assert "96" not in graph  # 沒有伴奏軌 → 不建該存檔節點

    def test_custom_model_uses_custom_node_with_model_type(self):
        graph = build_mss_separation_workflow("in.wav", [dict(CUSTOM)], OUT)
        sep = graph["10"]
        assert sep["class_type"] == "pymss_custom_mss_separate"
        assert sep["inputs"]["model_type"] == "bs_roformer"
        assert "download_missing" not in sep["inputs"]
        assert graph["96"]["inputs"]["audio"] == ["10", 2]

    def test_params_node_added_and_wired(self):
        params = {"batch_size": 2, "overlap_size": "Default", "chunk_size": "10mb",
                  "normalize": True, "enable_tta": True, "standardize": False}
        graph = build_mss_separation_workflow("in.wav", [dict(CATALOG)], OUT, params=params)
        p = graph["2"]
        assert p["class_type"] == "pymss_mss_params"
        assert p["inputs"]["batch_size"] == 2
        assert p["inputs"]["chunk_size"] == "10mb"
        assert p["inputs"]["enable_tta"] is True
        assert graph["10"]["inputs"]["params"] == ["2", 0]

    def test_no_params_node_by_default(self):
        assert "2" not in build_mss_separation_workflow("in.wav", [dict(CATALOG)], OUT)

    def test_output_format_falls_back_when_unknown(self):
        graph = build_mss_separation_workflow("in.wav", [dict(CATALOG)], {"format": "ogg"})
        for nid in ("95", "96"):
            assert graph[nid]["inputs"]["output_format"] == "wav"
            assert graph[nid]["inputs"]["sample_rate"] == "44100"  # 沒給→預設

    def test_empty_models_rejected(self):
        with pytest.raises(ValueError):
            build_mss_separation_workflow("in.wav", [], OUT)


class TestEnsemble:
    def test_two_model_dual_ensemble(self):
        models = [dict(CUSTOM), dict(CATALOG)]
        graph = build_mss_separation_workflow(
            "in.wav", models, OUT,
            ensemble={"type": "median_fft", "weights": [1.5, 0.5]},
        )
        assert graph["10"]["class_type"] == "pymss_custom_mss_separate"
        assert graph["11"]["class_type"] == "pymss_mss_separate"
        ens_v, ens_i = graph["90"], graph["91"]
        assert ens_v["class_type"] == ens_i["class_type"] == "pymss_audio_ensemble"
        assert ens_v["inputs"]["input_count"] == "2"
        assert ens_v["inputs"]["ensemble_type"] == "median_fft"
        # 人聲鏈：兩模型各取自己的 vocal 槽（custom 第 0 軌、catalog 第 0 軌）
        assert ens_v["inputs"]["audio_1"] == ["10", 0]
        assert ens_v["inputs"]["audio_2"] == ["11", 0]
        # 伴奏鏈：custom "other"＝第 1 軌→槽 2；catalog "Instrumental"＝第 1 軌→槽 2
        assert ens_i["inputs"]["audio_1"] == ["10", 2]
        assert ens_i["inputs"]["audio_2"] == ["11", 2]
        # weight_i 是 STRING 型別輸入（float 會被 validate_prompt 400 拒收）
        assert ens_v["inputs"]["weight_1"] == "1.5"
        assert ens_v["inputs"]["weight_2"] == "0.5"
        # weight_1..10 全是 required（API 沒給會 required_input_missing、節點失敗）→ 未參與的補 "1.0"
        for i in range(3, 11):
            assert ens_v["inputs"][f"weight_{i}"] == "1.0"
            assert ens_i["inputs"][f"weight_{i}"] == "1.0"
        assert graph["95"]["inputs"]["audio"] == ["90", 0]
        assert graph["95"]["inputs"]["filename"] == "mss_vocal"
        assert graph["96"]["inputs"]["audio"] == ["91", 0]
        assert graph["96"]["inputs"]["filename"] == "mss_inst"

    def test_missing_weights_default_to_one(self):
        graph = build_mss_separation_workflow(
            "in.wav", [dict(CATALOG), dict(CUSTOM)], OUT,
            ensemble={"type": "bad_type", "weights": ["oops"]},
        )
        ens = graph["90"]["inputs"]
        # builder 不改 type（驗證在 view 端）；權重壞值/缺值一律保底 "1.0"（字串）
        assert ens["ensemble_type"] == "bad_type"
        assert ens["weight_1"] == "1.0"
        assert ens["weight_2"] == "1.0"

    def test_ensemble_skips_models_without_the_track(self):
        """純人聲模型不參與伴奏集成；伴奏只剩一軌時直接存檔、不建 "91"。"""
        models = [dict(CATALOG), dict(VOCAL_ONLY)]
        graph = build_mss_separation_workflow("in.wav", models, OUT, ensemble={"type": "avg_wave"})
        ens_v = graph["90"]["inputs"]
        assert ens_v["input_count"] == "2"
        assert ens_v["audio_1"] == ["10", 0] and ens_v["audio_2"] == ["11", 0]
        assert "91" not in graph
        assert graph["96"]["inputs"]["audio"] == ["10", 2]  # 唯一有伴奏軌的來源直連

    def test_weights_map_by_model_then_collapse_positionally(self):
        """權重照「模型索引」取值，再按參與者順序壓回 weight_1..n。"""
        tri = dict(CATALOG, name="tri", stems=["vocals", "other"])
        models = [dict(CATALOG), dict(VOCAL_ONLY), tri]
        graph = build_mss_separation_workflow(
            "in.wav", models, OUT,
            ensemble={"type": "avg_wave", "weights": [2, 3, 4]},
        )
        ens_v = graph["90"]["inputs"]
        assert ens_v["input_count"] == "3"
        assert [ens_v["weight_1"], ens_v["weight_2"], ens_v["weight_3"]] == ["2.0", "3.0", "4.0"]
        ens_i = graph["91"]["inputs"]
        # 伴奏鏈只有 model 0（槽 2）與 model 2（槽 2）
        assert ens_i["input_count"] == "2"
        assert ens_i["audio_1"] == ["10", 2] and ens_i["audio_2"] == ["12", 2]
        assert ens_i["weight_1"] == "2.0"  # model 0 的權重
        assert ens_i["weight_2"] == "4.0"  # model 2 的權重（跳過 model 1）

    def test_no_inst_tracks_at_all_omits_both_91_and_96(self):
        models = [dict(VOCAL_ONLY), dict(VOCAL_ONLY, name="[vocal] second.ckpt")]
        graph = build_mss_separation_workflow("in.wav", models, OUT, ensemble={})
        assert graph["90"]["inputs"]["input_count"] == "2"
        assert "91" not in graph and "96" not in graph
        assert graph["95"]["inputs"]["audio"] == ["90", 0]
