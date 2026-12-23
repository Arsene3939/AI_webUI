"""
Configuration and helper functions for MiniMax-H3 ComfyUI Gradio WebUI.
"""
import json
import socket
import os
import math
import re
import threading
from typing import Tuple, Dict, Any, Union, Optional, List
from PIL import Image

# Server connection
if "NO_PROXY" not in os.environ:
    os.environ["NO_PROXY"] = "127.0.0.1,localhost"
elif "127.0.0.1" not in os.environ["NO_PROXY"]:
    os.environ["NO_PROXY"] = f"127.0.0.1,localhost,{os.environ['NO_PROXY']}"

COMFY_SERVER_URL = os.environ.get("COMFY_SERVER_URL", "http://127.0.0.1:8188")
COMFY_WS_URL = COMFY_SERVER_URL.replace("http://", "ws://").replace("https://", "wss://")

# Gradio WebUI Host and Port
WEBUI_HOST = os.environ.get("WEBUI_HOST", "0.0.0.0")
WEBUI_PORT = int(os.environ.get("WEBUI_PORT", "7860"))
# 優雅關閉上限（秒）：关闭/Ctrl+C/auto-reload 時，uvicorn 最多等这么久就強制收掉
# 殘留的瀏覽器長連線（SSE/WebSocket）。沒有這個上限時，gradio 分頁的長連線會讓
# 服務永遠卡在 "Waiting for connections to close" → auto-reload 卡死（Spec 2026-11-01 任務 1）。
WEBUI_SHUTDOWN_TIMEOUT = int(os.environ.get("WEBUI_SHUTDOWN_TIMEOUT", "5"))

# 管理頁「電腦關機」倒數秒數（Spec 2026-11-02 第 2 輪任務 1）：
# 點下關機後 shutdown /s /t N，這段緩衝讓管理員可用「取消關機」(shutdown /a) 中止。
ADMIN_PC_SHUTDOWN_DELAY_S = int(os.environ.get("ADMIN_PC_SHUTDOWN_DELAY_S", "15"))

# Server Operation Status Flag
SERVER_STATUS_OK = "OK"
SERVER_STATUS_UPDATING = "UPDATING"
SERVER_STATUS = SERVER_STATUS_OK
SERVER_STATUS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".server_status")

def get_server_status() -> str:
    """Returns current server operation status ('OK' or 'UPDATING')."""
    test_override = os.environ.get("TEST_OVERRIDE_STATUS")
    if test_override in (SERVER_STATUS_OK, SERVER_STATUS_UPDATING):
        return test_override
    if os.path.exists(SERVER_STATUS_FILE):
        try:
            with open(SERVER_STATUS_FILE, "r", encoding="utf-8") as f:
                content = f.read().strip()
                if content in (SERVER_STATUS_OK, SERVER_STATUS_UPDATING):
                    return content
        except Exception:
            pass
    return os.environ.get("SERVER_STATUS", SERVER_STATUS)

def set_server_status(status: str):
    """Sets current server operation status ('OK' or 'UPDATING')."""
    global SERVER_STATUS
    SERVER_STATUS = status
    os.environ["SERVER_STATUS"] = status
    try:
        with open(SERVER_STATUS_FILE, "w", encoding="utf-8") as f:
            f.write(status)
    except Exception:
        pass


# Startup System Resource Thresholds (Spec Task 2)
MIN_STARTUP_RAM_GB = float(os.environ.get("MIN_STARTUP_RAM_GB", "50.0"))
MAX_STARTUP_GPU_UTIL = float(os.environ.get("MAX_STARTUP_GPU_UTIL", "40.0"))
MIN_STARTUP_VRAM_GB = float(os.environ.get("MIN_STARTUP_VRAM_GB", "6.0"))

# Default Models (MiniMax-H3)
DEFAULT_UNET = "minimax_h3_fl2va_pruned_int8_convrot.safetensors"
DEFAULT_CLIP = "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
DEFAULT_VIDEO_VAE = "minimax_h3_video_vae_fp16.safetensors"
DEFAULT_AUDIO_VAE = "minimax_h3_audio_vae_fp32.safetensors"

# ── 模型檔案掃描（Spec 2026-11-02：管理員專屬模型選擇）──────────────────────
# 根目錄對應 ComfyUI 的 extra_model_paths.yaml（base_path + 各型別資料夾）。
COMFY_MODELS_DIR = os.environ.get("COMFY_MODELS_DIR", r"F:/Comfy_models")
COMFY_MODEL_SEARCH_DIRS: Dict[str, Tuple[str, ...]] = {
    "unet": ("diffusion_models", "unet"),
    "clip": ("text_encoders", "clip"),
    "vae": ("vae",),
    # comfy 生圖頁的 turbo LoRA（Spec 2026-11-21）
    "lora": ("loras",),
}
_MODEL_FILE_EXTS = (".safetensors", ".ckpt", ".pt", ".pth", ".pkl", ".bin")


def list_comfy_models(kind: str, preferred: Optional[str] = None) -> List[str]:
    """掃描某型別（unet／clip／vae）資料夾，回傳 ComfyUI 相對路徑格式（含子資料夾）的檔名清單。
    多個根目錄（如 diffusion_models ＋ unet）結果去重；`preferred` 存在時排最前。"""
    roots = COMFY_MODEL_SEARCH_DIRS.get(kind, ())
    found: set = set()
    for sub in roots:
        root = os.path.join(COMFY_MODELS_DIR, sub)
        if not os.path.isdir(root):
            continue
        try:
            for dirpath, _dirnames, filenames in os.walk(root):
                for fn in filenames:
                    if fn.lower().endswith(_MODEL_FILE_EXTS):
                        rel = os.path.relpath(os.path.join(dirpath, fn), root)
                        found.add(rel.replace(os.sep, "/"))
        except Exception:
            pass
    models = sorted(found)
    if preferred and preferred in models:
        models.remove(preferred)
        models.insert(0, preferred)
    return models


