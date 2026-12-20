"""
Unit tests for comfy_client.py API functions and server communication.
"""
import os
import requests
from unittest.mock import patch, MagicMock
import pytest
from core.comfy_client import (
    check_server,
    start_comfyui_backend,
    stop_comfyui_backend,
    upload_media_file,
    queue_prompt,
    download_output_file,
    check_system_resources,
    interrupt_execution,
)


class TestComfyClientServerCheck:
    @patch("core.comfy_client.requests.get")
    def test_check_server_online(self, mock_get):
        """Tests check_server when ComfyUI responds with 200."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_get.return_value = mock_resp

        ok, msg = check_server("http://127.0.0.1:8188")
        assert ok is True
        assert "運作中" in msg

    @patch("core.comfy_client.requests.get")
    def test_check_server_error_code(self, mock_get):
        """Tests check_server when ComfyUI responds with 500."""
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_get.return_value = mock_resp

        ok, msg = check_server("http://127.0.0.1:8188")
        assert ok is False
        assert "500" in msg

    @patch("core.comfy_client.requests.get")
    def test_check_server_offline(self, mock_get):
        """Tests check_server when ComfyUI connection fails."""
        mock_get.side_effect = requests.ConnectionError("Connection refused")

        ok, msg = check_server("http://127.0.0.1:8188")
        assert ok is False
        assert "離線中" in msg


class TestComfyClientUpload:
    def test_upload_media_file_not_found(self):
        """Nonexistent file must raise FileNotFoundError."""
        with pytest.raises(FileNotFoundError):
            upload_media_file("/non/existent/path/image.png")

    @patch("core.comfy_client.requests.post")
    def test_upload_media_file_success(self, mock_post, dummy_image_file):
        """Tests successful file upload to ComfyUI input directory."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"name": "uploaded_image.png"}
        mock_post.return_value = mock_resp

        result = upload_media_file(dummy_image_file, "http://127.0.0.1:8188")
        assert result == "uploaded_image.png"
        assert mock_post.called

    @patch("core.comfy_client.requests.post")
    def test_upload_media_file_uses_content_hash_prefix(self, mock_post, tmp_path):
        """Same filename with different content must upload under distinct hashed names;
        identical content keeps the same hashed name so ComfyUI caching still works."""
        sent_names = []

        def fake_post(url, files=None, data=None, timeout=60):
            sent_name = files["image"][0]
            sent_names.append(sent_name)
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {"name": sent_name}
            return resp

        mock_post.side_effect = fake_post

        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        dir_c = tmp_path / "c"
        for d in (dir_a, dir_b, dir_c):
            d.mkdir()
        f1 = dir_a / "song.wav"
        f2 = dir_b / "song.wav"
        f3 = dir_c / "song.wav"
        f1.write_bytes(b"RIFF_CONTENT_ONE")
        f2.write_bytes(b"RIFF_CONTENT_TWO")
        f3.write_bytes(b"RIFF_CONTENT_ONE")

        n1 = upload_media_file(str(f1), "http://127.0.0.1:8188")
        n2 = upload_media_file(str(f2), "http://127.0.0.1:8188")
        n3 = upload_media_file(str(f3), "http://127.0.0.1:8188")

        assert n1.endswith("_song.wav") and n2.endswith("_song.wav")
        assert n1 != n2, "same filename with different content must get distinct upload names"
        assert n1 == n3, "identical content must produce the same upload name for cache reuse"


class TestComfyClientQueuePrompt:
    @patch("core.comfy_client.requests.post")
    def test_queue_prompt_success(self, mock_post):
        """Tests successful prompt graph submission returning prompt_id."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"prompt_id": "test-prompt-id-999"}
        mock_post.return_value = mock_resp

        prompt_id = queue_prompt({"node": {}}, "client-123", "http://127.0.0.1:8188")
        assert prompt_id == "test-prompt-id-999"

    @patch("core.comfy_client.requests.post")
    def test_queue_prompt_rejected(self, mock_post):
        """Tests handling when ComfyUI rejects the graph submission."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "error": "Missing input node",
            "node_errors": {"minimax_node": "Invalid length"},
        }
        mock_post.return_value = mock_resp

        with pytest.raises(RuntimeError) as exc_info:
            queue_prompt({"node": {}}, "client-123", "http://127.0.0.1:8188")
        assert "ComfyUI 拒絕執行" in str(exc_info.value)


