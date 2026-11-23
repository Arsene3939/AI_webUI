"""
ComfyUI API workflow graph builder for comfy-mss 音訊分離（Spec 2026-11-21 第二輪）。

節點 class_type／輸入輸出以 comfy-mss 安裝版原始碼逐條核對
（comfy_mss/nodes/{io,separate,audio,params}.py、services/catalog.py）：
  pymss_load_audio           required: audio（COMBO＝input 目錄檔名）；outputs: (AUDIO, STRING audio_name)
  pymss_mss_params           batch_size(INT)/overlap_size/chunk_size(STRING)/normalize/enable_tta/standardize
  pymss_mss_separate         required: audio(AUDIO 連線)/model_name(COMBO＝comfy-mss 顯示名
                             "[主分類/次分類] 檔名.ckpt"，送裸名會被 validate_prompt 400 拒收)/
                             device/download_missing/source；optional: params/device_ids/debug；
                             固定 8 對輸出槽（MSS_MAX_STEMS=8）：stem_i(Audio)=槽 2(i-1)、
                             stem_i(String)=2(i-1)+1，stem 順序＝條目 target_stem／custom YAML instruments
  pymss_custom_mss_separate  required: audio/model_name(custom 資料夾名)/model_type/device（+同上 optional）
  pymss_audio_ensemble       input_count("2".."10")/ensemble_type/weight_1..10(STRING!)/audio_1..10(optional)
  pymss_save_audio           required: audio/output_format/sample_rate/wav_bit_depth/flac_bit_depth/mp3_bit_rate；
                             optional filename(STRING forceInput，API 給字串常數即可)；
                             完成後 history 帶 outputs[nid].saved_paths（本機絕對路徑）

雙軌輸出（Spec 第二輪需求）：每次工作流都存「人聲＋伴奏」兩軌——
  單模型：separate → Save Audio "95"(人聲) ＋ "96"(伴奏)
  集成：  兩顆 pymss_audio_ensemble（"90" 人聲集成、"91" 伴奏集成）→ "95"/"96"
部分模型只出人聲（如 target_stem 僅 vocals 的純提取模型）→ 該模型不參與伴奏集成、
伴奏鏈可能只剩單來源（直接存檔）甚至整條省略。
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

# 存檔名（pymss_save_audio filename；落地後前端靠 output_paths 順序認軌，檔名只是提示）
VOCAL_FILENAME = "mss_vocal"
INST_FILENAME = "mss_inst"

# 伴奏軌辨識關鍵字（多軌模型裡挑「伴奏/其他」那一軌）
_INST_STEM_KEYWORDS = (
    "instrument", "inst", "other", "backing", "accompan", "no_vocal", "nolead",
    "karaoke", "music", "伴奏", "其他",
)


def vocal_stem_index(stems: List[str]) -> int:
    """在模型 instruments 清單裡找人聲音軌的位置；找不到退回第一軌。"""
    for i, s in enumerate(stems):
        if "vocal" in str(s).lower() or "人聲" in str(s) or "人声" in str(s):
            return i
    return 0


def non_vocal_stem_indices(stems: List[str]) -> List[int]:
    """所有非人聲軌的索引（下拉選項用；純人聲模型回傳空清單）。"""
    return [i for i, s in enumerate(stems)
            if "vocal" not in str(s).lower() and "人聲" not in str(s) and "人声" not in str(s)]


def inst_stem_index(stems: List[str]) -> Optional[int]:
    """找伴奏/其他軌；純人聲模型（只有一軌或全是人聲）回 None＝本模型沒有伴奏軌。"""
    non_vocal = non_vocal_stem_indices(stems)
    if not non_vocal:
        return None
    for i in non_vocal:
        low = str(stems[i]).lower()
        if any(k in low for k in _INST_STEM_KEYWORDS):
            return i
    return non_vocal[0]


def _stem_slot(stem_index: int) -> int:
    return int(stem_index) * _STEM_SLOT_PAIR


class MssSeparationWorkflowBuilder:
    """
    一支分離／集成工作流的 ComfyUI API prompt graph（人聲＋伴奏雙軌輸出）。

    models 每筆：{"name","kind"("catalog"|"custom"),"model_type","stems"}
    （catalog 的 name 必須是 comfy-mss 節點列舉的顯示名，config.list_pymss_models 已換好）
    inst_choice：單模型模式使用者指定的伴奏軌名（無效/未給→自動挑）。
    ensemble=None（models 只剩一筆）→ 單模型分離；≥2 筆 → vocal/inst 各自集成。
    params 為 MSS Params 節點值（None 時不插該節點，用後端預設）。
    """

    def __init__(
        self,
        audio_filename: str,
        models: List[Dict[str, Any]],
        output: Dict[str, Any],
        ensemble: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, Any]] = None,
        inst_choice: Optional[str] = None,
        source: str = "huggingface",
    ):
        if not models:
            raise ValueError("at least one separation model is required")
        self.audio_filename = audio_filename
        self.models = models
        self.output = output
        self.ensemble = ensemble
        self.params = params
        self.inst_choice = inst_choice
        self.source = source

    def _model_stem_indices(self) -> List[Dict[str, Optional[int]]]:
        """每筆模型的 vocal/inst 軌索引（inst 可能 None＝該模型不產伴奏軌）。"""
        out = []
        for i, m in enumerate(self.models):
            stems = list(m.get("stems") or [])
            v = vocal_stem_index(stems)
            inst: Optional[int]
            if self.inst_choice and len(self.models) == 1 and self.inst_choice in stems:
                cand = stems.index(self.inst_choice)
                # 選到與人聲同軌＝無效選項 → 退回自動挑（view 端也會擋，這裡兜底）
                inst = inst_stem_index(stems) if cand == v else cand
            else:
                inst = inst_stem_index(stems)
            out.append({"vocal": v, "inst": inst})
        return out

    def _add_separate_nodes(self, graph: Dict[str, Any], audio_src: Any, params_from: Optional[Any]) -> List[str]:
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
                class_type = "pymss_custom_mss_separate"
            else:
                inputs = {
                    "audio": audio_src,
                    "model_name": model["name"],
                    "device": "auto",
                    "download_missing": True,
                    "source": self.source,
                }
                class_type = "pymss_mss_separate"
            if params_from is not None:
                inputs["params"] = params_from
            inputs["device_ids"] = "0"
            inputs["debug"] = False
            graph[nid] = {"class_type": class_type, "inputs": inputs}
            sep_ids.append(nid)
        return sep_ids

    def _chain_for_track(
        self,
        graph: Dict[str, Any],
        sep_ids: List[str],
        indices: List[Dict[str, Optional[int]]],
        slot_key: str,
        ensemble_id: str,
        save_id: str,
        filename: str,
    ) -> None:
        """一條音軌的「集成（若多來源）→ Save Audio」鏈。"""
        participants = [i for i, idx in enumerate(indices) if idx.get(slot_key) is not None]
        if not participants:
            return  # 完全沒有這軌（例如全是純人聲模型）→ 不建存檔節點
        weights = list((self.ensemble or {}).get("weights") or [])
        if len(sep_ids) >= 2 and len(participants) >= 2:
            # weight_1..10 全部是 required 輸入（有 default 但 API 沒給就報
            # required_input_missing、該節點執行失敗）→ 十個權重一律補齊；
            # comfy-mss 宣告 STRING（parse_weight 才轉 float），送 float 會 400。
            ens: Dict[str, Any] = {
                "input_count": str(len(participants)),
                "ensemble_type": (self.ensemble or {}).get("type", "avg_wave"),
            }
            ens.update({f"weight_{i}": "1.0" for i in range(1, 11)})
            for pos, mi in enumerate(participants):
                ens[f"audio_{pos + 1}"] = [sep_ids[mi], _stem_slot(indices[mi][slot_key])]
                w = weights[mi] if mi < len(weights) else 1.0
                try:
                    wf = float(w)
                except (TypeError, ValueError):
                    wf = 1.0
                ens[f"weight_{pos + 1}"] = str(wf)
            graph[ensemble_id] = {"class_type": "pymss_audio_ensemble", "inputs": ens}
            out_audio: Any = [ensemble_id, 0]
        else:
            mi = participants[0]
            out_audio = [sep_ids[mi], _stem_slot(indices[mi][slot_key])]

        o = self.output or {}
        graph[save_id] = {
            "class_type": "pymss_save_audio",
            "inputs": {
                "audio": out_audio,
                "output_format": o.get("format") if o.get("format") in MSS_OUTPUT_FORMATS else "wav",
                "sample_rate": str(o.get("sample_rate") or "44100"),
                "wav_bit_depth": o.get("wav_bit_depth") if o.get("wav_bit_depth") in MSS_WAV_BIT_DEPTHS else "FLOAT",
                "flac_bit_depth": o.get("flac_bit_depth") if o.get("flac_bit_depth") in MSS_FLAC_BIT_DEPTHS else "PCM_24",
                "mp3_bit_rate": o.get("mp3_bit_rate") if o.get("mp3_bit_rate") in MSS_MP3_BIT_RATES else "320k",
                "filename": filename,
            },
        }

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

        sep_ids = self._add_separate_nodes(graph, audio_src, params_from)
        indices = self._model_stem_indices()

        # "95" 人聲、"96" 伴奏：extract_completed_outputs 依節點 id 排序認軌（人聲在前）
        self._chain_for_track(graph, sep_ids, indices, "vocal", "90", "95", VOCAL_FILENAME)
        self._chain_for_track(graph, sep_ids, indices, "inst", "91", "96", INST_FILENAME)
        return graph


def build_mss_separation_workflow(
    audio_filename: str,
    models: List[Dict[str, Any]],
    output: Dict[str, Any],
    ensemble: Optional[Dict[str, Any]] = None,
    params: Optional[Dict[str, Any]] = None,
    inst_choice: Optional[str] = None,
    source: str = "huggingface",
) -> Dict[str, Any]:
    """Helper：組好分離／集成 API graph（人聲＋伴奏雙 Save Audio）。"""
    return MssSeparationWorkflowBuilder(
        audio_filename=audio_filename,
        models=models,
        output=output,
        ensemble=ensemble,
        params=params,
        inst_choice=inst_choice,
        source=source,
    ).build()
