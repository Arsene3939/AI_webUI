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

## 新增兩個側欄大分頁(與minimax, scaler,strata並列) 與其功能實作

### 1. comfy生圖
- (直接參考"F:\program_file\Comfy-Desktop\ComfyUI-Installs\ComfyUI(1)\ComfyUI\user\default\workflows\image_anima_base_v1.json"實作UI)
### 2. comfy-mss音訊分離
- 參考https://github.com/pymss-project/comfy-mss 這個repo的工作流來實作UI
- 把這個工作流安裝到"F:\program_file\Comfy-Desktop\ComfyUI-Installs\ComfyUI(1)\ComfyUI\user\default\workflows裡
- 因為可能要使用ensemble模式，會需要下載多個模型，目前mss沒有下載好的對應模型，你可以先把需要的模型載下來。我會用到可能需要的模型有
  1. mel-band-roformer-deux
  2. BS-Roformer-HyperACE_v2_voc
  3. BS PolarFormer

---

## 本輪施工規畫（2026-11-21）— 兩個新側欄大分頁

### 使用者已定案（2026-11-21 本輪）
- BS PolarFormer：不在 pymss 模型目錄（目錄共 326 筆，無 polarformer 條目），改以 comfy-mss「自訂模型」安裝：
  HuggingFace 配對 `hunterhogan/bs_polarformer`（model_bs_polarformer_float16.ckpt）
  ＋ `bgkb/bs_polarformer`（model_bs_polarformer_float16.yaml，內含 `use_pope: true`、`instruments: [vocals, other]`）
- comfy-mss 節點＋pymss：**兩個 ComfyUI 實例都裝**（WebUI 執行例 `ComfyUI-Installs\ComfyUI\ComfyUI` 為必須；`ComfyUI (1)` 桌機例也裝，開工作流才不紅節點）
- 生圖頁 turbo 開關與 LoRA 下拉**保留**，本輪**不下載** anima-turbo-lora-v0.2（Civitai 上架，官方 circlestone-labs/Anima HF 無 lora 檔）；下拉照掃 F:\Comfy_models\loras 現況

### 環境查證結論（連網 2026-11-21）
- comfy-mss 節點 class_type（nodes.py NODE_CLASS_MAPPINGS 核對過）：`pymss_load_audio`、`pymss_mss_params`、
  `pymss_mss_separate`、`pymss_custom_mss_separate`、`pymss_audio_ensemble`、`pymss_save_audio`（+ List／VR 變體，本輪用不到）
- pymss 已上 PyPI：**2.4.0**（內含 pymss-core 0.1.16 > 需求 0.1.9）；comfy-mss README 那句
  「尚未發佈、需本地 sibling checkout」過期，直接 `pip install pymss` 即可，不需 clone pymss/pymss-core。
  相依只有 av、librosa、numpy、pyyaml、torch>=2.4（venv 現行 torch 2.12.1+cu130 滿足，不會被動）、tqdm
- pymss 目錄內對應檔名：`becruily_deux.ckpt`（435MB，人聲+伴奏雙 stem）、`bs_roformer_voc_hyperacev2.ckpt`（289MB，人聲）
- 模型根目錄：comfy-mss 用 ComfyUI 模型資料夾鍵 `pymss`（預設 ComfyUI/models/pymss，可經 extra_model_paths.yaml
  的 `pymss:` 鍵改到共享碟）；自訂模型放 `<pymss根>/custom/<模型名>/{weights.ckpt,config.yaml}`

### 後端環境建置（施工順序 0，先跑，模型下載放背景）
1. 兩個 venv 各跑 `pip install pymss`（執行例 venv＋(1) venv）
2. 兩個實例的 custom_nodes 各 `git clone https://github.com/pymss-project/comfy-mss`
3. 執行例 `extra_model_paths.yaml` 增組：
   ```
   comfy-mss:
       base_path: F:/Comfy_models/
       pymss: pymss/
   ```
   （新增 F:/Comfy_models/pymss/ 資料夾；(1) 沒有 extra_model_paths.yaml，本輪不補——(1) 只用来開工作流，不提交任務）
4. 模型下載到 F:/Comfy_models/pymss/（pymss 內建下載器，source=huggingface，失敗降 modelscope）：
   - vocal/vocal_instrumental_dual/becruily_deux.ckpt ＋ .yaml
   - vocal/vocal_extraction/bs_roformer_voc_hyperacev2.ckpt ＋ .yaml
   - custom/bs_polarformer/ ← HF 兩檔（ckpt＋yaml）