def resolve_model_names(unet: Optional[str], clip: Optional[str],
                        video_vae: Optional[str], audio_vae: Optional[str],
                        is_admin: bool) -> Dict[str, str]:
    """生成前模型把關：非管理員、值為空、或值不在實際掃描到的清單內（防任意路徑注入），
    一律退回寫死的 DEFAULT_*。只有管理員的合法選擇會被採用。"""
    def pick(name: Optional[str], kind: str, default: str) -> str:
        if not is_admin or not name or not isinstance(name, str):
            return default
        return name if name in list_comfy_models(kind) else default

    return {
        "unet": pick(unet, "unet", DEFAULT_UNET),
        "clip": pick(clip, "clip", DEFAULT_CLIP),
        "video_vae": pick(video_vae, "vae", DEFAULT_VIDEO_VAE),
        "audio_vae": pick(audio_vae, "vae", DEFAULT_AUDIO_VAE),
    }

# Aspect Ratios and Megapixels calculation
ORIGINAL_RATIO_LABEL = "原圖比例 (自動對齊)"

ASPECT_RATIOS: Dict[str, Tuple[int, int]] = {
    "16:9 (橫向風景)": (16, 9),
    "9:16 (直向手機)": (9, 16),
    "1:1 (正方形)": (1, 1),
    "4:3 (標準比例)": (4, 3),
    "3:4 (直向比例)": (3, 4),
    "21:9 (超寬電影)": (21, 9),
}

# Image-based generation choices (I2V, R2V): defaults to auto-aligning original image ratio
I2V_ASPECT_RATIOS: list[str] = [
    ORIGINAL_RATIO_LABEL,
    "16:9 (橫向風景)",
    "9:16 (直向手機)",
    "1:1 (正方形)",
    "4:3 (標準比例)",
    "3:4 (直向比例)",
    "21:9 (超寬電影)",
]

# Text-based generation choices (T2V): standard fixed ratios
T2V_ASPECT_RATIOS: list[str] = [
    "16:9 (橫向風景)",
    "9:16 (直向手機)",
    "1:1 (正方形)",
    "4:3 (標準比例)",
    "3:4 (直向比例)",
    "21:9 (超寬電影)",
]

MEGAPIXEL_CHOICES = [0.2, 0.4, 0.6, 0.8, 1.0, 1.2, 1.4, 1.6, 1.8, 2.0]
DEFAULT_MEGAPIXELS = 1.0
DEFAULT_MULTIPLE = 32

# Quality Levels mapping (1~10 corresponding to 0.2MP~2.0MP)
QUALITY_LEVEL_TO_MP: Dict[int, float] = {
    1: 0.2,
    2: 0.4,
    3: 0.6,
    4: 0.8,
    5: 1.0,
    6: 1.2,
    7: 1.4,
    8: 1.6,
    9: 1.8,
    10: 2.0,
}

QUALITY_CHOICES = [
    "1 (0.2 MP - 極速預覽)",
    "2 (0.4 MP - 快速生成)",
    "3 (0.6 MP - 流暢體驗)",
    "4 (0.8 MP - 均衡畫質)",
    "5 (1.0 MP - 標準推薦)",
    "6 (1.2 MP - 高畫質)",
    "7 (1.4 MP - 優質畫質)",
    "8 (1.6 MP - 超高畫質)",
    "9 (1.8 MP - 旗艦細緻)",
    "10 (2.0 MP - 極致高解析)",
]
DEFAULT_QUALITY_LEVEL = "1 (0.2 MP - 極速預覽)"


def normalize_quality_choice(val: Any) -> str:
    """
    Normalizes any quality value (string descriptor, legacy preset string,
    megapixels float, or level int) to a guaranteed valid element of QUALITY_CHOICES.
    """
    if not val:
        return DEFAULT_QUALITY_LEVEL

    # 1. Exact match with current choices
    if isinstance(val, str) and val in QUALITY_CHOICES:
        return val

    # 2. Integer level matching (1..10)
    if isinstance(val, int) and 1 <= val <= len(QUALITY_CHOICES):
        return QUALITY_CHOICES[val - 1]

    val_str = str(val).strip()

    # 3. Plain integer string e.g. "1" .. "10"
    if val_str.isdigit():
        num = int(val_str)
        if 1 <= num <= len(QUALITY_CHOICES):
            return QUALITY_CHOICES[num - 1]

    # 4. Extract MP float from string or number and find closest choice.
    #    NB: quality_level_to_mp() silently falls back to 1.0 MP for garbage, which used to
    #    make the DEFAULT fallback below unreachable for strings (garbage mapped to the 1.0 MP
    #    tier regardless of DEFAULT_QUALITY_LEVEL). Parse strictly here instead so unknown
    #    values actually land on the configured default.
    mp = _parse_mp_strict(val)
    if mp is not None:
        return min(QUALITY_CHOICES, key=lambda c: abs(quality_level_to_mp(c) - mp))

    return DEFAULT_QUALITY_LEVEL


def _parse_mp_strict(val: Any) -> Optional[float]:
    """MP interpretation that returns None (not a silent 1.0) for unrecognizable values."""
    if isinstance(val, float):
        return val
    if isinstance(val, str):
        # Explicit MP mention, e.g. "1.0 MP" or legacy "3 (1.0 MP - 標準)"
        m = re.search(r"(\d+(?:\.\d+)?)\s*MP", val, re.IGNORECASE)
        if m:
            return float(m.group(1))
        cleaned = val.strip()
        try:
            return float(cleaned)  # bare MP number e.g. "1.5"
        except ValueError:
            return None
    return None


