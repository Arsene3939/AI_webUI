"""
ASGI assembly for the routed WebUI (Spec 2026-10-31, 方案A; spike-verified pattern):

  /            -> tiny HTML page that reads localStorage['webui_last_page']
                  (written by every module page) and JS-redirects to it;
                  minimax is the fallback for first-time visitors.
  /minimax      -> pages_minimax.PAGE.blocks   (mounted gradio app)
  /comfy_image  -> pages_comfy_image.PAGE.blocks   (Spec 2026-11-21)
  /comfy_mss    -> pages_comfy_mss.PAGE.blocks     (Spec 2026-11-21)
  /upscaler    -> pages_upscaler.PAGE.blocks
  /strata      -> pages_strata.PAGE.blocks

  Tab deep links like /minimax/i2v are pseudo-routes: a design red line is that
  tabs are NOT separate mounts. A thin HTTP middleware rewrites any GET html
  navigation to /<module>/<known-tab-segment> onto the module's index route, and
  the client-side router JS (shell.TAB_ROUTER_JS, injected via head=) clicks the
  matching tab button and keeps the address bar synced on tab switches.

theme/css/head ride the mount calls — gradio applies them when serving each
page's index (verified: mount params land in the served HTML).
"""
import mimetypes
import os
from typing import Dict, List, Optional

import gradio as gr
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import FileResponse

from config import OUTPUT_DIR
from task_manager import Task, task_manager
from task_manager.mss_naming import mss_download_filename
from components.styles import CUSTOM_CSS, CUSTOM_HEAD_JS, FAVICON_HTML, PWA_THEME_COLOR
from ui_text import CHROME_PWA_NAME, CHROME_PWA_SHORT_NAME
from utils.app_icons import ICON_FILES, ensure_app_icons

from .shell import APP_THEME, TAB_SEGMENTS, LAST_PAGE_STORAGE_KEY, build_tab_router_js
from . import pages_minimax, pages_comfy_image, pages_comfy_mss, pages_upscaler, pages_strata

# module path -> page instance (also defines valid URL namespace; anything else 404s)
PAGES: Dict[str, object] = {
    "minimax": pages_minimax.PAGE,
    "comfy_image": pages_comfy_image.PAGE,
    "comfy_mss": pages_comfy_mss.PAGE,
    "upscaler": pages_upscaler.PAGE,
    "strata": pages_strata.PAGE,
}

ROOT_HTML = """<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<title>AI 影片工作平台</title>
__FAVICON__
<link rel="manifest" href="/manifest.json">
<script>
(function () {
    var page = '/minimax';
    try { page = localStorage.getItem('%STORAGE_KEY%') || page; } catch (e) {}
    if (['/minimax','/comfy_image','/comfy_mss','/upscaler','/strata'].indexOf(page) < 0) page = '/minimax';
    location.replace(page);
})();
</script>
</head>
<body style="background:#0b1220;color:#e2e8f0;font-family:sans-serif;">
正在載入上次使用的頁面…（若未跳轉請直接選擇 <a style="color:#38bdf8" href="/minimax">/minimax</a>）
</body>
</html>
""".replace("%STORAGE_KEY%", LAST_PAGE_STORAGE_KEY).replace("__FAVICON__", FAVICON_HTML)

# 站體靜態資產（favicon 等；Spec 任務 2）：掛在 ASGI 根 /assets，
# 三個 gradio mount 只攔自己前綴，不會遮到這個路徑。
ASSETS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets"
)

_asgi_app: Optional[FastAPI] = None


