"""
comfy 生圖 view（/comfy_image 頁主體，Anima Base v1.0，ComfyUI 後端）。
UI 直接參考 image_anima_base_v1.json 的群節點參數（正向/負向提示詞、比例、
種子、turbo＋LoRA、unet/clip/vae）；提交的是純 API graph（見 workflow_builder）。
頁面結構與 upscaler 同構：生成／紀錄／管理 三個分頁。
"""
import random
import time
import uuid
from typing import Optional, Any
import gradio as gr
from core.admin_manager import AdminManager
from core.comfy_view import ComfyUIBaseView
from components.media_player import build_progress_html
from components.history_gallery import HistoryGalleryComponent, get_history_dropdown_choices
from views.comfy_image.admin_tab import ComfyImageAdminTab
from views.comfy_image.workflow_builder import (
    build_anima_image_workflow,
    ANIMA_MULTIPLE,
)
from config import (
    T2V_ASPECT_RATIOS,
    QUALITY_CHOICES,
    normalize_aspect_ratio,
    quality_level_to_mp,
    calculate_dimensions,
    list_comfy_models,
    resolve_anima_models,
    DEFAULT_ANIMA_UNET,
    DEFAULT_ANIMA_CLIP,
    DEFAULT_ANIMA_VAE,
    get_server_status,
    SERVER_STATUS_UPDATING,
)
from core.comfy_client import check_server
from task_manager import task_manager, Task
from utils.logger import get_logger
from ui_text import (
    COMFY_IMAGE_TAB_GENERATE,
    COMFY_IMAGE_HEADING,
    COMFY_IMAGE_INTRO,
    COMFY_IMAGE_POSITIVE_LABEL,
    COMFY_IMAGE_NEGATIVE_LABEL,
    COMFY_IMAGE_ASPECT_LABEL,
    COMFY_IMAGE_QUALITY_LABEL,
    COMFY_IMAGE_SEED_LABEL,
    COMFY_IMAGE_TURBO_LABEL,
    COMFY_IMAGE_TURBO_INFO,
    COMFY_IMAGE_LORA_LABEL,
    COMFY_IMAGE_MODELS_ACCORDION,
    COMFY_IMAGE_ADMIN_MODELS_NOTE,
    COMFY_IMAGE_UNET_LABEL,
    COMFY_IMAGE_CLIP_LABEL,
    COMFY_IMAGE_VAE_LABEL,
    COMFY_IMAGE_GENERATE_BTN,
    COMFY_IMAGE_STOP_BTN,
    COMFY_IMAGE_OUTPUT_LABEL,
    COMFY_IMAGE_TAB_HISTORY,
    COMFY_IMAGE_HISTORY_PREVIEW_LABEL,
    COMFY_IMAGE_HISTORY_MISSING,
    COMFY_IMAGE_MSG_SERVER_UPDATING,
    COMFY_IMAGE_MSG_NO_PROMPT,
    COMFY_IMAGE_MSG_SERVER_OFFLINE,
    COMFY_IMAGE_MSG_NO_LORA,
    COMFY_IMAGE_MSG_MISSING_DEFAULT,
    COMFY_IMAGE_MSG_STOPPED,
)

logger = get_logger("ComfyImageView")


