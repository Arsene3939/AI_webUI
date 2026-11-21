"""
comfy-mss 音訊分離頁（/comfy_mss，Spec 2026-11-21 兩頁新增）的 UI 文案
（COMFY_MSS_ 前綴）。分離模型檔名、集成演算法名稱（avg_wave…）、取樣率等
屬技術值，留在 config／builder，這裡只放使用者看得到的文字。
"""

# ── 分離分頁 ────────────────────────────────────────────────────────────────
COMFY_MSS_TAB_SEPARATE = "🎵 音訊分離"
COMFY_MSS_HEADING = "### 🎵 音訊分離 (Music Source Separation)"
COMFY_MSS_INTRO = "上傳歌曲音訊，選一個模型提取人聲或伴奏；勾選兩個以上模型會自動進入集成（ensemble）模式，合併多重分離結果，人聲更乾淨。"
COMFY_MSS_INPUT_AUDIO_LABEL = "上傳音訊檔案"
COMFY_MSS_MODELS_LABEL = "分離模型（勾 1 個＝單模型分離；勾 2 個以上＝集成模式）"
COMFY_MSS_MODELS_INFO = "清單只顯示已下載好的模型；缺模型時把檔案放進 pymss 模型資料夾後按「重新掃描模型」"
COMFY_MSS_REFRESH_MODELS_BTN = "🔄 重新掃描模型"
COMFY_MSS_STEM_LABEL = "輸出音軌"
COMFY_MSS_ENSEMBLE_LABEL = "集成演算法"
COMFY_MSS_ENSEMBLE_INFO = "集成模式固定提取各模型的人聲音軌後合併；演算法越往波形的平均／中位數，結果越穩"
COMFY_MSS_WEIGHTS_LABEL = "各模型權重"
COMFY_MSS_WEIGHT_LABEL_TEMPLATE = "權重：{}"
COMFY_MSS_WEIGHTS_EXTRA_INFO = "前 {} 個勾選的模型各有權重滑桿，更多的模型一律以權重 1 一起合併"
COMFY_MSS_FORMAT_LABEL = "輸出格式"
COMFY_MSS_SAMPLE_RATE_LABEL = "輸出取樣率"
COMFY_MSS_ADVANCED_ACCORDION = "🎛️ 進階分離參數"
COMFY_MSS_BATCH_LABEL = "批次大小"
COMFY_MSS_OVERLAP_LABEL = "重疊區塊（空白＝模型預設）"
COMFY_MSS_CHUNK_LABEL = "區塊大小（空白＝模型預設）"
COMFY_MSS_TTA_LABEL = "測試時增強（TTA：更穩但更慢）"
COMFY_MSS_NORMALIZE_LABEL = "輸出峰值正規化"
COMFY_MSS_STANDARDIZE_LABEL = "輸入標準化"
COMFY_MSS_GENERATE_BTN = "🚀 開始音訊分離"
COMFY_MSS_STOP_BTN = "🛑 中斷分離任務"
COMFY_MSS_OUTPUT_LABEL = "分離結果音訊"
COMFY_MSS_MODELS_NOT_READY = "⚠️ 目前沒有已下載完成的分離模型，請先下載模型或使用管理頁查看模型目錄"

# 生成器進度／錯誤訊息
COMFY_MSS_MSG_SERVER_UPDATING = "⚠️ 伺服器維護/更新中，暫停提交分離任務"
COMFY_MSS_MSG_NO_AUDIO = "❌ 請先上傳音訊檔案"
COMFY_MSS_MSG_NO_MODEL = "❌ 請至少勾選一個分離模型"
COMFY_MSS_MSG_SERVER_OFFLINE = "❌ 後端伺服器離線: {}"
COMFY_MSS_MSG_UPLOADING = "⚡ 前處理中：正在上傳音訊至 ComfyUI 後端..."
COMFY_MSS_MSG_UPLOAD_FAILED = "❌ 音訊上傳失敗: {}"
COMFY_MSS_MSG_MODEL_MISSING = "❌ 模型「{}」已不在就緒清單中（檔案可能被移走），請按重新掃描後確認"
COMFY_MSS_MSG_STOPPED = "⚠️ 音訊分離任務已中斷"

# ── 分離紀錄分頁（音訊預覽版歷史元件）────────────────────────────────────────
COMFY_MSS_TAB_HISTORY = "📜 分離紀錄"
COMFY_MSS_HISTORY_PREVIEW_LABEL = "音訊播放"
COMFY_MSS_HISTORY_MISSING = "⚠️ 找不到該音訊檔案"

# ── 管理分頁 ────────────────────────────────────────────────────────────────
COMFY_MSS_ADMIN_TAB_TITLE = "🔐 音訊分離管理"
COMFY_MSS_ADMIN_SECTION_MD = "### 🧩 pymss 分離模型"
COMFY_MSS_ADMIN_DIR_MD = "分離模型目錄：`{}`\n目錄模型放 ckpt＋同名 yaml；自訂模型放 custom/<模型名>/ 內的 ckpt＋yaml。放好後按重新掃描。"
COMFY_MSS_ADMIN_READY_TEMPLATE = "已就緒模型：**{}** 個\n{}"
COMFY_MSS_ADMIN_MISSING_TEMPLATE = "\n\n建議但尚未下載：**{}** 個\n{}"
COMFY_MSS_ADMIN_REFRESH_BTN = "🔄 重新掃描模型目錄"
COMFY_MSS_ADMIN_SCAN_FAIL = "❌ 模型目錄讀取失敗，請確認路徑存在"