class TestComfyClientDownload:
    @patch("core.comfy_client.requests.get")
    def test_download_output_file(self, mock_get, tmp_path, monkeypatch):
        """Tests downloading generated video stream to local output directory."""
        temp_dir = tmp_path / "downloads"
        temp_dir.mkdir()
        from core import comfy_client
        monkeypatch.setattr(comfy_client, "OUTPUT_DIR", str(temp_dir))

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.iter_content.return_value = [b"chunk1", b"chunk2"]
        mock_get.return_value = mock_resp

        saved_path = download_output_file("MiniMax_video.mp4", subfolder="video", server_url="http://127.0.0.1:8188")
        assert os.path.exists(saved_path)
        with open(saved_path, "rb") as f:
            content = f.read()
        assert content == b"chunk1chunk2"


class TestComfyClientBackendStartup:
    @patch("core.comfy_client.check_server")
    def test_start_comfyui_backend_already_running(self, mock_check):
        """When ComfyUI is already online, do not launch again."""
        mock_check.return_value = (True, "🟢 ComfyUI 後端運作中")
        ok, msg = start_comfyui_backend("http://127.0.0.1:8188")
        assert ok is True
        assert "已經在運作中" in msg

    @patch("core.comfy_client.check_system_resources")
    @patch("core.comfy_client.check_server")
    @patch("os.path.exists")
    def test_start_comfyui_backend_missing_main(self, mock_exists, mock_check, mock_resources):
        """When main.py cannot be found, report clear error message."""
        mock_check.return_value = (False, "Offline")
        mock_resources.return_value = (True, "", {})
        # Pretend main.py does not exist
        mock_exists.return_value = False

        ok, msg = start_comfyui_backend("http://127.0.0.1:8188")
        assert ok is False
        assert "找不到 ComfyUI 核心主程式" in msg


class TestComfyClientBackendStop:
    @patch("core.comfy_client.time.sleep")
    @patch("core.comfy_client.check_server")
    @patch("core.comfy_client.subprocess.check_output")
    def test_stop_comfyui_backend_success(self, mock_subprocess, mock_check, mock_sleep):
        """Tests stopping ComfyUI backend terminates process and port listener."""
        mock_check.side_effect = [(True, "Online"), (False, "Offline")]
        mock_subprocess.return_value = b"1234\n"

        ok, msg = stop_comfyui_backend("http://127.0.0.1:8188")
        assert ok is True
        assert "成功關閉" in msg

    @patch("core.comfy_client.check_server")
    def test_stop_comfyui_backend_already_offline(self, mock_check):
        """When ComfyUI is not running, stop returns immediately."""
        mock_check.return_value = (False, "Offline")

        ok, msg = stop_comfyui_backend("http://127.0.0.1:8188")
        assert ok is False
        assert "本來就未在運作" in msg

    @patch("core.comfy_client.time.sleep")
    @patch("core.comfy_client.check_server")
    @patch("core.comfy_client.subprocess.check_output")
    def test_stop_comfyui_backend_failure(self, mock_subprocess, mock_check, mock_sleep):
        """Tests handling when process refuses to terminate."""
        mock_check.side_effect = [(True, "Online"), (True, "Still Online")]
        mock_subprocess.return_value = b""

        ok, msg = stop_comfyui_backend("http://127.0.0.1:8188")
        assert ok is False
        assert "失敗" in msg


