"""
CSS and JavaScript definitions for MiniMax-H3 and multi-module AI WebUI.
"""

# ── Site favicon (Spec 2026-10-31 任務 2) ───────────────────────────────────
# 使用者自製的站 icon（影格+播放鍵）：assets/app_icon.png。
# webapp/server.py 在 ASGI 根掛 /assets 靜態目錄提供這個檔；三個模組頁與 "/"
# 跳轉頁的 <head> 都注入下面的 link（絕對路徑，跨 mount 通用）。
# 另外 server.py 掛了 /favicon.ico 路由兜底直接打 /favicon.ico 的瀏覽器。
FAVICON_FILE = "assets/app_icon.png"
# 手機桌面捷徑／安裝（Spec 2026-11-23 第七輪）：大尺寸 icon、iOS apple-touch-icon、狀態列底色。
# 各尺寸由 utils/app_icons.py 於伺服器啟動時產生；manifest 在根路由 /manifest.json（server.py），
# gradio 每頁已自帶 <link rel="manifest" href="/manifest.json">，這裡不重複。
PWA_THEME_COLOR = "#0b1220"
FAVICON_HTML = (
    f'<link rel="icon" type="image/png" href="/{FAVICON_FILE}">'
    '<link rel="icon" type="image/png" sizes="192x192" href="/assets/app_icon_192.png">'
    '<link rel="apple-touch-icon" sizes="180x180" href="/assets/apple-touch-icon.png">'
    f'<meta name="theme-color" content="{PWA_THEME_COLOR}">'
    '<meta name="mobile-web-app-capable" content="yes">'
    '<meta name="apple-mobile-web-app-capable" content="yes">'
    '<meta name="apple-mobile-web-app-title" content="__PWA_SHORT_NAME__">'
)

