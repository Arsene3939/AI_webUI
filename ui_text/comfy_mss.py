"""
comfy-mss 音訊分離頁（/comfy_mss，Spec 2026-11-21 兩頁新增）的 UI 文案
（COMFY_MSS_ 前綴）。分離模型檔名、集成演算法名稱（avg_wave…）、取樣率等
屬技術值，留在 config／builder，這裡只放使用者看得到的文字。
"""

# ── 分離分頁 ────────────────────────────────────────────────────────────────
COMFY_MSS_TAB_SEPARATE = "🎵 音訊分離"
COMFY_MSS_HEADING = "### 🎵 音訊分離 (Music Source Separation)"
COMFY_MSS_INTRO = "上傳歌曲音訊或貼上影片連結（本機 yt-dlp 下載），選一個模型提取人聲或伴奏；勾選兩個以上模型會自動進入集成（ensemble）模式，合併多重分離結果，人聲更乾淨。"
COMFY_MSS_INPUT_AUDIO_LABEL = "上傳音訊檔案"
COMFY_MSS_URL_LABEL = "或貼上影片連結（本機 yt-dlp 下載音檔）"
COMFY_MSS_URL_PLACEHOLDER = "貼上 YouTube、Bilibili 等影片網址，下載完成即可直接開始分離"
COMFY_MSS_URL_DOWNLOAD_BTN = "⬇️ 下載音檔"
COMFY_MSS_URL_CANCEL_BTN = "🛑 取消下載"
COMFY_MSS_MODELS_LABEL = "分離模型（勾 1 個＝單模型分離；勾 2 個以上＝集成模式）"
COMFY_MSS_MODELS_INFO = "清單只顯示已下載好的模型；缺模型時把檔案放進 pymss 模型資料夾後按「重新掃描模型」"
COMFY_MSS_CATEGORY_LABEL = "模型分類"
COMFY_MSS_CATEGORY_ALL = "全部"
COMFY_MSS_CATEGORY_LABELS = {
    "vocal": "🎤 人聲 (vocal)",
    "karaoke": "🎙️ 主唱/合聲 (karaoke)",
    "instrumental": "🎹 伴奏 (instrumental)",
    "multi_stem": "🎛️ 多軌分離 (multi_stem)",
    "drum": "🥁 鼓組 (drum)",
    "drums": "🥁 鼓組 (drums)",
    "restoration": "✨ 修復/去噪 (restoration)",
    "dereverb": "✨ 去殘響 (dereverb)",
    "denoise": "✨ 去噪 (denoise)",
    "other": "📦 其他 (other)",
    "custom": "🧩 自訂 (custom)",
}
COMFY_MSS_SELECTED_SUMMARY_TEMPLATE = "已跨分類勾選 {} 個模型：{}"
COMFY_MSS_REFRESH_MODELS_BTN = "🔄 重新掃描模型"
COMFY_MSS_STEM_LABEL = "伴奏軌（人聲軌固定輸出）"
COMFY_MSS_STEM_INFO = "人聲與伴奏兩軌都會輸出；這裡只挑「伴奏」那一軌要哪條（部分模型沒有伴奏軌，會自動跳過）"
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

# ── 人聲/伴奏混音播放器（Spec 2026-11-21 第二輪；markup 由 view 產生、
#    行為由 styles.MSS_MIX_PLAYER_JS 在站體 head 統一掛載）───────────────────
COMFY_MSS_PLAYER_TITLE = "🎚 人聲 ⇄ 伴奏 混音預覽"
COMFY_MSS_MIX_LEFT = "純人聲"
COMFY_MSS_MIX_CENTER = "原曲"
COMFY_MSS_MIX_RIGHT = "純伴奏"
COMFY_MSS_MIX_HINT = "播放中也能拖滑桿即時改變混音比例：最左＝純人聲、正中間＝人聲＋伴奏（原曲）、最右＝純伴奏。"
COMFY_MSS_DL_VOCAL = "⬇ 人聲軌"
COMFY_MSS_DL_INST = "⬇ 伴奏軌"
COMFY_MSS_PLAY_BTN = "▶"
COMFY_MSS_PAUSE_BTN = "⏸"
COMFY_MSS_LOADING_BTN = "⏳"
COMFY_MSS_PLAYER_LOADING = "⏳ 正在載入音軌…"
COMFY_MSS_PLAYER_WAITING = "⏳ 分離中…完成後這裡會出現人聲/伴奏混音播放器"
COMFY_MSS_PLAYER_IDLE = "完成後這裡會出現人聲/伴奏混音播放器"
COMFY_MSS_PLAYER_NO_INST = "此模型組合只輸出了人聲軌（沒有伴奏軌），僅能播放人聲。"
COMFY_MSS_PLAYER_NO_VOCAL = "此任務只保留了伴奏軌（找不到人聲軌），僅能播放伴奏。"
COMFY_MSS_PLAYER_FAILED = "🔌 瀏覽器無法載入音訊（檔案可能被移除或後端重新啟動過）"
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