def create_asgi_app(extra_allowed_paths: Optional[List[str]] = None) -> FastAPI:
    """Build (once, then cache) the FastAPI app hosting all three module pages.
    Safe as a uvicorn factory (`create_asgi_app` import-string form)."""
    global _asgi_app
    if _asgi_app is not None:
        if extra_allowed_paths:
            import warnings
            warnings.warn("create_asgi_app(): extra_allowed_paths ignored — app already built")
        return _asgi_app

    app = FastAPI(title="AI WebUI Multi-Module Platform")

    # 手機桌面捷徑／安裝用圖示（Spec 2026-11-23 第七輪）：缺檔或比原圖舊才重產，平時 no-op
    ensure_app_icons(ASSETS_DIR)

    @app.get("/", include_in_schema=False)
    def root_redirect_page():
        return HTMLResponse(ROOT_HTML)

    # favicon 兜底：有些瀏覽器無視 <link> 直接打 /favicon.ico
    @app.get("/favicon.ico", include_in_schema=False)
    def favicon_fallback():
        icon = os.path.join(ASSETS_DIR, "app_icon.png")
        if os.path.exists(icon):
            return FileResponse(icon, media_type="image/png")
        return HTMLResponse("", status_code=404)

    # Web App Manifest：gradio 每頁輸出的是根絕對路徑 <link rel="manifest" href="/manifest.json">，
    # 而頁面掛在 /<module> 子路徑 → 根這裡必須接住，否則 404 時 Android Chrome 的
    # 「安裝此應用程式／加到主畫面」只會用預設圖示。start_url="/" 會跳回上次使用的模組頁。
    @app.get("/manifest.json", include_in_schema=False)
    def web_app_manifest():
        icons = []
        for name, (size, style) in ICON_FILES.items():
            if style == "touch" or not os.path.exists(os.path.join(ASSETS_DIR, name)):
                continue
            icons.append({
                "src": f"/assets/{name}",
                "sizes": f"{size}x{size}",
                "type": "image/png",
                "purpose": style,
            })
        manifest = {
            "id": "/",
            "name": CHROME_PWA_NAME,
            "short_name": CHROME_PWA_SHORT_NAME,
            "start_url": "/",
            "scope": "/",
            "display": "standalone",
            "background_color": PWA_THEME_COLOR,
            "theme_color": PWA_THEME_COLOR,
            "icons": icons,
        }
        return JSONResponse(manifest, media_type="application/manifest+json")

    @app.get("/api/comfy_mss/download/{task_id}/{track_idx}", include_in_schema=False)
    def download_mss_track(task_id: str, track_idx: int):
        """以 Content-Disposition: attachment 回傳帶前綴檔名的 MSS 音軌，避免瀏覽器忽略 <a download>。"""
        if track_idx < 0:
            raise HTTPException(status_code=404, detail="Invalid track index")
        task = task_manager.get_task(task_id, module=Task.MODULE_COMFY_MSS)
        if not task or task.status != "completed":
            raise HTTPException(status_code=404, detail="Task not found")
        raw_paths = list(task.output_paths or [])
        if not raw_paths and task.video_path:
            raw_paths = [task.video_path]
        if track_idx >= len(raw_paths) or not raw_paths[track_idx]:
            raise HTTPException(status_code=404, detail="Track not found")
        abs_file = os.path.realpath(raw_paths[track_idx])
        abs_out = os.path.realpath(OUTPUT_DIR)
        try:
            in_output_dir = os.path.commonpath([abs_out, abs_file]) == abs_out
        except ValueError:
            in_output_dir = False
        if not in_output_dir or not os.path.isfile(abs_file):
            raise HTTPException(status_code=404, detail="Output file not found")
        track_kind = "vocal" if track_idx == 0 else ("inst" if track_idx == 1 else f"track{track_idx + 1}")
        download_name = mss_download_filename(task, abs_file, track_kind)
        mime_type, _ = mimetypes.guess_type(abs_file)
        return FileResponse(
            abs_file,
            media_type=mime_type or "application/octet-stream",
            filename=download_name,
            content_disposition_type="attachment",
        )

    if os.path.isdir(ASSETS_DIR):
        app.mount("/assets", StaticFiles(directory=ASSETS_DIR), name="assets")

    @app.middleware("http")
    async def tab_deeplink_rewrite(request: Request, call_next):
        # GET html navigation to /<module>/<known-tab-segment> -> serve the module
        # index; the injected router JS then activates the tab. Unknown segments
        # (and every gradio_api/static/config asset request) pass through untouched.
        path = request.scope.get("path", "")
        accept = request.headers.get("accept", "")
        if request.method == "GET" and "text/html" in accept:
            seg = path.strip("/").split("/")
            if len(seg) >= 2 and seg[0] in PAGES and seg[1] in TAB_SEGMENTS.get(seg[0], []):
                request.scope["path"] = f"/{seg[0]}/"
        return await call_next(request)

    allowed = [OUTPUT_DIR] + list(extra_allowed_paths or [])
    for name, page in PAGES.items():
        gr.mount_gradio_app(
            app,
            page.blocks,
            f"/{name}",
            theme=APP_THEME,
            css=CUSTOM_CSS,
            # FAVICON_HTML：站體 favicon（任務 2）；head= 原樣注入 <head>，
            # SVG data URI 不需额外静态挂载也不会被 CSP 外部资源限制卡住
            head=FAVICON_HTML + CUSTOM_HEAD_JS + build_tab_router_js(),
            allowed_paths=sorted(set(allowed)),
            show_error=True,
        )

    _asgi_app = app
    return app