def normalize_aspect_ratio(val: Any, default_ar: str = "16:9 (橫向風景)", allow_original: bool = True) -> str:
    """
    Normalizes any aspect ratio string (exact key, prefix, legacy format, or dimension)
    to a guaranteed valid element of ASPECT_RATIOS.keys() or ORIGINAL_RATIO_LABEL.
    """
    if not val:
        return default_ar

    val_str = str(val).strip()

    # 0. Check for Original Ratio / Auto-alignment label
    if allow_original and (val_str == ORIGINAL_RATIO_LABEL or "原圖" in val_str or "自動" in val_str):
        return ORIGINAL_RATIO_LABEL

    # 1. Exact match with standard ratios
    if val_str in ASPECT_RATIOS:
        return val_str

    # 2. Check if starts with rw:rh e.g. "16:9", "9:16", "1:1", etc.
    for k, (rw, rh) in ASPECT_RATIOS.items():
        if val_str.startswith(f"{rw}:{rh}"):
            return k

    # 3. Legacy resolution presets (e.g., "16:9 橫向風景 (1344 x 768)")
    for k in ASPECT_RATIOS:
        prefix = k.split()[0]  # e.g. "16:9"
        if prefix in val_str:
            return k

    return default_ar


def normalize_sampler(val: Any) -> str:
    """Guarantees returned sampler is in SAMPLER_CHOICES."""
    if val and isinstance(val, str) and val in SAMPLER_CHOICES:
        return val
    return SAMPLER_CHOICES[0]


def normalize_scheduler(val: Any) -> str:
    """Guarantees returned scheduler is in SCHEDULER_CHOICES."""
    if val and isinstance(val, str) and val in SCHEDULER_CHOICES:
        return val
    return SCHEDULER_CHOICES[0]


def set_comfy_server_url(url: str):
    """Dynamically updates the ComfyUI server URL and syncs imported references.

    Attribute-name scan (not a hardcoded module list): after the core/ + task_manager/
    package splits, `from config import COMFY_SERVER_URL` copies live in
    core.comfy_client, components.comfy_toolbar and every task_manager submodule —
    a fixed name list silently went stale and e2e traffic hit the default 8188.
    Scanning loaded modules keeps working no matter where files move next."""
    global COMFY_SERVER_URL, COMFY_WS_URL
    COMFY_SERVER_URL = url
    COMFY_WS_URL = url.replace("http://", "ws://").replace("https://", "wss://")
    import sys
    for mod in list(sys.modules.values()):
        if mod is None or getattr(mod, "__name__", "") == __name__:
            continue
        mod_vars = getattr(mod, "__dict__", None)
        if not isinstance(mod_vars, dict):
            continue
        if "COMFY_SERVER_URL" in mod_vars:
            mod_vars["COMFY_SERVER_URL"] = url
        if "COMFY_WS_URL" in mod_vars:
            mod_vars["COMFY_WS_URL"] = COMFY_WS_URL



def quality_level_to_mp(level_val: Any) -> float:
    """Converts a quality level (1~10 or string descriptor) or float to megapixels float."""
    # If float passed directly (e.g. 1.0, 0.5, 1.25)
    if isinstance(level_val, float):
        return level_val

    # If int 1..10 passed
    if isinstance(level_val, int) and level_val in QUALITY_LEVEL_TO_MP:
        return QUALITY_LEVEL_TO_MP[level_val]

    if isinstance(level_val, str):
        # Check if contains MP e.g. "1.0 MP", "5 (1.0 MP - 標準推薦)"
        m = re.search(r"(\d+(?:\.\d+)?)\s*MP", level_val, re.IGNORECASE)
        if m:
            return float(m.group(1))
        # Plain digit string e.g. "1".."10"
        cleaned = level_val.strip()
        if cleaned.isdigit() and int(cleaned) in QUALITY_LEVEL_TO_MP:
            return QUALITY_LEVEL_TO_MP[int(cleaned)]
        try:
            return float(cleaned)
        except Exception:
            pass

    return 1.0


def calculate_dimensions_adaptive_ratio(
    orig_w: int,
    orig_h: int,
    target_mp: Any = 1.0,
    multiple: int = DEFAULT_MULTIPLE,
) -> Tuple[int, int]:
    """
    Given original image width and height, calculates legal video output dimensions (w, h)
    whose aspect ratio matches orig_w / orig_h with minimal distortion (typically < 0.3% error),
    while strictly aligning w and h to multiples of `multiple` (default 32) and targeting `target_mp`.
    """
    if orig_w <= 0 or orig_h <= 0:
        return calculate_dimensions("16:9 (橫向風景)", target_mp, multiple)

    r = float(orig_w) / float(orig_h)
    mp_float = quality_level_to_mp(target_mp)
    target_area = float(mp_float) * 1_000_000.0

    raw_h = math.sqrt(target_area / r)
    raw_w = raw_h * r

    base_w_m = round(raw_w / multiple)
    base_h_m = round(raw_h / multiple)

    best_w, best_h = None, None
    best_score = float("inf")

    # Grid search across neighboring multiples within +/- 3 steps
    for dw in range(-3, 4):
        w = int((base_w_m + dw) * multiple)
        if w < multiple:
            continue
        for dh in range(-3, 4):
            h = int((base_h_m + dh) * multiple)
            if h < multiple:
                continue
            area = float(w * h)
            area_err = abs(area - target_area) / target_area
            # Allow up to 18% variance around the target area to find best aspect match
            if area_err > 0.18:
                continue
            ratio_err = abs((float(w) / float(h)) - r) / r
            score = ratio_err * 100.0 + area_err
            if score < best_score:
                best_score = score
                best_w, best_h = w, h

    if best_w is None:
        best_w = max(multiple, int(round(raw_w / multiple) * multiple))
        best_h = max(multiple, int(round(raw_h / multiple) * multiple))

    return best_w, best_h