5. ComfyUI 需重啟才會載入新節點（目前後端離線中，無人被打斷）

### 新頁 A：/comfy_image — 🎨 圖片生成（Anima Base v1.0）
直接參考 `image_anima_base_v1.json` 的群節點「Text to Image (Anima Base v1.0)」，
前端送**純 API graph**（群節點內部的 ComfySwitchNode／Primitive／ResolutionSelector 全部由
Python 端評算，尺寸改用既有 `config.calculate_dimensions`，multiple=16）：
- 拓撲（subgraph links 已逐條核對）：
  UNETLoader → (turbo 時插 LoraLoaderModelOnly strength=1) → KSampler
  （sampler=euler、scheduler=simple、denoise=1；turbo: steps=8/cfg=1，一般: steps=30/cfg=4）
  CLIPLoader(type=stable_diffusion) → CLIPTextEncode×2；VAELoader → VAEDecode；EmptyLatentImage
  → SaveImage(filename_prefix=image/Anima)
- UI 參數：正向／負向提示詞、長寬比＋品質等級 1~10（MP）、種子、turbo 開關＋LoRA 下拉、
  unet／clip／vae 下拉（非管理員一律固定預設值、管理員可選，同 resolve_model_names 把關模式）
- 預設模型：anima-base-v1.0.safetensors／qwen_3_06b_base.safetensors／qwen_image_vae.safetensors
- `list_comfy_models` 增 `lora` 型別（掃 loras/）
- 頁面結構完全比照 /upscaler：WebPageScaffold 子頁 + view（ComfyUIBaseView）+ workflow_builder
  + ComfyUIAdminTab + 歷史分頁（圖片預覽）
- 任務：task_type=`ANIMA`、module=`comfy_image`；完成輸出＝.png

### 新頁 B：/comfy_mss — 🎵 音訊分離（comfy-mss）
- API graph 拓撲：`pymss_load_audio` →〔可選 `pymss_mss_params`〕→ 1~3 個分離節點
  →（選 ≥2 模型時）`pymss_audio_ensemble` → `pymss_save_audio`（filename 直接給字串常數，不需 StringConcatenate）
- `pymss_mss_separate`：required=audio／model_name／device／download_missing／source；
  optional=params／device_ids／debug。**輸出固定 16 槽**：stem_i(Audio)=槽 2(i-1)、stem_i(String)=槽 2(i-1)+1，
  stem 順序＝模型 YAML `training.instruments`；目標 stem 取「vocal」字首者，比對不到退回槽 0
- `pymss_custom_mss_separate`：required=audio／model_name／model_type／device；PolarFormer 對
  model_type="bs_roformer"（README：PolarFormer 走 bs_roformer 架構，use_pope 在 YAML 裡）
- `pymss_audio_ensemble`：input_count="2".."10"、ensemble_type=avg_wave/median_wave/min_wave/max_wave/avg_fft/…、
  audio_1..10、weight_1..10
- `pymss_save_audio`：output_format=wav/flac/mp3、sample_rate=32000/44100/48000、
  wav_bit_depth=PCM_16/PCM_24/FLOAT（flac/mp3 同理）；完成時 history `outputs[nid].saved_paths`
  ＝**本機絕對路徑**清單（ComfyUI 與 WebUI 同機）→ 直接本機複製進 outputs/（路徑不存在才退回 /view）
