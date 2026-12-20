"""
Security & operational hardening regression tests:
- Dynamic/persisted DEVICE_STORAGE_SECRET (no hardcoded secret)
- Admin auth hardening (no 'testclient' bypass, format check, HTML XSS escaping, device_id forwarding)
- ComfyUI backend stop command injection prevention (shell=False, strict port parsing)
- ComfyUI output download path traversal prevention (_safe_output_path)
- App icon fallback generation for fresh clones
"""
import os
from unittest.mock import MagicMock, patch
import pytest


def test_device_storage_secret_env_and_persistence(tmp_path, monkeypatch):
    from core.session_context import load_or_create_device_storage_secret, SessionContext

    secret_file = tmp_path / ".device_storage_secret"
    monkeypatch.delenv("WEBUI_DEVICE_STORAGE_SECRET", raising=False)

    s1 = load_or_create_device_storage_secret(secret_file=str(secret_file))
    assert len(s1) >= 32
    assert s1 != "minimax_h3_device_secret_2026"
    assert secret_file.is_file()

    # Subsequent calls reuse persisted secret
    s2 = load_or_create_device_storage_secret(secret_file=str(secret_file))
    assert s2 == s1

    # Environment variable takes precedence
    monkeypatch.setenv("WEBUI_DEVICE_STORAGE_SECRET", "custom_env_secret_value_1234567890")
    s3 = load_or_create_device_storage_secret(secret_file=str(secret_file))
    assert s3 == "custom_env_secret_value_1234567890"

    # Generated device IDs have dev_ prefix and >= 16 hex chars (64-bit entropy)
    dev_id = SessionContext.ensure_device_id(None)
    assert dev_id.startswith("dev_") and len(dev_id) >= 20


def test_admin_auth_rejects_testclient_and_invalid_device_id():
    from core.admin_manager import AdminManager

    for fake_host in ("testclient", "localhost", "192.168.1.99"):
        req = MagicMock()
        req.client.host = fake_host
        assert AdminManager.is_super_user(req) is False

    # Loopback IP remains authorized
    req_loop = MagicMock()
    req_loop.client.host = "127.0.0.1"
    assert AdminManager.is_super_user(req_loop) is True

    # Malformed device_id with XSS/injection characters is rejected even if injected into file
    AdminManager.save_admin_device_list(["dev_valid_1", "<script>alert(1)</script>"])
    assert AdminManager.is_super_user(None, "dev_valid_1") is True
    assert AdminManager.is_super_user(None, "<script>alert(1)</script>") is False
    # Non-ASCII Unicode device_id must return False cleanly (never raise TypeError in compare_digest)
    assert AdminManager.is_super_user(None, "dev_測試") is False


def test_admin_html_builders_escape_xss(monkeypatch):
    from core import admin_manager as adm_mod
    from core.admin_manager import AdminManager

    xss_payload = '<script>alert("xss")</script>'
    img_payload = '<img src=x onerror=alert(1)>'

    monkeypatch.setattr(AdminManager, "load_admin_device_list", classmethod(lambda cls: [xss_payload]))
    monkeypatch.setattr(adm_mod, "get_lan_ip", lambda: img_payload)
    dev_list_html = AdminManager.build_admin_device_list_html()
    assert "<script>" not in dev_list_html
    assert "<img " not in dev_list_html
    assert "&lt;script&gt;" in dev_list_html

    monkeypatch.setattr(
        adm_mod,
        "get_comfyui_queue_status",
        lambda: {"online": True, "running": [[0, xss_payload]], "pending": [[1, img_payload]]},
    )
    queue_html = AdminManager.build_admin_queue_html()
    assert "<script>" not in queue_html
    assert "<img " not in queue_html
    assert "&lt;script&gt;" in queue_html
    assert "&lt;img " in queue_html

    monkeypatch.setattr(
        adm_mod.task_manager,
        "get_connected_devices_summary",
        lambda: [{"device_id": xss_payload, "ip": img_payload, "task_count": 2, "completed_count": 1, "last_active": 1700000000}],
    )
    devices_html = AdminManager.build_admin_devices_html()
    assert "<script>" not in devices_html
    assert "<img " not in devices_html
    assert "&lt;script&gt;" in devices_html


def test_stop_comfyui_backend_uses_shell_false_and_validates_port():
    from core import comfy_client

    with patch.object(comfy_client, "check_server", side_effect=[(True, "ok"), (False, "off")]),          patch.object(comfy_client.subprocess, "check_output", return_value=b"1234\n") as mock_out,          patch.object(comfy_client.subprocess, "run") as mock_run,          patch.object(comfy_client.time, "sleep"):
        ok, _ = comfy_client.stop_comfyui_backend("http://127.0.0.1:8188")
        assert ok is True
        # Must use list args with shell=False
        args, kwargs = mock_out.call_args
        assert isinstance(args[0], list) and kwargs.get("shell") is False
        r_args, r_kwargs = mock_run.call_args
        assert r_args[0] == ["taskkill", "/F", "/PID", "1234", "/T"]
        assert r_kwargs.get("shell") is False

    # Malicious URL with command injection payload must not invoke subprocess
    with patch.object(comfy_client, "check_server", side_effect=[(True, "ok"), (False, "off")]),          patch.object(comfy_client.subprocess, "check_output") as mock_out,          patch.object(comfy_client.subprocess, "run") as mock_run,          patch.object(comfy_client.time, "sleep"):
        comfy_client.stop_comfyui_backend("http://127.0.0.1:8188; calc.exe")
        mock_out.assert_not_called()
        mock_run.assert_not_called()


def test_download_output_file_blocks_path_traversal(tmp_path, monkeypatch):
    from core import comfy_client

    out_dir = tmp_path / "outputs"
    out_dir.mkdir()
    monkeypatch.setattr(comfy_client, "OUTPUT_DIR", str(out_dir))

    # Traversal segments are stripped to basename and stay strictly inside OUTPUT_DIR
    safe_posix = comfy_client._safe_output_path("../../evil.bat", output_dir=str(out_dir))
    assert os.path.dirname(safe_posix) == os.path.realpath(str(out_dir))
    assert safe_posix.endswith("_evil.bat")

    safe_win = comfy_client._safe_output_path("..\\..\\Windows\\System32\\evil.exe", output_dir=str(out_dir))
    assert os.path.dirname(safe_win) == os.path.realpath(str(out_dir))
    assert safe_win.endswith("_evil.exe")

    # Empty or dot-only filenames must be rejected
    for bad in ("", ".", "..", "///", "..\\.."):
        with pytest.raises(ValueError):
            comfy_client._safe_output_path(bad, output_dir=str(out_dir))


def test_ensure_app_icons_generates_fallback_source_icon(tmp_path):
    from utils.app_icons import ICON_FILES, SOURCE_ICON, ensure_app_icons

    out = ensure_app_icons(str(tmp_path))
    assert set(out) == set(ICON_FILES)
    src_icon = tmp_path / SOURCE_ICON
    assert src_icon.is_file()
    assert src_icon.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
