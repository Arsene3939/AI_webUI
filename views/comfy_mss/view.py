"""
comfy-mss 音訊分離 view（/comfy_mss 頁主體，ComfyUI＋comfy-mss 節點後端）。
一個模型＝單模型分離（可選輸出音軌）；兩個以上＝集成模式（固定合併人聲音軌，
可調權重）。提交純 API graph 見 workflow_builder；頁面結構與 upscaler 同構。
"""
import time
import uuid
from typing import Any, Dict, List, Optional
import gradio as gr
from core.comfy_view import ComfyUIBaseView
from components.media_player import build_progress_html
from components.history_gallery import HistoryGalleryComponent, get_history_dropdown_choices
from views.comfy_mss.admin_tab import ComfyMssAdminTab
from views.comfy_mss.workflow_builder import (
    build_mss_separation_workflow,
    ENSEMBLE_TYPES,
    MSS_OUTPUT_FORMATS,
    MSS_SAMPLE_RATES,
    MSS_WAV_BIT_DEPTHS,
    MSS_FLAC_BIT_DEPTHS,
    MSS_MP3_BIT_RATES,
    vocal_stem_index,
)
from config import (
    list_pymss_models,
    get_server_status,
    SERVER_STATUS_UPDATING,
)
from core.comfy_client import check_server, upload_media_file
from task_manager import task_manager, Task
from utils.logger import get_logger
from ui_text import (
    COMFY_MSS_TAB_SEPARATE,
    COMFY_MSS_HEADING,
    COMFY_MSS_INTRO,
    COMFY_MSS_INPUT_AUDIO_LABEL,
    COMFY_MSS_MODELS_LABEL,
    COMFY_MSS_MODELS_INFO,
    COMFY_MSS_REFRESH_MODELS_BTN,
    COMFY_MSS_STEM_LABEL,
    COMFY_MSS_ENSEMBLE_LABEL,
    COMFY_MSS_ENSEMBLE_INFO,
    COMFY_MSS_WEIGHTS_LABEL,
    COMFY_MSS_WEIGHT_LABEL_TEMPLATE,
    COMFY_MSS_WEIGHTS_EXTRA_INFO,
    COMFY_MSS_FORMAT_LABEL,
    COMFY_MSS_SAMPLE_RATE_LABEL,
    COMFY_MSS_ADVANCED_ACCORDION,
    COMFY_MSS_BATCH_LABEL,
    COMFY_MSS_OVERLAP_LABEL,
    COMFY_MSS_CHUNK_LABEL,
    COMFY_MSS_TTA_LABEL,
    COMFY_MSS_NORMALIZE_LABEL,
    COMFY_MSS_STANDARDIZE_LABEL,
    COMFY_MSS_GENERATE_BTN,
    COMFY_MSS_STOP_BTN,
    COMFY_MSS_OUTPUT_LABEL,
    COMFY_MSS_MODELS_NOT_READY,
    COMFY_MSS_TAB_HISTORY,
    COMFY_MSS_HISTORY_PREVIEW_LABEL,
    COMFY_MSS_HISTORY_MISSING,
    COMFY_MSS_MSG_SERVER_UPDATING,
    COMFY_MSS_MSG_NO_AUDIO,
    COMFY_MSS_MSG_NO_MODEL,
    COMFY_MSS_MSG_SERVER_OFFLINE,
    COMFY_MSS_MSG_UPLOADING,
    COMFY_MSS_MSG_UPLOAD_FAILED,
    COMFY_MSS_MSG_MODEL_MISSING,
    COMFY_MSS_MSG_STOPPED,
)

logger = get_logger("ComfyMssView")

# 權重滑桿數量（對應最常被集成的三個模型；多勾的模型自動以權重 1 參與）
N_WEIGHT_SLIDERS = 3


def _choice_label(info: Dict[str, Any]) -> str:
    stems = "/".join(info.get("stems") or []) or "?"
    return f"{info['name']} ({stems})"


