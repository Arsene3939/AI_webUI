"""
comfy 生圖（Anima Base v1.0）API graph 產生器測試（Spec 2026-11-21）。
對照來源：ComfyUI (1)/user/default/workflows/image_anima_base_v1.json 群節點
「Text to Image (Anima Base v1.0)」拓撲：turbo 與否決定 LoraLoaderModelOnly 插不插、
steps/cfg 數值；其餘固定 euler/simple/denoise 1.0、CLIPLoader type=stable_diffusion。
"""
from views.comfy_image.workflow_builder import (
    build_anima_image_workflow,
    ANIMA_CLIP_TYPE,
    ANIMA_STEPS_NORMAL,
    ANIMA_CFG_NORMAL,
    ANIMA_STEPS_TURBO,
    ANIMA_CFG_TURBO,
)


def _common(**over):
    kw = dict(
        positive_prompt="a cat",
        negative_prompt="blurry",
        width=1024,
        height=1024,
        seed=42,
        unet_name="anima-base-v1.0.safetensors",
        clip_name="qwen_3_06b_base.safetensors",
        vae_name="qwen_image_vae.safetensors",
    )
    kw.update(over)
    return build_anima_image_workflow(**kw)


class TestAnimaWorkflow:
    def test_normal_mode_topology(self):
        graph = _common()
        # 原工作流的內部 id 保留，方便與 JSON 對照
        for nid in ("78", "71", "72", "74", "77", "75", "76", "73", "46"):
            assert nid in graph
        assert "83" not in graph  # 非 turbo 不插 LoRA 節點
        assert graph["78"]["class_type"] == "UNETLoader"
        assert graph["76"]["inputs"]["model"] == ["78", 0]
        assert graph["71"]["inputs"]["type"] == ANIMA_CLIP_TYPE
        assert graph["77"]["inputs"]["text"] == "a cat"
        assert graph["75"]["inputs"]["text"] == "blurry"
        assert graph["74"]["inputs"]["width"] == 1024
        assert graph["74"]["inputs"]["height"] == 1024
        assert graph["46"]["class_type"] == "SaveImage"
        assert graph["46"]["inputs"]["filename_prefix"] == "image/Anima"

    def test_normal_mode_sampler_values(self):
        ks = _common()["76"]["inputs"]
        assert (ks["steps"], ks["cfg"]) == (ANIMA_STEPS_NORMAL, ANIMA_CFG_NORMAL)
        assert ks["sampler_name"] == "euler"
        assert ks["scheduler"] == "simple"
        assert ks["denoise"] == 1.0
        assert ks["seed"] == 42
        assert ks["positive"] == ["77", 0]
        assert ks["negative"] == ["75", 0]
        assert ks["latent_image"] == ["74", 0]

    def test_turbo_mode_inserts_lora_and_switches_params(self):
        graph = _common(turbo=True, lora_name="anima-turbo-lora-v0.2.safetensors")
        assert graph["83"]["class_type"] == "LoraLoaderModelOnly"
        assert graph["83"]["inputs"]["model"] == ["78", 0]
        assert graph["83"]["inputs"]["strength_model"] == 1.0
        assert graph["76"]["inputs"]["model"] == ["83", 0]
        ks = graph["76"]["inputs"]
        assert (ks["steps"], ks["cfg"]) == (ANIMA_STEPS_TURBO, ANIMA_CFG_TURBO)

    def test_turbo_without_lora_file_falls_back_to_normal(self):
        """LoRA 檔還沒下載（清單空）時呼叫端會給空 lora_name：graph 退回一般模式，
        不會塞出 lora_name="" 讓後端找不到檔。"""
        graph = _common(turbo=True, lora_name=None)
        assert "83" not in graph
        ks = graph["76"]["inputs"]
        assert (ks["steps"], ks["cfg"]) == (ANIMA_STEPS_NORMAL, ANIMA_CFG_NORMAL)

    def test_seed_and_numbers_are_ints(self):
        graph = _common(seed="7", width="1040", height="1008")
        assert graph["76"]["inputs"]["seed"] == 7
        assert graph["74"]["inputs"]["width"] == 1040
        assert graph["74"]["inputs"]["height"] == 1008
