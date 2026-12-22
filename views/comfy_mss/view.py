"""
comfy-mss 音訊分離 view（/comfy_mss 頁主體，ComfyUI＋comfy-mss 節點後端）。
一個模型＝單模型分離（可選輸出音軌）；兩個以上＝集成模式（固定合併人聲音軌，
可調權重）。提交純 API graph 見 workflow_builder；頁面結構與 upscaler 同構。
"""
import html as _html
import os
import re
import time
import uuid
from typing import Any, Dict, List, Optional
from urllib.parse import quote
import gradio as gr
from core.comfy_view import ComfyUIBaseView
from components.media_player import build_progress_html
from components.history_gallery import HistoryGalleryComponent, get_history_dropdown_choices
from views.comfy_mss.admin_tab import ComfyMssAdminTab
from views.comfy_mss.workflow_builder import (
    build_mss_separation_workflow,
    ENSEMBLE_TYPES,
    MSS_OUTPUT_FORMATS,
    MSS_SAMPLE_RATES,
    MSS_WAV_BIT_DEPTHS,
    MSS_FLAC_BIT_DEPTHS,
    MSS_MP3_BIT_RATES,
    vocal_stem_index,
    inst_stem_index,
    non_vocal_stem_indices,
)
from config import (
    list_pymss_models,
    get_server_status,
    SERVER_STATUS_UPDATING,
    PYMSS_EXPECTED_MODELS,
)
from core.comfy_client import check_server, upload_media_file
from task_manager import task_manager, Task
from utils.audio_downloader import (
    AudioDownloadError,
    cancel_device_downloads,
    download_audio_from_url,
    has_active_device_download,
    register_device_download_cancel,
    unregister_device_download_cancel,
)
from utils.logger import get_logger
from ui_text import (
    COMFY_MSS_TAB_SEPARATE,
    COMFY_MSS_HEADING,
    COMFY_MSS_INTRO,
    COMFY_MSS_INPUT_AUDIO_LABEL,
    COMFY_MSS_URL_LABEL,
    COMFY_MSS_URL_PLACEHOLDER,
    COMFY_MSS_URL_DOWNLOAD_BTN,
    COMFY_MSS_URL_CANCEL_BTN,
    COMFY_MSS_CATEGORY_LABEL,
    COMFY_MSS_CATEGORY_ALL,
    COMFY_MSS_CATEGORY_LABELS,
    COMFY_MSS_SELECTED_SUMMARY_TEMPLATE,
    COMFY_MSS_MODELS_LABEL,
    COMFY_MSS_MODELS_INFO,
    COMFY_MSS_REFRESH_MODELS_BTN,
    COMFY_MSS_STEM_LABEL,
    COMFY_MSS_ENSEMBLE_LABEL,
    COMFY_MSS_ENSEMBLE_INFO,
    COMFY_MSS_WEIGHTS_LABEL,
    COMFY_MSS_WEIGHT_LABEL_TEMPLATE,
    COMFY_MSS_WEIGHTS_EXTRA_INFO,
    COMFY_MSS_FORMAT_LABEL,
    COMFY_MSS_SAMPLE_RATE_LABEL,
    COMFY_MSS_ADVANCED_ACCORDION,
    COMFY_MSS_BATCH_LABEL,
    COMFY_MSS_OVERLAP_LABEL,
    COMFY_MSS_CHUNK_LABEL,
    COMFY_MSS_TTA_LABEL,
    COMFY_MSS_NORMALIZE_LABEL,
    COMFY_MSS_STANDARDIZE_LABEL,
    COMFY_MSS_GENERATE_BTN,
    COMFY_MSS_STOP_BTN,
    COMFY_MSS_MODELS_NOT_READY,
    COMFY_MSS_TAB_HISTORY,
    COMFY_MSS_HISTORY_PREVIEW_LABEL,
    COMFY_MSS_HISTORY_PLAYER_IDLE,
    COMFY_MSS_HISTORY_MISSING,
    COMFY_MSS_MSG_SERVER_UPDATING,
    COMFY_MSS_MSG_NO_AUDIO,
    COMFY_MSS_MSG_NO_MODEL,
    COMFY_MSS_MSG_SERVER_OFFLINE,
    COMFY_MSS_MSG_UPLOADING,
    COMFY_MSS_MSG_UPLOAD_FAILED,
    COMFY_MSS_MSG_MODEL_MISSING,
    COMFY_MSS_MSG_STOPPED,
    COMFY_MSS_MSG_URL_EMPTY,
    COMFY_MSS_MSG_URL_DOWNLOADING,
    COMFY_MSS_MSG_URL_READY,
    COMFY_MSS_MSG_URL_INVALID,
    COMFY_MSS_MSG_URL_BLOCKED,
    COMFY_MSS_MSG_YTDLP_MISSING,
    COMFY_MSS_MSG_URL_TIMEOUT,
    COMFY_MSS_MSG_URL_NO_FILE,
    COMFY_MSS_MSG_URL_BUSY,
    COMFY_MSS_MSG_URL_CANCELLED,
    COMFY_MSS_MSG_URL_FAILED,
    COMFY_MSS_STEM_INFO,
    COMFY_MSS_PLAYER_TITLE,
    COMFY_MSS_MIX_LEFT,
    COMFY_MSS_MIX_CENTER,
    COMFY_MSS_MIX_RIGHT,
    COMFY_MSS_MIX_HINT,
    COMFY_MSS_DL_VOCAL,
    COMFY_MSS_DL_INST,
    COMFY_MSS_PLAY_BTN,
    COMFY_MSS_LOADING_BTN,
    COMFY_MSS_PLAYER_LOADING,
    COMFY_MSS_PLAYER_WAITING,
    COMFY_MSS_PLAYER_IDLE,
    COMFY_MSS_PLAYER_NO_INST,
    COMFY_MSS_PLAYER_NO_VOCAL,
)

logger = get_logger("ComfyMssView")

# 權重滑桿數量（對應最常被集成的三個模型；多勾的模型自動以權重 1 參與）
N_WEIGHT_SLIDERS = 3

# 模型分類篩選內部鍵值與排序（官方常見分類在前、未分類次之、自訂置尾）
CATEGORY_ALL = "__all__"
_CATEGORY_ORDER = (
    "vocal",
    "karaoke",
    "instrumental",
    "multi_stem",
    "drum",
    "drums",
    "restoration",
    "dereverb",
    "denoise",
    "other",
    "custom",
)


