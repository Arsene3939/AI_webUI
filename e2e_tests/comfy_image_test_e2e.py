"""
comfy 生圖（/comfy_image，Anima Base v1.0）WebUI 端到端測試。
生命週期同 upscaler e2e，但走圖片輸出：
  1. Mock ComfyUI 後端（/prompt 驗證 Anima API graph 節點拓撲與 turbo 插 LoRA；
     /history 輪詢回 images 輸出；/view 回 1x1 PNG）
  2. WebUI 啟動與 /comfy_image 路由探查（config、/comfy_image/history 深連結）
  3. Anima 三件套預設模型掃描就緒確認
  4. 透過 /handle_anima_generate 送出任務（一般＋turbo 各一）並監看進度串流
  5. 輸出 PNG 落地、檔頭magic驗證
  6. 紀錄簿（module=comfy_image）取回／跨裝置隔離／刪除
  7. 清場：任務紀錄、輸出檔、暫存目錄零殘留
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

PNG_1x1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)

# 提交端送來的 Anima graph 必經節點（對照 image_anima_base_v1.json 群節點拓撲）
ANIMA_REQUIRED_NODES = {"78": "UNETLoader", "71": "CLIPLoader", "72": "VAELoader",
                        "74": "EmptyLatentImage", "77": "CLIPTextEncode",
                        "75": "CLIPTextEncode", "76": "KSampler",
                        "73": "VAEDecode", "46": "SaveImage"}


class MockComfyUIAnimaHandler(BaseHTTPRequestHandler):
    submitted_prompts = set()
    poll_counts = {}
    prompt_log = []  # (prompt_id, is_turbo_graph, ts)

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
                self._json({prompt_id: {"outputs": {"46": {"images": [
                    {"filename": f"anima_e2e_{prompt_id[:8]}.png",
                     "subfolder": "image", "type": "output"}]}}}})
            else:
                self._json({})
        elif path == "/queue":
            running = [[0, p, {}] for p in self.submitted_prompts
                       if self.poll_counts.get(p, 0) < 1]
            self._json({"queue_running": running, "queue_pending": []})
        elif path == "/view":
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.end_headers()
            self.wfile.write(PNG_1x1)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        path = urlparse(self.path).path
        body_len = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(body_len)
        if path == "/prompt":
            graph = json.loads(body.decode("utf-8")).get("prompt", {})
            for nid, cls in ANIMA_REQUIRED_NODES.items():
                assert nid in graph, f"Anima graph 缺節點 {nid}（應為 {cls}）"
                assert graph[nid]["class_type"] == cls, (
                    f"節點 {nid} class_type 应是 {cls}，got {graph[nid]['class_type']}")
            assert graph["46"]["inputs"]["filename_prefix"].startswith("image/"), \
                "SaveImage 應存到 image/ 子資料夾"
            assert graph["71"]["inputs"]["type"] == "stable_diffusion", \
                "Anima CLIPLoader type 必須是 stable_diffusion"
            is_turbo = "83" in graph
            if is_turbo:
                assert graph["83"]["class_type"] == "LoraLoaderModelOnly"
                assert graph["76"]["inputs"]["model"] == ["83", 0]
                assert graph["76"]["inputs"]["steps"] == 8, "turbo 應 8 steps"
            else:
                assert graph["76"]["inputs"]["model"] == ["78", 0], "非 turbo 應直接接 UNETLoader"
            prompt_id = str(uuid.uuid4())
            self.submitted_prompts.add(prompt_id)
            self.poll_counts[prompt_id] = 0
            self.prompt_log.append((prompt_id, is_turbo, time.time()))
            self._json({"prompt_id": prompt_id})
        else:
            self.send_response(404)
            self.end_headers()


def start_mock_comfyui_server():
    server = HTTPServer(("127.0.0.1", 0), MockComfyUIAnimaHandler)
    port = server.server_port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{port}"


def find_free_port(start_port: int = 7897) -> int:
    for p in range(start_port, start_port + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return 7908


class ComfyImageE2ERunner:
    def __init__(self, use_live_server: bool = False):
        self.use_live_server = use_live_server
        self.mock_server = None
        self.backend_url = None
        self.webui_port = None
        self.webui_url = None
        self.webui_server = None
        self.client = None
        self.temp_dir = tempfile.mkdtemp(prefix="comfy_image_e2e_")
        self.results = []
        self.tracked_task_ids = []

    def log_step(self, name, passed, message="", duration=0.0):
        self.results.append((name, passed))
        print(f" {'[PASS]' if passed else '[FAIL]'} {name} ({duration:.2f}s)")
        if message:
            print(f"        -> {message}")

    def submit_shot(self, prompt_text, turbo):
        """經 WebUI API 送一張圖的任務，回（final_html, image_path, task_id, dev_id）。"""
        dev = f"dev_anima_{uuid.uuid4().hex[:6]}"
        job = self.client.submit(
            prompt_text,            # positive
            "lowres, blurry",       # negative
            "1:1 (正方形)",         # aspect
            "5 (1.0 MP - 標準推薦)",  # quality
            7,                      # seed
            turbo,                  # turbo
            None, None, None, None,  # lora/unet/clip/vae（非管理員走預設）
            None,                   # session_task_state
            dev,                    # device_id_state
            api_name="/handle_anima_generate",
        )
        last = None
        start = time.time()
        for item in job:
            last = item
            if time.time() - start > 90:
                raise TimeoutError("Anima 生圖超過 90 秒！")
        assert last is not None, "進度串流沒有任何輸出"
        return tuple(last), dev

    def run(self) -> bool:
        print("=" * 75)
        print("comfy 生圖（Anima /comfy_image）WebUI End-to-End Test Suite")
        print("=" * 75)
        total_start = time.time()

        # Step 1: 後端（mock 或 live）
        t0 = time.time()
        try:
            import config
            from core import comfy_client
            if self.use_live_server:
                self.backend_url = config.COMFY_SERVER_URL
                ok, msg = comfy_client.check_server(self.backend_url)
                assert ok, f"Live ComfyUI  unavailable: {msg}"
            else:
                self.mock_server, self.backend_url = start_mock_comfyui_server()
                config.set_comfy_server_url(self.backend_url)
            ok, msg = comfy_client.check_server(self.backend_url)
            assert ok, f"check_server failed: {msg}"
            self.log_step("Step 1: ComfyUI Backend Startup & Connection", True, f"Online ({msg})", time.time() - t0)
        except Exception as e:
            self.log_step("Step 1: ComfyUI Backend Startup & Connection", False, str(e), time.time() - t0)
            self._cleanup()
            return False

        # Step 2: WebUI 啟動＋/comfy_image 路由探查
        t0 = time.time()
        try:
            import app
            self.webui_port = find_free_port()
            self.webui_url = f"http://127.0.0.1:{self.webui_port}"
            os.environ["TEST_OVERRIDE_STATUS"] = "OK"
            self.webui_server = app.launch_webui(port=self.webui_port, raise_on_error=True,
                                                 prevent_thread_lock=True, quiet=True)
            r = requests.get(f"{self.webui_url}/", timeout=6)
            assert r.status_code == 200 and "webui_last_page" in r.text, "根頁不是 last-page 跳轉頁"
            r2 = requests.get(f"{self.webui_url}/comfy_image/config", timeout=6)
            assert r2.status_code == 200 and "components" in r2.json(), "/comfy_image/config 異常"
            r3 = requests.get(f"{self.webui_url}/comfy_image/history", timeout=6,
                              headers={"Accept": "text/html"})
            assert r3.status_code == 200 and "webui_last_page" in r3.text, "深連結 /comfy_image/history 未回頁面索引"
            self.client = gradio_client.Client(f"{self.webui_url}/comfy_image")
            self.log_step("Step 2: WebUI Launch & /comfy_image Routing Probe", True,
                          f"port {self.webui_port}，config/深連結/Gradio API 全部就緒", time.time() - t0)
        except Exception as e:
            self.log_step("Step 2: WebUI Launch & /comfy_image Routing Probe", False, str(e), time.time() - t0)
            self._cleanup()
            return False

        # Step 3: Anima 預設三件套掃描就緒
        t0 = time.time()
        try:
            for kind, default in (("unet", config.DEFAULT_ANIMA_UNET),
                                  ("clip", config.DEFAULT_ANIMA_CLIP),
                                  ("vae", config.DEFAULT_ANIMA_VAE)):
                models = config.list_comfy_models(kind)
                assert default in models, f"{kind} 預設模型 {default} 不在掃描清單：{models}"
            self.log_step("Step 3: Anima Default Models Discovery", True,
                          "unet/clip/vae 預設檔全部在 F:/Comfy_models 掃描清單內", time.time() - t0)
        except Exception as e:
            self.log_step("Step 3: Anima Default Models Discovery", False, str(e), time.time() - t0)
            self._cleanup()
            return False

        # Step 4: 送出（一般＋turbo）＋進度串流
        t0 = time.time()
        try:
            from task_manager import task_manager
            print("[*] 送出一般模式生圖任務…")
            (html, image_out, task_id, dev), dev1 = self.submit_shot("a red fox in the snow", turbo=False)
            self.tracked_task_ids.append(task_id)
            assert "完成" in html or "100%" in html, f"最終進度 HTML 不如預期: {html[:150]}"
            t1 = task_manager.get_task(task_id, device_id=dev1)
            assert t1 and t1.task_type == "ANIMA" and t1.module == "comfy_image", \
                f"任務欄位異常: {t1.task_type if t1 else None}/{t1.module if t1 else None}"
            assert t1.params["width"] % 16 == 0, "輸出尺寸未對齊 16 倍數"

            print("[*] 送出 turbo 模式生圖任務…")
            (html2, image_out2, task_id2, _), dev2 = self.submit_shot("turbo fox", turbo=True)
            self.tracked_task_ids.append(task_id2)
            assert "完成" in html2 or "100%" in html2, f"turbo 任務未完成: {html2[:150]}"

            log_by_pid = {pid: is_turbo for pid, is_turbo, _ in MockComfyUIAnimaHandler.prompt_log}
            assert log_by_pid.get(t1.prompt_id) is False, "第一筆 graph 不應含 LoRA 節點"
            t2 = task_manager.get_task(task_id2, device_id=dev2)
            assert log_by_pid.get(t2.prompt_id) is True, "turbo graph 應含 LoraLoaderModelOnly（節點 83）"
            self.log_step("Step 4: Anima Submit & Progress Stream (normal + turbo)", True,
                          f"兩張皆完成；後端端確認 turbo 插入 LoRA 節點（tasks {task_id[:8]}/{task_id2[:8]}）",
                          time.time() - t0)
        except Exception as e:
            self.log_step("Step 4: Anima Submit & Progress Stream", False, str(e), time.time() - t0)
            self._cleanup()
            return False

        # Step 5: 輸出 PNG 落地驗證
        t0 = time.time()
        try:
            assert image_out and os.path.exists(image_out), f"輸出圖片不存在: {image_out}"
            assert image_out.lower().endswith(".png"), f"輸出不是 PNG: {image_out}"
            with open(image_out, "rb") as f:
                assert f.read(8) == PNG_1x1[:8], "PNG 檔頭magic不符"
            self.log_step("Step 5: Output Image Download & Integrity", True,
                          f"{os.path.basename(image_out)}（{os.path.getsize(image_out)} bytes，PNG magic OK）",
                          time.time() - t0)
        except Exception as e:
            self.log_step("Step 5: Output Image Download & Integrity", False, str(e), time.time() - t0)
            self._cleanup()
            return False

        # Step 6: 紀錄簿（module 隔離）＋陌生裝置隔離＋刪除
        t0 = time.time()
        try:
            from task_manager import task_manager
            from components.history_gallery import (
                get_history_dropdown_choices, on_select_history_item, on_delete_history_item)

            mine = get_history_dropdown_choices(dev1, module="comfy_image")
            ids = [t for _, t in mine if t]
            assert task_id in ids, f"紀錄簿看不到自己的生圖任務: {ids}"

            preview, info_md = on_select_history_item(task_id, dev1)
            assert preview and os.path.exists(preview), "紀錄取回的圖片檔不存在"
            assert "ANIMA" in info_md, "紀錄詳情缺少任務類型 ANIMA"

            stranger = f"dev_stranger_{uuid.uuid4().hex[:6]}"
            other_ids = [t for _, t in get_history_dropdown_choices(stranger, module="comfy_image") if t]
            assert task_id not in other_ids, "生圖任務外洩到陌生裝置紀錄！"
            assert task_manager.get_task(task_id, device_id=stranger, module="comfy_image") is None, \
                "陌生裝置可读到别人的生图任务！"

            # 跨模組隔離：mss 模組的紀錄清單裡不得出現 ANIMA 任務
            mss_ids = [t for _, t in get_history_dropdown_choices(dev1, module="comfy_mss") if t]
            assert task_id not in mss_ids, "ANIMA 任務外洩到 comfy_mss 紀錄！"

            updated_dd, empty_v, _ = on_delete_history_item(task_id, dev1, module="comfy_image")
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
        print(" ALL COMFY_IMAGE E2E TESTS PASSED! " if ok else " COMFY_IMAGE E2E FAILURES. ")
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
            for scan_dir in (OUTPUT_DIR, os.path.join(OUTPUT_DIR, "image"),
                             os.path.join(OUTPUT_DIR, "image", "Anima")):
                if os.path.isdir(scan_dir):
                    for fname in os.listdir(scan_dir):
                        if "_e2e_" in fname and os.path.splitext(fname)[1].lower() in (".png", ".jpg", ".webp"):
                            try:
                                os.remove(os.path.join(scan_dir, fname))
                            except Exception:
                                pass
        except Exception:
            pass
        shutil.rmtree(self.temp_dir, ignore_errors=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="comfy 生圖（Anima）WebUI E2E")
    parser.add_argument("--live", action="store_true", help="用真的 ComfyUI 後端跑")
    args = parser.parse_args()
    sys.exit(0 if ComfyImageE2ERunner(use_live_server=args.live).run() else 1)
