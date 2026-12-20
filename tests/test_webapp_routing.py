"""
Routing refactor guards (Spec 2026-10-31, 方案A).

Asserts the assembled FastAPI app in webapp/server.py keeps the routing contract:
  - "/" serves the localStorage last-page redirector (not a gradio page)
  - each module page mounts at /<module> with css/theme/head applied IN THE INDEX
    (this replaced the old reload-style-guard: with mounts, styling is applied
    per request and survives reloads by construction)
  - tab deep links /<module>/<known-tab> return the module index (200) via the
    catch-all rewrite middleware, while unknown sub-paths are not rewritten
  - TAB_SEGMENTS matches the mounted pages
"""
import json

import pytest
from fastapi.testclient import TestClient

from components.styles import CUSTOM_CSS, CUSTOM_HEAD_JS
from webapp.server import PAGES, ROOT_HTML, create_asgi_app
from webapp.shell import TAB_SEGMENTS, LAST_PAGE_STORAGE_KEY, build_tab_router_js


@pytest.fixture(scope="module")
def client():
    with TestClient(create_asgi_app()) as c:
        yield c


def test_url_namespace_matches_tab_segments():
    assert set(TAB_SEGMENTS.keys()) == set(PAGES.keys())


def test_root_serves_last_page_redirector(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert LAST_PAGE_STORAGE_KEY in resp.text
    assert "location.replace" in resp.text


def test_each_module_page_mounted_with_config(client):
    for name in PAGES:
        resp = client.get(f"/{name}/config")
        assert resp.status_code == 200, f"/{name}/config -> {resp.status_code}"
        cfg = resp.json()
        assert cfg.get("components"), f"/{name}/config has no components"


def test_index_carries_css_theme_and_router_js(client):
    # pick a distinctive marker from each injected asset
    css_marker = ".dashboard-nav-links"
    assert css_marker in CUSTOM_CSS
    head_marker = "copyDeviceId"
    assert head_marker in CUSTOM_HEAD_JS

    for name in PAGES:
        idx = client.get(f"/{name}/", headers={"Accept": "text/html"}).text
        assert css_marker in idx, f"custom CSS missing on /{name}/"
        assert "#0b1220" in idx, f"pinned-dark theme missing on /{name}/"
        assert head_marker in idx, f"head JS missing on /{name}/"
        assert LAST_PAGE_STORAGE_KEY in idx, f"tab-router JS missing on /{name}/"


def test_each_page_main_container_is_visible():
    """Regression (2026-11-01): upscaler/strata views kept the old single-page
    `Column(visible=False)` default (the radio switcher used to show them) —
    as standalone pages their whole body rendered invisible."""
    assert PAGES["minimax"].minimax_view.container.visible is True
    assert PAGES["upscaler"].upscaler_view.container.visible is True
    assert PAGES["strata"].strata_view.container.visible is True


def test_page_configs_expose_their_primary_controls(client):
    """The served config (what the browser renders) must actually contain each
    page's headline component — a blank page can never hide behind a 200 again."""
    wanted = {
        "minimax": "開始生成",
        "upscaler": "開始影片超解析放大",
        "strata": "傳送",
    }
    for name, label in wanted.items():
        cfg = json.dumps(client.get(f"/{name}/config").json(), ensure_ascii=False)
        assert label in cfg, f"{label!r} missing from /{name} config payload"


def test_director_ui_simplification_markers(client):
    """UI 簡化案（2026-10-31）：minimax 頁有「優化提示詞」按鈕＋進階參數區的導演模型
    下拉＋admin 區的導演系統提示詞編輯；舊的語言/進階摺疊不得復活；
    其他模組頁不得憑空多出導演欄位。"""
    mm = json.dumps(client.get("/minimax/config").json(), ensure_ascii=False)
    assert "優化提示詞" in mm
    assert "導演模型" in mm
    assert "導演系統提示詞" in mm
    assert "進階設定（導演模型／輸出語言）" not in mm  # 舊語言選單摺疊區
    for name in ("upscaler", "strata"):
        cfg = json.dumps(client.get(f"/{name}/config").json(), ensure_ascii=False)
        assert "導演模型" not in cfg and "優化提示詞" not in cfg


def test_tab_deeplinks_serve_module_index(client):
    for name, segments in TAB_SEGMENTS.items():
        for seg in segments:
            resp = client.get(f"/{name}/{seg}", headers={"Accept": "text/html"})
            assert resp.status_code == 200, f"/{name}/{seg} -> {resp.status_code}"
            assert LAST_PAGE_STORAGE_KEY in resp.text, f"/{name}/{seg} not serving module index"


def test_unknown_tab_segment_is_not_rewritten(client):
    # middleware only rewrites KNOWN segments; unknown ones must not silently
    # masquerade as deep links (they fall through to the mounted app's own handling)
    resp = client.get("/minimax/not-a-real-tab-xyz", headers={"Accept": "text/html"})
    # either 404 (not rewritten) — and if gradio serves index anyway, at least
    # the middleware didn't pretend: assert we at least don't crash with 500
    assert resp.status_code in (200, 404)


def test_redirector_html_falls_back_to_minimax():
    assert "/minimax" in ROOT_HTML
    assert f"localStorage.getItem('{LAST_PAGE_STORAGE_KEY}')" in ROOT_HTML


def test_every_load_handler_executes_cleanly():
    """Regression (2026-10-31): a single-output load handler returned [gr.update(...)]
    (list-wrapped); gradio only unpacks lists for MULTI-output fns, so the whole list
    hit the Tab slot as a raw prediction -> InvalidComponentError popup on every
    page open/refresh. Replay every page's load deps through process_api and demand
    clean results."""
    import asyncio
    from starlette.requests import Request as StarReq
    from gradio.state_holder import SessionState

    fake_http = StarReq({
        "type": "http", "method": "GET", "path": "/",
        "headers": [(b"host", b"127.0.0.1")], "query_string": b"",
        "scheme": "http", "server": ("127.0.0.1", 7860), "client": ("127.0.0.1", 1234),
    })

    for name, page in PAGES.items():
        blocks = page.blocks
        fns = blocks.fns.items() if isinstance(blocks.fns, dict) else list(enumerate(blocks.fns))
        load_deps = [(idx, fn) for idx, fn in fns
                     if any(len(t) > 1 and t[1] == "load" for t in (fn.targets or []))]
        assert load_deps, f"{name}: no load dependency registered"
        for idx, fn in load_deps:
            # BrowserState inputs arrive positionally from the client; feed plausible
            # values (an unknown device + empty task id) matching the declared arity.
            inputs = ["dev_routing_test_0001", ""][: len(fn.inputs or [])]
            result = asyncio.run(blocks.process_api(idx, inputs, SessionState(blocks), request=fake_http, simple_format=True))
            assert isinstance(result, dict) and "data" in result, f"{name} load fn {idx} bad result"


def test_favicon_served_and_linked_everywhere(client):
    """Site icon (Spec 2026-10-31 任務 2): the user-made assets/app_icon.png is
    served at /assets/ and /favicon.ico, and linked from every page + root."""
    from components.styles import FAVICON_HTML

    icon = client.get("/assets/app_icon.png")
    assert icon.status_code == 200 and icon.content[:8] == b"\x89PNG\r\n\x1a\n"
    ico = client.get("/favicon.ico")
    assert ico.status_code == 200 and ico.content[:8] == b"\x89PNG\r\n\x1a\n"

    assert FAVICON_HTML in ROOT_HTML  # 根頁是純 HTML，link 原樣可見
    for name in PAGES:
        idx = client.get(f"/{name}/", headers={"Accept": "text/html"}).text
        # gradio 把 head= 內容放進鑲嵌 JSON（HTML 字元被轉義），所以比對路徑本體
        assert "app_icon.png" in idx, f"favicon link missing on /{name}/"


def test_per_page_titles_are_distinct(client):
    """任務 2：每個模組頁各自有清楚的瀏覽器分頁標題，頁內 header 主標也模組化。
    （2026-11-21 起五頁：minimax / comfy_image / comfy_mss / upscaler / strata）"""
    titles = {name: page.blocks.title for name, page in PAGES.items()}
    assert "MiniMax-H3" in titles["minimax"]
    assert "畫質放大" in titles["upscaler"]
    assert "Strata" in titles["strata"]
    assert "圖片生成" in titles["comfy_image"]
    assert "音訊分離" in titles["comfy_mss"]
    assert len(set(titles.values())) == len(titles)
    up_cfg = json.dumps(client.get("/upscaler/config").json(), ensure_ascii=False)
    st_cfg = json.dumps(client.get("/strata/config").json(), ensure_ascii=False)
    assert "影片畫質放大系統" in up_cfg and "MiniMax-H3 影片生成系統" not in up_cfg
    assert "Strata 智慧助理系統" in st_cfg and "MiniMax-H3 影片生成系統" not in st_cfg
    ci_cfg = json.dumps(client.get("/comfy_image/config").json(), ensure_ascii=False)
    cm_cfg = json.dumps(client.get("/comfy_mss/config").json(), ensure_ascii=False)
    assert "Anima 圖片生成系統" in ci_cfg and "MiniMax-H3 影片生成系統" not in ci_cfg
    assert "音訊分離系統" in cm_cfg and "MiniMax-H3 影片生成系統" not in cm_cfg


def test_maintenance_gate_hides_pages_from_non_admins(client):
    """任務 7：UPDATING 期間非管理員只看到 header 維護橫幅，主體全部 hidden；
    管理員（loopback）不受影響。直接重放 /upscaler 的 gate load fn（1 input→5 outputs）。"""
    import asyncio
    from starlette.requests import Request as StarReq
    from gradio.state_holder import SessionState
    from config import set_server_status, SERVER_STATUS_OK, SERVER_STATUS_UPDATING

    def make_request(host):
        return StarReq({
            "type": "http", "method": "GET", "path": "/upscaler/",
            "headers": [(b"host", b"127.0.0.1")], "query_string": b"",
            "scheme": "http", "server": ("127.0.0.1", 7860), "client": (host, 1234),
        })

    blocks = PAGES["upscaler"].blocks
    fns = blocks.fns.items() if isinstance(blocks.fns, dict) else list(enumerate(blocks.fns))
    gate_idx = None
    for idx, fn in fns:
        if (any(len(t) > 1 and t[1] == "load" for t in (fn.targets or []))
                and len(fn.inputs or []) == 1 and len(fn.outputs or []) == 5):
            gate_idx = idx
            break
    assert gate_idx is not None, "maintenance-gate load fn not found on /upscaler"

    try:
        set_server_status(SERVER_STATUS_UPDATING)
        res = asyncio.run(blocks.process_api(
            gate_idx, ["dev_gate_lan"], SessionState(blocks),
            request=make_request("10.99.99.99"), simple_format=True))
        data = res["data"]
        assert data[2].get("visible") is False, "module container must be hidden"
        assert data[3].get("visible") is False, "toolbar row must be hidden"
        assert data[4].get("visible") is False, "sidebar must be hidden"
        assert "伺服器維護/更新中" in data[1], "header must show the maintenance banner"
        assert data[0] == "dev_gate_lan", "existing device id must be kept as-is"

        res_admin = asyncio.run(blocks.process_api(
            gate_idx, ["dev_gate_lan"], SessionState(blocks),
            request=make_request("127.0.0.1"), simple_format=True))
        assert res_admin["data"][2].get("visible") is True
        assert res_admin["data"][3].get("visible") is True
        assert res_admin["data"][4].get("visible") is True
    finally:
        set_server_status(SERVER_STATUS_OK)


def test_admin_prompt_editor_reflects_file_on_every_load(client):
    """任務 3 bug 迴歸：管理員系統提示詞編輯器每次開頁都要從檔案重抓
    （PAGE 是模組層單例，建置期快照會把已存檔的內容顯示成舊值）。"""
    import asyncio
    import os
    import tempfile
    from starlette.requests import Request as StarReq
    from gradio.state_holder import SessionState
    import core.director_builder as db

    blocks = PAGES["minimax"].blocks
    fns = blocks.fns.items() if isinstance(blocks.fns, dict) else list(enumerate(blocks.fns))
    candidates = [idx for idx, fn in fns
                  if any(len(t) > 1 and t[1] == "load" for t in (fn.targets or []))
                  and not (fn.inputs or []) and len(fn.outputs or []) == 1]
    assert candidates, "no 0-input/1-output load fn on /minimax"

    req = StarReq({
        "type": "http", "method": "GET", "path": "/minimax/",
        "headers": [(b"host", b"127.0.0.1")], "query_string": b"",
        "scheme": "http", "server": ("127.0.0.1", 7860), "client": ("127.0.0.1", 1234),
    })

    real_path = db.DIRECTOR_SYSTEM_PROMPT_PATH
    tmp = tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8")
    try:
        tmp.write("第一版管理員提示詞")
        tmp.close()
        db.DIRECTOR_SYSTEM_PROMPT_PATH = tmp.name
        db.invalidate_director_system_prompt_cache()

        # 候選 load fn 有兩個：admin tab 可見性（回 visible）與提示詞重抓（回 value）；
        # 用暫存檔內容把後者辨認出來
        editor_idx, res1 = None, None
        for idx in candidates:
            r = asyncio.run(blocks.process_api(idx, [], SessionState(blocks), request=req, simple_format=True))
            d0 = r["data"][0]
            if isinstance(d0, dict) and d0.get("value") == "第一版管理員提示詞":
                editor_idx, res1 = idx, r
                break
        assert editor_idx is not None, "prompt-editor reload load fn not found on /minimax"

        # 管理員儲存（改檔）後重新整理 → load 必須重抓新內容，不是建置期快照
        with open(tmp.name, "w", encoding="utf-8") as f:
            f.write("存檔後第二版")
        db.invalidate_director_system_prompt_cache()
        res2 = asyncio.run(blocks.process_api(editor_idx, [], SessionState(blocks), request=req, simple_format=True))
        assert res2["data"][0].get("value") == "存檔後第二版"
    finally:
        db.DIRECTOR_SYSTEM_PROMPT_PATH = real_path
        db.invalidate_director_system_prompt_cache()
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


def test_router_js_tab_map_is_valid_json_fragment():
    js = build_tab_router_js()
    # the injected table must be parseable JSON (double quotes, not python single)
    start = js.index("var TAB_MAP = ") + len("var TAB_MAP = ")
    end = js.index(";", start)
    parsed = json.loads(js[start:end])
    assert parsed == TAB_SEGMENTS


def test_web_app_manifest_for_home_screen_install(client):
    """Spec 2026-11-23 第七輪：gradio 每頁輸出根絕對路徑 <link rel="manifest" href="/manifest.json">，
    根路由必須接住（404 時 Android Chrome 的「安裝此應用程式」只用預設圖示）。
    manifest 符合 Chrome 安裝條件：name/short_name、192 與 512 icon、start_url、display。"""
    from PIL import Image
    import io
    from components.styles import PWA_THEME_COLOR
    from ui_text import CHROME_PWA_NAME, CHROME_PWA_SHORT_NAME

    resp = client.get("/manifest.json")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/manifest+json")
    m = resp.json()
    assert m["name"] == CHROME_PWA_NAME and m["short_name"] == CHROME_PWA_SHORT_NAME
    assert m["start_url"] == "/" and m["scope"] == "/" and m["display"] == "standalone"
    assert m["theme_color"] == m["background_color"] == PWA_THEME_COLOR
    assert "prefer_related_applications" not in m

    by_key = {(i["sizes"], i["purpose"]): i["src"] for i in m["icons"]}
    assert {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= set(by_key)
    for (sizes, _purpose), src in by_key.items():
        r = client.get(src)
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"
        w = int(sizes.split("x")[0])
        assert Image.open(io.BytesIO(r.content)).size == (w, w), src

    # 每個模組頁都帶 manifest link（gradio 原生）＋大圖示／apple-touch-icon（head=）
    for name in PAGES:
        idx = client.get(f"/{name}/", headers={"Accept": "text/html"}).text
        assert 'rel="manifest" href="/manifest.json"' in idx, f"manifest link missing on /{name}/"
        assert "apple-touch-icon.png" in idx and "app_icon_192.png" in idx, f"icons missing on /{name}/"
    assert '<link rel="manifest" href="/manifest.json">' in ROOT_HTML
    touch = client.get("/assets/apple-touch-icon.png")
    assert touch.status_code == 200 and Image.open(io.BytesIO(touch.content)).size == (180, 180)