def _model_category(info: Dict[str, Any]) -> str:
    """回傳模型主分類鍵值（小寫）：優先讀 primary_category，次判 custom 與顯示名前綴。"""
    primary = str(info.get("primary_category") or "").strip().lower()
    if primary:
        return primary
    if info.get("kind") == "custom":
        return "custom"
    name = str(info.get("name") or "")
    if name.startswith("[") and "] " in name:
        bracket = name[1:name.index("] ")]
        first = bracket.split("/", 1)[0].strip().lower()
        if first:
            return first
    return "other"


def _category_sort_key(cat: str):
    if cat in _CATEGORY_ORDER:
        return (0, _CATEGORY_ORDER.index(cat), cat)
    return (1, 0, cat)


def _category_label(cat: str, count: int) -> str:
    if cat == CATEGORY_ALL:
        return f"{COMFY_MSS_CATEGORY_ALL} ({count})"
    base = COMFY_MSS_CATEGORY_LABELS.get(cat, f"🏷️ {cat}")
    return f"{base} ({count})"


def _category_choices(models: List[Dict[str, Any]]) -> List[Any]:
    counts: Dict[str, int] = {}
    for m in models:
        cat = _model_category(m)
        counts[cat] = counts.get(cat, 0) + 1
    choices = [(_category_label(CATEGORY_ALL, len(models)), CATEGORY_ALL)]
    for cat in sorted(counts.keys(), key=_category_sort_key):
        choices.append((_category_label(cat, counts[cat]), cat))
    return choices


def _filter_models_by_category(models: List[Dict[str, Any]], category: Optional[str]) -> List[Dict[str, Any]]:
    if not category or category == CATEGORY_ALL:
        return sorted(models, key=lambda m: (_category_sort_key(_model_category(m)), m["name"].lower()))
    return [m for m in models if _model_category(m) == category]


def _merge_category_selection(
    prev_selected: Optional[List[str]],
    visible_checked: Optional[List[str]],
    visible_names: List[str],
    all_valid_names: Optional[List[str]] = None,
) -> List[str]:
    """跨分類保留已勾選模型：只套用目前可見清單內的勾選／取消異動。"""
    visible_set = set(visible_names)
    valid_set = set(all_valid_names) if all_valid_names is not None else None
    checked_list = list(visible_checked or [])
    checked_set = set(checked_list)
    merged: List[str] = []
    for name in (prev_selected or []):
        if valid_set is not None and name not in valid_set:
            continue
        if name in visible_set:
            if name in checked_set and name not in merged:
                merged.append(name)
        elif name not in merged:
            merged.append(name)
    for name in checked_list:
        if (valid_set is None or name in valid_set) and name not in merged:
            merged.append(name)
    return merged


def _short_model_name(name: str) -> str:
    if name.startswith("[") and "] " in name:
        return name.partition("] ")[2]
    return name


def _md_inline_code(text: str) -> str:
    """以 Markdown 行內程式碼包覆模型名稱，避免檔名底線或特殊字元破壞排版。"""
    clean = str(text).replace("`", "'")
    return f"`{clean}`"


def _selected_summary_update(selected: List[str], visible_names: List[str]):
    visible_set = set(visible_names)
    hidden = [m for m in selected if m not in visible_set]
    if not hidden:
        return gr.update(value="", visible=False)
    text = COMFY_MSS_SELECTED_SUMMARY_TEMPLATE.format(
        len(selected),
        "、".join(_md_inline_code(_short_model_name(m)) for m in selected),
    )
    return gr.update(value=text, visible=True)


def _choice_label(info: Dict[str, Any]) -> str:
    """
    CheckboxGroup 顯示用「易讀名」：model 原名在前、[分類/子分類] 後置（方便認模型種類）、
    尾帶音軌清單。選取後送後端的 value 仍是 comfy-mss 列舉顯示名（原名在前只是 labels）。
    """
    name = info["name"]
    if info.get("kind") == "custom":
        label = f"{name} [custom]"
    elif name.startswith("[") and "] " in name:
        bracket, _, base = name.partition("] ")   # bracket 不含結尾的 ]（partition 吃掉了）
        label = f"{base} {bracket}]"
    else:
        label = name
    stems = "/".join(info.get("stems") or [])
    return f"{label}（{stems}）" if stems else label


def _default_checked(models: List[Dict[str, Any]]) -> List[str]:
    """預設勾「mel-band-roformer Deux」（PYMSS_EXPECTED_MODELS 首筆）；掃不到就不預選。"""
    want = PYMSS_EXPECTED_MODELS[0]
    for m in models:
        n = m["name"]
        if n == want or n.endswith(f"] {want}") or n.endswith(f"] {want}.ckpt"):
            return [n]
    return []


# ── 人聲/伴奏混音播放器（Spec 2026-11-21 第二輪）─────────────────────────────
# gr.HTML 只負責 markup（含 data-* 音訊 URL）；實際混合/Web Audio 行為在
# components/styles.py MSS_MIX_PLAYER_JS（站體 head 統一注入），播放中滑桿直接改
# 兩條 bus 的 gain：g_vocal=min(1,2(1-p))、g_inst=min(1,2p)——正中間兩條都是 1，
# 人聲＋伴奏疊加＝原曲。muscriptor（web/src/audio.ts）同型設計。

from task_manager.mss_naming import (
    basename_any_os as _basename,
    mss_download_filename as _mss_download_filename,
    mss_track_prefix as _mss_track_prefix,
)


def _mss_file_url(path: str) -> str:
    """outputs/ 檔走該頁 mount 的 gradio 靜態檔路由（allowed_paths 已含 OUTPUT_DIR）。"""
    return f"/comfy_mss/gradio_api/file={quote(path.replace(os.sep, '/'))}"


def _mss_download_url(task: Task, track_idx: int, fallback_path: str) -> str:
    """下載按鈕走專屬 attachment 路由，由伺服器送出 Content-Disposition 確保預設檔名生效。"""
    task_id = getattr(task, "task_id", "") or ""
    if task_id:
        return f"/api/comfy_mss/download/{quote(task_id, safe='')}/{track_idx}"
    return _mss_file_url(fallback_path)


