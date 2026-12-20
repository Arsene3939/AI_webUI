# 使用手冊與規範
## 伺服器維護旗標 (`SERVER_STATUS`)，**每次開始更動程式碼前要改**
- **目的**：
  - 當管理者或開發者需要對伺服器進行更新、模型替換或代碼維護時，可平滑將 WebUI 切換至維護模式，防止使用者在維護期間發送生成請求導致任務異常或損壞。
- **旗標定義與介面 (`config.py`)**：
  - 常數：`SERVER_STATUS_OK = "OK"`, `SERVER_STATUS_UPDATING = "UPDATING"`
  - 全域變數：`SERVER_STATUS`（預設為 `SERVER_STATUS_OK`）
  - 介面函式：`get_server_status() -> str`、`set_server_status(status: str) -> None`
- **使用方式**：
  1. **代碼/配置檔設定**：
     - 在修改代碼前，於 `config.py` 將 `SERVER_STATUS = SERVER_STATUS_UPDATING`。
     - 或在 Python 腳本/控制台中執行：`from config import set_server_status, SERVER_STATUS_UPDATING; set_server_status(SERVER_STATUS_UPDATING)`。
  2. **環境變數設定**：
     - 在啟動伺服器前於終端設定：`set SERVER_STATUS=UPDATING`（Windows）或 `export SERVER_STATUS=UPDATING`（Linux）。
  3. **維護完成後恢復**：
     - 將 `config.py` 改回 `SERVER_STATUS = SERVER_STATUS_OK`，或調用 `set_server_status(SERVER_STATUS_OK)`，或取消環境變數。
## 注意事項
- 應避免UI介面出現過多開發相關字詞，讓使用者只看到他需要看到的東西

---

# 接下來要執行的任務與詳細規劃：

## 1. 各種歷史頁面要顯示詳細內容：除了現在已有的以外、還要加上該次生成的所有參數。

### 現況
- 各頁歷史分頁共用 `components/history_gallery.py`；`on_select_history_item` 只顯示
  任務類型／時間／耗時／單檔檔名／提示詞（失敗單再多狀態與步數），完全沒列 `task.params`。
- 管理頁任務詳細（`AdminManager.on_select_admin_task` + `ADMIN_TASK_DETAIL_MD`）只硬塞
  寬/高/種子/長度四個參數，其他模組（comfy_mss／upscaler…）的參數一律看不到。
- 多輸出任務（comfy_mss 人聲＋伴奏兩軌）只列第 0 軌檔名。

### 規畫
1. `ui_text/upscaler.py`（歷史共用文案區）：
   - 新增 `TASK_PARAM_LABELS`：參數鍵 → 中文標籤對照表，涵蓋 minimax（含 first_frame/last_frame/duration/steps…）、upscaler、comfy_image、comfy_mss、strata 各模組 `task.params` 的鍵。
   - 新增 `TASK_PARAM_BOOL_YES`／`TASK_PARAM_BOOL_NO`、`TASK_PARAM_EMPTY`（空值佔位）、`TASK_HISTORY_PARAMS_LABEL`。
   - `TASK_HISTORY_INFO_DONE`／`TASK_HISTORY_INFO_FAILED` 模板各加「* **生成參數**：＋參數清單」段落；DONE 的「檔案名稱」改「產出檔案」，多檔（`output_paths` ≥2，如 MSS 兩軌）全部列出。
2. `components/history_gallery.py`：
   - 新增 `format_params_markdown(params, indent)`：逐條列出 `task.params` 全部鍵值；已另顯示的 `prompt`／`positive` 跳過；bool → 是/否；清單以「、」串；檔案路徑鍵（audio/video/first_frame/last_frame）只顯示檔名；超長值截斷；未知鍵底線轉空格；空參數顯示佔位。
   - `on_select_history_item` 完成／失敗兩條路徑都附加參數段落；完成單輸出檔名清單。
3. 管理頁同步：`ADMIN_TASK_DETAIL_MD` 移除硬塞四項、改放完整參數清單，`on_select_admin_task` 共用同一 `format_params_markdown`。
4. 測試：新增標籤映射／值格式化／歷史與管理詳細含參數段落的斷言；修正受模板改動影響的既有測試。

## 2. 管理員頁面除了本機用127.0.0.1 IP可以直接判斷之外，手動加入時改用device ID。

### 現況
- `outputs/admin_ips.json`＝IP 清單；`is_super_user(request)` 依 `gr.Request.client.host`：迴環自動管理、比對 LAN、比對白名單 IP。
- 管理頁 UI 只有「新增管理員 IP」輸入框＋移除下拉；裝置 ID（`gr.BrowserState`，瀏覽器產生）只顯示在「目前連線裝置」表格，無法直接授權。

