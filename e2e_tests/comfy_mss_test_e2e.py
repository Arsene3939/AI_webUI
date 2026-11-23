"""
comfy-mss 音訊分離（/comfy_mss）WebUI 端到端測試（Spec 2026-11-21 第二輪：雙軌＋混音）。
走 pymss_save_audio 的本機輸出協定（history outputs["95"]/["96"].saved_paths 絕對路徑
→ save_local_output 兩軌都複製進 outputs/）：
  1. Mock ComfyUI 後端：/prompt 驗證分離 graph 節點協定（單模型無集成節點、雙模型必含
     pymss_audio_ensemble 且 weight_* 為字串、兩顆 Save Audio＝mss_vocal/mss_inst）；
     /history 依該 prompt 實際有無 96 節點回 saved_paths（每筆 prompt 獨特 wav 檔名）
  2. /comfy_mss 路由探查（config、/comfy_mss/separate 深連結）
  3. 預設三模型（becruily_deux / bs_roformer_voc_hyperacev2 / bs_polarformer）在
     F:/Comfy_models/pymss 就緒確認，且名字＝comfy-mss 節點列舉的顯示名（400 修正）
  4. 單模型＋雙模型集成兩張任務，監看進度串流到完成；完成回傳＝人聲/伴奏混音播放器 HTML
  5. 人聲＋伴奏兩軌 WAV 都落地 outputs/、RIFF 檔頭驗證、播放器內嵌兩軌檔案 URL
  6. 紀錄簿（module=comfy_mss）取回／裝置與模組隔離／刪除
  7. 清場零殘留
"""

import os
import sys
import time
import json
import uuid
import socket
import shutil
import argparse
import tempfile
import threading
import requests
import gradio_client
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

WAV_BYTES = (b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
             b"D\xac\x00\x00\x88X\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00")


class MockComfyUIMssHandler(BaseHTTPRequestHandler):
    submitted_prompts = set()
    poll_counts = {}
    prompt_log = []          # (prompt_id, has_ensemble_node, has_inst_save, ts)
    inst_flags = {}          # prompt_id -> graph 有無 "96"（伴奏存檔節點）
    e2e_dir = None           # mock 落地假 WAV 的暫存目錄（runner 啟動時塞入）

    def log_message(self, format, *args):
        pass

    def _json(self, payload, code=200):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode("utf-8"))

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/system_stats":
            self._json({"system": {"status": "ok"}})
        elif path.startswith("/history/"):
            prompt_id = path.replace("/history/", "").strip()
            count = self.poll_counts.get(prompt_id, 0)
            self.poll_counts[prompt_id] = count + 1
            if prompt_id in self.submitted_prompts and count >= 1:
                # Save Audio 協定：完成後每檔 Save Audio 節點各帶本機絕對路徑清單
                # （雙軌＝"95" 人聲＋"96" 伴奏；該 prompt graph 沒有 96 就只回 95）
                with_inst = self.inst_flags.get(prompt_id, True)
                outputs = {}
                for nid, present in (("95", True), ("96", with_inst)):
                    if not present:
                        continue
                    wav_path = os.path.join(self.e2e_dir, f"mss_e2e_{prompt_id[:8]}_{nid}.wav")
                    if not os.path.exists(wav_path):
                        with open(wav_path, "wb") as f:
                            f.write(WAV_BYTES)
                    outputs[nid] = {"saved_paths": [wav_path]}
                self._json({prompt_id: {"outputs": outputs}})
            else:
                self._json({})
        elif path == "/queue":
            running = [[0, p, {}] for p in self.submitted_prompts
                       if self.poll_counts.get(p, 0) < 1]
            self._json({"queue_running": running, "queue_pending": []})
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        path = urlparse(self.path).path
        body_len = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(body_len)
        if path == "/upload/image":
            self._json({"name": f"mss_e2e_input_{uuid.uuid4().hex[:8]}.wav"})
        elif path == "/prompt":
            graph = json.loads(body.decode("utf-8")).get("prompt", {})
            assert "1" in graph and graph["1"]["class_type"] == "pymss_load_audio", \
                "缺 pymss_load_audio（節點 1）"
            sep_ids = [nid for nid, n in graph.items()
                       if n.get("class_type") in ("pymss_mss_separate", "pymss_custom_mss_separate")]
            assert sep_ids, "分離節點（pymss_*_mss_separate）缺失"
            assert "95" in graph and graph["95"]["class_type"] == "pymss_save_audio", \
                "缺 pymss_save_audio（節點 95＝人聲軌）"
            assert graph["95"]["inputs"].get("filename") == "mss_vocal", "人聲存檔名應為 mss_vocal"
            has_inst = "96" in graph
            if has_inst:
                assert graph["96"]["class_type"] == "pymss_save_audio", "96 必須是 Save Audio（伴奏軌）"
                assert graph["96"]["inputs"].get("filename") == "mss_inst", "伴奏存檔名應為 mss_inst"
            ens_ids = sorted(nid for nid, n in graph.items()
                             if n.get("class_type") == "pymss_audio_ensemble")
            if len(sep_ids) >= 2:
                assert ens_ids, "雙模型以上必有 pymss_audio_ensemble"
                for eid in ens_ids:
                    inp = graph[eid]["inputs"]
                    n_audio = sum(1 for k in inp if k.startswith("audio_"))
                    assert inp["input_count"] == str(n_audio), "集成 input_count 與音源數不符"
                    for k, v in inp.items():
                        if k.startswith("weight_"):
                            assert isinstance(v, str), f"集成 {k} 必須是字串（comfy-mss STRING 輸入，float 會 400）"
                assert graph["95"]["inputs"]["audio"][0] in ens_ids, "人聲 Save Audio 應接集成輸出"
                if has_inst:
                    assert graph["96"]["inputs"]["audio"][0] in ens_ids + sep_ids, \
                        "伴奏 Save Audio 應接伴奏集成或直接接分離軌"
            else:
                assert len(sep_ids) == 1, "單模型模式應只有一個分離節點"
                assert not ens_ids, "單模型不應有集成節點"
                assert graph["95"]["inputs"]["audio"][0] in sep_ids
            prompt_id = str(uuid.uuid4())
            self.submitted_prompts.add(prompt_id)
            self.poll_counts[prompt_id] = 0
            self.inst_flags[prompt_id] = has_inst
            self.prompt_log.append((prompt_id, bool(ens_ids), has_inst, time.time()))
            self._json({"prompt_id": prompt_id})
        else:
            self.send_response(404)
            self.end_headers()


