"""
ComfyUI API workflow graph builder for comfy 生圖（Anima Base v1.0）。

直接參考並逐條核對過這支 UI 工作流的群節點定義（definitions.subgraphs）：
F:\\program_file\\Comfy-Desktop\\ComfyUI-Installs\\ComfyUI (1)\\ComfyUI\\user\\default\\workflows\\image_anima_base_v1.json
群節點「Text to Image (Anima Base v1.0)」拓撲：
  CLIPLoader(stable_diffusion) → CLIPTextEncode×2
  VAELoader → VAEDecode；EmptyLatentImage → KSampler
  UNETLoader → [LoraLoaderModelOnly] →(ComfySwitchNode)→ KSampler.model
  PrimitiveInt/Float + Switch：turbo 開關決定 steps/cfg
API 提交沒有群節點，Switch/Primitive 全部由本模組在 Python 端評算：
  turbo=True  → 插入 LoraLoaderModelOnly（strength 1.0）、steps=8、cfg=1.0
  turbo=False → UNETLoader 直接進 KSampler、steps=30、cfg=4.0
sampler_name/scheduler/denoise 固定 euler/simple/1.0（與原工作流一致）。
解析度由 config.calculate_dimensions（multiple=16）算好後直接塞數值。
"""
from typing import Any, Dict, Optional

ANIMA_CLIP_TYPE = "stable_diffusion"
ANIMA_SAMPLER_NAME = "euler"
ANIMA_SCHEDULER = "simple"
ANIMA_STEPS_NORMAL = 30
ANIMA_CFG_NORMAL = 4.0
ANIMA_STEPS_TURBO = 8
ANIMA_CFG_TURBO = 1.0
ANIMA_MULTIPLE = 16  # 原工作流 ResolutionSelector 的 multiple 值


class AnimaImageWorkflowBuilder:
    """Anima 文生圖的 ComfyUI API prompt graph。"""

    def __init__(
        self,
        positive_prompt: str,
        negative_prompt: str,
        width: int,
        height: int,
        seed: int,
        unet_name: str,
        clip_name: str,
        vae_name: str,
        turbo: bool = False,
        lora_name: Optional[str] = None,
        filename_prefix: str = "image/Anima",
    ):
        self.positive_prompt = positive_prompt
        self.negative_prompt = negative_prompt
        self.width = int(width)
        self.height = int(height)
        self.seed = int(seed)
        self.unet_name = unet_name
        self.clip_name = clip_name
        self.vae_name = vae_name
        # turbo 需要實際存在的 LoRA；沒給或空字串時退回一般模式（不插 LoRA 節點）
        self.turbo = bool(turbo) and bool(lora_name)
        self.lora_name = lora_name
        self.filename_prefix = filename_prefix

    def build(self) -> Dict[str, Any]:
        """
        節點編號對到原工作流的內部 id，方便與 image_anima_base_v1.json 對照除錯：
          78 UNETLoader / 83 LoraLoaderModelOnly（turbo）/ 71 CLIPLoader
          77 CLIPTextEncode(正) / 75 CLIPTextEncode(負) / 74 EmptyLatentImage
          76 KSampler / 73 VAEDecode / 72 VAELoader / 46 SaveImage
        """
        model_from: Any = ["78", 0]
        graph: Dict[str, Any] = {
            "78": {
                "class_type": "UNETLoader",
                "inputs": {"unet_name": self.unet_name, "weight_default": "default"},
            },
            "71": {
                "class_type": "CLIPLoader",
                "inputs": {"clip_name": self.clip_name, "type": ANIMA_CLIP_TYPE, "device": "default"},
            },
            "72": {
                "class_type": "VAELoader",
                "inputs": {"vae_name": self.vae_name},
            },
            "74": {
                "class_type": "EmptyLatentImage",
                "inputs": {"width": self.width, "height": self.height, "batch_size": 1},
            },
            "77": {
                "class_type": "CLIPTextEncode",
                "inputs": {"clip": ["71", 0], "text": self.positive_prompt},
            },
            "75": {
                "class_type": "CLIPTextEncode",
                "inputs": {"clip": ["71", 0], "text": self.negative_prompt},
            },
        }
        if self.turbo:
            graph["83"] = {
                "class_type": "LoraLoaderModelOnly",
                "inputs": {
                    "model": ["78", 0],
                    "lora_name": self.lora_name,
                    "strength_model": 1.0,
                },
            }
            model_from = ["83", 0]
            steps, cfg = ANIMA_STEPS_TURBO, ANIMA_CFG_TURBO
        else:
            steps, cfg = ANIMA_STEPS_NORMAL, ANIMA_CFG_NORMAL

        graph["76"] = {
            "class_type": "KSampler",
            "inputs": {
                "model": model_from,
                "seed": self.seed,
                "steps": steps,
                "cfg": cfg,
                "sampler_name": ANIMA_SAMPLER_NAME,
                "scheduler": ANIMA_SCHEDULER,
                "positive": ["77", 0],
                "negative": ["75", 0],
                "latent_image": ["74", 0],
                "denoise": 1.0,
            },
        }
        graph["73"] = {
            "class_type": "VAEDecode",
            "inputs": {"samples": ["76", 0], "vae": ["72", 0]},
        }
        graph["46"] = {
            "class_type": "SaveImage",
            "inputs": {"images": ["73", 0], "filename_prefix": self.filename_prefix},
        }
        return graph


def build_anima_image_workflow(
    positive_prompt: str,
    negative_prompt: str,
    width: int,
    height: int,
    seed: int,
    unet_name: str,
    clip_name: str,
    vae_name: str,
    turbo: bool = False,
    lora_name: Optional[str] = None,
    filename_prefix: str = "image/Anima",
) -> Dict[str, Any]:
    """Helper：組好 Anima 文生圖 API graph。"""
    return AnimaImageWorkflowBuilder(
        positive_prompt=positive_prompt,
        negative_prompt=negative_prompt,
        width=width,
        height=height,
        seed=seed,
        unet_name=unet_name,
        clip_name=clip_name,
        vae_name=vae_name,
        turbo=turbo,
        lora_name=lora_name,
        filename_prefix=filename_prefix,
    ).build()
