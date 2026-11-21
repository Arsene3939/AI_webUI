"""
comfy 生圖頁（/comfy_image，Anima Base v1.0）的 UI 文案（COMFY_IMAGE_ 前綴，
Spec 2026-11-21 兩頁新增）。含數字／變數的訊息以 {} 模板常數存放。
"""

# ── 生成分頁 ────────────────────────────────────────────────────────────────
COMFY_IMAGE_TAB_GENERATE = "🎨 圖片生成"
COMFY_IMAGE_HEADING = "### 🎨 圖片生成 (Anima Base v1.0)"
COMFY_IMAGE_INTRO = "輸入文字描述，用 Anima 模型生成插畫風格圖片；畫質等級 1~10 對應輸出解析度，比例與種子皆可控制。"
COMFY_IMAGE_POSITIVE_LABEL = "正向提示詞（描述想生成的畫面）"
COMFY_IMAGE_NEGATIVE_LABEL = "負向提示詞（排除不想要的元素）"
COMFY_IMAGE_ASPECT_LABEL = "畫面比例"
COMFY_IMAGE_QUALITY_LABEL = "畫質等級"
COMFY_IMAGE_SEED_LABEL = "隨機種子（-1 = 每次隨機）"
COMFY_IMAGE_TURBO_LABEL = "⚡ Turbo 快速模式"
COMFY_IMAGE_TURBO_INFO = "開啟後改用 LoRA 以 8 步、低引導值生成：速度快很多，但細節略少。需 loras 資料夾內有可用 LoRA 檔"
COMFY_IMAGE_LORA_LABEL = "Turbo LoRA"
COMFY_IMAGE_UNET_LABEL = "主模型 (diffusion_models)"
COMFY_IMAGE_CLIP_LABEL = "文字理解模型 (text_encoders)"
COMFY_IMAGE_VAE_LABEL = "圖像編碼模型 (vae)"
COMFY_IMAGE_MODELS_ACCORDION = "🧩 生成模型"
COMFY_IMAGE_ADMIN_MODELS_NOTE = "以下模型選擇只對管理員顯示；一般使用者一律採系統預設，確保結果一致。"
COMFY_IMAGE_GENERATE_BTN = "🚀 開始生成圖片"
COMFY_IMAGE_STOP_BTN = "🛑 中斷生成"
COMFY_IMAGE_OUTPUT_LABEL = "生成結果圖片"

# 生成器進度／錯誤訊息
COMFY_IMAGE_MSG_SERVER_UPDATING = "⚠️ 伺服器維護/更新中，暫停提交生成任務"
COMFY_IMAGE_MSG_NO_PROMPT = "❌ 請先輸入正向提示詞"
COMFY_IMAGE_MSG_SERVER_OFFLINE = "❌ 後端伺服器離線: {}"
COMFY_IMAGE_MSG_NO_LORA = "❌ Turbo 模式需要 LoRA，但 loras 資料夾目前沒有可用模型（管理員放入 LoRA 檔後再試）"
COMFY_IMAGE_MSG_MISSING_DEFAULT = "❌ 找不到預設生成模型（{}），請確認模型檔已下載或改用其他模型"
COMFY_IMAGE_MSG_STOPPED = "⚠️ 圖片生成任務已中斷"

# ── 生成紀錄分頁（圖片預覽版歷史元件）────────────────────────────────────────
COMFY_IMAGE_TAB_HISTORY = "📜 生成紀錄"
COMFY_IMAGE_HISTORY_PREVIEW_LABEL = "圖片預覽"
COMFY_IMAGE_HISTORY_MISSING = "⚠️ 找不到該圖片檔案"

# ── 管理分頁（COMFY_IMAGE_ADMIN_ 段落）──────────────────────────────────────
COMFY_IMAGE_ADMIN_TAB_TITLE = "🔐 圖片生成管理"
COMFY_IMAGE_ADMIN_SECTION_MD = "### 🧩 圖片生成模型檔案"
COMFY_IMAGE_ADMIN_DESC_MD = "生圖使用 F:\\Comfy_models 內的主模型／文字理解／編碼模型與 LoRA。放好新檔後按重新掃描即可出現在下拉清單（僅管理員可換）。"
COMFY_IMAGE_ADMIN_SCAN_TEMPLATE = "目前掃描到：主模型 **{}** 個、文字理解模型 **{}** 個、圖像編碼模型 **{}** 個、LoRA **{}** 個。"
COMFY_IMAGE_ADMIN_LORA_MISSING = "⚠️ 尚未發現任何 LoRA 檔，Turbo 模式暫時無法使用。"
COMFY_IMAGE_ADMIN_REFRESH_BTN = "🔄 重新掃描模型清單"
COMFY_IMAGE_ADMIN_DEFAULTS_MD = "一般使用者固定使用的預設模型：\n* 主模型：`{}`\n* 文字理解：`{}`\n* 圖像編碼：`{}`"
