"""
App icon set for the home-screen shortcut / PWA install（Spec 2026-11-23 第七輪）。

使用者自製的站 icon（assets/app_icon.png：影格＋播放鍵）只有 64×64，手機桌面需要 192/512。
這裡用 64 格座標系向量重繪同一個設計（色票與幾何取自原檔），4× 超取樣後縮圖抗鋸齒；
若 app_icon.png 本身已是 ≥512px 的高解析原圖，則直接由原圖縮出各尺寸（使用者原作優先）。

`.gitignore` 排除 *.png，新 clone 不會有這些檔 → 伺服器啟動時呼叫 ensure_app_icons()，
缺檔或比 app_icon.png 舊才重產（毫秒級，平時是 no-op）。
"""
import os
from typing import Dict, Tuple

from PIL import Image, ImageDraw

from utils.logger import get_logger

logger = get_logger("AppIcons")

SOURCE_ICON = "app_icon.png"
# 檔名 → (邊長, 樣式)。any＝透明圓角原樣；maskable＝滿版底色、主體縮進 Android 80% 安全圓；
# touch＝iOS apple-touch-icon（系統自己裁圓角，需不透明滿版）
ICON_FILES: Dict[str, Tuple[int, str]] = {
    "app_icon_192.png": (192, "any"),
    "app_icon_512.png": (512, "any"),
    "app_icon_maskable_512.png": (512, "maskable"),
    "apple-touch-icon.png": (180, "touch"),
}

# 原檔實際色票
FRAME = (15, 23, 42, 255)        # 影格底（深藍黑）
SCREEN = (37, 99, 235, 255)      # 畫面（藍）
PERF = (96, 165, 250, 255)       # 齒孔（淺藍）
PLAY = (255, 255, 255, 255)      # 播放鍵
_MASKABLE_SCALE = 0.75           # 齒孔外角距中心 ≈ 0.39×邊長 < 0.40 安全半徑
_TOUCH_SCALE = 0.86
_SUPERSAMPLE = 4
_HIRES_MIN = 512                 # app_icon.png 達此尺寸即視為高解析原圖


def _draw_design(size: int, scale: float = 1.0, full_bleed: bool = False) -> Image.Image:
    """在 size×size 畫布上重繪設計（64 格座標）；scale<1 時以中心縮小，full_bleed 時底色鋪滿。"""
    big = size * _SUPERSAMPLE
    img = Image.new("RGBA", (big, big), FRAME if full_bleed else (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    unit = big / 64.0 * scale
    off = big / 2.0 - 32.0 * unit  # 讓 64 格中心 (32,32) 對齊畫布中心

    def P(x: float, y: float) -> Tuple[float, float]:
        return off + x * unit, off + y * unit

    def rrect(x0, y0, x1, y1, r, fill):
        d.rounded_rectangle([P(x0, y0), P(x1, y1)], radius=r * unit, fill=fill)

    rrect(2, 2, 62, 62, 11, FRAME)                       # 影格外框
    for x0 in (11.5, 23.5, 35.5, 47.5):                  # 上下各 4 個齒孔
        rrect(x0, 6, x0 + 5, 11, 1, PERF)
        rrect(x0, 53, x0 + 5, 58, 1, PERF)
    rrect(9.5, 13.5, 54.5, 50.5, 8, SCREEN)              # 畫面
    d.polygon([P(26, 21.5), P(26, 42.5), P(45, 32)], fill=PLAY)  # 播放鍵
    return img.resize((size, size), Image.LANCZOS)


def _from_hires_source(src: Image.Image, size: int, style: str) -> Image.Image:
    """高解析原圖 → 指定尺寸／樣式（maskable/touch 墊滿版底色並縮進安全區）。"""
    if style == "any":
        return src.resize((size, size), Image.LANCZOS)
    scale = _MASKABLE_SCALE if style == "maskable" else _TOUCH_SCALE
    canvas = Image.new("RGBA", (size, size), FRAME)
    inner = max(1, round(size * scale))
    fitted = src.resize((inner, inner), Image.LANCZOS)
    pos = ((size - inner) // 2, (size - inner) // 2)
    canvas.alpha_composite(fitted, pos)
    return canvas


def render_icon(size: int, style: str, source: Image.Image = None) -> Image.Image:
    if source is not None:
        return _from_hires_source(source, size, style)
    if style == "maskable":
        return _draw_design(size, _MASKABLE_SCALE, full_bleed=True)
    if style == "touch":
        return _draw_design(size, _TOUCH_SCALE, full_bleed=True)
    return _draw_design(size)


def ensure_app_icons(assets_dir: str) -> Dict[str, str]:
    """產出（或沿用）全部桌面圖示，回傳 {檔名: 絕對路徑}。任何錯誤只記 log，不擋伺服器啟動。"""
    out: Dict[str, str] = {}
    src_path = os.path.join(assets_dir, SOURCE_ICON)
    src_mtime = os.path.getmtime(src_path) if os.path.exists(src_path) else 0.0
    hires = None
    try:
        if src_mtime:
            with Image.open(src_path) as im:
                if min(im.size) >= _HIRES_MIN:
                    hires = im.convert("RGBA").copy()
    except Exception as e:
        logger.warning("Cannot read %s: %s", src_path, e)

    os.makedirs(assets_dir, exist_ok=True)
    if not os.path.exists(src_path):
        try:
            _draw_design(64).save(src_path, "PNG", optimize=True)
            logger.info("Generated fallback site icon %s (64px)", SOURCE_ICON)
        except Exception as e:
            logger.warning("Failed to generate fallback site icon %s: %s", SOURCE_ICON, e)
    for name, (size, style) in ICON_FILES.items():
        path = os.path.join(assets_dir, name)
        try:
            if not os.path.exists(path) or os.path.getmtime(path) < src_mtime:
                img = render_icon(size, style, hires)
                if style != "any":
                    img = img.convert("RGB")  # maskable/touch 必須不透明
                img.save(path, "PNG", optimize=True)
                logger.info("Generated app icon %s (%dpx, %s)", name, size, style)
            out[name] = path
        except Exception as e:
            logger.warning("Failed to generate app icon %s: %s", name, e)
    return out