CUSTOM_CSS = """
/* Responsive adjustments for mobile screens */
.container {
    max-width: 1000px !important;
    margin-left: auto !important;
    margin-right: auto !important;
    padding: 10px !important;
}

/* Finger-friendly buttons */
button.primary-btn {
    font-size: 1.15rem !important;
    font-weight: 600 !important;
    height: 52px !important;
    border-radius: 10px !important;
    margin-top: 10px !important;
    box-shadow: 0 4px 12px rgba(0, 100, 255, 0.25) !important;
}

button.recover-btn {
    font-weight: 600 !important;
    border-radius: 8px !important;
    background-color: #0369a1 !important;
    color: white !important;
}

/* Header Banner */
.header-card {
    background: linear-gradient(135deg, #1e293b 0%, #0f172a 100%);
    border: 1px solid #334155;
    padding: 16px 20px;
    border-radius: 12px;
    margin-bottom: 12px;
    color: #f8fafc;
}

.ip-badge {
    background-color: #0284c7;
    color: white;
    padding: 4px 10px;
    border-radius: 6px;
    font-family: monospace;
    font-weight: bold;
}

.id-badge {
    background-color: #334155;
    color: #38bdf8;
    padding: 3px 8px;
    border-radius: 6px;
    font-family: monospace;
    font-weight: 600;
}

/* Header ID Badge Copy Button */
.id-badge-btn {
    background-color: #334155;
    color: #38bdf8;
    border: 1px solid #475569;
    padding: 3px 10px;
    border-radius: 6px;
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 0.88rem;
    font-weight: 600;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 4px;
    line-height: 1.4;
    transition: all 0.15s ease-in-out;
    user-select: none;
    -webkit-user-select: none;
    vertical-align: middle;
}

.id-badge-btn:hover {
    background-color: #475569;
    color: #7dd3fc;
    border-color: #38bdf8;
    box-shadow: 0 0 8px rgba(56, 189, 248, 0.25);
}

.id-badge-btn:active {
    transform: scale(0.96);
    background-color: #1e293b;
}

/* Header ID Edit Icon Button */
.id-edit-btn {
    background-color: #334155;
    color: #f8fafc;
    border: 1px solid #475569;
    padding: 3px 8px;
    border-radius: 6px;
    font-size: 0.85rem;
    line-height: 1.4;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    transition: all 0.15s ease-in-out;
    user-select: none;
    -webkit-user-select: none;
    vertical-align: middle;
}

.id-edit-btn:hover {
    background-color: #475569;
    border-color: #38bdf8;
    box-shadow: 0 0 8px rgba(56, 189, 248, 0.25);
    transform: scale(1.05);
}

.id-edit-btn:active {
    transform: scale(0.95);
}

/* Hidden Trigger Button for clean layout */
.hidden-trigger-btn {
    position: fixed !important;
    left: -9999px !important;
    top: -9999px !important;
    width: 1px !important;
    height: 1px !important;
    padding: 0 !important;
    margin: 0 !important;
    border: none !important;
    opacity: 0 !important;
    pointer-events: none !important;
    overflow: hidden !important;
}

/* Mobile video player fix */
video {
    width: 100% !important;
    border-radius: 8px !important;
    background-color: #000;
}

/* Prevent virtual keyboard on dropdowns for mobile */
.gr-dropdown input {
    cursor: pointer !important;
    -webkit-user-select: none !important;
    user-select: none !important;
}

.header-row {
    align-items: center;
    margin-bottom: 4px;
}

/* ==================================================================
   狀態回饋訊息（Spec 2026-10-31 任務 3）：
   後端狀態、最後一幀提示、管理員操作訊息等 feedback 一律改成
   「像任務進度訊息一樣」的自然文字行——不得被任何方塊包住。
   除了把 class 本體的描繪清空，也一併脱掉 gradio 預設 .block 包装層
   的背景/框線（截圖中的「兩層方塊」就是 class 一層 + .block 一層）。
   ================================================================== */
.backend-status-box {
    min-height: 1.6em !important;
    line-height: 1.5 !important;
    padding: 0 !important;
    margin: 0 0 6px 0 !important;
    border-radius: 0 !important;
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    box-sizing: border-box !important;
}

/* elem_classes 落在 .block 的內層時，外層 .block 仍会被主題描邊/上色 ⇒ 再層方塊 */
.block:has(> .backend-status-box) {
    background: transparent !important;
    border: none !important;
    padding: 0 !important;
    box-shadow: none !important;
}

.backend-status-box .prose {
    background: transparent !important;
    padding: 0 !important;
    margin: 0 !important;
}

.backend-status-box p {
    margin: 0 !important;
    padding: 0 !important;
}

/* ==================================================================
   Sidebar Overlay & Layout Preservation (展開時覆蓋而非擠壓原有UI)

   ⚠️ 只准覆蓋 .sidebar 本體：`.sidebar-parent` 是 gradio 6 包住整個 App
   的 flex 主容器，舊版那種 class 子字串相容的寬側欄選擇器曾把整個頁面壓成
   260px 寬（手機/電腦版窄直幅的元兇，已被防回歸測試封鎖）。寬度與定位現在
   統一由下方一組 :not(.right) 規則處理（同時壓過 gradio 手機斷點的 100vw
   原生規則）。
   ================================================================== */
.sidebar-parent,
.sidebar-parent:has(.sidebar.open),
.sidebar-parent:has(.sidebar.open:not(.right)),
.sidebar-parent:has(.sidebar.open.right),
div:has(> .sidebar.open) {
    padding-left: 0 !important;
    padding-right: 0 !important;
    transition: none !important;
}

.sidebar:not(.right),
.sidebar.svelte-1uruprb:not(.right) {
    background: #0f172a !important;
    border-right: 1px solid #334155 !important;
    z-index: 1005 !important;
    width: 260px !important;
    left: -260px !important;
}

.sidebar.open:not(.right),
.sidebar.open.svelte-1uruprb:not(.right) {
    transform: translateX(260px) !important;
    box-shadow: 6px 0 24px rgba(0, 0, 0, 0.6) !important;
    z-index: 1005 !important;
}

/* Sidebar 收合拉頁籤（gradio 原生 chevron 預設深色背景下幾乎看不見，這裡改成高對比可辨識樣式）
   展開時位於儀表板右上角、收起時位於螢幕左緣，點一下就收合/展開 */
.sidebar .toggle-button {
    top: 12px !important;
    width: 30px !important;
    height: 40px !important;
    background: #1e293b !important;
    border: 1px solid #38bdf8 !important;
    z-index: 1006 !important;
}

.sidebar .chevron-left {
    width: 10px !important;
    height: 10px !important;
    border-top: 2px solid #7dd3fc !important;
    border-right: 2px solid #7dd3fc !important;
}

.sidebar .toggle-button:hover {
    background: #334155 !important;
    border-color: #7dd3fc !important;
}

/* (舊 Mobile Sidebar Width Override 區塊已移除：上方統一側欄規則已含手機端，
   gradio 手機斷點的 100vw 原生規則由 :not(.right) 選擇器等價壓制) */

/* 3 Simple Clean Options for Dashboard (無冗贅按鈕與說明) */
.dashboard-title {
    margin: 4px 0 12px 0 !important;
    color: #e2e8f0 !important;
    font-size: 1.1rem !important;
    font-weight: 700 !important;
}

/* 側欄改頁面連結後（/minimax /upscaler /strata 各自獨立頁面），
   直接樣式化 <a.dashboard-link>；外觀與舊 radio 選項完全一致。 */
.dashboard-simple-radio {
    background: transparent !important;
    border: none !important;
    padding: 0 !important;
}

.dashboard-nav-links {
    display: flex !important;
    flex-direction: column !important;
    gap: 8px !important;
}

a.dashboard-link {
    display: flex !important;
    align-items: center !important;
    padding: 12px 14px !important;
    background: #1e293b !important;
    border: 1px solid #334155 !important;
    border-radius: 8px !important;
    color: #e2e8f0 !important;
    font-size: 0.95rem !important;
    font-weight: 500 !important;
    text-decoration: none !important;
    cursor: pointer !important;
    transition: all 0.15s ease-in-out !important;
    margin: 0 !important;
}

a.dashboard-link:hover {
    border-color: #38bdf8 !important;
    background: #253349 !important;
    color: #38bdf8 !important;
}

a.dashboard-link.active {
    border-color: #38bdf8 !important;
    background: #0284c7 !important;
    color: #ffffff !important;
    font-weight: 600 !important;
    box-shadow: 0 2px 8px rgba(2, 132, 199, 0.35) !important;
}

/* ==================================================================
   深色文字防呆：无论系統/gradio 主題是白是黑，這些區塊內部文字一律
   直接指定淺色，避免白主題系統下出現「黑字壓深底」（整個 body 是深底）。
   ================================================================== */
.header-card h2,
.header-card > div {
    color: #f8fafc !important;
}

.backend-status-box {
    color: #e2e8f0 !important;
    font-size: 0.9rem !important;
    font-weight: 500 !important;
}

/* 影片導演狀態行（同樣採無方框純文字行風格） */
.director-thinking { color: #38bdf8 !important; font-weight: 500; }
.director-ok { color: #4ade80 !important; font-weight: 500; }
.director-warn { color: #fbbf24 !important; font-weight: 500; }

.backend-status-box p {
    color: #e2e8f0 !important;
}

/* ==================================================================
   Desktop layout optimization (viewport >= 1024px).
   Gradio 6 is mobile-first: without these rules the app renders as a
   narrow centered column on a desktop browser. Everything below is
   wrapped in a min-width media query, so phone/tablet layouts (<1024px)
   are byte-for-byte unaffected.
   ================================================================== */
@media (min-width: 1024px) {
    .container {
        max-width: 1280px !important;
        padding: 16px 32px !important;
    }

    /* Give the dashboard toggle & header a little more breathing room */
    .header-card {
        padding: 18px 26px;
        margin-bottom: 16px;
    }
}

/* ==================================================================
   comfy-mss 人聲/伴奏混音播放器（Spec 2026-11-21 第二輪）
   markup 由 views/comfy_mss/view.build_mss_player_html 產生；行為見
   本檔 MSS_MIX_PLAYER_JS。
   ================================================================== */
.mss-player {
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 14px 16px;
    border: 1px solid rgba(148, 163, 184, 0.25);
    border-radius: 12px;
    background: rgba(148, 163, 184, 0.06);
}
.mss-player-title {
    font-weight: 600;
    font-size: 1.02em;
}
.mss-row {
    display: flex;
    align-items: center;
    gap: 10px;
}
.mss-play {
    min-width: 46px;
    font-size: 1.05em;
    line-height: 1;
    padding: 8px 10px;
    border-radius: 10px;
    border: 1px solid rgba(148, 163, 184, 0.35);
    background: rgba(148, 163, 184, 0.12);
    cursor: pointer;
}
.mss-play:disabled {
    cursor: wait;
    opacity: 0.65;
}
.mss-player.mss-loading .mss-row,
.mss-player.mss-loading .mss-mix-row,
.mss-player.mss-loading .mss-mix-center {
    opacity: 0.6;
}
.mss-seek { flex: 1; }
.mss-time {
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    opacity: 0.75;
    font-size: 0.9em;
}
.mss-mix-row {
    display: flex;
    align-items: center;
    gap: 10px;
}
.mss-mix { flex: 1; accent-color: #22c55e; }
.mss-mix-side {
    font-size: 0.85em;
    opacity: 0.8;
    white-space: nowrap;
}
.mss-mix-center {
    text-align: center;
    font-size: 0.8em;
    opacity: 0.55;
    margin-top: -6px;
}
.mss-dl { display: flex; gap: 12px; flex-wrap: wrap; }
.mss-dl a {
    text-decoration: none;
    font-size: 0.9em;
    padding: 6px 12px;
    border: 1px solid rgba(148, 163, 184, 0.3);
    border-radius: 8px;
}
.mss-hint { font-size: 0.8em; opacity: 0.6; }

/* ==================================================================
   任務詳細資料卡（歷史分頁／管理頁共用，core/task_display.py，Spec 2026-11-23）
   顏色一律走 gradio 主題變數（深淺色都可讀）；長模型名／檔名／提示詞強制換行，
   手機（≤640px）標籤欄收窄、字級略縮，值自動換行，不再橫向捲動。
   ================================================================== */
.task-detail {
    font-size: 0.92rem;
    line-height: 1.55;
    color: var(--body-text-color);
    min-width: 0;
}
.task-detail .td-title { font-size: 1.05rem; font-weight: 700; margin-bottom: 8px; }
.task-detail .td-sec {
    font-weight: 700;
    margin: 12px 0 6px;
    padding-top: 10px;
    border-top: 1px solid var(--border-color-primary);
}
.task-detail .td-grid {
    display: grid;
    grid-template-columns: minmax(6.5em, max-content) minmax(0, 1fr);
    gap: 4px 14px;
    margin: 0;
}
.task-detail .td-grid dt { color: var(--body-text-color-subdued); font-weight: 600; }
.task-detail .td-grid dd { margin: 0; min-width: 0; overflow-wrap: anywhere; }
.task-detail code {
    font-size: 0.86em;
    padding: 1px 5px;
    border-radius: 4px;
    background: var(--background-fill-secondary);
    overflow-wrap: anywhere;
    white-space: normal;
}
.task-detail .td-files { margin: 0; padding-left: 1.2em; }
.task-detail .td-files li { overflow-wrap: anywhere; }
.task-detail .td-prompt {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    max-height: 260px;
    overflow-y: auto;
    padding: 8px 10px;
    border-radius: 6px;
    border: 1px solid var(--border-color-primary);
    background: var(--background-fill-secondary);
}
.task-detail .td-note { color: var(--body-text-color-subdued); font-style: italic; }

@media (max-width: 640px) {
    /* 手機：維持兩欄但標籤欄封頂 34%、字級略縮，長值自動換行（全堆疊會把參數表拉得太長） */
    .task-detail { font-size: 0.86rem; }
    .task-detail .td-grid { grid-template-columns: minmax(4.5em, 34%) minmax(0, 1fr); gap: 3px 10px; }
    /* 歷史分頁按鈕列：下拉獨占一行在上，刷新／刪除兩鈕並排在下 */
    .history-toolbar { flex-wrap: wrap !important; }
    /* gradio 會把表單元件包進 div.form，故以 :has() 命中下拉的外層 */
    .history-toolbar > .form:has(.history-dropdown),
    .history-toolbar > .history-dropdown { flex: 1 1 100% !important; order: -1; }
    .history-toolbar > button {
        flex: 1 1 40% !important; min-width: 0 !important;
        white-space: nowrap; padding-left: 8px !important; padding-right: 8px !important;
    }
}
"""