def calculate_dimensions_from_image(
    image_input: Any,
    quality_level: Any = 1.0,
    multiple: int = DEFAULT_MULTIPLE,
) -> Tuple[int, int]:
    """
    Extracts width and height from an image (filepath, PIL Image, or tuple (w, h)),
    and returns mathematically optimal, distortion-free output video dimensions.
    """
    if not image_input:
        return calculate_dimensions("16:9 (橫向風景)", quality_level, multiple)

    orig_w, orig_h = None, None
    if isinstance(image_input, (tuple, list)) and len(image_input) >= 2:
        orig_w, orig_h = int(image_input[0]), int(image_input[1])
    elif hasattr(image_input, "size"):  # PIL Image
        orig_w, orig_h = image_input.size
    elif isinstance(image_input, str) and os.path.exists(image_input):
        try:
            with Image.open(image_input) as im:
                orig_w, orig_h = im.size
        except Exception:
            pass

    if orig_w and orig_h and orig_w > 0 and orig_h > 0:
        return calculate_dimensions_adaptive_ratio(orig_w, orig_h, quality_level, multiple)

    return calculate_dimensions("16:9 (橫向風景)", quality_level, multiple)


def calculate_dimensions(
    aspect_ratio: str,
    megapixels: Any = 1.0,
    multiple: int = DEFAULT_MULTIPLE,
    image_input: Any = None,
) -> Tuple[int, int]:
    """
    Calculates width and height from aspect ratio string and megapixels (or quality level 1~10),
    snapping dimensions to the nearest multiple (typically 32 for MiniMax-H3).
    If aspect_ratio is '原圖比例 (自動對齊)', extracts image_input dimensions and computes adaptive match.
    """
    if aspect_ratio == ORIGINAL_RATIO_LABEL or "原圖" in str(aspect_ratio) or "自動" in str(aspect_ratio):
        if image_input is not None:
            return calculate_dimensions_from_image(image_input, megapixels, multiple)
        # If no image provided yet, default to standard 16:9 canvas
        aspect_ratio = "16:9 (橫向風景)"

    ratio_val = None
    for k, (rw, rh) in ASPECT_RATIOS.items():
        if aspect_ratio == k or aspect_ratio.startswith(f"{rw}:{rh}"):
            ratio_val = rw / rh
            break

    if ratio_val is None:
        try:
            clean_ar = aspect_ratio.split()[0]
            parts = clean_ar.split(":")
            ratio_val = float(parts[0]) / float(parts[1])
        except Exception:
            ratio_val = 16.0 / 9.0

    mp_float = quality_level_to_mp(megapixels)
    total_pixels = float(mp_float) * 1_000_000
    raw_h = math.sqrt(total_pixels / ratio_val)
    raw_w = raw_h * ratio_val

    w = max(multiple, int(round(raw_w / multiple) * multiple))
    h = max(multiple, int(round(raw_h / multiple) * multiple))
    return w, h


def find_nearest_aspect_ratio(orig_w: int, orig_h: int) -> str:
    """Given raw image dimensions, finds the closest standard aspect ratio preset."""
    if orig_h <= 0:
        return "16:9 (橫向風景)"
    target_ratio = orig_w / orig_h
    best_key = "16:9 (橫向風景)"
    min_diff = float("inf")
    for key, (rw, rh) in ASPECT_RATIOS.items():
        std_ratio = rw / rh
        diff = abs(target_ratio - std_ratio)
        if diff < min_diff:
            min_diff = diff
            best_key = key
    return best_key


# Legacy Resolution Presets for backward compatibility
RESOLUTION_PRESETS = {
    "16:9 橫向風景 (1344 x 768)": (1344, 768),
    "9:16 直向手機 (768 x 1344)": (768, 1344),
    "16:9 中解析 (1152 x 640)": (1152, 640),
    "9:16 中解析 (640 x 1152)": (640, 1152),
    "1:1 正方形 (1024 x 1024)": (1024, 1024),
    "4:3 標準比例 (1024 x 768)": (1024, 768),
    "3:4 直向比例 (768 x 1024)": (768, 1024),
    "自訂尺寸 (使用下方滑桿)": (None, None),
}

# Sampler & Scheduler Options
SAMPLER_CHOICES = ["res_multistep", "euler", "heun", "dpmpp_2m"]
SCHEDULER_CHOICES = ["simple", "beta", "normal"]

# Output directory for locally saved generated videos
OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "outputs")
try:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
except Exception:
    pass


# ── 後端啟動資源門檻：執行期可調設定（Spec 2026-11-01 任務 2）──────────────
# 常數（env／預設值）是底片；管理員頁面儲存後寫進這個 JSON，之後每次檢查都讀檔
# （同 admin_ips.json 的持久化模式；存檔當下立即生效，不用重啟）。
SYSTEM_THRESHOLDS_FILE = os.path.join(OUTPUT_DIR, "system_thresholds.json")
_system_thresholds_lock = threading.Lock()

# 合法範圍（防止滑桿滑錯／亂填把啟動檢查永久卡死）
THRESHOLD_LIMITS = {
    "min_ram_gb": (0.0, 256.0),
    "max_gpu_util": (0.0, 100.0),
    "min_vram_gb": (0.0, 128.0),
}


