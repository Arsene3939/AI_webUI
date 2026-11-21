"""
comfy-mss 音訊分離 API graph 產生器測試（Spec 2026-11-21）。
節點協定以 comfy-mss main 分支原始碼為準：
  pymss_mss_separate 固定 16 輸出槽，stem_i(Audio)=槽 2(i-1)；
  自訂模型走 pymss_custom_mss_separate（model_type 必填）；
  多模型走 pymss_audio_ensemble（input_count 字串、權重預設 1.0）。
"""
import pytest
from views.comfy_mss.workflow_builder import (
    build_mss_separation_workflow,
    vocal_stem_index,
    ENSEMBLE_TYPES,
)

CATALOG = {"name": "becruily_deux", "kind": "catalog", "model_type": "mel_band_roformer",
           "stems": ["Vocals", "Instrumental"], "stem_index": 0}
CUSTOM = {"name": "bs_polarformer", "kind": "custom", "model_type": "bs_roformer",
          "stems": ["vocals", "other"], "stem_index": 0}
OUT = {"format": "wav", "sample_rate": "44100", "wav_bit_depth": "FLOAT",
       "flac_bit_depth": "PCM_24", "mp3_bit_rate": "320k"}


class TestVocalStemIndex:
    def test_finds_vocal_case_insensitive(self):
        assert vocal_stem_index(["Vocals", "Instrumental"]) == 0
        assert vocal_stem_index(["drums", "vocal backings", "other"]) == 1

    def test_fallback_first_track(self):
        assert vocal_stem_index(["drums", "bass"]) == 0
        assert vocal_stem_index([]) == 0


class TestSingleModel:
    def test_catalog_model_graph(self):
        graph = build_mss_separation_workflow("input.wav", [dict(CATALOG)], OUT)
        assert graph["1"]["class_type"] == "pymss_load_audio"
        assert graph["1"]["inputs"]["audio"] == "input.wav"
        sep = graph["10"]
        assert sep["class_type"] == "pymss_mss_separate"
        assert sep["inputs"]["audio"] == ["1", 0]
        assert sep["inputs"]["model_name"] == "becruily_deux"
        assert sep["inputs"]["download_missing"] is True
        assert sep["inputs"]["source"] == "huggingface"
        assert "model_type" not in sep["inputs"]
        assert "90" not in graph  # 單模型不建集成節點
        save = graph["95"]
        assert save["class_type"] == "pymss_save_audio"
        assert save["inputs"]["audio"] == ["10", 0]  # Vocals = 第 0 軌 → 槽 0
        assert save["inputs"]["filename"] == "mss_output"  # 未指定→常數預設（view 端會傳 mss_<軌名>）

    def test_selected_non_vocal_stem_maps_to_its_slot(self):
        m = dict(CATALOG, stem_index=1)  # Instrumental
        graph = build_mss_separation_workflow("in.wav", [m], OUT, filename="mss_Instrumental")
        assert graph["95"]["inputs"]["audio"] == ["10", 2]  # stem 1 → Audio 槽 2
        assert graph["95"]["inputs"]["filename"] == "mss_Instrumental"

    def test_custom_model_uses_custom_node_with_model_type(self):
        graph = build_mss_separation_workflow("in.wav", [dict(CUSTOM)], OUT)
        sep = graph["10"]
        assert sep["class_type"] == "pymss_custom_mss_separate"
        assert sep["inputs"]["model_type"] == "bs_roformer"
        assert "download_missing" not in sep["inputs"]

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
        assert graph["95"]["inputs"]["output_format"] == "wav"
        assert graph["95"]["inputs"]["sample_rate"] == "44100"  # 沒給→預設

    def test_empty_models_rejected(self):
        with pytest.raises(ValueError):
            build_mss_separation_workflow("in.wav", [], OUT)


class TestEnsemble:
    def test_two_model_ensemble_graph(self):
        models = [dict(CUSTOM), dict(CATALOG, stem_index=1)]
        graph = build_mss_separation_workflow(
            "in.wav", models, OUT,
            ensemble={"type": "median_fft", "weights": [1.5, 0.5]},
            filename="mss_ensemble",
        )
        assert graph["10"]["class_type"] == "pymss_custom_mss_separate"
        assert graph["11"]["class_type"] == "pymss_mss_separate"
        ens = graph["90"]
        assert ens["class_type"] == "pymss_audio_ensemble"
        assert ens["inputs"]["input_count"] == "2"
        assert ens["inputs"]["ensemble_type"] == "median_fft"
        # 各模型取自己的 vocal 軌槽位（custom: stems[0]；catalog: stem_index 1 → 槽 2）
        assert ens["inputs"]["audio_1"] == ["10", 0]
        assert ens["inputs"]["audio_2"] == ["11", 2]
        assert ens["inputs"]["weight_1"] == 1.5
        assert ens["inputs"]["weight_2"] == 0.5
        assert graph["95"]["inputs"]["audio"] == ["90", 0]
        assert graph["95"]["inputs"]["filename"] == "mss_ensemble"

    def test_missing_weights_default_to_one(self):
        graph = build_mss_separation_workflow(
            "in.wav", [dict(CATALOG), dict(CUSTOM)], OUT,
            ensemble={"type": "bad_type", "weights": ["oops"]},
        )
        ens = graph["90"]["inputs"]
        # builder 不改 type（驗證在 view 端）；權重壞值/缺值一律保底 1.0
        assert ens["ensemble_type"] == "bad_type"
        assert ens["weight_1"] == 1.0
        assert ens["weight_2"] == 1.0

    def test_ensemble_links_every_separate_node(self):
        models = [dict(CATALOG), dict(CUSTOM), dict(CATALOG, name="x3")]
        graph = build_mss_separation_workflow("in.wav", models, OUT, ensemble={})
        ens = graph["90"]["inputs"]
        assert ens["input_count"] == "3"
        for i in range(3):
            assert ens[f"audio_{i + 1}"] == [str(10 + i), 0]