def _build_mss_download_links_html(
    task: Task,
    vocal_path: Optional[str],
    inst_path: Optional[str] = None,
) -> str:
    """產出帶前綴檔名（伺服器 Content-Disposition + download="..."）的人聲／伴奏下載按鈕區塊。"""
    anchors: List[str] = []
    if vocal_path:
        vocal_url = _mss_download_url(task, 0, vocal_path)
        vocal_dl = _mss_download_filename(task, vocal_path, "vocal")
        vocal_dl_attr = f' download="{_html.escape(vocal_dl, quote=True)}"' if vocal_dl else " download"
        anchors.append(f'<a href="{vocal_url}"{vocal_dl_attr}>{_html.escape(COMFY_MSS_DL_VOCAL)}</a>')
    if inst_path:
        inst_url = _mss_download_url(task, 1, inst_path)
        inst_dl = _mss_download_filename(task, inst_path, "inst")
        inst_dl_attr = f' download="{_html.escape(inst_dl, quote=True)}"' if inst_dl else " download"
        anchors.append(f'<a href="{inst_url}"{inst_dl_attr}>{_html.escape(COMFY_MSS_DL_INST)}</a>')
    return f'<div class="mss-dl">{"".join(anchors)}</div>' if anchors else ""


def build_mss_history_downloads_html(selected_task_id: str, device_id: Optional[str]) -> str:
    """歷史紀錄分頁：為選取的已完成 MSS 任務顯示帶前綴檔名的雙軌下載連結（保留軌位語意）。"""
    if not selected_task_id:
        return ""
    task = task_manager.get_task(selected_task_id, device_id=device_id, module=Task.MODULE_COMFY_MSS)
    if not task or task.status != "completed":
        return ""
    raw_paths = list(task.output_paths or [])
    if not raw_paths and task.video_path:
        raw_paths = [task.video_path]
    vocal_path = raw_paths[0] if len(raw_paths) > 0 and raw_paths[0] and os.path.exists(raw_paths[0]) else None
    inst_path = raw_paths[1] if len(raw_paths) > 1 and raw_paths[1] and os.path.exists(raw_paths[1]) else None
    return _build_mss_download_links_html(task, vocal_path, inst_path)


def build_mss_player_html(task: Task, *, check_exists: bool = False) -> str:
    """完成任務 → 混音播放器 HTML（人聲＋伴奏）；只有單軌時退回純 <audio>。
    `check_exists=True` 時（歷史紀錄頁籤）會逐軌檢查檔案是否仍在硬碟上，保留軌位語意。"""
    raw_paths = list(task.output_paths or [])
    if not raw_paths and task.video_path:
        raw_paths = [task.video_path]

    def _valid(idx: int) -> Optional[str]:
        if idx >= len(raw_paths) or not raw_paths[idx]:
            return None
        p = raw_paths[idx]
        if check_exists and not os.path.exists(p):
            return None
        return p

    vocal_path = _valid(0)
    inst_path = _valid(1)
    if not vocal_path and not inst_path:
        return ""
    links = _build_mss_download_links_html(task, vocal_path, inst_path)
    if not vocal_path and inst_path:
        inst_url = _mss_file_url(inst_path)
        return (
            '<div class="mss-player mss-single">'
            f'<div class="mss-player-title">{_html.escape(COMFY_MSS_PLAYER_TITLE)}</div>'
            f'<audio controls controlslist="nodownload" preload="metadata" src="{inst_url}" style="width:100%"></audio>'
            f'{links}<div class="mss-hint">{_html.escape(COMFY_MSS_PLAYER_NO_VOCAL)}</div>'
            "</div>"
        )
    vocal_url = _mss_file_url(vocal_path)
    inst_url = _mss_file_url(inst_path) if inst_path else ""
    if not inst_url:
        return (
            '<div class="mss-player mss-single">'
            f'<div class="mss-player-title">{_html.escape(COMFY_MSS_PLAYER_TITLE)}</div>'
            f'<audio controls controlslist="nodownload" preload="metadata" src="{vocal_url}" style="width:100%"></audio>'
            f'{links}<div class="mss-hint">{_html.escape(COMFY_MSS_PLAYER_NO_INST)}</div>'
            "</div>"
        )
    return (
        f'<div class="mss-player mss-loading" data-mss-player data-vocal-url="{vocal_url}" data-inst-url="{inst_url}">'
        f'<div class="mss-player-title">{_html.escape(COMFY_MSS_PLAYER_TITLE)}</div>'
        '<div class="mss-row">'
        f'<button type="button" class="mss-play" disabled>{_html.escape(COMFY_MSS_LOADING_BTN)}</button>'
        '<input type="range" class="mss-seek" min="0" max="1000" step="1" value="0" disabled>'
        f'<span class="mss-time">{_html.escape(COMFY_MSS_PLAYER_LOADING)}</span>'
        "</div>"
        '<div class="mss-mix-row">'
        f'<span class="mss-mix-side">{_html.escape(COMFY_MSS_MIX_LEFT)}</span>'
        '<input type="range" class="mss-mix" min="0" max="100" value="50" disabled>'
        f'<span class="mss-mix-side">{_html.escape(COMFY_MSS_MIX_RIGHT)}</span>'
        "</div>"
        f'<div class="mss-mix-center">⬅ {_html.escape(COMFY_MSS_MIX_CENTER)} ➡</div>'
        f'{links}<div class="mss-hint">{_html.escape(COMFY_MSS_MIX_HINT)}</div>'
        "</div>"
    )


def _format_download_error(exc: AudioDownloadError) -> str:
    """將 AudioDownloadError 結構化錯誤碼映射為已跳脫的 UI 錯誤文案。"""
    code_map = {
        "EMPTY_URL": COMFY_MSS_MSG_URL_EMPTY,
        "INVALID_URL": COMFY_MSS_MSG_URL_INVALID,
        "BLOCKED_HOST": COMFY_MSS_MSG_URL_BLOCKED,
        "YTDLP_NOT_FOUND": COMFY_MSS_MSG_YTDLP_MISSING,
        "TIMEOUT": COMFY_MSS_MSG_URL_TIMEOUT,
        "NO_OUTPUT_FILE": COMFY_MSS_MSG_URL_NO_FILE,
        "BUSY": COMFY_MSS_MSG_URL_BUSY,
        "CANCELLED": COMFY_MSS_MSG_STOPPED,
    }
    if exc.code in code_map:
        return code_map[exc.code]
    safe_detail = _html.escape(str(exc.detail or "unknown error")[:200], quote=True)
    return COMFY_MSS_MSG_URL_FAILED.format(safe_detail)