### 規畫
1. 儲存升級：`admin_ips.json` 改 `{"ips": [...], "devices": [...]}`；舊純清單格式讀取時自動視為 ips（向後相容，不需手動遷移）。
2. `core/admin_manager.py`：
   - `load_admin_device_list()`／`save_admin_device_list()`（各自保留另一鍵）；
   - `is_super_user(request, device_id=None)`：①迴環 IP→管理（不變）②LAN/白名單 IP（不變）③新增：device_id 命中 devices 白名單→管理（不依賴 request）；
   - `check_super_user_visibility(request, device_id=None)`；
   - 新增 `on_add_admin_device`／`on_remove_admin_entry`（移除下拉同時列裝置 ID 與殘留舊 IP）；chips 面板區分「本機／裝置／舊 IP」。
3. UI（`BaseAdminTab`）：新增區改為「新增管理員裝置 ID」文字框（可貼「目前連線裝置」表格裡的 ID）＋加入鈕；移除列改名「移除授權」。
4. 接線：所有門護點補 `session_ctx.device_id_state` 輸入並轉傳 `is_super_user`：base／comfy／strata／minimax admin tab 全部操作與自動刷新、各頁 admin tab 可見性 load（pages_*.py）、shell 維護門（load/tick 已有 device_id 輸入，轉傳即可）、工具列後端啟停、minimax 三生成 tab 與 comfy_image 的 admin 模型區、strata 設定儲存。
5. 信任模型：裝置 ID 存在瀏覽器 localStorage（BrowserState），與現有裝置徽章／任務歸屬同一信任層級（內網情境，與 IP 白名單同級）。
6. 測試：舊清單讀取相容、裝置命中／未命中、add/remove 裝置流程、`is_super_user(request)` 舊行為不變；`test_admin_tabs.py` 的 add/remove IP 流程測試改裝置語意。

---

# 第四輪施工完成紀錄（2026-11-23）

## 任務 1：歷史頁面顯示該次生成的所有參數 — ✅ 完成
- 新增 `core/task_display.py`：`format_params_markdown()`／`format_output_names()` 共用格式化。
  放 core 底層是必要的：`core.admin_manager → components` 套件 `__init__` 會拉回
  `comfy_toolbar → admin_manager` 形成循環 import（試過直接放 history_gallery 即爆炸）。
- `ui_text/upscaler.py`：新增 `TASK_PARAM_LABELS`（40+ 鍵的中文對照，涵蓋五模組）、
  `TASK_HISTORY_PARAMS_LABEL`、`TASK_PARAM_BOOL_YES/NO`、`TASK_PARAM_EMPTY`、
  `TASK_OUTPUT_NAMES_JOINER`；`TASK_HISTORY_INFO_DONE/FAILED` 模板加參數段落，
  DONE 的「檔案名稱」改「產出檔案」（多檔全部列出）。
- `ui_text/admin.py`：`ADMIN_TASK_DETAIL_MD` 拿掉硬塞的解析度／種子／影片長度，
  改完整參數清單＋產出檔案清單（佔位 {7}{8}{9}）。
- `components/history_gallery.py`：完成／失敗兩條路徑都附加參數清單與多輸出檔案清單；
  舊 import 路徑（`from components.history_gallery import format_params_markdown`）維持可用。
- 格式化規則：`prompt`/`positive` 不重複列；bool→是/否；清單頓號串；上傳檔路徑鍵
  （audio/video/first_frame/last_frame/ref_*）只顯示檔名；值含反引號替換成單引號；
  超過 120 字元截斷；未知鍵底線轉空格；空值→「—」。

## 任務 2：管理員手動授權改用裝置 ID — ✅ 完成
- `outputs/admin_ips.json` 升級為 `{"ips": [...], "devices": [...]}`；舊純清單格式
  讀取自動視為 ips；存任一清單都保留另一鍵（既有檔案已由執行中的測試完成格式轉換）。
  ⚠️ 注意：`test_app_state`／`test_admin_tabs` 沿襲舊測試行為，結尾會清空白名單檔——
  若曾在真實 outputs 裡手動存過授權 IP，跑完測試會被清掉（本輪測試已改用 tmp 隔離新測試）。