CUSTOM_HEAD_JS = """
<script>
window.copyDeviceId = function(btn, text) {
    function showSuccess() {
        var orig = btn.innerHTML;
        btn.innerHTML = '✅ 已複製!';
        btn.style.borderColor = '#22c55e';
        btn.style.color = '#86efac';
        setTimeout(function() {
            btn.innerHTML = orig;
            btn.style.borderColor = '';
            btn.style.color = '';
        }, 1500);
    }
    if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(showSuccess, function() {
            window.fallbackCopy(text, showSuccess);
        });
    } else {
        window.fallbackCopy(text, showSuccess);
    }
};

window.fallbackCopy = function(text, cb) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    ta.style.top = '-9999px';
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    try {
        var successful = document.execCommand('copy');
        if (successful) {
            cb();
        } else {
            prompt('請手動選取並複製代碼：', text);
        }
    } catch (err) {
        prompt('請手動選取並複製代碼：', text);
    }
    document.body.removeChild(ta);
};

window.triggerEditId = function() {
    var triggerBtn = document.getElementById('edit-id-trigger-btn');
    if (triggerBtn) {
        var btn = triggerBtn.tagName === 'BUTTON' ? triggerBtn : triggerBtn.querySelector('button');
        if (btn) {
            btn.click();
        } else {
            triggerBtn.click();
        }
    }
};

/* ---- 下拉選單「再點一次收起」補丁 ----
   gradio 上游限制：Dropdown/Multiselect 展開後再按触发区不会收起
   （只支援點外面或按 Esc 收合；见 GitHub gradio#3532 系列行為）。
   本補丁偵測「選單已開著、這一下落在触发区（選單外）」的情况，在 gradio
   自己的 click handler 跑完後，補發一發組件内建的 Escape 收合路徑
   （已核對 6.30 前端 bundle：keydown Escape -> open=false）。
   不 intercept、不 preventDefault，gradio 升級後若原生支援收合，本補丁
   的「仍開著才補發」檢查會讓它自動失效。 */
(function () {
    function visibleListbox() {
        var lbs = document.querySelectorAll('[role="listbox"]');
        for (var i = 0; i < lbs.length; i++) {
            if (lbs[i].getClientRects().length) return lbs[i];
        }
        return null;
    }
    document.addEventListener('click', function (ev) {
        var lb = visibleListbox();
        if (!lb || lb.contains(ev.target)) return;      // 沒開著／點的是選項 → 交給 gradio
        var host = lb.parentElement || lb;              // 展開時 container 涵蓋 触发区+選單
        var lbRect = lb.getBoundingClientRect();
        var hitHeader = false;
        var hostRects = host.getClientRects();
        for (var i = 0; i < hostRects.length; i++) {
            var r = hostRects[i];
            var inHost = ev.clientX >= r.left && ev.clientX <= r.right &&
                         ev.clientY >= r.top && ev.clientY <= r.bottom;
            var inList = ev.clientX >= lbRect.left && ev.clientX <= lbRect.right &&
                         ev.clientY >= lbRect.top && ev.clientY <= lbRect.bottom;
            if (inHost && !inList) { hitHeader = true; break; }
        }
        if (!hitHeader) return;                          // 點框外 → gradio 點外面收合已處理
        setTimeout(function () {
            if (!visibleListbox()) return;               // gradio 自己收了就不插手
            var target = document.activeElement || document.body;
            var init = { key: 'Escape', code: 'Escape', keyCode: 27, which: 27,
                         bubbles: true, cancelable: true };
            target.dispatchEvent(new KeyboardEvent('keydown', init));
            target.dispatchEvent(new KeyboardEvent('keyup', init));
        }, 0);
    }, true);
})();

/* ---- comfy-mss 人聲/伴奏混音播放器（Spec 2026-11-21 第二輪）----
   頁內 gr.HTML 只輸出 markup（data-mss-player＋data-vocal-url/data-inst-url），
   行為由本區塊實作：Web Audio 兩條 gain bus（vocal／inst）並聯到 destination，
   混音滑桿 p∈[0,1] → g_vocal=min(1,2(1-p))、g_inst=min(1,2p)——最左＝純人聲、
   最右＝純伴奏、正中間兩條 bus 都是 1，人聲＋伴奏疊加＝原曲。參考 muscriptor
   web/src/audio.ts 的雙 bus 設計；setTargetAtTime 讓播放中拖滑桿即時變換不-click。
   播放器掛載時即背景預載並解碼兩軌（AudioBuffer 依 URL 做 LRU 快取），就緒後解鎖 UI；按播放時 resume AudioContext 瞬間起播。 */
(function () {
    if (window.__mssPlayerBoot) return;
    window.__mssPlayerBoot = true;
    var PLAY = "__PLAY_BTN__";
    var PAUSE = "__PAUSE_BTN__";
    var LOADING = "__LOADING_BTN__";
    var LOADING_TEXT = "__LOADING_TEXT__";
    var FAILED = "__FAILED__";

    var ctx = null;
    var cache = {};                                  // url -> Promise<AudioBuffer|null>
    var cacheOrder = [];                             // LRU 順序（尾端為最近使用）
    var MAX_CACHE = 8;
    var activePlayers = [];                          // [{ root, isStale, pause, dispose }]
    var activePlaying = null;                        // { root, pause }：同時只播放一組播放器（分離／歷史互不疊音）
    function ac() {
        if (!ctx || ctx.state === "closed") {
            ctx = new (window.AudioContext || window.webkitAudioContext)();
        }
        return ctx;
    }
    function removeFromOrder(u) {
        var idx = cacheOrder.indexOf(u);
        if (idx >= 0) cacheOrder.splice(idx, 1);
    }
    function touchCache(u) {
        removeFromOrder(u);
        cacheOrder.push(u);
        while (cacheOrder.length > MAX_CACHE) {
            var oldest = cacheOrder.shift();
            if (oldest && oldest !== u) delete cache[oldest];
        }
    }
    function decode(url) {
        if (!url) return Promise.resolve(null);
        if (cache[url]) {
            touchCache(url);
            return cache[url];
        }
        touchCache(url);
        var p = fetch(url).then(function (r) {
            if (!r.ok) throw new Error("HTTP " + r.status);
            return r.arrayBuffer();
        }).then(function (b) {
            return ac().decodeAudioData(b);
        }).catch(function (err) {
            if (cache[url] === p) {
                delete cache[url];
                removeFromOrder(url);
            }
            if (typeof console !== "undefined" && console.warn) {
                console.warn("[MSS Player] Audio decode failed:", url, err);
            }
            return null;
        });
        cache[url] = p;
        return p;
    }
    function fmt(t) {
        if (!isFinite(t) || t < 0) t = 0;
        var m = Math.floor(t / 60), s = Math.floor(t % 60);
        return m + ":" + (s < 10 ? "0" : "") + s;
    }
    function playerKey(root) {
        return JSON.stringify([
            root.getAttribute("data-vocal-url") || "",
            root.getAttribute("data-inst-url") || "",
        ]);
    }

    function initPlayer(root) {
        if (root.__mssInit) return;                  // gradio 重渲染後 MutationObserver 會再掃到
        root.__mssInit = true;
        var vocalUrl = root.getAttribute("data-vocal-url") || "";
        var instUrl = root.getAttribute("data-inst-url") || "";
        var key = playerKey(root);
        var playBtn = root.querySelector(".mss-play");
        var seek = root.querySelector(".mss-seek");
        var timeEl = root.querySelector(".mss-time");
        var mix = root.querySelector(".mss-mix");
        var boundListeners = [];
        function bind(el, evt, fn) {
            if (!el) return;
            el.addEventListener(evt, fn);
            boundListeners.push([el, evt, fn]);
        }
        // gen：每次 preload/play/pause/dispose 遞增；過期的非同步回調一律忽略
        var st = {
            ready: false,
            loading: false,
            playing: false,
            disposed: false,
            bufs: null,
            offset: 0,
            duration: 0,
            t0: 0,
            gen: 0,
            nodes: [],
            gainV: null,
            gainI: null,
        };

        function isStale() {
            return !root.isConnected || !root.hasAttribute("data-mss-player")
                || playerKey(root) !== key
                || root.querySelector(".mss-play") !== playBtn
                || root.querySelector(".mss-seek") !== seek
                || root.querySelector(".mss-mix") !== mix
                || root.querySelector(".mss-time") !== timeEl;
        }
        function setControlsDisabled(flag) {
            if (playBtn) playBtn.disabled = flag;
            if (seek) seek.disabled = flag;
            if (mix) mix.disabled = flag;
        }
        function setLoadingUI() {
            if (root.classList) root.classList.add("mss-loading");
            setControlsDisabled(true);
            if (playBtn) playBtn.textContent = LOADING;
            if (seek) seek.value = "0";
            if (timeEl) timeEl.textContent = LOADING_TEXT;
        }
        function setReadyUI() {
            if (root.classList) root.classList.remove("mss-loading");
            setControlsDisabled(false);
            if (playBtn) playBtn.textContent = st.playing ? PAUSE : PLAY;
            if (seek) seek.value = String(Math.round(st.duration ? st.offset / st.duration * 1000 : 0));
            if (timeEl) timeEl.textContent = fmt(st.offset) + " / " + fmt(st.duration);
        }
        function setFailedUI() {
            if (root.classList) root.classList.remove("mss-loading");
            if (playBtn) { playBtn.disabled = false; playBtn.textContent = PLAY; }
            if (seek) seek.disabled = true;
            if (mix) mix.disabled = true;
            if (timeEl) timeEl.textContent = FAILED;
        }
        function mixP() {
            var v = parseFloat(mix && mix.value);
            return isNaN(v) ? 0.5 : Math.min(1, Math.max(0, v / 100));
        }
        function applyMix() {
            if (st.disposed || !st.gainV || !st.gainI) return;
            var c = ac(), p = mixP();
            st.gainV.gain.setTargetAtTime(Math.min(1, 2 * (1 - p)), c.currentTime, 0.02);
            st.gainI.gain.setTargetAtTime(Math.min(1, 2 * p), c.currentTime, 0.02);
        }
        function cleanup() {
            for (var i = 0; i < st.nodes.length; i++) {
                try { st.nodes[i].stop(); } catch (e) {}
                try { st.nodes[i].disconnect(); } catch (e) {}
            }
            st.nodes = [];
            if (st.gainV) { try { st.gainV.disconnect(); } catch (e) {} }
            if (st.gainI) { try { st.gainI.disconnect(); } catch (e) {} }
            st.gainV = st.gainI = null;
        }
        function clearActive() {
            if (activePlaying && activePlaying.root === root) activePlaying = null;
        }
        function setPlayingUI() {
            if (playBtn) playBtn.textContent = st.playing ? PAUSE : PLAY;
        }
        function curTime() {
            return st.playing ? st.offset + (ac().currentTime - st.t0) : st.offset;
        }
        function dispose() {
            if (st.disposed) return;
            st.disposed = true;
            st.gen++;                                // 作廢還在載入中的 preload/play
            st.playing = false;
            st.loading = false;
            st.ready = false;
            st.bufs = null;
            clearActive();
            cleanup();
            for (var i = 0; i < boundListeners.length; i++) {
                var item = boundListeners[i];
                try { item[0].removeEventListener(item[1], item[2]); } catch (e) {}
            }
            boundListeners = [];
            root.__mssInit = false;
        }
        function finish() {
            if (st.disposed) return;
            st.playing = false;
            st.offset = 0;
            clearActive();
            cleanup();
            setPlayingUI();
            if (seek) seek.value = "0";
            if (timeEl) timeEl.textContent = "0:00 / " + fmt(st.duration);
        }
        function pause() {
            if (st.disposed) return;
            st.gen++;                                // 作廢還在載入中的 play()
            st.loading = false;
            st.offset = curTime();
            st.playing = false;
            clearActive();
            cleanup();
            setPlayingUI();
        }
        var ctrl = { root: root, isStale: isStale, pause: pause, dispose: dispose };
        activePlayers.push(ctrl);

        function tick() {
            if (st.disposed || isStale()) {          // gradio 已移除或原地換歌 → 立即無聲收尾
                dispose();
                return;
            }
            if (!st.playing) return;
            var cur = curTime();
            if (st.duration && cur >= st.duration) { finish(); return; }
            if (seek) seek.value = String(Math.round(st.duration ? cur / st.duration * 1000 : 0));
            if (timeEl) timeEl.textContent = fmt(cur) + " / " + fmt(st.duration);
            requestAnimationFrame(tick);
        }
        function startPlayback(bufs, gen) {
            if (isStale()) { dispose(); return; }
            if (st.disposed || gen !== st.gen) return;
            var c = ac();
            cleanup();
            activePlaying = ctrl;

            function beginNodes() {
                if (isStale()) { dispose(); return; }
                if (st.disposed || gen !== st.gen) return;
                var gV = c.createGain(), gI = c.createGain();
                gV.connect(c.destination);
                gI.connect(c.destination);
                st.gainV = gV;
                st.gainI = gI;
                applyMix();
                st.duration = Math.max(bufs[0] ? bufs[0].duration : 0, bufs[1] ? bufs[1].duration : 0);
                var off = Math.min(st.offset, st.duration);
                st.offset = off;
                st.t0 = c.currentTime;
                st.playing = true;
                setPlayingUI();
                for (var k = 0; k < 2; k++) {        // 0=vocal bus、1=inst bus
                    var buf = bufs[k];
                    if (!buf) continue;
                    var src = c.createBufferSource();
                    src.buffer = buf;
                    src.connect(k === 0 ? gV : gI);
                    src.onended = (function (mySrc) {
                        return function () {
                            if (st.disposed || gen !== st.gen || !st.playing) return;
                            var idx = st.nodes.indexOf(mySrc);
                            if (idx >= 0) st.nodes.splice(idx, 1);
                            if (!st.nodes.length) finish();
                        };
                    })(src);
                    src.start(0, off);
                    st.nodes.push(src);
                }
                requestAnimationFrame(tick);
            }

            var resumeP = (c.state === "suspended" && typeof c.resume === "function") ? c.resume() : null;
            if (resumeP && typeof resumeP.then === "function") {
                resumeP.then(beginNodes, function (err) {
                    if (st.disposed || gen !== st.gen) return;
                    if (typeof console !== "undefined" && console.warn) {
                        console.warn("[MSS Player] AudioContext resume failed:", err);
                    }
                    st.playing = false;
                    clearActive();
                    cleanup();
                    setPlayingUI();
                });
            } else {
                beginNodes();
            }
        }
        function preload(autoPlay) {
            if (st.disposed || isStale()) { dispose(); return; }
            var gen = ++st.gen;
            st.loading = true;
            st.ready = false;
            setLoadingUI();
            Promise.all([decode(vocalUrl), instUrl ? decode(instUrl) : Promise.resolve(null)])
            .then(function (bufs) {
                if (isStale()) { dispose(); return; }
                if (st.disposed || gen !== st.gen) return;
                st.loading = false;
                var missingVocal = vocalUrl && !bufs[0];
                var missingInst = instUrl && !bufs[1];
                if ((!bufs[0] && !bufs[1]) || missingVocal || missingInst) {
                    st.bufs = null;
                    st.ready = false;
                    clearActive();
                    cleanup();
                    setFailedUI();
                    return;
                }
                st.bufs = bufs;
                st.duration = Math.max(bufs[0] ? bufs[0].duration : 0, bufs[1] ? bufs[1].duration : 0);
                st.ready = true;
                setReadyUI();
                if (autoPlay) startPlayback(bufs, gen);
            });
        }
        function play() {
            if (st.disposed || isStale()) { dispose(); return; }
            if (st.loading) return;
            if (activePlaying && activePlaying.root !== root) {
                activePlaying.pause();
            }
            if (!st.ready || !st.bufs) {
                preload(true);
                return;
            }
            var gen = ++st.gen;
            startPlayback(st.bufs, gen);
        }

        bind(playBtn, "click", function () {
            if (st.disposed || isStale()) { syncPlayers(); return; }
            if (st.loading) return;
            if (st.playing) pause(); else play();
        });
        bind(seek, "input", function () {
            if (st.disposed || isStale() || !st.ready || !st.duration) return;
            var frac = Math.min(1, Math.max(0, (parseFloat(seek.value) || 0) / 1000));
            st.offset = frac * st.duration;
            if (st.playing) { play(); }              // 從新位置重來（play 會 bump gen 停掉舊來源）
            else if (timeEl) timeEl.textContent = fmt(st.offset) + " / " + fmt(st.duration);
        });
        bind(mix, "input", applyMix);
        // 初始化即開始預載兩軌音訊，解碼就緒後才解鎖 UI 呈現 Ready
        preload(false);
    }

    function syncPlayers() {
        for (var j = activePlayers.length - 1; j >= 0; j--) {
            if (activePlayers[j].isStale()) {
                activePlayers[j].dispose();
                activePlayers.splice(j, 1);
            }
        }
        var nodes = document.querySelectorAll("[data-mss-player]");
        for (var i = 0; i < nodes.length; i++) initPlayer(nodes[i]);
    }
    function boot() {
        syncPlayers();
        new MutationObserver(syncPlayers).observe(document.body, {
            childList: true,
            subtree: true,
            attributes: true,
            attributeFilter: ["data-mss-player", "data-vocal-url", "data-inst-url"],
        });
    }
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
    else boot();
})();
</script>
"""


# 播放器按鈕／錯誤文字由 ui_text 提供（站體使用者文字統一來源）：
# 用 token 替換而非 % 格式化，JS 內文的 % 不會相沖。
from ui_text import (
    COMFY_MSS_PLAY_BTN,
    COMFY_MSS_PAUSE_BTN,
    COMFY_MSS_LOADING_BTN,
    COMFY_MSS_PLAYER_LOADING,
    COMFY_MSS_PLAYER_FAILED,
)
CUSTOM_HEAD_JS = (
    CUSTOM_HEAD_JS
    .replace("__PLAY_BTN__", COMFY_MSS_PLAY_BTN)
    .replace("__PAUSE_BTN__", COMFY_MSS_PAUSE_BTN)
    .replace("__LOADING_BTN__", COMFY_MSS_LOADING_BTN)
    .replace("__LOADING_TEXT__", COMFY_MSS_PLAYER_LOADING)
    .replace("__FAILED__", COMFY_MSS_PLAYER_FAILED)
)

import html as _html
from ui_text import CHROME_PWA_SHORT_NAME
FAVICON_HTML = FAVICON_HTML.replace("__PWA_SHORT_NAME__", _html.escape(CHROME_PWA_SHORT_NAME, quote=True))