def _build_url_status_html(msg: str) -> str:
    """獨立顯示於影片連結列下方的下載狀態提示（不受 poll_progress 輪詢覆蓋）。"""
    return f'<div class="mss-url-status" style="font-size:0.88rem;line-height:1.4;margin:2px 0 6px;">{msg}</div>'


def handle_mss_url_download(video_url: Optional[str], device_id: Optional[str] = None):
    """
    Generator：透過本機 yt-dlp 下載影片音檔並回填至輸入音訊欄位。
    yield 二元組 (input_audio 更新, 獨立網址下載狀態 HTML)。
    """
    no_update = gr.update()
    if get_server_status() == SERVER_STATUS_UPDATING:
        yield no_update, gr.update(value=_build_url_status_html(COMFY_MSS_MSG_SERVER_UPDATING), visible=True)
        return

    raw_url = str(video_url or "").strip()
    if not raw_url:
        yield no_update, gr.update(value=_build_url_status_html(COMFY_MSS_MSG_URL_EMPTY), visible=True)
        return

    yield no_update, gr.update(value=_build_url_status_html(COMFY_MSS_MSG_URL_DOWNLOADING), visible=True)
    cancel_ev = register_device_download_cancel(device_id, scope="manual")
    try:
        audio_path = download_audio_from_url(raw_url, cancel_event=cancel_ev)
    except AudioDownloadError as e:
        msg = COMFY_MSS_MSG_URL_CANCELLED if e.code == "CANCELLED" else _format_download_error(e)
        yield no_update, gr.update(value=_build_url_status_html(msg), visible=True)
        return
    except Exception as e:
        logger.error("Unexpected error downloading audio from URL: %s", e)
        safe_err = _html.escape(str(e)[:200], quote=True)
        yield no_update, gr.update(
            value=_build_url_status_html(COMFY_MSS_MSG_URL_FAILED.format(safe_err)),
            visible=True,
        )
        return
    finally:
        unregister_device_download_cancel(device_id, cancel_ev, scope="manual")

    safe_name = _html.escape(_basename(audio_path), quote=True)
    yield audio_path, gr.update(
        value=_build_url_status_html(COMFY_MSS_MSG_URL_READY.format(safe_name)),
        visible=True,
    )


def handle_mss_generate(
    audio_file: Optional[str],
    selected_models: Optional[List[str]],
    inst_choice: Optional[str],
    ensemble_type: str,
    weights: List[Any],
    output_opts: Dict[str, Any],
    params: Dict[str, Any],
    device_id: Optional[str] = None,
    current_session_task: Optional[str] = None,
    video_url: Optional[str] = None,
):
    """
    Generator：上傳音訊 → 建 MSS 任務（單模型或集成，人聲＋伴奏雙軌）→ 輪詢到完成。
    yield 五元組 (進度 HTML, 播放器 HTML, 已顯示任務 id, 任務 id, 裝置 id)。
    """
    if not device_id:
        device_id = f"dev_{uuid.uuid4().hex[:6]}"
    no_update = gr.update()

    if get_server_status() == SERVER_STATUS_UPDATING:
        yield build_progress_html(COMFY_MSS_MSG_SERVER_UPDATING), no_update, no_update, current_session_task, device_id
        return

    raw_url = str(video_url or "").strip()
    if not audio_file and not raw_url:
        yield build_progress_html(COMFY_MSS_MSG_NO_AUDIO), no_update, no_update, current_session_task, device_id
        return

    if not selected_models:
        yield build_progress_html(COMFY_MSS_MSG_NO_MODEL), no_update, no_update, current_session_task, device_id
        return

    server_ok, msg = check_server()
    if not server_ok:
        yield build_progress_html(COMFY_MSS_MSG_SERVER_OFFLINE.format(msg)), no_update, no_update, current_session_task, device_id
        return

    # 送出前重掃一次：只認實際還在Disk上的配對，避免下拉清單過期導致後端找不到模型
    # （catalog 模型 name 已是 comfy-mss 節點列舉的顯示名，直接送進 graph 不會 400）
    ready = {m["name"]: m for m in list_pymss_models()}
    models: List[Dict[str, Any]] = []
    for name in selected_models:
        info = ready.get(name)
        if not info:
            yield build_progress_html(
                COMFY_MSS_MSG_MODEL_MISSING.format(name)), no_update, no_update, current_session_task, device_id
            return
        models.append(dict(info))

    single = len(models) == 1
    inst_label = ""
    if single:
        stems = models[0]["stems"]
        v_idx = vocal_stem_index(stems)
        if inst_choice and inst_choice in stems and stems.index(inst_choice) != v_idx:
            inst_label = inst_choice
    else:
        ensemble_type = ensemble_type if ensemble_type in ENSEMBLE_TYPES else "avg_wave"

    ensemble = None if single else {"type": ensemble_type, "weights": list(weights or [])}

    if not audio_file and raw_url:
        yield build_progress_html(COMFY_MSS_MSG_URL_DOWNLOADING), no_update, no_update, current_session_task, device_id
        cancel_ev = register_device_download_cancel(device_id)
        try:
            audio_file = download_audio_from_url(raw_url, cancel_event=cancel_ev)
        except AudioDownloadError as e:
            yield build_progress_html(_format_download_error(e)), no_update, no_update, current_session_task, device_id
            return
        except Exception as e:
            logger.error("Unexpected error downloading audio before separation: %s", e)
            safe_err = _html.escape(str(e)[:200], quote=True)
            yield build_progress_html(COMFY_MSS_MSG_URL_FAILED.format(safe_err)), no_update, no_update, current_session_task, device_id
            return
        finally:
            unregister_device_download_cancel(device_id, cancel_ev)
        if cancel_ev.is_set():
            yield build_progress_html(COMFY_MSS_MSG_STOPPED), no_update, no_update, current_session_task, device_id
            return

    yield build_progress_html(COMFY_MSS_MSG_UPLOADING), no_update, no_update, current_session_task, device_id
    try:
        uploaded_fn = upload_media_file(audio_file)
    except Exception as e:
        logger.error("Failed to upload audio to ComfyUI: %s", e)
        yield build_progress_html(COMFY_MSS_MSG_UPLOAD_FAILED.format(str(e))), no_update, no_update, current_session_task, device_id
        return

    prompt_graph = build_mss_separation_workflow(
        audio_filename=uploaded_fn,
        models=models,
        output=output_opts,
        ensemble=ensemble,
        params=params,
        inst_choice=inst_label or None,
    )

    task = task_manager.create_task(
        task_type="MSS",
        module=Task.MODULE_COMFY_MSS,
        prompt=f"音訊分離：{len(models)} 模型 "
               f"{'集成' if not single else '單模型'}（{', '.join(m['name'] for m in models)}）",
        params={
            "audio": audio_file,
            "source_filename": _basename(audio_file),
            "models": [m["name"] for m in models],
            "ensemble": (not single),
            "ensemble_type": ensemble["type"] if ensemble else "",
            "weights": list(weights or []) if not single else [],
            "inst_stem": inst_label,
            **output_opts,
        },
        device_id=device_id,
    )
    task_manager.start_background_task(task, prompt_graph)

    while True:
        t = task_manager.get_task(task.task_id, device_id=device_id)
        if not t:
            break
        if t.status == "completed":
            yield build_progress_html(t), build_mss_player_html(t), t.task_id, t.task_id, device_id
        elif t.status in ("queued", "running"):
            yield build_progress_html(t), COMFY_MSS_PLAYER_WAITING, None, t.task_id, device_id
        else:
            yield build_progress_html(t), no_update, None, t.task_id, device_id
        if t.status in ["completed", "failed", "interrupted"]:
            break
        time.sleep(0.5)