def get_system_thresholds() -> Dict[str, float]:
    """目前生效的啟動門檻：env 預設值 → 管理頁儲存值覆寫。回傳副本，呼叫端可安全修改。"""
    vals = {
        "min_ram_gb": MIN_STARTUP_RAM_GB,
        "max_gpu_util": MAX_STARTUP_GPU_UTIL,
        "min_vram_gb": MIN_STARTUP_VRAM_GB,
    }
    try:
        if os.path.exists(SYSTEM_THRESHOLDS_FILE):
            with _system_thresholds_lock, open(SYSTEM_THRESHOLDS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            for key in vals:
                if key in saved:
                    lo, hi = THRESHOLD_LIMITS[key]
                    vals[key] = min(max(float(saved[key]), lo), hi)
    except Exception:
        pass  # 檔案損毀時靜默退回 env 預設，啟動檢查永遠不會被設定檔打掛
    return vals


def set_system_thresholds(min_ram_gb: float, max_gpu_util: float, min_vram_gb: float) -> Tuple[bool, str]:
    """驗證範圍後原子寫入設定檔；回 (ok, message)。"""
    try:
        vals = {
            "min_ram_gb": float(min_ram_gb),
            "max_gpu_util": float(max_gpu_util),
            "min_vram_gb": float(min_vram_gb),
        }
    except (TypeError, ValueError):
        return False, "門檻值必須是數字"
    for key, val in vals.items():
        lo, hi = THRESHOLD_LIMITS[key]
        if not (lo <= val <= hi):
            return False, f"{key} 必須在 {lo:g} ～ {hi:g} 之間（收到 {val:g}）"
    try:
        tmp = SYSTEM_THRESHOLDS_FILE + ".tmp"
        with _system_thresholds_lock:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(vals, f, ensure_ascii=False, indent=2)
            os.replace(tmp, SYSTEM_THRESHOLDS_FILE)
    except Exception as e:
        return False, f"儲存失敗: {e}"
    return True, "資源門檻已儲存，下次啟動檢查立即採用新值"


def get_lan_ip() -> str:
    """Get the primary local area network IPv4 address of this machine."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def align_frame_count(frame_count: int) -> int:
    """MiniMax H3 model snaps frame length to 17k + 5 at 24 fps."""
    n = max(5, frame_count)
    while n % 17 != 5:
        n += 1
    return n


# MiniMax-H3 只支援 24fps 輸出（Spec 2026-10-31 任務 5）：
# UI 不再提供影格率選項，三個生成 tab 一律以此值提交工作流。
MINIMAX_FIXED_FPS = 24


def duration_to_frames(duration_seconds: float, fps: int = 24) -> int:
    """Convert duration in seconds to aligned frame count."""
    raw_frames = round(duration_seconds * fps)
    return align_frame_count(raw_frames)



# Video Resolution Upscaler Constants & Model Discovery
DEFAULT_UPSCALE_MODELS_DIR = os.environ.get(
    "UPSCALE_MODELS_DIR", r"F:\Comfy_models\upscale_models"
)


def get_upscale_models(models_dir: Optional[str] = None) -> List[str]:
    """
    Scans the upscale models directory and returns a sorted list of model filenames.
    Defaults to F:\\Comfy_models\\upscale_models.
    """
    path = models_dir or DEFAULT_UPSCALE_MODELS_DIR
    valid_exts = (".safetensors", ".pth", ".pt", ".bin", ".onnx")
    models = []
    if os.path.exists(path) and os.path.isdir(path):
        try:
            for f in os.listdir(path):
                if any(f.endswith(ext) for ext in valid_exts):
                    models.append(f)
        except Exception:
            pass
    if not models:
        # Fallback presets if directory is inaccessible or empty
        models = [
            "4x-AnimeSharp.safetensors",
            "4x-UltraSharp.safetensors",
            "RealESRGAN_x4plus.safetensors",
        ]
    return sorted(models)


# ============================================================================
# 影片導演 (AI Film Director) — standalone Qwen3-VL vision models discovery.
# NOTE: the H3 workflow encoder (qwen3vl_32b_minimax_h3_nvfp4_awq) is a
# layer-truncated conditioning checkpoint (50/64 layers, NO lm_head) and
# CANNOT generate text — it is deliberately excluded from the director list.
# ============================================================================
DIRECTOR_MODELS_DIR = os.environ.get("DIRECTOR_MODELS_DIR", r"F:\Comfy_models\text_encoders")
# core CLIPLoader recipe that loads standalone Qwen3-VL files (see comfy 0.30 CLIPLoader)
# 2026-10-31 對照官方 ComfyUI 範本工作流（user/default/workflows/llm_qwen3vl_text_gen.json）
# 核對：官方對同一批 standalone qwen3vl 檔用的 type 是 ideogram4（非 joyimage）。
DIRECTOR_CLIP_TYPE = os.environ.get("DIRECTOR_CLIP_TYPE", "ideogram4")
# 導演模型放置裝置："default"＝交給 ComfyUI 显存管理；"cpu"＝完全不吃显存
# （12GB 卡且显存已被其他程式佔滿時的保底選項，速度慢但可用）
DIRECTOR_CLIP_DEVICE = os.environ.get("DIRECTOR_CLIP_DEVICE", "default")
DEFAULT_DIRECTOR_MODEL = os.environ.get("DIRECTOR_MODEL", "qwen3vl_8b_nvfp4.safetensors")
DIRECTOR_TIMEOUT_SECONDS = int(os.environ.get("DIRECTOR_TIMEOUT_SECONDS", "300"))
DIRECTOR_EXCLUDE_KEYWORDS = ("minimax",)
# 導演系統提示詞的外部檔案（管理員可在管理員專區直接編輯；缺失/空時
# director_builder 會退回內嵌預設版）。mtime 快取：存檔後下次生成立即生效。
DIRECTOR_SYSTEM_PROMPT_PATH = os.environ.get(
    "DIRECTOR_SYSTEM_PROMPT_PATH",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "utils", "director_system_prompt.md"),
)


def get_director_models(models_dir: Optional[str] = None) -> List[str]:
    """
    Lists standalone Qwen3-VL checkpoints that can act as the director
    (full LM with generation head). Files are discovered in the ComfyUI
    text_encoders folder; H3's truncated conditioning copy is filtered out.
    """
    path = models_dir or DIRECTOR_MODELS_DIR
    models: List[str] = []
    if os.path.isdir(path):
        try:
            for f in os.listdir(path):
                low = f.lower()
                if not low.startswith("qwen3vl") or not low.endswith(".safetensors"):
                    continue
                if any(k in low for k in DIRECTOR_EXCLUDE_KEYWORDS):
                    continue
                models.append(f)
        except Exception:
            pass
    models.sort()
    # default model first when present; it may not be downloaded yet (then the
    # UI shows a friendly "導演未就緒" state instead of a broken dropdown)
    if DEFAULT_DIRECTOR_MODEL in models:
        models.remove(DEFAULT_DIRECTOR_MODEL)
        models.insert(0, DEFAULT_DIRECTOR_MODEL)
    return models


# ============================================================================
# 💬 Strata 智慧助理（本機 Strata 推理服務 — Spec 2026-11-03）
# 「顯存自動讓位」設計已因 12GB 卡實測可讓量太少而作廢：/strata 頁改用與 comfy
# 兩頁相同的模式——「啟動助理模型」按鈕＋既有系統資源檢查擋下，不另設新門檻。
# ============================================================================
STRATA_CLI_PATH = os.environ.get("STRATA_CLI_PATH", r"F:\Strata\terminal\current\bin\strata.cmd")
# 後台啟動設定檔名稱（Strata 端 `strata runtime start --profile …` 用的 profile）
STRATA_LAUNCH_PROFILE = os.environ.get("STRATA_LAUNCH_PROFILE", "launch-iq3_s-256k")
# 啟動後等待助理上線的時間上限：載入模型約 1～2 分鐘
STRATA_START_TIMEOUT_S = int(os.environ.get("STRATA_START_TIMEOUT_S", "180"))

# 服務位址／金鑰：env 預設值 → 管理頁儲存值（outputs/strata_settings.json）覆寫，
# 與 system_thresholds 相同的「檔案為生效值、常數為底片」持久化模式。
STRATA_DEFAULT_BASE_URL = os.environ.get("STRATA_BASE_URL", "http://127.0.0.1:8080")
STRATA_DEFAULT_API_KEY = os.environ.get("STRATA_API_KEY", "")
STRATA_SETTINGS_FILE = os.path.join(OUTPUT_DIR, "strata_settings.json")
_strata_settings_lock = threading.Lock()


def _normalize_strata_base_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if url.endswith("/v1"):  # 管理員常把 OpenAI 端點整串貼上來；統一存根位址
        url = url[:-3].rstrip("/")
    return url


def get_strata_settings() -> Dict[str, str]:
    """目前生效的 Strata 連線設定：env 預設值 → 管理頁儲存值覆寫。回傳副本。"""
    vals = {
        "base_url": _normalize_strata_base_url(STRATA_DEFAULT_BASE_URL),
        "api_key": STRATA_DEFAULT_API_KEY,
    }
    try:
        if os.path.exists(STRATA_SETTINGS_FILE):
            with _strata_settings_lock, open(STRATA_SETTINGS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved.get("base_url"), str) and saved["base_url"].strip():
                vals["base_url"] = _normalize_strata_base_url(saved["base_url"])
            if isinstance(saved.get("api_key"), str):
                vals["api_key"] = saved["api_key"]
    except Exception:
        pass  # 檔案損毀靜默退回 env 預設，對話／導演永遠不會被設定檔打掛
    return vals


def set_strata_settings(base_url: str, api_key: str) -> Tuple[bool, str]:
    """驗證後原子寫入設定檔；回 (ok, 給管理頁看的訊息)。存檔當下立即生效。"""
    url = _normalize_strata_base_url(base_url)
    if not url:
        return False, "服務位址不能為空"
    if not url.startswith(("http://", "https://")):
        return False, "服務位址必須以 http:// 或 https:// 開頭"
    try:
        tmp = STRATA_SETTINGS_FILE + ".tmp"
        with _strata_settings_lock:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"base_url": url, "api_key": (api_key or "").strip()}, f,
                          ensure_ascii=False, indent=2)
            os.replace(tmp, STRATA_SETTINGS_FILE)
    except Exception as e:
        return False, f"儲存失敗: {e}"
    return True, "Strata 設定已儲存，立即生效"


# 導演模型下拉的 Strata 選項（方案 B：選項一律出現在清單，實際能不能用在使用時檢查）
DIRECTOR_STRATA_LABEL = os.environ.get("DIRECTOR_STRATA_LABEL", "Strata 智慧助理")

# ============================================================================
# 🎨 comfy 生圖（Anima Base v1.0）— Spec 2026-11-21 新增 /comfy_image 頁
# 模型檔來自 list_comfy_models 掃描（unet/clip/vae/lora 四型別）；
# 非管理員一律用下方預設值（同 resolve_model_names 的把關模式）。
# ============================================================================
DEFAULT_ANIMA_UNET = "anima-base-v1.0.safetensors"
DEFAULT_ANIMA_CLIP = "qwen_3_06b_base.safetensors"
DEFAULT_ANIMA_VAE = "qwen_image_vae.safetensors"
# turbo LoRA 本輪未下載（Civitai 檔）：不存在時清單掃描自然不會出現它
DEFAULT_ANIMA_LORA = "anima-turbo-lora-v0.2.safetensors"


def resolve_anima_models(unet: Optional[str], clip: Optional[str], vae: Optional[str],
                         lora: Optional[str], is_admin: bool) -> Dict[str, str]:
    """生圖前模型把關：同 resolve_model_names——非管理員、空值、不在掃描清單內
    一律退回 DEFAULT_ANIMA_*。LoRA 例外：預設檔尚未下載時退回清單第一筆（管理員
    放好檔就能選到），清單全空則回空字串（view 端擋下 turbo 提交）。"""
    def pick(name: Optional[str], kind: str, default: str) -> str:
        if not is_admin or not name or not isinstance(name, str):
            return default
        return name if name in list_comfy_models(kind) else default

    result = {
        "unet": pick(unet, "unet", DEFAULT_ANIMA_UNET),
        "clip": pick(clip, "clip", DEFAULT_ANIMA_CLIP),
        "vae": pick(vae, "vae", DEFAULT_ANIMA_VAE),
    }
    loras = list_comfy_models("lora")
    admin_lora = lora if (is_admin and isinstance(lora, str) and lora in loras) else ""
    if admin_lora:
        result["lora"] = admin_lora
    elif DEFAULT_ANIMA_LORA in loras:
        result["lora"] = DEFAULT_ANIMA_LORA
    else:
        result["lora"] = loras[0] if loras else ""
    return result


# ============================================================================
# 🎵 comfy-mss 音訊分離（pymss custom nodes）— Spec 2026-11-21 新增 /comfy_mss 頁
# 模型根目錄＝ComfyUI extra_model_paths.yaml 的 `pymss` 鍵（comfy-mss 讀同一個鍵）：
#   comfy-mss: base_path: F:/Comfy_models/  pymss: pymss/
# 目錄模型：根目錄下任意位置的 ckpt+yaml 配對（pymss 下載器依 catalog relpath 放置）；
# 自訂模型：custom/<模型名>/ 裡的 ckpt+yaml 配對（comfy-mss Custom MSS Separate 協定）。
# ============================================================================
COMFY_MSS_MODEL_DIR = os.environ.get("COMFY_MSS_MODEL_DIR", os.path.join(COMFY_MODELS_DIR, "pymss"))
COMFY_MSS_CUSTOM_DIR_NAME = "custom"
# 本專案預設要就緒的三個分離模型（管理頁「尚未下載」提示用；名字＝掃描結果的 name）
PYMSS_EXPECTED_MODELS = ("becruily_deux", "bs_roformer_voc_hyperacev2", "bs_polarformer")
_MSS_WEIGHT_EXT = (".ckpt", ".pth", ".pt", ".safetensors", ".safetensor", ".bin")


def _load_mss_yaml(path: str) -> Dict[str, Any]:
    """MSST/pymss YAML 常帶 !!python/tuple 等 python 標籤，SafeLoader 會炸；
    用寬容 loader（多構造子退回 list），檔案是本地受信任的模型設定。"""
    try:
        import yaml

        class _LenientLoader(yaml.SafeLoader):
            pass

        def _any_python_tag(loader, suffix, node):
            if isinstance(node, yaml.SequenceNode):
                return loader.construct_sequence(node)
            if isinstance(node, yaml.MappingNode):
                return loader.construct_mapping(node)
            return loader.construct_scalar(node)

        _LenientLoader.add_multi_constructor("tag:yaml.org,2002:python/", _any_python_tag)
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.load(f, Loader=_LenientLoader)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _mss_model_info(ckpt: str, yaml_path: str, display_name: str, kind: str) -> Dict[str, Any]:
    """讀 YAML 抽出 stem 清單與架構建議，組出一筆可用模型紀錄。"""
    cfg = _load_mss_yaml(yaml_path)
    training = cfg.get("training") if isinstance(cfg.get("training"), dict) else {}
    stems = [str(s) for s in (training.get("instruments") or []) if str(s).strip()]
    model_cfg = cfg.get("model") if isinstance(cfg.get("model"), dict) else {}
    audio_cfg = cfg.get("audio") if isinstance(cfg.get("audio"), dict) else {}
    # 架構建議（給 comfy-mss Custom Separate 的 model_type；catalog 模型不需要）：
    # use_pope 先判＝PolarFormer（pymss README：走 bs_roformer 架構）；
    # model.num_bands 是 mel_band 族；其餘交給 pymss auto 偵測。
    if model_cfg.get("use_pope"):
        model_type = "bs_roformer"
    elif model_cfg.get("num_bands") is not None or audio_cfg.get("num_bands") is not None:
        model_type = "mel_band_roformer"
    else:
        model_type = "auto"
    return {
        "name": display_name,
        "kind": kind,               # catalog | custom（comfy-mss 兩種分離節點）
        "primary_category": "custom" if kind == "custom" else "",
        "secondary_category": "",
        "stems": stems,
        "model_type": model_type,
        "ckpt_path": ckpt,
        "yaml_path": yaml_path,
    }


# ---- pymss 官方目錄條目對應（Spec 2026-11-21 第二輪：400 修正）----------------
# comfy-mss 分離節點的 model_name 列舉＝comfy-mss services/catalog.py 的顯示名
# "[主分類/次分類] 檔名.ckpt"（pymss 條目 name 本身含 .ckpt 副檔名）。送裸主幹名會被
# validate_prompt 擋下（400），所以掃描時就把 catalog 模型的名字換成顯示名，
# 讓「清單選項 → 任務參數 → API graph」一路都是後端認得的值。
_PYMSS_INDEX_CACHE: Optional[Dict[str, Any]] = None


def _pymss_catalog_index() -> Dict[str, Any]:
    """pymss 目錄條目索引：key＝條目名／別名／relpath 小寫正規化（Windows 不分大小寫）。
    pymss 匯入失敗（未裝）回空 dict，掃描退回檔案主幹名。"""
    global _PYMSS_INDEX_CACHE
    if _PYMSS_INDEX_CACHE is not None:
        return _PYMSS_INDEX_CACHE
    idx: Dict[str, Any] = {}
    try:
        import pymss
        for entry in pymss.list_models(supported=True):
            keys = {str(getattr(entry, "name", "")).lower(), str(getattr(entry, "relpath", "")).lower()}
            for alias in (getattr(entry, "aliases", ()) or ()):
                keys.add(str(alias).lower())
            rel = str(getattr(entry, "relpath", "")).replace("\\", "/").lstrip("/")
            keys.add(rel.replace("/", os.sep).lower())
            for k in keys:
                if k:
                    idx[os.path.normcase(k)] = entry
    except Exception:
        pass
    _PYMSS_INDEX_CACHE = idx
    return idx


def _find_pymss_entry(models_dir: str, ckpt_path: str) -> Optional[Any]:
    """以「相對於模型根目錄的 relpath」或「檔名」找到 pymss 官方條目。"""
    idx = _pymss_catalog_index()
    if not idx:
        return None
    try:
        rel = os.path.relpath(ckpt_path, models_dir).replace("\\", "/")
    except ValueError:
        rel = os.path.basename(ckpt_path)
    return idx.get(os.path.normcase(rel)) or idx.get(os.path.normcase(os.path.basename(ckpt_path)))


def _mss_entry_display_name(entry: Any) -> str:
    """comfy-mss entry_display_name 同式：[主分類/次分類] 名稱（無分類就裸名）。"""
    name = str(getattr(entry, "name", "")).strip()
    parts = [getattr(entry, "primary_category", None), getattr(entry, "secondary_category", None)]
    cat = "/".join(str(p) for p in parts if p)
    return f"[{cat}] {name}" if cat else name


def _mss_entry_stems(entry: Any) -> List[str]:
    """comfy-mss entry_stems 同式：config_instruments（新版 pymss）優先，
    退回 target_stem（'Vocals/Instrumental' 以 | 或 / 切）；都沒有回 [] 讓 YAML 值接手。"""
    raw = getattr(entry, "config_instruments", None) or getattr(entry, "target_stem", None)
    if not raw:
        return []
    import re as _re
    return [s.strip() for s in _re.split(r"[|/]", str(raw)) if s.strip()]


def pymss_expected_missing(models: List[Dict[str, Any]]) -> List[str]:
    """PYMSS_EXPECTED_MODELS 對照掃描結果（catalog 名換顯示名後結尾比對；custom 直接比名）。"""
    names = [m["name"] for m in models]
    missing = []
    for want in PYMSS_EXPECTED_MODELS:
        if not any(n == want or n.endswith(f"] {want}") or n.endswith(f"] {want}.ckpt") for n in names):
            missing.append(want)
    return missing


def list_pymss_models(models_dir: Optional[str] = None) -> List[Dict[str, Any]]:
    """掃描 pymss 模型根目錄，回傳「兩檔齊備」可用模型清單
    （目錄模型 ckpt+同名 yaml；自訂模型 custom/<資料夾>/ 內 ckpt+yaml 配對）。"""
    root = models_dir or COMFY_MSS_MODEL_DIR
    found: List[Dict[str, Any]] = []
    if not os.path.isdir(root):
        return found
    custom_root = os.path.join(root, COMFY_MSS_CUSTOM_DIR_NAME)

    def is_custom_path(path: str) -> bool:
        return os.path.normcase(os.path.abspath(path)).startswith(os.path.normcase(os.path.abspath(custom_root)) + os.sep)

    # 自訂模型：custom/<資料夾>/ 一層
    if os.path.isdir(custom_root):
        try:
            for entry in sorted(os.listdir(custom_root)):
                sub = os.path.join(custom_root, entry)
                if not os.path.isdir(sub):
                    continue
                ckpts = [os.path.join(sub, f) for f in sorted(os.listdir(sub))
                         if f.lower().endswith(_MSS_WEIGHT_EXT)]
                yamls = [os.path.join(sub, f) for f in sorted(os.listdir(sub))
                         if f.lower().endswith((".yaml", ".yml"))]
                if ckpts and yamls:
                    found.append(_mss_model_info(ckpts[0], yamls[0], entry, "custom"))
        except Exception:
            pass

    # 目錄模型：根目錄下（custom/ 以外）任意深度的 ckpt + 同資料夾同名 yaml
    for dirpath, dirnames, filenames in os.walk(root):
        if is_custom_path(dirpath):
            dirnames[:] = []
            continue
        by_lower = {f.lower(): f for f in filenames}
        for f in filenames:
            if not f.lower().endswith(_MSS_WEIGHT_EXT):
                continue
            stem = os.path.splitext(f)[0]
            yaml_name = by_lower.get(f.lower()[: -len(os.path.splitext(f)[1])] + ".yaml") \
                or by_lower.get(stem.lower() + ".yml")
            if yaml_name:
                ckpt_path = os.path.join(dirpath, f)
                yaml_path = os.path.join(dirpath, yaml_name)
                info = _mss_model_info(ckpt_path, yaml_path, stem, "catalog")
                # 對上 pymss 官方條目時：名字改用 comfy-mss 節點列舉的顯示名，
                # stems 優先用條目 target_stem（與後端節點實際輸出軌序一致）
                entry = _find_pymss_entry(root, ckpt_path)
                if entry is not None:
                    info["name"] = _mss_entry_display_name(entry)
                    info["primary_category"] = str(getattr(entry, "primary_category", "") or "").strip().lower()
                    info["secondary_category"] = str(getattr(entry, "secondary_category", "") or "").strip().lower()
                    entry_stems = _mss_entry_stems(entry)
                    if entry_stems:
                        info["stems"] = entry_stems
                    info["model_type"] = str(getattr(entry, "model_type", "") or info["model_type"])
                found.append(info)
    found.sort(key=lambda m: m["name"].lower())
    return found