# yt-dlp 影片連結下載進度／錯誤訊息
COMFY_MSS_MSG_URL_EMPTY = "❌ 請先貼上影片連結"
COMFY_MSS_MSG_URL_DOWNLOADING = "⏳ 正在透過本機 yt-dlp 下載音檔..."
COMFY_MSS_MSG_URL_READY = "✅ 音檔下載完成：{}，可直接開始音訊分離"
COMFY_MSS_MSG_URL_INVALID = "❌ 影片連結格式無效，僅支援 http:// 或 https:// 公開網址"
COMFY_MSS_MSG_URL_BLOCKED = "❌ 基於安全限制，不支援存取本機、內網或無法解析的網址"
COMFY_MSS_MSG_YTDLP_MISSING = "❌ 找不到本機 yt-dlp 指令，請先安裝 yt-dlp 並確認已加入 PATH"
COMFY_MSS_MSG_URL_TIMEOUT = "❌ yt-dlp 下載逾時，請稍後再試或改用手動上傳音檔"
COMFY_MSS_MSG_URL_NO_FILE = "❌ yt-dlp 未產生有效音訊檔案，請確認該連結包含音訊或檔案大小未超過上限"
COMFY_MSS_MSG_URL_BUSY = "⏳ 目前同時下載任務已達上限，請稍候再試"
COMFY_MSS_MSG_URL_CANCELLED = "⚠️ 音檔下載已取消"
COMFY_MSS_MSG_URL_FAILED = "❌ yt-dlp 下載音檔失敗：{}"

# 任務輪詢階段文案（task_manager/comfy_progress.py；區別於影片模組的「合成影片／儲存影片」）
COMFY_MSS_TASK_MSG_SAMPLING_STEPS = "⚡ 音訊分離中: {}/{} 步"
COMFY_MSS_TASK_MSG_SAMPLING_STEPS_ELAPSED = "⚡ 音訊分離中: {}/{} 步 (耗時 {})"
COMFY_MSS_TASK_MSG_SAMPLING_PLAIN = "⚡ 音訊分離中..."
COMFY_MSS_TASK_MSG_SAMPLING_PLAIN_ELAPSED = "⚡ 音訊分離中... (耗時 {})"
COMFY_MSS_TASK_MSG_COMPOSITING = "⚡ 後處理中：正在合成音訊... (耗時 {})"
COMFY_MSS_TASK_MSG_SAVING = "⚡ 後處理中：正在儲存音訊... (耗時 {})"
COMFY_MSS_TASK_MSG_COMPLETED = "✅ 音訊分離完成！耗時 {}"

# ── 分離紀錄分頁（混音預覽版歷史元件）────────────────────────────────────────
COMFY_MSS_TAB_HISTORY = "📜 分離紀錄"
COMFY_MSS_HISTORY_PREVIEW_LABEL = "音訊播放"
COMFY_MSS_HISTORY_PLAYER_IDLE = "選取上方下拉清單中的已完成任務後，這裡會出現人聲/伴奏混音播放器"
COMFY_MSS_HISTORY_MISSING = "⚠️ 找不到該音訊檔案"

# ── 管理分頁 ────────────────────────────────────────────────────────────────
COMFY_MSS_ADMIN_TAB_TITLE = "🔐 音訊分離管理"
COMFY_MSS_ADMIN_SECTION_MD = "### 🧩 pymss 分離模型"
COMFY_MSS_ADMIN_DIR_MD = "分離模型目錄：`{}`\n目錄模型放 ckpt＋同名 yaml；自訂模型放 custom/<模型名>/ 內的 ckpt＋yaml。放好後按重新掃描。"
COMFY_MSS_ADMIN_READY_TEMPLATE = "已就緒模型：**{}** 個\n{}"
COMFY_MSS_ADMIN_MISSING_TEMPLATE = "\n\n建議但尚未下載：**{}** 個\n{}"
COMFY_MSS_ADMIN_REFRESH_BTN = "🔄 重新掃描模型目錄"
COMFY_MSS_ADMIN_SCAN_FAIL = "❌ 模型目錄讀取失敗，請確認路徑存在"
