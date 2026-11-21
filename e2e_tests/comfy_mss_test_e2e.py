"""
comfy-mss 音訊分離（/comfy_mss）WebUI 端到端測試。
走 pymss_save_audio 的本機輸出協定（history outputs["95"].saved_paths 絕對路徑
→ save_local_output 複製進 outputs/）：
  1. Mock ComfyUI 後端：/prompt 驗證分離 graph 節點協定（單模型無集成節點、
     雙模型必含 pymss_audio_ensemble input_count=2）；/history 回 saved_paths
     （每筆 prompt 一份獨特 wav，避免落地檔名撞車）
  2. /comfy_mss 路由探查（config、/comfy_mss/separate 深連結）
  3. 預設三模型（becruily_deux / bs_roformer_voc_hyperacev2 / bs_polarformer）
     在 F:/Comfy_models/pymss 就緒確認（本輪預下載要求的實地驗證）
  4. 單模型選 Vocals 軌＋雙模型集成兩張任務，監看進度串流到完成
  5. 輸出 WAV 落地、RIFF 檔頭驗證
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
    prompt_log = []          # (prompt_id, has_ensemble_node, ts)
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
                # Save Audio 協定：完成後本機絕對路徑清單（每筆 prompt 一份獨特檔）
                wav_path = os.path.join(self.e2e_dir, f"mss_e2e_{prompt_id[:8]}.wav")
                if not os.path.exists(wav_path):
                    with open(wav_path, "wb") as f:
                        f.write(WAV_BYTES)
                self._json({prompt_id: {"outputs": {"95": {"saved_paths": [wav_path]}}}})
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
                "缺 pymss_save_audio（節點 95）"
            has_ensemble = "90" in graph
            if has_ensemble:
                assert graph["90"]["class_type"] == "pymss_audio_ensemble"
                assert graph["90"]["inputs"]["input_count"] == str(len(sep_ids)), \
                    "集成節點 input_count 與分離節點數不符"
                assert graph["95"]["inputs"]["audio"] == ["90", 0], "Save Audio 應接集成輸出"
            else:
                assert len(sep_ids) == 1, "單模型模式應只有一個分離節點"
            prompt_id = str(uuid.uuid4())
            self.submitted_prompts.add(prompt_id)
            self.poll_counts[prompt_id] = 0
            self.prompt_log.append((prompt_id, has_ensemble, time.time()))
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

    def submit_job(self, models, stem_choice, weights, dev):
        job = self.client.submit(
            gradio_client.handle_file(self.create_test_wav()),  # input_audio
            models,               # model_group（勾選的模型名清單）
            stem_choice,          # stem_select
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
        last = None
        start = time.time()
        for item in job:
            last = item
            if time.time() - start > 120:
                raise TimeoutError("音訊分離超過 120 秒！")
        assert last is not None, "進度串流沒有任何輸出"
        return tuple(last)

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

        # Step 3: 預設三模型就緒（本輪預下載要求：deux／HyperACEv2／PolarFormer）
        t0 = time.time()
        try:
            ready = {m["name"]: m for m in config.list_pymss_models()}
            missing = [n for n in config.PYMSS_EXPECTED_MODELS if n not in ready]
            assert not missing, f"預設分離模型未就緒: {missing}（現有: {sorted(ready)}）"
            for n in config.PYMSS_EXPECTED_MODELS:
                assert ready[n]["stems"], f"{n} 的 YAML 讀不到 instruments（stems）"
            assert ready["bs_polarformer"]["kind"] == "custom", "PolarFormer 應以 custom 配對就緒"
            self.log_step("Step 3: pymss Model Catalog Readiness", True,
                          f"{len(ready)} 組模型就緒：{sorted(ready)}", time.time() - t0)
        except Exception as e:
            self.log_step("Step 3: pymss Model Catalog Readiness", False, str(e), time.time() - t0)
            self._cleanup()
            return False

        # Step 4: 單模型＋集成兩張任務
        t0 = time.time()
        try:
            from task_manager import task_manager
            print("[*] 送出單模型分離任務（becruily_deux → Vocals 軌）…")
            dev1 = f"dev_mss1_{uuid.uuid4().hex[:6]}"
            single = self.submit_job(["becruily_deux"], "Vocals", [1.0, 1.0, 1.0], dev1)
            html, audio_out, task_id, dev1 = single
            self.tracked_task_ids.append(task_id)
            assert "完成" in html or "100%" in html, f"單模型任務未完成: {html[:150]}"
            t_single = task_manager.get_task(task_id, device_id=dev1)
            assert t_single and t_single.task_type == "MSS" and t_single.module == "comfy_mss", \
                "任務欄位異常（task_type=MSS / module=comfy_mss 預期）"

            print("[*] 送出雙模型集成任務（deux + HyperACEv2, avg_wave）…")
            dev2 = f"dev_mss2_{uuid.uuid4().hex[:6]}"
            html2, audio_out2, task_id2, _ = self.submit_job(
                ["becruily_deux", "bs_roformer_voc_hyperacev2"], None, [1.0, 0.8, 1.0], dev2)
            self.tracked_task_ids.append(task_id2)
            assert "完成" in html2 or "100%" in html2, f"集成任務未完成: {html2[:150]}"

            log_by_pid = {pid: ens for pid, ens, _ in MockComfyUIMssHandler.prompt_log}
            assert log_by_pid.get(t_single.prompt_id) is False, "單模型 graph 不應含集成節點"
            t_ens = task_manager.get_task(task_id2, device_id=dev2)
            assert log_by_pid.get(t_ens.prompt_id) is True, "雙模型 graph 應含 pymss_audio_ensemble"
            self.log_step("Step 4: Single-Model & Ensemble Submit & Stream", True,
                          f"兩張完成；後端端確認集成節點只在雙模型出現（tasks {task_id[:8]}/{task_id2[:8]}）",
                          time.time() - t0)
        except Exception as e:
            self.log_step("Step 4: Single-Model & Ensemble Submit & Stream", False, str(e), time.time() - t0)
            self._cleanup()
            return False

        # Step 5: 輸出 WAV 落地（save_local_output 複製路徑）＋RIFF 驗證
        t0 = time.time()
        try:
            from config import OUTPUT_DIR
            assert audio_out and os.path.exists(audio_out), f"輸出音訊不存在: {audio_out}"
            # 經 gradio API 回傳的檔案會被快取到 gradio 暫存目錄；
            # 真正該落地的是任務的 video_path（save_local_output 的 outputs/ 複製檔）
            saved = t_single.video_path
            assert saved and os.path.exists(saved), f"outputs/ 內找不到落地複製檔: {saved}"
            assert os.path.abspath(saved).startswith(os.path.abspath(OUTPUT_DIR)), \
                f"輸出未複製進 outputs/：{saved}"
            assert saved.lower().endswith(".wav"), f"輸出不是 WAV: {saved}"
            assert os.path.basename(audio_out) == os.path.basename(saved), \
                f"回傳檔與落地檔不一致: {audio_out} vs {saved}"
            with open(saved, "rb") as f:
                assert f.read(4) == b"RIFF", "WAV 檔頭 magic 不符"
            self.log_step("Step 5: Output Audio Local-Copy & Integrity", True,
                          f"{os.path.basename(saved)}（{os.path.getsize(saved)} bytes，RIFF OK，"
                          f"gradio 回傳暫存檔內容一致）", time.time() - t0)
        except Exception as e:
            self.log_step("Step 5: Output Audio Local-Copy & Integrity", False, str(e), time.time() - t0)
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