- `core/admin_manager.py`：`is_super_user(request, device_id=None)`——裝置 ID 命中白名單
  直接是管理員（不依賴 IP）；127.0.0.1/::1 迴環自動管理與舊 IP 白名單比對完全不變；
  新增 `load/save_admin_device_list`、`on_add_admin_device`（正則驗證裝置 ID 格式）、
  `on_remove_admin_entry`（先查裝置再查舊 IP）、`get_admin_remove_choices`（裝置在前、
  殘留 IP 在後）；`build_admin_ip_list_html` chips 區分 💻 裝置／綠 IP。
- `BaseAdminTab` UI：「新增管理員 IP」→「新增管理員裝置 ID」（提示文字導引到
  「目前連線裝置」表格複製 ID）；移除列改「移除授權」；chips 面板同時顯示兩種授權。
- 門護接線全部帶 `session_ctx.device_id_state`：base／comfy／strata admin tab 全部操作
  （狀態切換、門檻儲存、關機／取消、釋放顯存、後端重啟、佇列操作、自動刷新 heartbeat）、
  minimax 管理分頁任務詳細四操作、六個 pages_*.py 的 admin tab／模型區可見性 load、
  shell 維護門（load/tick）、工具列 🛑 停後端（FORCE-stop 路徑）、
  minimax T2V/I2V/R2V 與 comfy_image 的 admin 模型選擇把關、strata 連線設定儲存。
- 方法簽名一律 `(..., device_id=None, request=gr.Request)`；舊呼叫端（含 app.py 別名）
  以 request 關鍵字仍完全相容。

## 驗證
- 全量 pytest：**349 passed**（新增 `tests/test_history_params.py` 10 項、
  `TestAdminDeviceWhitelist` 4 項；更新 test_app_state／test_admin_tabs／test_backend_stop_guard）。
- e2e 四套件全過：minimax／comfy_image／comfy_mss 一次綠；upscaler 首跑 Step 6.5
  偶發失敗（跨模組串行时序競態，訊息空）、重跑兩次皆綠（9 steps，串行間隔 +0.25s），
  判定為環境競態非本輪改動問題；outputs/ 無 e2e 殘留。
- 未更動 ComfyUI 後端；`.server_status` 已恢復 OK。未 commit。
---

# 第五輪修正規畫（2026-11-23，使用者回饋）

## A. 管理員名單只認裝置 ID（不相容舊格式）
- 授權來源只剩兩種：①本機驗證 IP（127.0.0.1/::1 迴環＋本機自己的網卡 IP，即面板「固定本機權限」那兩格）
  ②手動加入的裝置 ID。手動 IP 白名單整個移除（`load/save_admin_ip_list`、IP chips、IP 移除路徑全刪）。
- 儲存改 `outputs/admin_devices.json`（純裝置 ID 清單）；舊 `admin_ips.json` 不讀不轉（現檔為空，刪除）。
- 文案全改裝置 ID：「手動授權的管理員裝置 ID：」「選取欲移除的管理員裝置 ID」「🗑️ 移除此裝置 ID」
  「目前尚未加入其他管理員裝置 ID」等；常數由 `ADMIN_IP_*`／`ADMIN_ENTRY_*` 改名 `ADMIN_DEVICE_*`。

## B. 歷史詳細資料：渲染壞掉／缺模型名稱／手機排版
- 根因：`gr.Markdown` 會 `inspect.cleandoc` 去共同縮排；上輪插入的參數段落縮排疊了兩層，
  去縮排後仍有 ≥4 空白 → 被當「縮排程式碼區塊」顯示成原始 Markdown 字。
- 改法：詳細面板改 `gr.HTML` 卡片（`core/task_display.build_task_detail_html`，所有值 html.escape）：
  基本資訊 → 🧠 使用模型 → ⚙️ 生成參數 → 📁 產出檔案 → 📝 提示詞（＋負向提示詞）。
  標籤/值用 CSS grid，≤640px 自動改單欄堆疊；長檔名/模型名 `overflow-wrap:anywhere`；
  提示詞 `white-space: pre-wrap` 不再橫向捲動。顏色走 gradio CSS 變數（深淺色主題皆可讀）。
- 模型名稱：從 params 抽 unet/clip/vae/video_vae/audio_vae/lora/model/models 獨立成「使用模型」段；
  MSS 顯示名轉易讀（`檔名 [分類]`）。minimax T2V/I2V/R2V 之前沒存模型 → `saved_params` 補存實際使用的
  unet/clip/video_vae/audio_vae；舊紀錄無此資訊 → 顯示「此紀錄未保存模型資訊」（不臆測）。
- 管理頁任務詳細共用同一卡片。
- 歷史頁按鈕列（刷新／下拉／刪除）手機寬度下改為下拉獨占一行、兩按鈕並排。
- 驗證：獨立 harness（只 import 純格式化模組、唯讀讀任務檔）於桌面與 390px 寬截圖比對。