class MssSeparationView(ComfyUIBaseView):
    """comfy-mss 音訊分離模組：單模型分離與多模型 ensemble 兩種模式。"""

    def __init__(self):
        super().__init__(name="comfy_mss", icon="🎵", title="comfyUI: pymss audio separation")
        self.tabs: Optional[gr.Tabs] = None
        self.input_audio: Optional[gr.Audio] = None
        self.video_url_input: Optional[gr.Textbox] = None
        self.download_url_btn: Optional[gr.Button] = None
        self.cancel_url_btn: Optional[gr.Button] = None
        self.url_status: Optional[gr.HTML] = None
        self.model_category: Optional[gr.Radio] = None
        self.model_group: Optional[gr.CheckboxGroup] = None
        self.selected_summary: Optional[gr.Markdown] = None
        self.selected_models_state: Optional[gr.JSON] = None
        self.refresh_models_btn: Optional[gr.Button] = None
        self.stem_select: Optional[gr.Dropdown] = None
        self.ensemble_type: Optional[gr.Dropdown] = None
        self.weights_row: Optional[gr.Row] = None
        self.weight_sliders: List[gr.Slider] = []
        self.weights_note: Optional[gr.Markdown] = None
        self.output_format: Optional[gr.Radio] = None
        self.sample_rate: Optional[gr.Radio] = None
        self.wav_bit_depth: Optional[gr.Dropdown] = None
        self.flac_bit_depth: Optional[gr.Dropdown] = None
        self.mp3_bit_rate: Optional[gr.Dropdown] = None
        self.batch_size: Optional[gr.Number] = None
        self.overlap_size: Optional[gr.Textbox] = None
        self.chunk_size: Optional[gr.Textbox] = None
        self.tta_toggle: Optional[gr.Checkbox] = None
        self.normalize_toggle: Optional[gr.Checkbox] = None
        self.standardize_toggle: Optional[gr.Checkbox] = None
        self.generate_btn: Optional[gr.Button] = None
        self.stop_btn: Optional[gr.Button] = None
        self.status: Optional[gr.HTML] = None
        self.output_player: Optional[gr.HTML] = None
        # 已渲染播放器對應的任務 id：輪詢只在他變動時重建 HTML，避免重播中途換檔
        self.shown_player: Optional[gr.State] = None
        self.history_gallery = HistoryGalleryComponent(
            module=Task.MODULE_COMFY_MSS,
            output_kind="audio",
            preview_label=COMFY_MSS_HISTORY_PREVIEW_LABEL,
            missing_msg=COMFY_MSS_HISTORY_MISSING,
            preview_html_fn=lambda task: build_mss_player_html(task, check_exists=True),
            preview_empty_html=COMFY_MSS_HISTORY_PLAYER_IDLE,
        )
        self.admin_tab = ComfyMssAdminTab()

    @staticmethod
    def _model_choices(category: str = CATEGORY_ALL) -> List[Any]:
        filtered = _filter_models_by_category(list_pymss_models(), category)
        return [(_choice_label(m), m["name"]) for m in filtered]

    def render(self, session_ctx: Any) -> gr.Column:
        models_info = list_pymss_models()
        ordered_models = _filter_models_by_category(models_info, CATEGORY_ALL)
        choices = [(_choice_label(m), m["name"]) for m in ordered_models]
        cat_choices = _category_choices(models_info)
        default_selected = _default_checked(models_info)
        with gr.Column(visible=True) as self.container:
            with gr.Tabs() as self.tabs:
                with gr.Tab(COMFY_MSS_TAB_SEPARATE):
                    gr.Markdown(COMFY_MSS_HEADING)
                    gr.Markdown(COMFY_MSS_INTRO)

                    with gr.Row():
                        with gr.Column(scale=1):
                            self.input_audio = gr.Audio(
                                label=COMFY_MSS_INPUT_AUDIO_LABEL,
                                type="filepath",
                            )
                            with gr.Row():
                                self.video_url_input = gr.Textbox(
                                    value="",
                                    label=COMFY_MSS_URL_LABEL,
                                    placeholder=COMFY_MSS_URL_PLACEHOLDER,
                                    lines=1,
                                    max_lines=1,
                                    scale=4,
                                )
                                self.download_url_btn = gr.Button(
                                    COMFY_MSS_URL_DOWNLOAD_BTN,
                                    variant="secondary",
                                    scale=1,
                                )
                                self.cancel_url_btn = gr.Button(
                                    COMFY_MSS_URL_CANCEL_BTN,
                                    variant="stop",
                                    visible=False,
                                    scale=1,
                                )
                            self.url_status = gr.HTML(value="", visible=False)
                            self.selected_models_state = gr.JSON(value=list(default_selected), visible=False)
                            self.model_category = gr.Radio(
                                choices=cat_choices,
                                value=CATEGORY_ALL,
                                label=COMFY_MSS_CATEGORY_LABEL,
                                visible=len(cat_choices) > 2,
                            )
                            self.model_group = gr.CheckboxGroup(
                                choices=choices,
                                value=list(default_selected),  # 預設勾 mel-band-roformer Deux
                                label=COMFY_MSS_MODELS_LABEL,
                                info=COMFY_MSS_MODELS_INFO if choices else COMFY_MSS_MODELS_NOT_READY,
                            )
                            self.selected_summary = gr.Markdown("", visible=False)
                            with gr.Row():
                                self.refresh_models_btn = gr.Button(
                                    COMFY_MSS_REFRESH_MODELS_BTN,
                                    variant="secondary",
                                    size="sm",
                                )

                            self.stem_select = gr.Dropdown(
                                choices=[], value=None,
                                label=COMFY_MSS_STEM_LABEL,
                                info=COMFY_MSS_STEM_INFO,
                                visible=False,
                                # 選項由勾選聯動即時灌入；API／直接提交允許自訂值
                                # （handler 會比對模型 stems，無效就退回自動挑伴奏軌）
                                allow_custom_value=True,
                            )
                            self.ensemble_type = gr.Dropdown(
                                choices=list(ENSEMBLE_TYPES), value="avg_wave",
                                label=COMFY_MSS_ENSEMBLE_LABEL,
                                info=COMFY_MSS_ENSEMBLE_INFO,
                                visible=False,
                                filterable=False,
                            )
                            with gr.Row(visible=False) as self.weights_row:
                                gr.Markdown(COMFY_MSS_WEIGHTS_LABEL, scale=3)
                                self.weight_sliders = [
                                    gr.Slider(minimum=0.0, maximum=4.0, step=0.1, value=1.0,
                                              label=COMFY_MSS_WEIGHT_LABEL_TEMPLATE.format(f"#{i + 1}"),
                                              scale=4)
                                    for i in range(N_WEIGHT_SLIDERS)
                                ]
                            self.weights_note = gr.Markdown("", visible=False)

                            with gr.Row():
                                self.output_format = gr.Radio(
                                    choices=[(f.upper(), f) for f in MSS_OUTPUT_FORMATS],
                                    value="mp3", label=COMFY_MSS_FORMAT_LABEL,  # 預設 MP3（Spec 2026-11-22）
                                )
                                self.sample_rate = gr.Radio(
                                    choices=list(MSS_SAMPLE_RATES),
                                    value="44100", label=COMFY_MSS_SAMPLE_RATE_LABEL,
                                )

                            self.generate_btn = gr.Button(
                                COMFY_MSS_GENERATE_BTN, variant="primary",
                                elem_classes=["primary-btn"],
                            )
                            self.stop_btn = gr.Button(
                                COMFY_MSS_STOP_BTN, variant="stop", visible=False,
                                elem_classes=["primary-btn"],
                            )

                        with gr.Column(scale=1):
                            self.status = gr.HTML(value=build_progress_html(None))
                            # 人聲/伴奏雙軌＋混音滑桿（行為在 styles.MSS_MIX_PLAYER_JS）
                            self.output_player = gr.HTML(value=COMFY_MSS_PLAYER_IDLE)
                            self.shown_player = gr.State(value=None)

                    with gr.Accordion(COMFY_MSS_ADVANCED_ACCORDION, open=False):
                        with gr.Row():
                            self.batch_size = gr.Number(value=1, precision=0, label=COMFY_MSS_BATCH_LABEL)
                            self.overlap_size = gr.Textbox(value="Default", label=COMFY_MSS_OVERLAP_LABEL)
                            self.chunk_size = gr.Textbox(value="Default", label=COMFY_MSS_CHUNK_LABEL)
                        with gr.Row():
                            self.tta_toggle = gr.Checkbox(value=False, label=COMFY_MSS_TTA_LABEL)
                            self.normalize_toggle = gr.Checkbox(value=False, label=COMFY_MSS_NORMALIZE_LABEL)
                            self.standardize_toggle = gr.Checkbox(value=False, label=COMFY_MSS_STANDARDIZE_LABEL)
                        with gr.Row():
                            self.wav_bit_depth = gr.Dropdown(
                                choices=list(MSS_WAV_BIT_DEPTHS), value="FLOAT",
                                label="WAV 位元深度", filterable=False)
                            self.flac_bit_depth = gr.Dropdown(
                                choices=list(MSS_FLAC_BIT_DEPTHS), value="PCM_24",
                                label="FLAC 位元深度", filterable=False)
                            self.mp3_bit_rate = gr.Dropdown(
                                choices=list(MSS_MP3_BIT_RATES), value="320k",
                                label="MP3 位元率", filterable=False)

                with gr.Tab(COMFY_MSS_TAB_HISTORY):
                    self.history_gallery.render()

                self.admin_tab.render(session_ctx)
        return self.container

    def _selection_updates(self, selected: List[str], models: Optional[List[Dict[str, Any]]] = None):
        """
        勾選模型清單改變 → 單模型：伴奏軌下拉（人聲軌固定輸出，只挑伴奏要哪條；
        純人聲模型沒有伴奏軌就整個隐藏）；多模型：集成演算法＋權重滑桿。
        """
        selected = selected or []
        scanned = models if models is not None else list_pymss_models()
        ready = {m["name"]: m for m in scanned}
        stem_updates = gr.update(choices=[], value=None, visible=False)
        if len(selected) == 1:
            info = ready.get(selected[0])
            if info:
                stems = info["stems"]
                cand = non_vocal_stem_indices(stems)
                if cand:
                    best = inst_stem_index(stems)
                    default = stems[best] if best is not None else stems[cand[0]]
                    stem_updates = gr.update(
                        choices=[stems[i] for i in cand], value=default, visible=True)
        ens_update = gr.update(
            value="avg_wave",
            visible=len(selected) >= 2,
        )
        weight_row_update = gr.update(visible=len(selected) >= 2)
        slider_updates = []
        for i, slider in enumerate(self.weight_sliders):
            if i < len(selected):
                slider_updates.append(gr.update(label=COMFY_MSS_WEIGHT_LABEL_TEMPLATE.format(selected[i])))
            else:
                slider_updates.append(gr.update(label=COMFY_MSS_WEIGHT_LABEL_TEMPLATE.format(f"#{i + 1}")))
        extra = len(selected) > N_WEIGHT_SLIDERS
        note_update = gr.update(
            value=COMFY_MSS_WEIGHTS_EXTRA_INFO.format(N_WEIGHT_SLIDERS) if extra else "",
            visible=extra,
        )
        return (stem_updates, ens_update, weight_row_update, note_update, *slider_updates)

    def refresh_choices_update(self, current: Optional[List[str]], category: str = CATEGORY_ALL):
        """單元件刷新輔助方法（保留供外部／既有測試呼叫）。"""
        models = list_pymss_models()
        filtered = _filter_models_by_category(models, category)
        names = [m["name"] for m in filtered]
        keep = [s for s in (current or []) if s in names]
        return gr.update(
            choices=[(_choice_label(m), m["name"]) for m in filtered],
            value=keep,
            info=COMFY_MSS_MODELS_INFO if models else COMFY_MSS_MODELS_NOT_READY,
        )

    def _on_category_change(self, category: Optional[str], selected_state: Optional[List[str]]):
        models = list_pymss_models()
        filtered = _filter_models_by_category(models, category)
        visible_names = [m["name"] for m in filtered]
        selected = list(selected_state or [])
        visible_checked = [m for m in selected if m in visible_names]
        return (
            gr.update(
                choices=[(_choice_label(m), m["name"]) for m in filtered],
                value=visible_checked,
                info=COMFY_MSS_MODELS_INFO if models else COMFY_MSS_MODELS_NOT_READY,
            ),
            _selected_summary_update(selected, visible_names),
        )

    def _on_model_group_change(
        self,
        visible_checked: Optional[List[str]],
        category: Optional[str],
        selected_state: Optional[List[str]],
    ):
        models = list_pymss_models()
        all_names = [m["name"] for m in models]
        filtered = _filter_models_by_category(models, category)
        visible_names = [m["name"] for m in filtered]
        merged = _merge_category_selection(selected_state, visible_checked, visible_names, all_names)
        summary_upd = _selected_summary_update(merged, visible_names)
        return (merged, summary_upd, *self._selection_updates(merged, models=models))

    def _on_refresh_models(self, category: Optional[str], selected_state: Optional[List[str]]):
        models = list_pymss_models()
        all_names = [m["name"] for m in models]
        cat_choices = _category_choices(models)
        valid_cats = [c[1] for c in cat_choices]
        active_cat = category if category in valid_cats else CATEGORY_ALL
        filtered = _filter_models_by_category(models, active_cat)
        visible_names = [m["name"] for m in filtered]
        keep_all = [m for m in (selected_state or []) if m in all_names]
        visible_checked = [m for m in keep_all if m in visible_names]
        cat_upd = gr.update(choices=cat_choices, value=active_cat, visible=len(cat_choices) > 2)
        group_upd = gr.update(
            choices=[(_choice_label(m), m["name"]) for m in filtered],
            value=visible_checked,
            info=COMFY_MSS_MODELS_INFO if models else COMFY_MSS_MODELS_NOT_READY,
        )
        summary_upd = _selected_summary_update(keep_all, visible_names)
        return (cat_upd, group_upd, keep_all, summary_upd, *self._selection_updates(keep_all, models=models))

    def register_events(self, session_ctx: Any, poll_timer: Optional[gr.Timer] = None) -> None:
        weight_outs = list(self.weight_sliders)
        if self.model_category and self.model_group and self.selected_models_state and self.selected_summary:
            self.model_category.input(
                self._on_category_change,
                inputs=[self.model_category, self.selected_models_state],
                outputs=[self.model_group, self.selected_summary],
            )
            self.model_group.input(
                self._on_model_group_change,
                inputs=[self.model_group, self.model_category, self.selected_models_state],
                outputs=[
                    self.selected_models_state,
                    self.selected_summary,
                    self.stem_select,
                    self.ensemble_type,
                    self.weights_row,
                    self.weights_note,
                    *weight_outs,
                ],
            )

        if self.refresh_models_btn and self.model_category and self.model_group and self.selected_models_state and self.selected_summary:
            self.refresh_models_btn.click(
                self._on_refresh_models,
                inputs=[self.model_category, self.selected_models_state],
                outputs=[
                    self.model_category,
                    self.model_group,
                    self.selected_models_state,
                    self.selected_summary,
                    self.stem_select,
                    self.ensemble_type,
                    self.weights_row,
                    self.weights_note,
                    *weight_outs,
                ],
            )

        if self.download_url_btn and self.cancel_url_btn and self.video_url_input and self.url_status:
            for trigger, api_name in (
                (self.download_url_btn.click, "handle_mss_url_download"),
                (self.video_url_input.submit, None),
            ):
                trigger(
                    lambda: (gr.update(visible=False), gr.update(visible=True)),
                    outputs=[self.download_url_btn, self.cancel_url_btn],
                ).then(
                    handle_mss_url_download,
                    inputs=[self.video_url_input, session_ctx.device_id_state],
                    outputs=[self.input_audio, self.url_status],
                    api_name=api_name,
                    concurrency_limit=2,
                    concurrency_id="mss_url_download",
                ).then(
                    lambda: (gr.update(visible=True), gr.update(visible=False)),
                    outputs=[self.download_url_btn, self.cancel_url_btn],
                )

            def handle_cancel_url_download(device_id):
                cancel_device_downloads(device_id, scope="manual")
                return (
                    gr.update(value=_build_url_status_html(COMFY_MSS_MSG_URL_CANCELLED), visible=True),
                    gr.update(visible=True),
                    gr.update(visible=False),
                )

            self.cancel_url_btn.click(
                handle_cancel_url_download,
                inputs=[session_ctx.device_id_state],
                outputs=[self.url_status, self.download_url_btn, self.cancel_url_btn],
                api_name="handle_cancel_mss_url_download",
            )

        def generate_wrapper(audio_file, selected_models, inst_choice, ensemble_type,
                             w1, w2, w3, output_format, sample_rate,
                             wav_bd, flac_bd, mp3_br, batch_size, overlap_size, chunk_size,
                             tta, normalize, standardize, session_task, device_id, video_url=""):
            selected_models = [str(m) for m in selected_models] if isinstance(selected_models, list) else []
            weights = [w1, w2, w3]
            output_opts = {
                "format": output_format,
                "sample_rate": sample_rate,
                "wav_bit_depth": wav_bd,
                "flac_bit_depth": flac_bd,
                "mp3_bit_rate": mp3_br,
            }
            def _blank(v):
                v = str(v or "").strip()
                return "" if not v or v.lower() == "default" else v
            params = {
                "batch_size": int(batch_size or 1),
                "overlap_size": _blank(overlap_size) or "Default",
                "chunk_size": _blank(chunk_size) or "Default",
                "normalize": bool(normalize),
                "enable_tta": bool(tta),
                "standardize": bool(standardize),
            }
            for progress_html, player_html, shown_id, task_id, dev_id in handle_mss_generate(
                audio_file=audio_file,
                selected_models=selected_models,
                inst_choice=inst_choice,
                ensemble_type=ensemble_type,
                weights=weights,
                output_opts=output_opts,
                params=params,
                device_id=device_id,
                current_session_task=session_task,
                video_url=video_url,
            ):
                yield progress_html, player_html, shown_id, task_id, dev_id

        if self.generate_btn:
            self.generate_btn.click(
                lambda: (gr.update(visible=False), gr.update(visible=True)),
                outputs=[self.generate_btn, self.stop_btn],
            ).then(
                generate_wrapper,
                inputs=[
                    self.input_audio,
                    self.selected_models_state,
                    self.stem_select,
                    self.ensemble_type,
                    self.weight_sliders[0],
                    self.weight_sliders[1],
                    self.weight_sliders[2],
                    self.output_format,
                    self.sample_rate,
                    self.wav_bit_depth,
                    self.flac_bit_depth,
                    self.mp3_bit_rate,
                    self.batch_size,
                    self.overlap_size,
                    self.chunk_size,
                    self.tta_toggle,
                    self.normalize_toggle,
                    self.standardize_toggle,
                    session_ctx.session_task_state,
                    session_ctx.device_id_state,
                    self.video_url_input,
                ],
                outputs=[
                    self.status,
                    self.output_player,
                    self.shown_player,
                    session_ctx.session_task_state,
                    session_ctx.device_id_state,
                ],
                api_name="handle_mss_generate",
                concurrency_limit=None,
            ).then(
                lambda: (gr.update(visible=True), gr.update(visible=False)),
                outputs=[self.generate_btn, self.stop_btn],
            )

        def handle_stop(device_id):
            cancel_device_downloads(device_id, scope="generate")
            task_manager.interrupt_device_tasks(device_id, module=Task.MODULE_COMFY_MSS)
            return (
                build_progress_html(COMFY_MSS_MSG_STOPPED),
                gr.update(visible=True),
                gr.update(visible=False),
            )

        if self.stop_btn:
            self.stop_btn.click(
                handle_stop,
                inputs=[session_ctx.device_id_state],
                outputs=[self.status, self.generate_btn, self.stop_btn],
                api_name="handle_stop_mss",
            )

        def poll_progress(device_id, session_task_id, shown_id):
            # 六個輸出：進度、播放器 HTML、已顯示任務 id、生成鈕、停止鈕、歷史下拉
            idle = (gr.update(), gr.update(), gr.update(), gr.update(), gr.update(), gr.update())
            if not device_id or has_active_device_download(device_id, scope="generate"):
                return idle
            task = task_manager.get_active_task_for_device(device_id, module=Task.MODULE_COMFY_MSS)
            if not task:
                task = task_manager.get_task(session_task_id, device_id=device_id, module=Task.MODULE_COMFY_MSS)
            if not task:
                return idle

            if task.status == "completed":
                history_choices = get_history_dropdown_choices(device_id, module=Task.MODULE_COMFY_MSS)
                # 只在播放器還沒顯示這支任務的雙軌結果時重建（滑桿／播放進度不會被刷掉）
                if shown_id != task.task_id:
                    player_update, new_shown = build_mss_player_html(task), task.task_id
                else:
                    player_update, new_shown = gr.update(), shown_id
                return (
                    build_progress_html(task),
                    player_update,
                    new_shown,
                    gr.update(visible=True),
                    gr.update(visible=False),
                    gr.update(choices=history_choices),
                )
            elif task.status in ("running", "queued"):
                return (
                    build_progress_html(task),
                    COMFY_MSS_PLAYER_WAITING,
                    None,
                    gr.update(visible=False),
                    gr.update(visible=True),
                    gr.update(),
                )
            elif task.status in ("failed", "interrupted"):
                return (
                    build_progress_html(task),
                    gr.update(),
                    gr.update(),
                    gr.update(visible=True),
                    gr.update(visible=False),
                    gr.update(),
                )
            return idle

        if poll_timer:
            poll_timer.tick(
                poll_progress,
                inputs=[session_ctx.device_id_state, session_ctx.session_task_state, self.shown_player],
                outputs=[
                    self.status,
                    self.output_player,
                    self.shown_player,
                    self.generate_btn,
                    self.stop_btn,
                    self.history_gallery.dropdown,
                ],
            )

        # 管理分頁的重新掃描按鈕也順帶刷新生成頁的模型清單
        if self.admin_tab.scan_btn and self.model_category and self.model_group and self.selected_models_state and self.selected_summary:
            self.admin_tab.scan_btn.click(
                self._on_refresh_models,
                inputs=[self.model_category, self.selected_models_state],
                outputs=[
                    self.model_category,
                    self.model_group,
                    self.selected_models_state,
                    self.selected_summary,
                    self.stem_select,
                    self.ensemble_type,
                    self.weights_row,
                    self.weights_note,
                    *weight_outs,
                ],
            )

        self.history_gallery.register_events(session_ctx.device_id_state)
        self.admin_tab.register_events(session_ctx)
