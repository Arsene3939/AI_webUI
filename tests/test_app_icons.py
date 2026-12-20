"""
手機桌面圖示產生器（utils/app_icons.py，Spec 2026-11-23 第七輪）：
尺寸／不透明度、maskable 主體縮在 80% 安全圓內、缺檔或比原圖舊才重產、高解析原圖優先。
全在 tmp 目錄進行，不碰真的 assets/。
"""
import os
import time

from PIL import Image

from utils.app_icons import ICON_FILES, SOURCE_ICON, ensure_app_icons, render_icon


def _src(tmp_path, size=64, color=(37, 99, 235, 255)):
    p = tmp_path / SOURCE_ICON
    Image.new("RGBA", (size, size), color).save(p)
    return p


def test_generates_all_sizes_and_modes(tmp_path):
    _src(tmp_path)
    out = ensure_app_icons(str(tmp_path))
    assert set(out) == set(ICON_FILES)
    for name, (size, style) in ICON_FILES.items():
        im = Image.open(out[name])
        assert im.size == (size, size), name
        # maskable / apple-touch-icon 必須不透明（系統自己裁形狀）
        assert im.mode == ("RGBA" if style == "any" else "RGB"), name


def test_any_icon_has_transparent_corners_and_drawn_center(tmp_path):
    im = render_icon(512, "any")
    assert im.getpixel((0, 0))[3] == 0                      # 圓角外透明
    assert im.getpixel((256, 256))[:3] == (255, 255, 255)   # 中央是白色播放鍵


def test_maskable_content_inside_safe_circle(tmp_path):
    """maskable：80% 安全圓（半徑 0.4×邊長）外只能是底色。"""
    im = render_icon(512, "maskable").convert("RGB")
    bg = im.getpixel((0, 0))
    r_safe = 0.40 * 512
    for y in range(0, 512, 4):
        for x in range(0, 512, 4):
            if ((x - 256) ** 2 + (y - 256) ** 2) ** 0.5 > r_safe + 2:
                assert im.getpixel((x, y)) == bg, (x, y)


def test_regenerates_only_when_missing_or_stale(tmp_path):
    src = _src(tmp_path)
    out = ensure_app_icons(str(tmp_path))
    path = out["app_icon_512.png"]
    old = time.time() - 100
    os.utime(src, (old, old))           # 原圖比產物舊 → 不重產
    before = os.path.getmtime(path)
    ensure_app_icons(str(tmp_path))
    assert os.path.getmtime(path) == before
    os.remove(out["app_icon_192.png"])  # 缺檔 → 補產
    ensure_app_icons(str(tmp_path))
    assert os.path.exists(out["app_icon_192.png"])
    new = time.time() + 100
    os.utime(src, (new, new))           # 原圖更新 → 全部重產
    ensure_app_icons(str(tmp_path))
    assert os.path.getmtime(path) > before


def test_hires_source_is_used_instead_of_redraw(tmp_path):
    """使用者放入 ≥512px 原圖 → 各尺寸由原圖縮出（純紅原圖 → 產物中心是紅色）。"""
    _src(tmp_path, size=1024, color=(255, 0, 0, 255))
    out = ensure_app_icons(str(tmp_path))
    for name in ICON_FILES:
        im = Image.open(out[name]).convert("RGB")
        c = im.size[0] // 2
        assert im.getpixel((c, c)) == (255, 0, 0), name