## 第五輪施工完成紀錄（2026-11-23）
**A. 管理員只認裝置 ID — ✅**
- `core/admin_manager.py`：手動 IP 白名單整段刪除（`load/save_admin_ip_list`、`is_valid_ip_address`、IP 比對與 IP chips）；
  授權＝本機驗證 IP（迴環＋本機網卡）或 `outputs/admin_devices.json` 裡的裝置 ID。
  API 改名：`build_admin_device_list_html`／`get_admin_device_remove_choices`／`on_remove_admin_device`。
- 文案（`ui_text/admin.py`）全改裝置 ID：「🛡️ 管理員裝置名單」「手動授權的管理員裝置 ID：」
  「選取欲移除的管理員裝置 ID」「🗑️ 移除此裝置 ID」「目前尚未加入其他管理員裝置 ID」等。
- 舊 `admin_ips.json` 不讀不轉、已刪除；其中使用者剛加入的 `dev_71c8f5` 一次性搬到 `admin_devices.json`（保留授權）。
- 測試隔離修正：`ADMIN_DEVICES_FILE` 是 import 時算好的路徑，conftest 的 OUTPUT_DIR patch 管不到 →
  conftest 另行 patch，避免測試收尾清空真實名單（已確認跑完全套後真實檔案仍為 `["dev_71c8f5"]`）。

**B. 歷史詳細資料 — ✅**
- 根因確認：`gr.Markdown.postprocess` 會 `inspect.cleandoc`，動態插入段落縮排疊兩層 → 被當縮排程式碼區塊。
- `core/task_display.build_task_detail_html`：HTML 卡片（全值 html.escape）——基本資訊／🧠 使用模型／⚙️ 生成參數／
  📁 產出檔案／📝 提示詞／🚫 負向提示詞；歷史頁與管理頁共用（管理頁多任務代碼、所屬裝置）。面板元件改 `gr.HTML`。
- 使用模型：unet/clip/vae/video_vae/audio_vae/lora/model/models 獨立成段，MSS 顯示名轉「檔名 [分類]」；
  minimax T2V/I2V/R2V 起 `saved_params` 存實際使用模型；舊紀錄顯示「此紀錄未保存模型資訊」。
- 耗時改「X分Y秒」；CSS（`components/styles.py` .task-detail）走主題變數、長字串強制換行、提示詞 pre-wrap 限高捲動；
  ≤640px：標籤欄收窄的雙欄、歷史按鈕列改「下拉獨占一行＋兩鈕並排」（gradio 把下拉包在 div.form，用 `:has()` 命中）。
- 視覺驗證：獨立 harness（唯讀真實紀錄）桌面＋390px iframe 截圖逐段確認；正式頁 hot-reload 後管理名單區塊截圖確認。

**驗證**：pytest **352 passed**；e2e 四套件（minimax／upscaler／comfy_image／comfy_mss）全綠、無殘留；
`.server_status` 已恢復 OK；未 commit。

---

# 第六輪修正（2026-11-23，使用者回報：管理員選的 minimax 模型沒套用）
- 根因：T2V/I2V/R2V 生成事件 inputs 依序傳 17 個值（…session_task, device_id, unet, clip, video_vae, audio_vae），
  但 handler 簽名在 device_id 之後還有兩個沒人用的舊參數 `custom_w, custom_h` → 位置參數整體錯位：
  UNet→custom_w、CLIP→custom_h、影片VAE→unet_name、音訊VAE→clip_name。resolve_model_names 發現
  「unet_name 不在 UNet 清單」就靜默退回預設 → 管理員怎麼選都跑原始模型（歷史紀錄如實記下預設值）。
  e2e 四個模型槽都送 None，退回預設的結果與錯位無法區分，所以一直沒抓到。
- 修正：刪除三個 handler 的死參數 custom_w/custom_h（全專案無任何讀取點）。
- 防回歸：新增測試——①從實際建好的 Blocks 取出生成事件的 inputs，與 handler 簽名綁定，斷言最後四個 input
  正好落在 unet_name/clip_name/video_vae/audio_vae；②以管理員身分帶非預設模型呼叫 handler，斷言 graph 與
  task.params 用的是所選模型；③非管理員帶非預設模型 → 仍退回預設。

## 第六輪施工完成紀錄（2026-11-23）— ✅
- 刪除 `views/minimax/tabs/{t2v,i2v,r2v}_tab.py` handler 的死參數 custom_w/custom_h，四個模型下拉恢復正確對位。
- `tests/test_model_access.py` 新增 `TestGenerateEventWiring`（3 個 tab 的 inputs↔簽名對位、管理員選擇真正進 workflow 與
  task.params、非管理員仍退回預設）；以「把 bug 放回去」驗證測試確實會失敗，再還原。