def handle_mss_generate(
    audio_file: Optional[str],
    selected_models: Optional[List[str]],
    stem_choice: Optional[str],
    ensemble_type: str,
    weights: List[Any],
    output_opts: Dict[str, Any],
    params: Dict[str, Any],
    device_id: Optional[str] = None,
    current_session_task: Optional[str] = None,
):
    """Generator：上傳音訊 → 建 MSS 任務（單模型或集成）→ 輪詢到完成。"""
    if not device_id:
        device_id = f"dev_{uuid.uuid4().hex[:6]}"

    if get_server_status() == SERVER_STATUS_UPDATING:
        yield build_progress_html(COMFY_MSS_MSG_SERVER_UPDATING), None, current_session_task, device_id
        return

    if not audio_file:
        yield build_progress_html(COMFY_MSS_MSG_NO_AUDIO), None, current_session_task, device_id
        return

    if not selected_models:
        yield build_progress_html(COMFY_MSS_MSG_NO_MODEL), None, current_session_task, device_id
        return

    server_ok, msg = check_server()
    if not server_ok:
        yield build_progress_html(COMFY_MSS_MSG_SERVER_OFFLINE.format(msg)), None, current_session_task, device_id
        return

    # 送出前重掃一次：只認實際還在Disk上的配對，避免下拉清單過期導致後端找不到模型
    ready = {m["name"]: m for m in list_pymss_models()}
    models: List[Dict[str, Any]] = []
    for name in selected_models:
        info = ready.get(name)
        if not info:
            yield build_progress_html(
                COMFY_MSS_MSG_MODEL_MISSING.format(name)), None, current_session_task, device_id
            return
        models.append(info)

    single = len(models) == 1
    if single:
        stems = models[0]["stems"]
        if stem_choice and stem_choice in stems:
            models[0]["stem_index"] = stems.index(stem_choice)
        else:
            models[0]["stem_index"] = vocal_stem_index(stems)
        stem_label = (models[0]["stems"] or ["vocals"])[models[0]["stem_index"]]
        filename = f"mss_{stem_label}"
        ensemble = None
    else:
        for m in models:
            m["stem_index"] = vocal_stem_index(m["stems"])
        filename = "mss_ensemble"
        ensemble = {"type": ensemble_type if ensemble_type in ENSEMBLE_TYPES else "avg_wave",
                    "weights": list(weights or [])}

    yield build_progress_html(COMFY_MSS_MSG_UPLOADING), None, current_session_task, device_id
    try:
        uploaded_fn = upload_media_file(audio_file)
    except Exception as e:
        logger.error("Failed to upload audio to ComfyUI: %s", e)
        yield build_progress_html(COMFY_MSS_MSG_UPLOAD_FAILED.format(str(e))), None, current_session_task, device_id
        return

    prompt_graph = build_mss_separation_workflow(
        audio_filename=uploaded_fn,
        models=models,
        output=output_opts,
        ensemble=ensemble,
        params=params,
        filename=filename,
    )

    task = task_manager.create_task(
        task_type="MSS",
        module=Task.MODULE_COMFY_MSS,
        prompt=f"音訊分離：{len(models)} 模型 "
               f"{'集成' if not single else '單模型'}（{', '.join(m['name'] for m in models)}）",
        params={
            "audio": audio_file,
            "models": [m["name"] for m in models],
            "ensemble": (not single),
            "ensemble_type": ensemble["type"] if ensemble else "",
            "weights": list(weights or []) if not single else [],
            "stem": stem_choice or "",
            **output_opts,
        },
        device_id=device_id,
    )
    task_manager.start_background_task(task, prompt_graph)

    while True:
        t = task_manager.get_task(task.task_id, device_id=device_id)
        if not t:
            break
        yield build_progress_html(t), t.video_path, t.task_id, device_id
        if t.status in ["completed", "failed", "interrupted"]:
            break
        time.sleep(0.5)


