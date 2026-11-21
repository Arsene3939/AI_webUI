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