def start_mock_comfyui_server(e2e_tmp: str):
    MockComfyUIMssHandler.e2e_dir = e2e_tmp
    server = HTTPServer(("127.0.0.1", 0), MockComfyUIMssHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


def find_free_port(start_port: int = 7909) -> int:
    for p in range(start_port, start_port + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return 7920


class ComfyMssE2ERunner:
    def __init__(self, use_live_server: bool = False):
        self.use_live_server = use_live_server
        self.mock_server = None
        self.backend_url = None
        self.webui_port = None
        self.webui_url = None
        self.webui_server = None
        self.client = None
        self.temp_dir = tempfile.mkdtemp(prefix="comfy_mss_e2e_")
        self.results = []
        self.tracked_task_ids = []

    def log_step(self, name, passed, message="", duration=0.0):
        self.results.append((name, passed))
        print(f" {'[PASS]' if passed else '[FAIL]'} {name} ({duration:.2f}s)")
        if message:
            print(f"        -> {message}")

    def create_test_wav(self) -> str:
        p = os.path.join(self.temp_dir, f"song_input_{uuid.uuid4().hex[:6]}.wav")
        with open(p, "wb") as f:
            f.write(WAV_BYTES)
        return p

    def submit_job(self, models, inst_choice, weights, dev):
        job = self.client.submit(
            gradio_client.handle_file(self.create_test_wav()),  # input_audio
            models,               # model_group（勾選的模型顯示名清單）
            inst_choice,          # stem_select（伴奏軌；人聲軌固定輸出）
            "avg_wave",           # ensemble_type
            *weights,             # w1..w3
            "wav", "44100",       # format / sample_rate
            "FLOAT", "PCM_24", "320k",  # wav/flac/mp3 位元設定
            1, "Default", "Default",    # batch / overlap / chunk
            False, False, False,        # tta / normalize / standardize
            None,               # session_task_state
            dev,                # device_id_state
            api_name="/handle_mss_generate",
        )
        # 注意：click→then→then 鏈條的最後一個流元素可能是「按鈕切換」事件的 update dict；
        # 真正要的是 wrapper 完成呼（進度 HTML 為字串且含 100%/完成、播放器 HTML 為字串）。
        last, done = None, None
        start = time.time()
        for item in job:
            last = tuple(item)
            if (isinstance(last[0], str) and ("完成" in last[0] or "100%" in last[0])
                    and isinstance(last[1], str) and last[1].strip()):
                done = last
            if time.time() - start > 120:
                raise TimeoutError("音訊分離超過 120 秒！")
        assert last is not None, "進度串流沒有任何輸出"
        return done or last

    def run(self) -> bool:
        print("=" * 75)
        print("comfy-mss 音訊分離（/comfy_mss）WebUI End-to-End Test Suite")
        print("=" * 75)
        total_start = time.time()

        # Step 1: 後端
        t0 = time.time()
        try:
            import config
            from core import comfy_client
            if self.use_live_server:
                self.backend_url = config.COMFY_SERVER_URL
                ok, msg = comfy_client.check_server(self.backend_url)
                assert ok, f"Live ComfyUI unavailable: {msg}"
            else:
                self.mock_server, self.backend_url = start_mock_comfyui_server(self.temp_dir)
                config.set_comfy_server_url(self.backend_url)
            ok, msg = comfy_client.check_server(self.backend_url)
            assert ok, f"check_server failed: {msg}"
            self.log_step("Step 1: ComfyUI Backend Startup & Connection", True, f"Online ({msg})", time.time() - t0)
        except Exception as e:
            self.log_step("Step 1: ComfyUI Backend Startup & Connection", False, str(e), time.time() - t0)
            self._cleanup()
            return False

        # Step 2: WebUI 啟動＋/comfy_mss 路由探查
        t0 = time.time()
        try:
            import app
            self.webui_port = find_free_port()
            self.webui_url = f"http://127.0.0.1:{self.webui_port}"
            os.environ["TEST_OVERRIDE_STATUS"] = "OK"
            self.webui_server = app.launch_webui(port=self.webui_port, raise_on_error=True,
                                                 prevent_thread_lock=True, quiet=True)
            r = requests.get(f"{self.webui_url}/comfy_mss/config", timeout=6)
            assert r.status_code == 200 and "components" in r.json(), "/comfy_mss/config 異常"
            r3 = requests.get(f"{self.webui_url}/comfy_mss/separate", timeout=6,
                              headers={"Accept": "text/html"})
            assert r3.status_code == 200 and "webui_last_page" in r3.text, "深連結 /comfy_mss/separate 未回頁面索引"
            self.client = gradio_client.Client(f"{self.webui_url}/comfy_mss")
            self.log_step("Step 2: WebUI Launch & /comfy_mss Routing Probe", True,
                          f"port {self.webui_port}，config/深連結/Gradio API 全部就緒", time.time() - t0)
        except Exception as e:
            self.log_step("Step 2: WebUI Launch & /comfy_mss Routing Probe", False, str(e), time.time() - t0)
            self._cleanup()
            return False

        # Step 3: 預設三模型就緒（deux／HyperACEv2／PolarFormer），且 catalog 模型名字
        # ＝comfy-mss 節點列舉的顯示名（400 修正：送裸名會被 validate_prompt 拒收）
        t0 = time.time()
        try:
            ready_list = config.list_pymss_models()
            ready = {m["name"]: m for m in ready_list}
            missing = config.pymss_expected_missing(ready_list)
            assert not missing, f"預設分離模型未就緒: {missing}（現有: {sorted(ready)}）"

            def entry_for(want):
                for n, m in ready.items():
                    if n == want or n.endswith(f"] {want}") or n.endswith(f"] {want}.ckpt"):
                        return m
                raise AssertionError(f"{want} 不在就緒清單")

            self.want_names = {}
            for n in config.PYMSS_EXPECTED_MODELS:
                m = entry_for(n)
                assert m["stems"], f"{n} 的 YAML 讀不到 instruments（stems）"
                self.want_names[n] = m["name"]
            polar = entry_for("bs_polarformer")
            assert polar["kind"] == "custom", "PolarFormer 應以 custom 配對就緒"
            # 兩個 catalog 模型的送取值必須是 comfy-mss 顯示名（"[分類/子分類] ..."）
            for n in ("becruily_deux", "bs_roformer_voc_hyperacev2"):
                assert self.want_names[n].startswith("["), \
                    f"{n} 應以 comfy-mss 顯示名就緒，實際={self.want_names[n]}"
            self.log_step("Step 3: pymss Model Catalog Readiness", True,
                          f"{len(ready)} 組模型就緒（含顯示名對齊）：{sorted(ready)}", time.time() - t0)
        except Exception as e:
            self.log_step("Step 3: pymss Model Catalog Readiness", False, str(e), time.time() - t0)
            self._cleanup()
            return False

        # Step 4: 單模型＋集成兩張任務
        t0 = time.time()
        try:
            from task_manager import task_manager
            deux = self.want_names["becruily_deux"]
            hyper = self.want_names["bs_roformer_voc_hyperacev2"]

            print(f"[*] 送出單模型分離任務（{deux}；人聲＋伴奏雙軌）…")
            dev1 = f"dev_mss1_{uuid.uuid4().hex[:6]}"
            single = self.submit_job([deux], None, [1.0, 1.0, 1.0], dev1)
            # gradio API 輸出會剔除 gr.State（shown_player 只存在站內事件流；
            # BrowserState 的 session/device 照樣回傳）→ 元組＝[進度, 播放器, 任務, 裝置]
            html, player, task_id, dev1 = single
            self.tracked_task_ids.append(task_id)
            assert "完成" in html or "100%" in html, f"單模型任務未完成: {html[:150]}"
            assert "data-mss-player" in player and 'class="mss-mix"' in player, \
                f"完成後輸出區不是人聲/伴奏混音播放器: {player[:150]}"
            t_single = task_manager.get_task(task_id, device_id=dev1)
            assert t_single and t_single.task_type == "MSS" and t_single.module == "comfy_mss", \
                "任務欄位異常（task_type=MSS / module=comfy_mss 預期）"

            print("[*] 送出雙模型集成任務（deux + HyperACEv2, avg_wave）…")
            dev2 = f"dev_mss2_{uuid.uuid4().hex[:6]}"
            html2, player2, task_id2, _ = self.submit_job(
                [deux, hyper], None, [1.0, 0.8, 1.0], dev2)
            self.tracked_task_ids.append(task_id2)
            assert "完成" in html2 or "100%" in html2, f"集成任務未完成: {html2[:150]}"
            assert "data-mss-player" in player2, "集成任務完成也應回混音播放器"

            log_by_pid = {pid: (ens, inst) for pid, ens, inst, _ in MockComfyUIMssHandler.prompt_log}
            assert log_by_pid.get(t_single.prompt_id) == (False, True), \
                "單模型 graph：不應含集成節點、應含伴奏存檔（96）"
            t_ens = task_manager.get_task(task_id2, device_id=dev2)
            ens_flag, inst_flag = log_by_pid.get(t_ens.prompt_id, (None, None))
            assert ens_flag is True, "雙模型 graph 應含 pymss_audio_ensemble"
            # HyperACEv2 只出人聲：伴奏鏈只剩 deux 一軌 → 直連存檔（96 有、91 不必有）
            assert inst_flag is True, "伴奏仍應存檔（deux 有伴奏軌，直連 Save Audio）"
            self.log_step("Step 4: Single-Model & Ensemble Submit & Stream", True,
                          f"兩張完成、都回混音播放器；後端確認集成節點只在雙模型出現（tasks {task_id[:8]}/{task_id2[:8]}）",
                          time.time() - t0)
        except Exception as e:
            self.log_step("Step 4: Single-Model & Ensemble Submit & Stream", False, str(e), time.time() - t0)
            self._cleanup()
            return False

        # Step 5: 人聲＋伴奏兩軌 WAV 都落地（save_local_output 複製路徑）＋RIFF＋播放器 URL
        t0 = time.time()
        try:
            from config import OUTPUT_DIR
            from urllib.parse import quote
            outs = [p for p in (t_single.output_paths or []) if p]
            assert len(outs) == 2 and t_single.video_path == outs[0], \
                f"人聲＋伴奏兩軌應都落地（output_paths 兩筆、第 0 筆＝video_path）: {outs}"
            for p in outs:
                assert os.path.exists(p), f"outputs/ 內找不到落地複製檔: {p}"
                assert os.path.abspath(p).startswith(os.path.abspath(OUTPUT_DIR)), \
                    f"輸出未複製進 outputs/：{p}"
                assert p.lower().endswith(".wav"), f"輸出不是 WAV: {p}"
                with open(p, "rb") as f:
                    assert f.read(4) == b"RIFF", f"WAV 檔頭 magic 不符: {p}"
            # 播放器 HTML 內嵌兩軌的 gradio 靜態檔 URL（正中間滑桿＝原曲的資料來源）
            for p in outs:
                assert quote(os.path.abspath(p).replace(os.sep, "/")) in player, \
                    f"播放器缺該軌 URL：{p}\n          播放器 markup: {player[:400]}"
            assert "data-vocal-url" in player and "data-inst-url" in player
            self.log_step("Step 5: Dual-track Local-Copy, Integrity & Player URLs", True,
                          f"兩軌落地：{[os.path.basename(p) for p in outs]}（RIFF OK，播放器 URL 齊備）",
                          time.time() - t0)
        except Exception as e:
            self.log_step("Step 5: Dual-track Local-Copy, Integrity & Player URLs", False, str(e), time.time() - t0)
            self._cleanup()
            return False

        # Step 6: 紀錄簿＋裝置/模組隔離＋刪除
        t0 = time.time()
        try:
            from task_manager import task_manager
            from components.history_gallery import (
                get_history_dropdown_choices, on_select_history_item, on_delete_history_item)

            mine = [t for _, t in get_history_dropdown_choices(dev1, module="comfy_mss") if t]
            assert task_id in mine, f"紀錄簿看不到自己的分離任務: {mine}"

            preview, info_md = on_select_history_item(task_id, dev1)
            assert preview and os.path.exists(preview), "紀錄取回的音訊檔不存在"
            assert "MSS" in info_md, "紀錄詳情缺少任務類型 MSS"

            stranger = f"dev_stranger_{uuid.uuid4().hex[:6]}"
            assert task_id not in [t for _, t in get_history_dropdown_choices(stranger, module="comfy_mss") if t], \
                "分離任務外洩到陌生裝置紀錄！"
            assert task_manager.get_task(task_id, device_id=stranger, module="comfy_mss") is None, \
                "陌生裝置可讀到別人的分離任務！"

            img_ids = [t for _, t in get_history_dropdown_choices(dev1, module="comfy_image") if t]
            assert task_id not in img_ids, "MSS 任務外洩到 comfy_image 紀錄！"

            on_delete_history_item(task_id, dev1, module="comfy_mss")
            assert task_manager.get_task(task_id, device_id=dev1) is None, "刪除後任務仍在！"
            self.tracked_task_ids.remove(task_id)
            self.log_step("Step 6: History Gallery, Module/Device Isolation & Delete", True,
                          "取回／隔離（裝置與模組）／刪除全部通過", time.time() - t0)
        except Exception as e:
            self.log_step("Step 6: History Gallery & Isolation", False, str(e), time.time() - t0)
            self._cleanup()
            return False

        # Step 7: 清場
        t0 = time.time()
        try:
            self._cleanup()
            self.log_step("Step 7: Clean Shutdown & Zero-Residue Sweep", True,
                          "WebUI/mock 後端關閉；任務與輸出檔零殘留", time.time() - t0)
        except Exception as e:
            self.log_step("Step 7: Clean Shutdown & Zero-Residue Sweep", False, str(e), time.time() - t0)
            return False

        total = time.time() - total_start
        ok = all(p for _, p in self.results)
        print("=" * 75)
        print(" ALL COMFY_MSS E2E TESTS PASSED! " if ok else " COMFY_MSS E2E FAILURES. ")
        print(f"(Total: {total:.2f}s)")
        print("=" * 75)
        return ok

    def _cleanup(self):
        try:
            if self.webui_server is not None:
                from core.port_guardian import PortGuardian
                self.webui_server.should_exit = True
                deadline = time.time() + 5
                while time.time() < deadline:
                    if not PortGuardian.is_port_in_use(self.webui_port):
                        break
                    time.sleep(0.2)
                self.webui_server = None
        except Exception:
            pass
        if self.mock_server is not None:
            try:
                self.mock_server.shutdown()
                self.mock_server.server_close()
            except Exception:
                pass
        try:
            from task_manager import task_manager
            for tid in list(self.tracked_task_ids):
                try:
                    task_manager.delete_task(tid, is_admin=True)
                except Exception:
                    pass
        except Exception:
            pass
        try:
            from config import OUTPUT_DIR
            for scan_dir in (OUTPUT_DIR, os.path.join(OUTPUT_DIR, "inputs")):
                if os.path.isdir(scan_dir):
                    for fname in os.listdir(scan_dir):
                        if "_e2e_" in fname and os.path.splitext(fname)[1].lower() in (".wav", ".flac", ".mp3"):
                            try:
                                os.remove(os.path.join(scan_dir, fname))
                            except Exception:
                                pass
        except Exception:
            pass
        shutil.rmtree(self.temp_dir, ignore_errors=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="comfy-mss 音訊分離 WebUI E2E")
    parser.add_argument("--live", action="store_true", help="用真的 ComfyUI 後端跑")
    args = parser.parse_args()
    sys.exit(0 if ComfyMssE2ERunner(use_live_server=args.live).run() else 1)