- pytest **357 passed**；minimax e2e 全綠、無殘留；`.server_status` 已恢復 OK；未 commit。
- 注意：17:15 那筆 I2V 確實是用預設模型跑的（紀錄正確）；修正後需重新生成才會用到所選模型。

---

# 第七輪（2026-11-23）：手機「安裝此應用程式」桌面捷徑改用站方 icon
## 現況與根因
- gradio 6.30 每頁都輸出 `<link rel="manifest" href="/manifest.json">`（根絕對路徑），但我們的頁面掛在
  /minimax 等子路徑，根 `/manifest.json` 沒有路由 → **404**。Android Chrome 只要 manifest 載入失敗，
  捷徑一律用預設圖示（StackOverflow 78016974 實測：manifest 404／CORS 失敗→預設圖，修好即顯示站方圖）。
- 現有 icon `assets/app_icon.png` 只有 64×64（使用者自製：影格＋播放鍵），桌面圖示需要 192/512。
- 連線是 `http://192.168.0.13:7860`（非 HTTPS）→ 依 Chrome 安裝條件（web.dev/articles/install-criteria：
  HTTPS＋manifest 含 name/short_name、192 與 512 icon、start_url、display）不會成為「真 PWA」，
  而是桌面捷徑；但捷徑同樣吃 manifest＋icon，故兩條路一起照顧。
## 規畫
1. `utils/app_icons.py`：以 64 格座標向量重繪使用者 icon（取原檔實際色票與幾何，4× 超取樣抗鋸齒），產出
   `app_icon_192.png`、`app_icon_512.png`（透明圓角，purpose any）、`app_icon_maskable_512.png`（滿版底色、
   主體縮進 80% 安全圓內）、`apple-touch-icon.png`（180，iOS 不透明）。啟動時缺檔或比 `app_icon.png` 舊才重產；
   若日後放入 ≥512px 的高解析原圖到 `app_icon.png`，改由原圖縮出各尺寸（使用者原作優先）。
   （`.gitignore` 排除 *.png，所以一定要能由程式自動產生，新 clone 也有圖示。）
2. `webapp/server.py`：根路由 `GET /manifest.json`（application/manifest+json）：name/short_name、id/start_url/scope=`/`
   （"/" 會跳回上次使用的模組頁）、display=standalone、深色 theme/background、三個 icon。
3. `<head>`：加 192 icon、apple-touch-icon、theme-color、apple-mobile-web-app-title；根跳轉頁補 manifest link。
4. 名稱文案進 `ui_text/chrome.py`。測試：manifest 欄位與 icon 尺寸／可下載、head 連結、icon 產生器尺寸與快取規則。

## 第七輪施工完成紀錄（2026-11-23）— ✅
- `utils/app_icons.py`（新）：向量重繪使用者 icon → `assets/app_icon_192.png`、`app_icon_512.png`、
  `app_icon_maskable_512.png`、`apple-touch-icon.png`；伺服器啟動時缺檔／過期才重產；≥512px 原圖優先。
- `webapp/server.py`：根 `GET /manifest.json`（application/manifest+json）；根跳轉頁補 manifest link。
- `components/styles.py` FAVICON_HTML：192 icon、apple-touch-icon、theme-color、mobile/apple web-app meta。
- `ui_text/chrome.py`：`CHROME_PWA_NAME`「AI 影片工作平台」、`CHROME_PWA_SHORT_NAME`「AI 工作平台」。
- 驗證：正式站 `/manifest.json` 200、四個 icon 200；真 Chrome 渲染後 DOM 有 manifest/apple-touch-icon/192 icon/
  theme-color，manifest 可解析出 3 個 icon。pytest **363 passed**（新增 test_app_icons 5 項、routing 1 項）。
- e2e：upscaler／comfy_image 綠；minimax Step 6（最後一筆 video 欄空）與 comfy_mss Step 4（完成那筆缺播放器）
  **偶發失敗**，重跑 4 次 3 綠、失敗點會漂移；伺服器端任務皆正常完成存檔。本輪改動不碰生成／任務路徑，
  判定為既有的「mock 瞬間完成 × gradio 串流最後一筆」時序問題，**未修**，待另開一輪調查。
- 附帶：修好 `~/.local/bin/fetch.py` 遇轉址必崩的兩個 bug（迭代未呼叫的 method、chain 初值 None）。
- `.server_status` 已恢復 OK；未 commit。
