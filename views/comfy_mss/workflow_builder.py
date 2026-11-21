"""
ComfyUI API workflow graph builder for comfy-mss 音訊分離（Spec 2026-11-21）。

節點 class_type／輸入輸出以 comfy-mss main 分支原始碼逐條核對
（comfy_mss/nodes/{io,separate,audio,params}.py、nodes.py NODE_CLASS_MAPPINGS）：
  pymss_load_audio        required: audio(COMBO 檔名)；outputs: (AUDIO, STRING audio_name)
  pymss_mss_params        batch_size/overlap_size/chunk_size/normalize/enable_tta/standardize
  pymss_mss_separate      required: audio/model_name/device/download_missing/source；
                          optional: params/device_ids/debug；
                          固定 16 個輸出槽：stem_i(Audio)=槽 2(i-1)、stem_i(String)=槽 2(i-1)+1，
                          stem 順序＝模型 YAML training.instruments
  pymss_custom_mss_separate required: audio/model_name/model_type/device（+同上 optional）
  pymss_audio_ensemble    input_count("2".."10")/ensemble_type/audio_1..10/weight_1..10
  pymss_save_audio        required: audio/output_format/sample_rate/wav_bit_depth/
                          flac_bit_depth/mp3_bit_rate；optional: filename(STRING 常數即可)
                          完成後 history 帶 outputs[nid].saved_paths（本機絕對路徑）

UI 端原例用 StringConcatenate 組檔名，API graph 直接塞字串常數即可（不需該節點）。
"""
from typing import Any, Dict, List, Optional

ENSEMBLE_TYPES = (
    "avg_wave", "median_wave", "min_wave", "max_wave",
    "avg_fft", "median_fft", "min_fft", "max_fft",
)
MSS_OUTPUT_FORMATS = ("wav", "flac", "mp3")
MSS_SAMPLE_RATES = ("32000", "44100", "48000")
MSS_WAV_BIT_DEPTHS = ("FLOAT", "PCM_24", "PCM_16")
MSS_FLAC_BIT_DEPTHS = ("PCM_24", "PCM_16")
MSS_MP3_BIT_RATES = ("320k", "256k", "192k", "128k")

# stem 槽位數：每個 stem 一對 (Audio, String)，見 separate.py pair_stem_outputs
_STEM_SLOT_PAIR = 2


def vocal_stem_index(stems: List[str]) -> int:
    """在模型 instruments 清單裡找人聲音軌的位置；找不到退回第一軌。"""
    for i, s in enumerate(stems):
        if "vocal" in str(s).lower():
            return i
    return 0


class MssSeparationWorkflowBuilder:
    """
    一支分離／集成工作流的 ComfyUI API prompt graph。

    models 每筆：{"name","kind"("catalog"|"custom"),"model_type","stem_index"}
    ensemble=None 且 len(models)==1 → 單模型分離（輸出該筆 stem_index 軌）；
    len(models)>=2 → 各模型先分離自己的 vocal 軌，再送 pymss_audio_ensemble 合併。
    params 為 MSS Params 節點值（None 時不插該節點，用後端預設）。
    """

    def __init__(
        self,
        audio_filename: str,
        models: List[Dict[str, Any]],
        output: Dict[str, Any],
        ensemble: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, Any]] = None,
        filename: str = "mss_output",
        source: str = "huggingface",
    ):
        if not models:
            raise ValueError("at least one separation model is required")
        self.audio_filename = audio_filename
        self.models = models
        self.output = output
        self.ensemble = ensemble
        self.params = params
        self.filename = filename
        self.source = source

    def build(self) -> Dict[str, Any]:
        graph: Dict[str, Any] = {
            "1": {
                "class_type": "pymss_load_audio",
                "inputs": {"audio": self.audio_filename},
            },
        }
        audio_src: Any = ["1", 0]

        params_from: Optional[Any] = None
        if self.params:
            p = self.params
            graph["2"] = {
                "class_type": "pymss_mss_params",
                "inputs": {
                    "batch_size": int(p.get("batch_size") or 1),
                    "overlap_size": str(p.get("overlap_size") or "Default"),
                    "chunk_size": str(p.get("chunk_size") or "Default"),
                    "normalize": bool(p.get("normalize")),
                    "enable_tta": bool(p.get("enable_tta")),
                    "standardize": bool(p.get("standardize")),
                },
            }
            params_from = ["2", 0]

        sep_ids: List[str] = []
        for i, model in enumerate(self.models):
            nid = str(10 + i)
            if model.get("kind") == "custom":
                inputs: Dict[str, Any] = {
                    "audio": audio_src,
                    "model_name": model["name"],
                    "model_type": model.get("model_type") or "auto",
                    "device": "auto",
                }
            else:
                inputs = {
                    "audio": audio_src,
                    "model_name": model["name"],
                    "device": "auto",
                    "download_missing": True,
                    "source": self.source,
                }
            if params_from is not None:
                inputs["params"] = params_from
            inputs["device_ids"] = "0"
            inputs["debug"] = False
            graph[nid] = {"class_type": (
                "pymss_custom_mss_separate" if model.get("kind") == "custom" else "pymss_mss_separate"
            ), "inputs": inputs}
            sep_ids.append(nid)

        stem_slot = int(self.models[0].get("stem_index") or 0) * _STEM_SLOT_PAIR
        if len(sep_ids) >= 2:
            ens: Dict[str, Any] = {
                "input_count": str(len(sep_ids)),
                "ensemble_type": (self.ensemble or {}).get("type", "avg_wave"),
            }
            weights = list((self.ensemble or {}).get("weights") or [])
            for idx, sid in enumerate(sep_ids):
                # 集成只合併各模型的 vocal 軌（多模型 stem 名稱不一致，vocal 是唯一共同語言）
                s_slot = int(self.models[idx].get("stem_index") or 0) * _STEM_SLOT_PAIR
                ens[f"audio_{idx + 1}"] = [sid, s_slot]
                w = weights[idx] if idx < len(weights) else 1.0
                try:
                    ens[f"weight_{idx + 1}"] = float(w)
                except (TypeError, ValueError):
                    ens[f"weight_{idx + 1}"] = 1.0
            graph["90"] = {"class_type": "pymss_audio_ensemble", "inputs": ens}
            out_audio: Any = ["90", 0]
        else:
            out_audio = [sep_ids[0], stem_slot]

        o = self.output
        graph["95"] = {
            "class_type": "pymss_save_audio",
            "inputs": {
                "audio": out_audio,
                "output_format": o.get("format", "wav") if o.get("format") in MSS_OUTPUT_FORMATS else "wav",
                "sample_rate": str(o.get("sample_rate") or "44100"),
                "wav_bit_depth": o.get("wav_bit_depth", "FLOAT"),
                "flac_bit_depth": o.get("flac_bit_depth", "PCM_24"),
                "mp3_bit_rate": o.get("mp3_bit_rate", "320k"),
                "filename": self.filename,
            },
        }
        return graph


def build_mss_separation_workflow(
    audio_filename: str,
    models: List[Dict[str, Any]],
    output: Dict[str, Any],
    ensemble: Optional[Dict[str, Any]] = None,
    params: Optional[Dict[str, Any]] = None,
    filename: str = "mss_output",
    source: str = "huggingface",
) -> Dict[str, Any]:
    """Helper：組好分離／集成 API graph。"""
    return MssSeparationWorkflowBuilder(
        audio_filename=audio_filename,
        models=models,
        output=output,
        ensemble=ensemble,
        params=params,
        filename=filename,
        source=source,
    ).build()