class MssSeparationView(ComfyUIBaseView):
    """comfy-mss 音訊分離模組：單模型分離與多模型 ensemble 兩種模式。"""

    def __init__(self):
        super().__init__(name="comfy_mss", icon="🎵", title="comfyUI: pymss audio separation")
        self.tabs: Optional[gr.Tabs] = None
        self.input_audio: Optional[gr.Audio] = None
        self.model_group: Optional[gr.CheckboxGroup] = None
        self.refresh_models_btn: Optional[gr.Button] = None
        self.stem_select: Optional[gr.Dropdown] = None
        self.ensemble_type: Optional[gr.Dropdown] = None
        self.weights_row: Optional[gr.Row] = None
        self.weight_sliders: List[gr.Slider] = []
        self.weights_note: Optional[gr.Markdown] = None
        self.output_format: Optional[gr.Radio] = None
        self.sample_rate: Optional[gr.Radio] = None
        self.wav_bit_depth: Optional[gr.Dropdown] = None
        self.flac_bit_depth: Optional[gr.Dropdown] = None
        self.mp3_bit_rate: Optional[gr.Dropdown] = None
        self.batch_size: Optional[gr.Number] = None
        self.overlap_size: Optional[gr.Textbox] = None
        self.chunk_size: Optional[gr.Textbox] = None
        self.tta_toggle: Optional[gr.Checkbox] = None
        self.normalize_toggle: Optional[gr.Checkbox] = None
        self.standardize_toggle: Optional[gr.Checkbox] = None
        self.generate_btn: Optional[gr.Button] = None
        self.stop_btn: Optional[gr.Button] = None
        self.status: Optional[gr.HTML] = None
        self.output_audio: Optional[gr.Audio] = None
        self.history_gallery = HistoryGalleryComponent(
            module=Task.MODULE_COMFY_MSS,
            output_kind="audio",
            preview_label=COMFY_MSS_HISTORY_PREVIEW_LABEL,
            missing_msg=COMFY_MSS_HISTORY_MISSING,
        )
        self.admin_tab = ComfyMssAdminTab()

    @staticmethod
    def _model_choices() -> List[Any]:
        return [(_choice_label(m), m["name"]) for m in list_pymss_models()]

    def render(self, session_ctx: Any) -> gr.Column:
        choices = self._model_choices()
        with gr.Column(visible=True) as self.container:
            with gr.Tabs() as self.tabs:
                with gr.Tab(COMFY_MSS_TAB_SEPARATE):
                    gr.Markdown(COMFY_MSS_HEADING)
                    gr.Markdown(COMFY_MSS_INTRO)

                    with gr.Row():
                        with gr.Column(scale=1):
                            self.input_audio = gr.Audio(
                                label=COMFY_MSS_INPUT_AUDIO_LABEL,
                                type="filepath",
                            )
                            self.model_group = gr.CheckboxGroup(
                                choices=choices,
                                value=[],
                                label=COMFY_MSS_MODELS_LABEL,
                                info=COMFY_MSS_MODELS_INFO if choices else COMFY_MSS_MODELS_NOT_READY,
                            )
                            with gr.Row():
                                self.refresh_models_btn = gr.Button(
                                    COMFY_MSS_REFRESH_MODELS_BTN,
                                    variant="secondary",
                                    size="sm",
                                )

                            self.stem_select = gr.Dropdown(
                                choices=[], value=None,
                                label=COMFY_MSS_STEM_LABEL,
                                visible=False,
                                filterable=False,
                                # 選項由勾選聯動即時灌入；API／直接提交允許自訂值
                                # （handler 會拿模型 YAML 的 instruments 實際驗證，
                                #  不在清單就退回人聲軌）
                                allow_custom_value=True,
                            )
                            self.ensemble_type = gr.Dropdown(
                                choices=list(ENSEMBLE_TYPES), value="avg_wave",
                                label=COMFY_MSS_ENSEMBLE_LABEL,
                                info=COMFY_MSS_ENSEMBLE_INFO,
                                visible=False,
                                filterable=False,
                            )
                            with gr.Row(visible=False) as self.weights_row:
                                gr.Markdown(COMFY_MSS_WEIGHTS_LABEL, scale=3)
                                self.weight_sliders = [
                                    gr.Slider(minimum=0.0, maximum=4.0, step=0.1, value=1.0,
                                              label=COMFY_MSS_WEIGHT_LABEL_TEMPLATE.format(f"#{i + 1}"),
                                              scale=4)
                                    for i in range(N_WEIGHT_SLIDERS)
                                ]
                            self.weights_note = gr.Markdown("", visible=False)

                            with gr.Row():
                                self.output_format = gr.Radio(
                                    choices=[(f.upper(), f) for f in MSS_OUTPUT_FORMATS],
                                    value="wav", label=COMFY_MSS_FORMAT_LABEL,
                                )
                                self.sample_rate = gr.Radio(
                                    choices=list(MSS_SAMPLE_RATES),
                                    value="44100", label=COMFY_MSS_SAMPLE_RATE_LABEL,
                                )

                            self.generate_btn = gr.Button(
                                COMFY_MSS_GENERATE_BTN, variant="primary",
                                elem_classes=["primary-btn"],
                            )
                            self.stop_btn = gr.Button(
                                COMFY_MSS_STOP_BTN, variant="stop", visible=False,
                                elem_classes=["primary-btn"],
                            )

                        with gr.Column(scale=1):
                            self.status = gr.HTML(value=build_progress_html(None))
                            self.output_audio = gr.Audio(
                                label=COMFY_MSS_OUTPUT_LABEL, type="filepath",
                                interactive=False,
                            )

                    with gr.Accordion(COMFY_MSS_ADVANCED_ACCORDION, open=False):
                        with gr.Row():
                            self.batch_size = gr.Number(value=1, precision=0, label=COMFY_MSS_BATCH_LABEL)
                            self.overlap_size = gr.Textbox(value="Default", label=COMFY_MSS_OVERLAP_LABEL)
                            self.chunk_size = gr.Textbox(value="Default", label=COMFY_MSS_CHUNK_LABEL)
                        with gr.Row():
                            self.tta_toggle = gr.Checkbox(value=False, label=COMFY_MSS_TTA_LABEL)
                            self.normalize_toggle = gr.Checkbox(value=False, label=COMFY_MSS_NORMALIZE_LABEL)
                            self.standardize_toggle = gr.Checkbox(value=False, label=COMFY_MSS_STANDARDIZE_LABEL)
                        with gr.Row():
                            self.wav_bit_depth = gr.Dropdown(
                                choices=list(MSS_WAV_BIT_DEPTHS), value="FLOAT",
                                label="WAV 位元深度", filterable=False)
                            self.flac_bit_depth = gr.Dropdown(
                                choices=list(MSS_FLAC_BIT_DEPTHS), value="PCM_24",
                                label="FLAC 位元深度", filterable=False)
                            self.mp3_bit_rate = gr.Dropdown(
                                choices=list(MSS_MP3_BIT_RATES), value="320k",
                                label="MP3 位元率", filterable=False)

                with gr.Tab(COMFY_MSS_TAB_HISTORY):
                    self.history_gallery.render()

                self.admin_tab.render(session_ctx)
        return self.container

    def _selection_updates(self, selected: List[str]):
        """勾選模型清單改變 → 單模型：音軌下拉；多模型：集成演算法＋權重滑桿。"""
        selected = selected or []
        ready = {m["name"]: m for m in list_pymss_models()}
        stem_updates = gr.update(choices=[], value=None, visible=False)
        if len(selected) == 1:
            info = ready.get(selected[0])
            if info:
                stems = info["stems"]
                default = stems[vocal_stem_index(stems)] if stems else None
                stem_updates = gr.update(choices=stems, value=default, visible=True)
        ens_update = gr.update(
            value="avg_wave",
            visible=len(selected) >= 2,
        )
        weight_row_update = gr.update(visible=len(selected) >= 2)
        slider_updates = []
        for i, slider in enumerate(self.weight_sliders):
            if i < len(selected):
                slider_updates.append(gr.update(label=COMFY_MSS_WEIGHT_LABEL_TEMPLATE.format(selected[i])))
            else:
                slider_updates.append(gr.update(label=COMFY_MSS_WEIGHT_LABEL_TEMPLATE.format(f"#{i + 1}")))
        extra = len(selected) > N_WEIGHT_SLIDERS
        note_update = gr.update(
            value=COMFY_MSS_WEIGHTS_EXTRA_INFO.format(N_WEIGHT_SLIDERS) if extra else "",
            visible=extra,
        )
        return (stem_updates, ens_update, weight_row_update, note_update, *slider_updates)

    def refresh_choices_update(self, current: Optional[List[str]]):
        models = list_pymss_models()
        names = [m["name"] for m in models]
        keep = [s for s in (current or []) if s in names]
        return gr.update(choices=[(_choice_label(m), m["name"]) for m in models], value=keep)

    def register_events(self, session_ctx: Any, poll_timer: Optional[gr.Timer] = None) -> None:
        weight_outs = list(self.weight_sliders)
        if self.model_group:
            self.model_group.change(
                self._selection_updates,
                inputs=[self.model_group],
                outputs=[self.stem_select, self.ensemble_type, self.weights_row, self.weights_note, *weight_outs],
            )

        if self.refresh_models_btn:
            self.refresh_models_btn.click(
                lambda current: self.refresh_choices_update(current),
                inputs=[self.model_group],
                outputs=[self.model_group],
            )

        def generate_wrapper(audio_file, selected_models, stem_choice, ensemble_type,
                             w1, w2, w3, output_format, sample_rate,
                             wav_bd, flac_bd, mp3_br, batch_size, overlap_size, chunk_size,
                             tta, normalize, standardize, session_task, device_id):
            weights = [w1, w2, w3]
            output_opts = {
                "format": output_format,
                "sample_rate": sample_rate,
                "wav_bit_depth": wav_bd,
                "flac_bit_depth": flac_bd,
                "mp3_bit_rate": mp3_br,
            }
            def _blank(v):
                v = str(v or "").strip()
                return "" if not v or v.lower() == "default" else v
            params = {
                "batch_size": int(batch_size or 1),
                "overlap_size": _blank(overlap_size) or "Default",
                "chunk_size": _blank(chunk_size) or "Default",
                "normalize": bool(normalize),
                "enable_tta": bool(tta),
                "standardize": bool(standardize),
            }
            for progress_html, audio_out, task_id, dev_id in handle_mss_generate(
                audio_file=audio_file,
                selected_models=selected_models,
                stem_choice=stem_choice,
                ensemble_type=ensemble_type,
                weights=weights,
                output_opts=output_opts,
                params=params,
                device_id=device_id,
                current_session_task=session_task,
            ):
                yield progress_html, audio_out, task_id, dev_id

        if self.generate_btn:
            self.generate_btn.click(
                lambda: (gr.update(visible=False), gr.update(visible=True)),
                outputs=[self.generate_btn, self.stop_btn],
            ).then(
                generate_wrapper,
                inputs=[
                    self.input_audio,
                    self.model_group,
                    self.stem_select,
                    self.ensemble_type,
                    self.weight_sliders[0],
                    self.weight_sliders[1],
                    self.weight_sliders[2],
                    self.output_format,
                    self.sample_rate,
                    self.wav_bit_depth,
                    self.flac_bit_depth,
                    self.mp3_bit_rate,
                    self.batch_size,
                    self.overlap_size,
                    self.chunk_size,
                    self.tta_toggle,
                    self.normalize_toggle,
                    self.standardize_toggle,
                    session_ctx.session_task_state,
                    session_ctx.device_id_state,
                ],
                outputs=[
                    self.status,
                    self.output_audio,
                    session_ctx.session_task_state,
                    session_ctx.device_id_state,
                ],
                api_name="handle_mss_generate",
                concurrency_limit=None,
            ).then(
                lambda: (gr.update(visible=True), gr.update(visible=False)),
                outputs=[self.generate_btn, self.stop_btn],
            )

        def handle_stop(device_id):
            task_manager.interrupt_device_tasks(device_id, module=Task.MODULE_COMFY_MSS)
            return (
                build_progress_html(COMFY_MSS_MSG_STOPPED),
                gr.update(visible=True),
                gr.update(visible=False),
            )

        if self.stop_btn:
            self.stop_btn.click(
                handle_stop,
                inputs=[session_ctx.device_id_state],
                outputs=[self.status, self.generate_btn, self.stop_btn],
                api_name="handle_stop_mss",
            )

        def poll_progress(device_id, session_task_id):
            if not device_id:
                return gr.update(), gr.update(), gr.update(), gr.update(), gr.update()
            task = task_manager.get_active_task_for_device(device_id, module=Task.MODULE_COMFY_MSS)
            if not task:
                task = task_manager.get_task(session_task_id, device_id=device_id, module=Task.MODULE_COMFY_MSS)
            if not task:
                return gr.update(), gr.update(), gr.update(), gr.update(), gr.update()

            if task.status == "completed":
                history_choices = get_history_dropdown_choices(device_id, module=Task.MODULE_COMFY_MSS)
                return (
                    build_progress_html(task),
                    task.video_path,
                    gr.update(visible=True),
                    gr.update(visible=False),
                    gr.update(choices=history_choices),
                )
            elif task.status in ("running", "queued"):
                return (
                    build_progress_html(task),
                    gr.update(),
                    gr.update(visible=False),
                    gr.update(visible=True),
                    gr.update(),
                )
            elif task.status in ("failed", "interrupted"):
                return (
                    build_progress_html(task),
                    gr.update(),
                    gr.update(visible=True),
                    gr.update(visible=False),
                    gr.update(),
                )
            return gr.update(), gr.update(), gr.update(), gr.update(), gr.update()

        if poll_timer:
            poll_timer.tick(
                poll_progress,
                inputs=[session_ctx.device_id_state, session_ctx.session_task_state],
                outputs=[
                    self.status,
                    self.output_audio,
                    self.generate_btn,
                    self.stop_btn,
                    self.history_gallery.dropdown,
                ],
            )

        # 管理分頁的重新掃描按鈕也順帶刷新生成頁的模型清單
        if self.admin_tab.scan_btn:
            self.admin_tab.scan_btn.click(
                lambda current: self.refresh_choices_update(current),
                inputs=[self.model_group],
                outputs=[self.model_group],
            )

        self.history_gallery.register_events(session_ctx.device_id_state)
        self.admin_tab.register_events(session_ctx)