class TestSystemResourceChecking:
    @patch("core.comfy_client.subprocess.check_output")
    @patch("core.comfy_client.psutil.virtual_memory")
    def test_check_system_resources_all_sufficient(self, mock_vm, mock_subprocess):
        """When RAM > 50GB, GPU util < 20%, and free VRAM > 10GB, check passes."""
        vm = MagicMock()
        vm.available = 64 * (1024 ** 3)  # 64 GB
        mock_vm.return_value = vm

        mock_subprocess.return_value = "10.0, 16384.0\n"  # 10% util, 16 GB free VRAM

        ok, msg, stats = check_system_resources(min_ram_gb=50.0, max_gpu_util=20.0, min_vram_gb=10.0)
        assert ok is True
        assert msg == ""
        assert stats["ram_available_gb"] == 64.0
        assert stats["gpu_util_pct"] == 10.0
        assert stats["gpu_free_vram_gb"] == 16.0

    @patch("core.comfy_client.subprocess.check_output")
    @patch("core.comfy_client.psutil.virtual_memory")
    def test_check_system_resources_insufficient(self, mock_vm, mock_subprocess):
        """When resources do not meet the thresholds, check fails with warning."""
        vm = MagicMock()
        vm.available = 32 * (1024 ** 3)  # 32 GB (< 50 GB)
        mock_vm.return_value = vm

        mock_subprocess.return_value = "35.0, 8192.0\n"  # 35% util (>= 20%), 8 GB VRAM (<= 10 GB)

        ok, msg, stats = check_system_resources(min_ram_gb=50.0, max_gpu_util=20.0, min_vram_gb=10.0)
        assert ok is False
        assert "運算資源不足" in msg
        assert "記憶體" in msg
        assert "GPU 佔用率" in msg
        assert "顯存" in msg

    @patch("core.comfy_client.subprocess.check_output")
    @patch("core.comfy_client.psutil.virtual_memory")
    def test_thresholds_read_at_call_time(self, mock_vm, mock_subprocess, tmp_path, monkeypatch):
        """Spec 2026-11-01 任務 2: no-arg calls pick up admin-saved thresholds at call
        time (previously frozen at import via default args)."""
        import config, json
        path = str(tmp_path / "system_thresholds.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"min_ram_gb": 8, "max_gpu_util": 95, "min_vram_gb": 12}, f)
        monkeypatch.setattr(config, "SYSTEM_THRESHOLDS_FILE", path)

        vm = MagicMock()
        vm.available = 32 * (1024 ** 3)  # 32 GB: passes saved RAM gate (8), would fail env default (50)
        mock_vm.return_value = vm
        mock_subprocess.return_value = "10.0, 10240.0\n"  # 10% util OK(<95), 10 GB free VRAM (< saved 12)

        ok, msg, stats = check_system_resources()
        assert ok is False
        assert "顯存" in msg and "記憶體" not in msg  # only the VRAM gate tripped -> file values in effect

    @patch("core.comfy_client.check_system_resources")
    @patch("core.comfy_client.check_server")
    def test_start_backend_blocked_by_resources(self, mock_check, mock_resources):
        """Backend startup is blocked when system resources are insufficient (Spec 2)."""
        mock_check.return_value = (False, "Offline")
        mock_resources.return_value = (False, "⚠️ 伺服器運算資源不足：可用記憶體 30 GB", {})

        ok, msg = start_comfyui_backend("http://127.0.0.1:8188")
        assert ok is False
        assert "運算資源不足" in msg


class TestInterruptExecution:
    @patch("core.comfy_client.requests.post")
    def test_interrupt_targeted_prompt(self, mock_post):
        """Targeted interrupt deletes from queue and cancels prompt without general kill."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_post.return_value = mock_resp

        success = interrupt_execution(prompt_id="test_prompt_123")
        assert success is True
        # Verify /queue was called with delete
        delete_call_found = any(
            "/queue" in str(c) and "delete" in str(kwargs.get("json", {}))
            for _, c, kwargs in mock_post.mock_calls if len(c) > 0 or kwargs
        )
        assert delete_call_found

def test_upload_media_file_truncates_long_utf8_filename(tmp_path):
    """超長 ASCII 或 CJK 檔名加上雜湊前綴後仍必須控制在 240 bytes 以內並保留副檔名。"""
    from core.comfy_client import _build_hashed_upload_filename, _MAX_UPLOAD_FILENAME_BYTES

    long_cjk = ("音訊分離測試歌名" * 20) + ".flac"  # 480+ bytes
    built = _build_hashed_upload_filename(long_cjk, "abcdef012345")
    assert built.startswith("abcdef012345_")
    assert built.endswith(".flac")
    assert len(built.encode("utf-8")) <= _MAX_UPLOAD_FILENAME_BYTES

    long_ascii = ("a" * 250) + ".wav"
    built_ascii = _build_hashed_upload_filename(long_ascii, "1234567890ab")
    assert built_ascii.startswith("1234567890ab_")
    assert built_ascii.endswith(".wav")
    assert len(built_ascii.encode("utf-8")) <= _MAX_UPLOAD_FILENAME_BYTES