def handle_anima_generate(
    positive_prompt: Optional[str],
    negative_prompt: Optional[str],
    aspect_ratio: str,
    quality_level: str,
    seed_val: Any,
    turbo: bool,
    lora: Optional[str],
    unet: Optional[str],
    clip: Optional[str],
    vae: Optional[str],
    is_admin: bool,
    device_id: Optional[str] = None,
    current_session_task: Optional[str] = None,
):
    """
    Generator：解析模型權限 → 算尺寸 → 建 ANIMA 任務進串列調度器，
    並持續 yield (進度 HTML, 圖片路徑, 任務 ID, 裝置 ID) 直到結束。
    """
    if not device_id:
        device_id = f"dev_{uuid.uuid4().hex[:6]}"

    if get_server_status() == SERVER_STATUS_UPDATING:
        yield build_progress_html(COMFY_IMAGE_MSG_SERVER_UPDATING), None, current_session_task, device_id
        return

    if not (positive_prompt or "").strip():
        yield build_progress_html(COMFY_IMAGE_MSG_NO_PROMPT), None, current_session_task, device_id
        return

    server_ok, msg = check_server()
    if not server_ok:
        yield build_progress_html(COMFY_IMAGE_MSG_SERVER_OFFLINE.format(msg)), None, current_session_task, device_id
        return

    models = resolve_anima_models(unet, clip, vae, lora, is_admin=is_admin)
    if turbo and not models["lora"]:
        yield build_progress_html(COMFY_IMAGE_MSG_NO_LORA), None, current_session_task, device_id
        return

    # 預設模型缺席（尚未下載/被改名）時提早給清楚訊息，而不是讓後端報節點錯誤
    for kind, default in (("unet", DEFAULT_ANIMA_UNET), ("clip", DEFAULT_ANIMA_CLIP), ("vae", DEFAULT_ANIMA_VAE)):
        if models[kind] == default and default not in list_comfy_models(kind):
            yield build_progress_html(COMFY_IMAGE_MSG_MISSING_DEFAULT.format(default)), None, current_session_task, device_id
            return

    width, height = calculate_dimensions(
        normalize_aspect_ratio(aspect_ratio, allow_original=False),
        quality_level_to_mp(quality_level),
        ANIMA_MULTIPLE,
    )
    try:
        seed = int(seed_val)
    except (TypeError, ValueError):
        seed = -1
    if seed < 0:
        seed = random.randint(1, 2**53)

    prompt_graph = build_anima_image_workflow(
        positive_prompt=positive_prompt,
        negative_prompt=negative_prompt or "",
        width=width,
        height=height,
        seed=seed,
        unet_name=models["unet"],
        clip_name=models["clip"],
        vae_name=models["vae"],
        turbo=bool(turbo),
        lora_name=models["lora"] or None,
    )

    task = task_manager.create_task(
        task_type="ANIMA",
        module=Task.MODULE_COMFY_IMAGE,
        prompt=positive_prompt.strip(),
        params={
            "positive": positive_prompt.strip(),
            "negative": (negative_prompt or "").strip(),
            "aspect_ratio": aspect_ratio,
            "quality": quality_level,
            "seed": seed,
            "turbo": bool(turbo),
            "lora": models["lora"],
            "unet": models["unet"],
            "clip": models["clip"],
            "vae": models["vae"],
            "width": width,
            "height": height,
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


class ComfyImageView(ComfyUIBaseView):
    """comfy 生圖模組（Anima）：文字 → 插畫圖片，ComfyUI Anima 工作流後端。"""

    def __init__(self):
        super().__init__(name="comfy_image", icon="🎨", title="comfyUI: anima image generator")
        self.tabs: Optional[gr.Tabs] = None
        self.positive_prompt: Optional[gr.Textbox] = None
        self.negative_prompt: Optional[gr.Textbox] = None
        self.aspect_ratio: Optional[gr.Dropdown] = None
        self.quality_level: Optional[gr.Dropdown] = None
        self.seed_input: Optional[gr.Number] = None
        self.turbo_toggle: Optional[gr.Checkbox] = None
        self.turbo_lora: Optional[gr.Dropdown] = None
        self.admin_models_accordion: Optional[gr.Accordion] = None
        self.unet_model: Optional[gr.Dropdown] = None
        self.clip_model: Optional[gr.Dropdown] = None
        self.vae_model: Optional[gr.Dropdown] = None
        self.generate_btn: Optional[gr.Button] = None
        self.stop_btn: Optional[gr.Button] = None
        self.status: Optional[gr.HTML] = None
        self.output_image: Optional[gr.Image] = None
        self.history_gallery = HistoryGalleryComponent(
            module=Task.MODULE_COMFY_IMAGE,
            output_kind="image",
            preview_label=COMFY_IMAGE_HISTORY_PREVIEW_LABEL,
            missing_msg=COMFY_IMAGE_HISTORY_MISSING,
        )
        self.admin_tab = ComfyImageAdminTab()

    def _model_choices(self):
        unets = list_comfy_models("unet", preferred=DEFAULT_ANIMA_UNET)
        clips = list_comfy_models("clip", preferred=DEFAULT_ANIMA_CLIP)
        vaes = list_comfy_models("vae", preferred=DEFAULT_ANIMA_VAE)
        loras = list_comfy_models("lora")
        return unets, clips, vaes, loras

    def render(self, session_ctx: Any) -> gr.Column:
        unets, clips, vaes, loras = self._model_choices()
        with gr.Column(visible=True) as self.container:
            with gr.Tabs() as self.tabs:
                with gr.Tab(COMFY_IMAGE_TAB_GENERATE):
                    gr.Markdown(COMFY_IMAGE_HEADING)
                    gr.Markdown(COMFY_IMAGE_INTRO)

                    with gr.Row():
                        with gr.Column(scale=1):
                            self.positive_prompt = gr.Textbox(
                                label=COMFY_IMAGE_POSITIVE_LABEL,
                                lines=8,
                                max_lines=20,
                            )
                            self.negative_prompt = gr.Textbox(
                                label=COMFY_IMAGE_NEGATIVE_LABEL,
                                lines=3,
                                max_lines=8,
                            )
                            with gr.Row():
                                self.aspect_ratio = gr.Dropdown(
                                    choices=list(T2V_ASPECT_RATIOS),
                                    value="1:1 (正方形)",
                                    label=COMFY_IMAGE_ASPECT_LABEL,
                                    filterable=False,
                                    scale=2,
                                )
                                self.quality_level = gr.Dropdown(
                                    choices=QUALITY_CHOICES,
                                    value="5 (1.0 MP - 標準推薦)",
                                    label=COMFY_IMAGE_QUALITY_LABEL,
                                    filterable=False,
                                    scale=2,
                                )
                                self.seed_input = gr.Number(
                                    value=-1,
                                    precision=0,
                                    label=COMFY_IMAGE_SEED_LABEL,
                                    scale=1,
                                )
                            with gr.Row():
                                self.turbo_toggle = gr.Checkbox(
                                    value=False,
                                    label=COMFY_IMAGE_TURBO_LABEL,
                                    info=COMFY_IMAGE_TURBO_INFO,
                                    scale=1,
                                )
                                self.turbo_lora = gr.Dropdown(
                                    choices=loras,
                                    value=loras[0] if loras else None,
                                    label=COMFY_IMAGE_LORA_LABEL,
                                    visible=False,
                                    filterable=False,
                                    scale=2,
                                )

                            # 模型下拉：預設隱藏，管理員由頁面 load 顯示
                            with gr.Accordion(
                                COMFY_IMAGE_MODELS_ACCORDION, open=False, visible=False
                            ) as self.admin_models_accordion:
                                gr.Markdown(COMFY_IMAGE_ADMIN_MODELS_NOTE)
                                with gr.Row():
                                    self.unet_model = gr.Dropdown(
                                        choices=unets,
                                        value=DEFAULT_ANIMA_UNET,
                                        label=COMFY_IMAGE_UNET_LABEL,
                                        filterable=True,
                                        allow_custom_value=True,
                                    )
                                    self.clip_model = gr.Dropdown(
                                        choices=clips,
                                        value=DEFAULT_ANIMA_CLIP,
                                        label=COMFY_IMAGE_CLIP_LABEL,
                                        filterable=True,
                                        allow_custom_value=True,
                                    )
                                    self.vae_model = gr.Dropdown(
                                        choices=vaes,
                                        value=DEFAULT_ANIMA_VAE,
                                        label=COMFY_IMAGE_VAE_LABEL,
                                        filterable=True,
                                        allow_custom_value=True,
                                    )

                            self.generate_btn = gr.Button(
                                COMFY_IMAGE_GENERATE_BTN,
                                variant="primary",
                                elem_classes=["primary-btn"],
                            )
                            self.stop_btn = gr.Button(
                                COMFY_IMAGE_STOP_BTN,
                                variant="stop",
                                visible=False,
                                elem_classes=["primary-btn"],
                            )

                        with gr.Column(scale=1):
                            self.status = gr.HTML(value=build_progress_html(None))
                            self.output_image = gr.Image(
                                label=COMFY_IMAGE_OUTPUT_LABEL,
                                type="filepath",
                                interactive=False,
                            )

                with gr.Tab(COMFY_IMAGE_TAB_HISTORY):
                    self.history_gallery.render()

                self.admin_tab.render(session_ctx)
        return self.container

    def refresh_model_updates(self):
        """重新掃描 F:/Comfy_models 四型別模型，回各下拉的 gr.update。"""
        unets, clips, vaes, loras = self._model_choices()
        # 只在「還沒選到清單裡」時才動 value，避免重掃把管理員現選的值蓋掉
        def upd(choices, default, keep):
            if not choices:
                return gr.update(choices=choices, value=None)
            if keep in choices:
                return gr.update(choices=choices, value=keep)
            return gr.update(choices=choices, value=choices[0])
        return (
            upd(unets, DEFAULT_ANIMA_UNET, getattr(self.unet_model, "value", None)),
            upd(clips, DEFAULT_ANIMA_CLIP, getattr(self.clip_model, "value", None)),
            upd(vaes, DEFAULT_ANIMA_VAE, getattr(self.vae_model, "value", None)),
            upd(loras, None, getattr(self.turbo_lora, "value", None)),
        )

    def register_events(self, session_ctx: Any, poll_timer: Optional[gr.Timer] = None) -> None:
        # turbo 開關 ⇄ LoRA 下拉可見性
        if self.turbo_toggle and self.turbo_lora:
            self.turbo_toggle.change(
                lambda t: gr.update(visible=bool(t)),
                inputs=[self.turbo_toggle],
                outputs=[self.turbo_lora],
            )

        def generate_wrapper(positive, negative, aspect, quality, seed, turbo, lora,
                             unet, clip, vae, session_task, device_id, request: gr.Request = None):
            is_admin = AdminManager.is_super_user(request, device_id)
            for progress_html, image_out, task_id, dev_id in handle_anima_generate(
                positive_prompt=positive,
                negative_prompt=negative,
                aspect_ratio=aspect,
                quality_level=quality,
                seed_val=seed,
                turbo=turbo,
                lora=lora,
                unet=unet,
                clip=clip,
                vae=vae,
                is_admin=is_admin,
                device_id=device_id,
                current_session_task=session_task,
            ):
                yield progress_html, image_out, task_id, dev_id

        if self.generate_btn:
            self.generate_btn.click(
                lambda: (gr.update(visible=False), gr.update(visible=True)),
                outputs=[self.generate_btn, self.stop_btn],
            ).then(
                generate_wrapper,
                inputs=[
                    self.positive_prompt,
                    self.negative_prompt,
                    self.aspect_ratio,
                    self.quality_level,
                    self.seed_input,
                    self.turbo_toggle,
                    self.turbo_lora,
                    self.unet_model,
                    self.clip_model,
                    self.vae_model,
                    session_ctx.session_task_state,
                    session_ctx.device_id_state,
                ],
                outputs=[
                    self.status,
                    self.output_image,
                    session_ctx.session_task_state,
                    session_ctx.device_id_state,
                ],
                api_name="handle_anima_generate",
                concurrency_limit=None,
            ).then(
                lambda: (gr.update(visible=True), gr.update(visible=False)),
                outputs=[self.generate_btn, self.stop_btn],
            )

        def handle_stop(device_id):
            task_manager.interrupt_device_tasks(device_id, module=Task.MODULE_COMFY_IMAGE)
            return (
                build_progress_html(COMFY_IMAGE_MSG_STOPPED),
                gr.update(visible=True),
                gr.update(visible=False),
            )

        if self.stop_btn:
            self.stop_btn.click(
                handle_stop,
                inputs=[session_ctx.device_id_state],
                outputs=[self.status, self.generate_btn, self.stop_btn],
                api_name="handle_stop_anima",
            )

        def poll_progress(device_id, session_task_id):
            if not device_id:
                return gr.update(), gr.update(), gr.update(), gr.update(), gr.update()

            task = task_manager.get_active_task_for_device(device_id, module=Task.MODULE_COMFY_IMAGE)
            if not task:
                task = task_manager.get_task(session_task_id, device_id=device_id, module=Task.MODULE_COMFY_IMAGE)
            if not task:
                return gr.update(), gr.update(), gr.update(), gr.update(), gr.update()

            if task.status == "completed":
                html = build_progress_html(task)
                history_choices = get_history_dropdown_choices(device_id, module=Task.MODULE_COMFY_IMAGE)
                return (
                    html,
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
                    self.output_image,
                    self.generate_btn,
                    self.stop_btn,
                    self.history_gallery.dropdown,
                ],
            )

        # 管理分頁的重新掃描按鈕：同步刷新生成頁的四個模型下拉
        if self.admin_tab.scan_btn:
            self.admin_tab.scan_btn.click(
                lambda: self.refresh_model_updates(),
                outputs=[self.unet_model, self.clip_model, self.vae_model, self.turbo_lora],
            )

        self.history_gallery.register_events(session_ctx.device_id_state)
        self.admin_tab.register_events(session_ctx)