- UI：上傳音訊、模型**多選**（清單＝掃 F:/Comfy_models/pymss：目錄模型看 relpath 兩檔齊不齊、
  custom/* 看 ckpt+yaml 配對；只列就緒的）、選 1 模型＝單模型分離（可選輸出 stem）、
  選 ≥2 模型＝ensemble（演算法＋逐模型權重，固定輸出人聲 stem）、輸出格式／取樣率、
  進階摺疊（batch_size／overlap_size／chunk_size／tta／normalize／standardize，預設 Default）
- 任務：task_type=`MSS`、module=`comfy_mss`；輸出 .wav/.flac/.mp3
- 另產一份 UI 格式參考工作流進 (1) 的 workflows：`audio_mss_ensemble_v1.json`（三模型＋avg_wave ensemble）

### 共用層修改
- `task_manager/models.py`：Task 增 MODULE_COMFY_IMAGE／MODULE_COMFY_MSS，derive_module 配對 ANIMA／MSS
- `task_manager/comfy_progress.py`、`task_manager/server_sync.py`：完成偵測擴充認
  `images`（.png/.jpg/.jpeg/.webp）、`audios`、`saved_paths`（本機絕對路徑→複製）；
  `video_path` 欄位沿用，存任一種媒體檔
- `components/history_gallery.py`：HistoryGalleryComponent 增 `output_kind`（"video"|"image"|"audio"）
  切換預覽元件；`get_history_dropdown_choices` 等既有函式不動
- 路由／導覽：`webapp/server.py` PAGES、`webapp/shell.py` TAB_SEGMENTS、
  `components/dashboard_sidebar.py` MODULE_NAV_ITEMS＋MODULE_CHOICES、ROOT_HTML 路徑白名單、
  app.py 與 run.bat 的 Pages 顯示文字
- ui_text：新增 `ui_text/comfy_image.py`、`ui_text/comfy_mss.py`；chrome.py 增兩頁的 NAV／HEADER／PAGE_TITLE；
  `tests/test_ui_text.py` MIGRATED_FILES 登記所有新 UI 來源檔

### 驗證順序（協議）
0. 施工期間 `.server_status`＝UPDATING，跑 e2e 前恢復 OK
1. pytest 全綠（venv python：F:/program_file/Comfy-Desktop/ComfyUI-Installs/ComfyUI/ComfyUI/.venv）
2. minimax e2e → upscaler e2e（mock 後端，零殘留）
3. 新增測試：test_anima_workflow_builder／test_mss_workflow_builder／test_comfy_model_scan／
   test_comfy_image_page／test_comfy_mss_page（路由測試隨 PAGES 自動覆蓋新頁）；
   新 e2e：comfy_image_test_e2e（history 回 images）、comfy_mss_test_e2e（history 回 saved_paths）
4. 全綠後在本檔末尾補「施工完成紀錄」

## 本輪施工完成紀錄（2026-11-21）— 兩個新側欄大分頁

### 完成項目
- **新頁 A `/comfy_image`（🎨 Anima 圖片生成）**：`views/comfy_image/`（view／workflow_builder／admin_tab）＋ `webapp/pages_comfy_image.py`。
  API graph 逐條對照 `image_anima_base_v1.json` 群節點拓撲（保留原節點 id 78/83/71/72/74/77/75/76/73/46）；
  turbo＝插 LoraLoaderModelOnly（strength 1.0）＋steps 8/cfg 1.0，非 turbo＝30/4.0，euler/simple/denoise 1.0 固定；
  尺寸走 `calculate_dimensions(multiple=16)`。task_type=`ANIMA`、module=`comfy_image`。
- **新頁 B `/comfy_mss`（🎵 音訊分離）**：`views/comfy_mss/`（view／workflow_builder／admin_tab）＋ `webapp/pages_comfy_mss.py`。
  單模型（可選輸出音軌，預設人聲軌）與 ≥2 模型集成（各取人聲軌→`pymss_audio_ensemble`，前 3 個可調權重）；
  stem 槽位＝`2×(i-1)`（對上 separate 節點固定 16 槽協定）。task_type=`MSS`、module=`comfy_mss`。
- **共用層**：`Task` 新增兩 module＋`derive_module`；`extract_completed_output()`（view 下載／本機 saved_paths 複製兩種完成路徑）；
  `comfy_client.save_local_output()`；`comfy_progress`／`server_sync` 完成偵測扩 images/audios/saved_paths；
  `history_gallery` 支援 image/audio 預覽元件（gr.Image/gr.Audio, filepath）與 `missing_msg`；
  `ui_text/comfy_image.py`＋`comfy_mss.py`（已加入 `test_ui_text.MIGRATED_FILES`）；
  路由（`server.PAGES`、根頁白名單、`shell.TAB_SEGMENTS`）、側欄五個連結、app.py/run.bat 印字全部同步為五頁。
- **後端環境**（本輪已驗證）：pymss 2.4.0（PyPI）裝進兩個 venv；comfy-mss git clone 進兩個 ComfyUI 的 custom_nodes；
  runtime `extra_model_paths.yaml` 加 `pymss: pymss/`；`F:/Comfy_models/pymss/` 三模型齊備
  （becruily_deux 435MB、bs_roformer_voc_hyperacev2 289MB、custom/bs_polarformer ckpt+yaml 102MB），
  `config.list_pymss_models()` 實際掃到三筆（stems／model_type 正確：PolarFormer→custom/bs_roformer）。
- **參考工作流**：`Comfy-Desktop/ComfyUI-Installs/ComfyUI (1)/ComfyUI/user/default/workflows/audio_mss_ensemble_v1.json`
  （UI 格式；load→deux/HyperACEv2(custom 三節點)→ensemble(3, avg_wave)→save；链接槽位已腳本驗證一致）。
- **順手修掉的既有 bug**：upscaler 停止按鈕 `build_progress_html(msg, 0.0)` 多帶一個參數（函式只收 1 個）。

### Gradio 6.30 相容性調整
- `show_copy_button`（Textbox）與 `show_download_button`（Audio）在 gradio 6 已移除 → 新頁不用。
- 音軌下拉 `stem_select` 改 `allow_custom_value=True`：選項由勾選聯動灌入，API 直接提交時才不會被
  preprocess 擋下；handler 會拿模型 YAML 的 instruments 實際驗證，髒值退回人聲軌。

### 驗證結果（全綠）
- pytest：**308 passed**（venv python；新增 test_anima_workflow_builder／test_mss_workflow_builder／
  test_comfy_model_scan／test_comfy_image_page／test_comfy_mss_page 共 48 案；
  既有 test_admin_tabs 側欄案與 test_webapp_routing 標題案改為五頁斷言）。
- e2e 四套全過、零殘留（outputs/ 與 task_history.json 均無 e2e 任務與媒體檔殘留）：
  comfy_image_test_e2e（含 turbo 提交；mock 後端驗證 graph 節點＋圖片 /view 下載）、
  comfy_mss_test_e2e（單模型選 Vocals 軌＋雙模型集成；saved_paths→save_local_output 落地複製、RIFF 驗證、
  三預設模型就緒檢查）、upscaler_test_e2e、minimax_test_e2e。
- `.server_status` 已恢復 **OK**。

### 待辦／後續注意
- ComfyUI 後端目前離線（8188/8189 未跑）；custom nodes 實際生效要用者重啟 ComfyUI 後，於 /comfy_mss 走一次
  `--live` e2e 或真實任務才算端到端驗證（comfy-mss 節點注冊、pymss 匯入皆只到 mock 層級）。
- anima-turbo LoRA（使用者決定本輪不下載）：UI 選項保留，`loras/` 放入檔後管理頁重新掃描即可選到；
  目前清單非空（有其他 LoRA），turbo 提交會退回「清單第一筆」而不是擋下。
- 側欄連結 active 高亮比對的是長模組描述字串、頁面傳的是短 module_key——既有行為，本輪未動。

## 本輪施工規畫（2026-11-21 第二輪）— MSS 400 修正 ＋ 人聲/伴奏雙軌混音預覽

### 使用者需求
1. `/comfy_mss` 任何模型組合送出都 400 Bad Request（http://127.0.0.1:8188/prompt）→ 排查修正。
2. 每次都輸出「人聲＋伴奏」兩軌；預覽區一根滑桿調整 vocal/inst 混合比例：最左＝純人聲、
   最右＝純伴奏、正中間＝原曲（vocal+inst 總和），且**播放中能即時調整**。參考
   `C:\Users\Arsene\Desktop\tools\AI\muscriptor`（web/src/audio.ts：兩 bus 各一個 GainNode，
   播放中 setTargetAtTime 調 gain，滑桿即 mix 參數）。

### 400 根因（讀 comfy-mss 安裝版原始碼定案）
- `pymss_mss_separate.model_name` 的 COMBO 列舉＝comfy-mss 的**顯示名**
  `"[主分類/次分類] 檔名.ckpt"`（services/catalog.py `entry_display_name`；pymss 條目 name 含 `.ckpt`）。
  我們的 graph 送的是 ckpt 主幹名（`becruily_deux`）→ 不在列舉 → validate_prompt 400。
  實際兩筆：`[vocal/vocal_instrumental_dual] becruily_deux.ckpt`、`[vocal/vocal_extraction] bs_roformer_voc_hyperacev2.ckpt`；
  custom 節點 model_name＝custom 資料夾名（`bs_polarformer`，這條本來就對）。
- 次要地雷（一起修）：`pymss_audio_ensemble.weight_i` 宣告是 **STRING**（parse_weight 才轉 float），
  我們送 float → 集成圖也會 400。改送字串。
- 其他核對過沒問題：device=auto ✓、source=huggingface ✓、save 節點 wav/flac/mp3 列舉 ✓、
  filename 是 forceInput 的 STRING（API 可直接給字串）✓、`MSS_MAX_STEMS=8`（16 槽）與槽位算式一致 ✓、
  pymss_load_audio 的 audio COMBO＝input 目錄檔名（上傳檔直接命中）✓。
- 對齊方式：config 掃描時用本地 pymss 目錄條目（`list_models(supported=True)`）把「檔名/relpath」對應到
  條目，名字改用 comfy-mss 顯示名；stems 優先用條目 `target_stem`（comfy-mss 同邏輯，`Vocals/Instrumental`
  →兩軌），YAML 退回。兩軌槽位：vocal＝名字含 vocal 的軌（本專案三模型都是第 1 軌）、
  inst＝其他軌中優先 instrument|inst|other|backing|accompaniment，再退回第一條非人聲軌。

### 雙軌＋混音實作
- **builder**：單模型＝1 個 separate → 兩個 `pymss_save_audio`（"95" vocal ←槽 2·vi、"96" inst ←槽 2·ii）。
  集成＝兩個 `pymss_audio_ensemble`（"90" vocal、"91" inst，各接每個模型的對應槽）→ 95/96 兩個存檔。
  檔名常數 `mss_vocal` / `mss_inst`。
- **task 層**：`Task.output_paths`（全部完成輸出，第 0 筆＝video_path 主軌）進 to_dict/from_dict；
  `extract_completed_outputs()` 回全部（節點 id 排序，vocal 95<96 inst）；comfy_progress／server_sync
  逐筆下載/複製；`delete_task` 連帶清掉所有 output_paths。
- **單模型選軌 UI**：原「輸出音軌」下拉語義改為「伴奏軌」（人聲固定輸出；選項＝非人聲軌，預設 auto）。
- **播放器**（muscriptor 同型）：完成後輸出區改 `gr.HTML` 自備播放器 markup（data-attr 帶兩軌
  gradio file URL）；混合邏輯放站體 head JS（`styles.py` 新增 `MSS_MIX_PLAYER_JS`，server.py head= 附掛）：
  Web Audio 兩條 bus（fetch→decodeAudioData→GainNode→destination），播放中滑桿 input 直接改 gain
  （g_v=min(1,2(1-p))、g_i=min(1,2p)，p=0.5 兩條都是 1 ＝ vocal+inst 原曲疊加），附播放/進度/時間/下載連結。
  poll 用 gr.State 記已顯示任務 id，避免每 tick 重建播放器重複解碼。
- **紀錄簿**：主預覽＝人聲軌（gr.Audio）；詳情顯示兩軌檔案路徑。
- 參考工作流 `audio_mss_ensemble_v1.json` 同步改成雙集成＋雙存檔、model_name 用顯示名。
- ui_text 新增：伴奏軌下拉文案、播放器標籤（純人聲／原曲／純伴奏）、下載連結文字、hint。
- 測試：builder（雙存檔/雙集成/weight 字串/stem 槽位）、config 掃描顯示名＋target_stem stems（fake pymss 注入）、
  e2e mock 改兩筆 saved_paths＋output_paths 斷言、page 測試 updated；最後起真的 ComfyUI 後端打
  /object_info＋/prompt 驗證 200（驗證通過後立即 interrupt 並把後端關回原本離線狀態）。

### 本輪施工完成紀錄（2026-11-21 第二輪）
**完成項目**
- **400 修正**：config 掃描把 catalog 模型名換成 comfy-mss 顯示名（`[分類/子分類] 檔名.ckpt`，
  本地 pymss 目錄條目對映 relpath/檔名）、stems 優先用條目 `target_stem`；集成 `weight_i` 一律轉字串。
  管理分頁缺檔比對改 `config.pymss_expected_missing`（裸名/顯示名都算有）。
- **雙軌輸出**：builder 每支圖必存 "95"＝mss_vocal ＋ "96"＝mss_inst（集成時 "90"/"91" 兩顆 ensemble，
  純人聲模型自動不參與伴奏鏈、伴奏只剩一源時直連存檔、完全沒有時省略 96）。
  `Task.output_paths` 端到端（to_dict/from_dict、`extract_completed_outputs` 逐筆落地、delete_task 清兩軌）。
- **混音播放器**：輸出區改 gr.HTML markup＋站體 head JS（muscriptor 同型雙 GainNode bus，
  g_v=min(1,2(1-p))、g_i=min(1,2p)，正中間＝原曲；播放中 setTargetAtTime 即時調gain、
  播放/進度/時間/兩軌下載連結；只有一軌時退回純 <audio>）。伴奏下拉改「伴奏軌」語意。
- **修掉兩個任務層 bug**：①comfy_progress 完成日誌殘留舊變數名 `local_path`（NameError 被 poll 的
  except 吞掉→worker 無限迴圈，測試掛 25 分鐘才抓到）；②monitor worker 與輪詢 sync 的雙重複製競態
  （兩份複製會覆蓋 output_paths，播放器 URL 與任務對不上）→ 迴圈開頭加 completed 守衛。
- 參考工作流 `audio_mss_ensemble_v1.json`：model_name 改顯示名、加伴奏 ensemble＋第二顆 Save Audio、
  links 兩端槽位全部腳本驗證。

**Gradio 6 注意事項（本輪發現）**：事件輸出的 `gr.State` 不會出現在 gradio API 回傳元組
（`gr.BrowserState` 會）；`/handle_mss_generate` 的 shown_player 只在站內事件流生效，
e2e 用 gradio_client 解包要按「剔除 State」的 4 元組。另：click→then→then 鏈條的最後一個流元素
可能是按鈕切換事件的 update dict，e2e 改為挑「進度含 100% 且播放器為字串」的那一呼。

**驗證結果**
- pytest：**331 passed**（builder 雙存檔/雙集成/weight 字串/stem 選擇、config 顯示名掃描＋假 pymss
  注入、expected_missing、page handler 五元組＋播放器 HTML、聯動、UI 結構）。
- e2e 四套全綠零殘留：comfy_mss（雙 saved_paths、兩軌落地 RIFF、播放器 URL、純人聲模型直連伴奏存檔）、
  comfy_image、minimax、upscaler。
- **真的 ComfyUI 後端實測**（驗證後已關回離線）：/object_info 的 model_name 列舉包含兩筆顯示名、
  `pymss_audio_ensemble.weight_1`＝STRING；雙軌圖 POST /prompt **200**（原 400 消失）；完整跑完真的生成
  `mss_vocal.wav`＋`mss_inst.wav`（各 176KB，RIFF），驗證檔全數刪除，input/output/outputs 零殘留。

**已知行為（非 bug）**：HyperACEv2 这类純人聲提取模型的組合沒有伴奏軌 → 播放器退回單軌純人聲、
伴奏下拉自動隱藏；兩軌同名檔（mss_vocal/mss_inst）在 ComfyUI 端由 pymss_save_audio 直接命名。

### 本輪施工完成紀錄（2026-11-22 第三輪）— bs_polarformer 400 追查 ＋ UI 預設值調整
**使用者需求**：勾 bs_polarformer 仍 400？→ 查證；選項 label 改易讀（model 原名在前、[分類] 保留）；
預設輸出格式 MP3；預設勾 mel-band-roformer Deux。

**bs_polarformer 追查（真的後端）**
- `pymss_custom_mss_separate` 列舉實測：model_name=["bs_polarformer"]、model_type 含 bs_roformer
  → 我們送的值本來就對。單選 polarformer 實測 POST /prompt **200（node_errors 空）並完整生成兩軌**
  （mss_vocal/mss_inst .wav）。custom 節點列舉在後端**啟動時**建立，模型檔是在後端運行中放進去的
  → 舊後端程序的列舉可能還是舊狀態；要重啟後端才看得到（本輪驗證已把後端關回離線，下次啟動即全新）。
- **顺帶挖出真正的集成 bug**：`pymss_audio_ensemble` 的 weight_1..10 **全部是 required**
  （有 default 但 API 沒給會 `required_input_missing`、該節點執行失敗 → 只存出伴奏軌）。
  已讓 builder 把十個權重一律補 "1.0"（參與者的照滑桿值）。實測 hyperacev2＋polarformer 集成＋MP3：
  /prompt 200、node_errors 空、`mss_vocal_00002.mp3`＋`mss_inst_00003.mp3` 兩軌都落地。

**UI 變更**
- `_choice_label`：易讀原名在前＋[分類/子分類] 後置＋（音軌清單），custom 標 [custom]；
  實際送後端的 value 仍是 comfy-mss 顯示名，不受影響。
- 預設：輸出格式 MP3；模型預設勾 `PYMSS_EXPECTED_MODELS[0]`（becruily_deux＝Mel-Band-Roformer Deux）。

**驗證**：全量 pytest **335 passed**；builder（weight 十筆補齊斷言）、page（label/預設值）；
mss e2e 重跑全綠（四套 e2e 皆綠）；後端殘留清乾淨
（使用者的 mss_vocal/mss_inst 輸出檔 2026-11-21 23:36–23:55 保留不動）。
