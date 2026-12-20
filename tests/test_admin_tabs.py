"""
Unit tests for Admin Tab OOP hierarchy, encapsulation, and inheritance across views.
"""
import pytest
from unittest.mock import MagicMock
import gradio as gr
from core.base_admin_tab import BaseAdminTab
from core.comfy_admin_tab import ComfyUIAdminTab
from core.admin_manager import AdminManager
from core.session_context import SessionContext
from views.minimax.admin_tab import MiniMaxAdminTab
from views.upscaler.admin_tab import UpscalerAdminTab
from views.strata.admin_tab import StrataAdminTab


class TestAdminTabHierarchy:
    def test_inheritance_hierarchy(self):
        """Verifies proper OOP inheritance tree."""
        assert issubclass(ComfyUIAdminTab, BaseAdminTab)
        assert issubclass(MiniMaxAdminTab, ComfyUIAdminTab)
        assert issubclass(UpscalerAdminTab, ComfyUIAdminTab)
        assert issubclass(StrataAdminTab, BaseAdminTab)

    def test_admin_manager_ip_normalization(self):
        """Tests that IPv4-mapped IPv6, loopback, and custom IPs are correctly recognized."""
        # 1. Standard localhost & loopback
        req_local = MagicMock()
        req_local.client.host = "127.0.0.1"
        assert AdminManager.is_super_user(req_local) is True

        req_ipv6_loopback = MagicMock()
        req_ipv6_loopback.client.host = "::1"
        assert AdminManager.is_super_user(req_ipv6_loopback) is True

        # 2. IPv4-mapped IPv6 loopback (very common in Windows ASGI/Uvicorn)
        req_mapped_local = MagicMock()
        req_mapped_local.client.host = "::ffff:127.0.0.1"
        assert AdminManager.is_super_user(req_mapped_local) is True

        # 3. 其他 IP 一律不認（手動 IP 白名單已移除，Spec 2026-11-23 第五輪）
        for host in ("192.168.1.99", "::ffff:192.168.1.99", "10.0.0.8"):
            req_other = MagicMock()
            req_other.client.host = host
            assert AdminManager.is_super_user(req_other) is False

    def test_minimax_admin_tab_components(self):
        """Ensures MiniMaxAdminTab instantiates base, comfy, and minimax specific components."""
        with gr.Blocks():
            session_ctx = SessionContext().render()
            tab = MiniMaxAdminTab()
            tab.render(session_ctx)

            # Base components
            assert tab.status_badge is not None
            assert tab.toggle_status_btn is not None
            assert tab.hw_dashboard_html is not None
            assert tab.devices_html is not None
            assert tab.new_device_input is not None
            assert tab.add_device_btn is not None
            assert tab.remove_device_dropdown is not None
            assert tab.remove_device_btn is not None
            assert tab.device_list_html is not None

            # ComfyUI components
            assert tab.free_vram_btn is not None
            assert tab.restart_backend_btn is not None
            assert tab.queue_html is not None

            # MiniMax specific components
            assert tab.device_filter is not None
            assert tab.status_filter is not None
            assert tab.all_tasks_dropdown is not None

    def test_threshold_settings_components_and_flow(self):
        """Spec 2026-11-01 任務 2: 3 sliders + save + status wired on every admin tab;
        save is super-user-guarded; reload re-reads the saved file (page-load refresh)."""
        import config
        with gr.Blocks():
            session_ctx = SessionContext().render()
            tab = MiniMaxAdminTab()
            tab.render(session_ctx)
            tab.register_events(session_ctx)

            assert tab.threshold_min_ram is not None
            assert tab.threshold_max_gpu is not None
            assert tab.threshold_min_vram is not None
            assert tab.thresholds_save_btn is not None
            assert tab.thresholds_status is not None
            assert hasattr(tab, "wire_page_load")

        admin_req = MagicMock()
        admin_req.client.host = "127.0.0.1"
        unauth = MagicMock()
        unauth.client.host = "192.168.50.50"

        msg = AdminManager.on_save_system_thresholds(30, 55, 7.5, request=unauth)
        assert "權限不足" in msg

        import tempfile, os
        tmp = tempfile.mktemp(suffix=".json")
        old = config.SYSTEM_THRESHOLDS_FILE
        config.SYSTEM_THRESHOLDS_FILE = tmp
        try:
            msg = AdminManager.on_save_system_thresholds(30, 55, 7.5, request=admin_req)
            assert "已儲存" in msg and "7.5" in msg
            updates = AdminManager.reload_system_thresholds()
            assert [u["value"] for u in updates] == [30.0, 55.0, 7.5]
        finally:
            config.SYSTEM_THRESHOLDS_FILE = old
            if os.path.exists(tmp):
                os.remove(tmp)

        # dashboard html carries the current thresholds for at-a-glance comparison
        html = AdminManager.build_admin_hw_dashboard_html()
        assert "啟動門檻" in html

    def test_pc_power_controls(self):
        """Spec 2026-11-02 第2輪任務1: 電腦關機/取消關機存在且受 super-user 門護；
        非管理員不得觸發任何 shutdown 指令；管理員路徑走 shutdown /s /t N 與 /a。"""
        from unittest.mock import patch, call

        with gr.Blocks():
            session_ctx = SessionContext().render()
            tab = MiniMaxAdminTab()
            tab.render(session_ctx)
            tab.register_events(session_ctx)
            assert tab.shutdown_pc_btn is not None
            assert tab.cancel_shutdown_btn is not None
            assert tab.pc_power_status is not None

        admin_req = MagicMock()
        admin_req.client.host = "127.0.0.1"
        unauth = MagicMock()
        unauth.client.host = "10.10.9.9"

        with patch("core.admin_manager.subprocess.Popen") as popen, \
             patch("core.admin_manager.subprocess.run") as prun:
            # 非管理員：只能拿到權限訊息，不碰任何系統指令
            msg = AdminManager.on_shutdown_pc(request=unauth)
            assert "權限不足" in msg
            assert AdminManager.on_cancel_shutdown(request=unauth).count("權限不足") == 1
            popen.assert_not_called()
            prun.assert_not_called()

            # 管理員：排定倒數關機（带 /s /t 延遲緩衝）
            msg = AdminManager.on_shutdown_pc(request=admin_req)
            assert "秒後關機" in msg
            args = popen.call_args[0][0]
            assert args[0] == "shutdown" and "/s" in args and "/t" in args

            # 取消：shutdown /a；回傳碼非 0（沒有待取消程序）也要給友善訊息
            prun.return_value = MagicMock(returncode=0)
            assert "已取消" in AdminManager.on_cancel_shutdown(request=admin_req)
            assert prun.call_args[0][0] == ["shutdown", "/a"]
            prun.return_value = MagicMock(returncode=112, stderr="no abort")
            assert "沒有待中止的關機" in AdminManager.on_cancel_shutdown(request=admin_req)

    def test_upscaler_admin_tab_components(self):
        """Ensures UpscalerAdminTab instantiates comfy and upscaler specific controls."""
        with gr.Blocks():
            session_ctx = SessionContext().render()
            tab = UpscalerAdminTab()
            tab.render(session_ctx)

            assert tab.free_vram_btn is not None
            assert tab.clean_cache_btn is not None

    def test_strata_admin_tab_components(self):
        """Ensures StrataAdminTab instantiates base and strata LLM endpoint configuration."""
        with gr.Blocks():
            session_ctx = SessionContext().render()
            tab = StrataAdminTab()
            tab.render(session_ctx)

            assert tab.hw_dashboard_html is not None
            assert tab.api_base_input is not None
            assert tab.api_key_input is not None
            assert tab.save_conn_btn is not None
            assert tab.refresh_status_btn is not None
            # Strata should not have ComfyUI specific VRAM purge button
            assert not hasattr(tab, "free_vram_btn")


class TestAdminDeviceList:
    """Spec 2026-11-23 第五輪：管理員只認「本機驗證 IP」與「手動加入的裝置 ID」。
    名單存 outputs/admin_devices.json（純清單，conftest 已隔離到 tmp）；
    沒有 IP 白名單、不讀舊 admin_ips.json。"""

    def test_device_id_grants_admin_other_ips_never(self):
        admin_local = MagicMock()
        admin_local.client.host = "127.0.0.1"
        phone = MagicMock()
        phone.client.host = "10.0.0.5"

        AdminManager.save_admin_device_list(["dev_alice"])
        # 裝置命中：不需 IP 配對也是管理員
        assert AdminManager.is_super_user(None, "dev_alice") is True
        assert AdminManager.is_super_user(phone, "dev_alice") is True
        assert AdminManager.is_super_user(phone, "dev_bob") is False
        assert AdminManager.is_super_user(phone) is False
        assert AdminManager.check_super_user_visibility(phone, "dev_alice")["visible"] is True
        # 本機迴環照舊自動管理
        assert AdminManager.is_super_user(admin_local, None) is True

    def test_legacy_ip_file_is_ignored(self, isolated_test_env):
        """舊 admin_ips.json 不讀不轉：裡面的 IP 與裝置都不生效。"""
        import json, os
        legacy = os.path.join(isolated_test_env["output_dir"], "admin_ips.json")
        with open(legacy, "w", encoding="utf-8") as f:
            json.dump({"ips": ["10.0.0.5"], "devices": ["dev_old"]}, f)
        phone = MagicMock()
        phone.client.host = "10.0.0.5"
        assert AdminManager.load_admin_device_list() == []
        assert AdminManager.is_super_user(phone) is False
        assert AdminManager.is_super_user(phone, "dev_old") is False

    def test_add_remove_device_flow(self):
        admin = MagicMock()
        admin.client.host = "127.0.0.1"
        phone = MagicMock()
        phone.client.host = "10.0.0.5"

        # 非管理員呼叫端（他人 IP＋未授權裝置）不能加
        _, _, msg = AdminManager.on_add_admin_device("dev_x", "dev_phone", request=phone)
        assert "權限不足" in msg

        html, rem_upd, msg = AdminManager.on_add_admin_device("dev_x", request=admin)
        assert "已成功將裝置 ID 'dev_x' 加入管理員名單" in msg
        assert AdminManager.load_admin_device_list() == ["dev_x"]
        assert "dev_x" in html and "手動授權的管理員裝置 ID" in html
        assert rem_upd["choices"] == ["dev_x"]

        _, _, dup = AdminManager.on_add_admin_device("dev_x", request=admin)
        assert "已在管理員名單中" in dup
        _, _, bad = AdminManager.on_add_admin_device("bad id!!", request=admin)
        assert "不是有效的裝置 ID" in bad
        _, _, empty = AdminManager.on_add_admin_device("   ", request=admin)
        assert "請輸入欲授權的裝置 ID" in empty

        # 新加入的裝置自己也能管理名單（純靠裝置 ID）
        _, _, msg2 = AdminManager.on_add_admin_device("dev_y", "dev_x", request=phone)
        assert "已成功將裝置 ID 'dev_y'" in msg2

        _, _, gone = AdminManager.on_remove_admin_device("dev_ghost", request=admin)
        assert "不在管理員名單中" in gone
        _, _, pick = AdminManager.on_remove_admin_device("", request=admin)
        assert "請從選單中選取要移除的管理員裝置 ID" in pick

        for dev in ("dev_x", "dev_y"):
            _, _, rm = AdminManager.on_remove_admin_device(dev, request=admin)
            assert f"已將裝置 ID '{dev}' 從管理員名單中移除" in rm
        assert AdminManager.load_admin_device_list() == []
        assert "無可移除的管理員裝置 ID" in AdminManager.get_admin_device_remove_choices()[0]
        assert "目前尚未加入其他管理員裝置 ID" in AdminManager.build_admin_device_list_html()


class TestDashboardSidebar:
    def test_sidebar_dashboard_structure(self):
        """Ensures Dashboard uses gr.Sidebar with links to every routed page
        (/minimax /comfy_image /comfy_mss /upscaler /strata).
        (Routing refactor 2026-10-31: the in-page radio switcher became real page links;
         2026-11-21 added the two comfy pages.)"""
        from components.dashboard_sidebar import DashboardNavComponent, MODULE_MINIMAX

        with gr.Blocks():
            comp = DashboardNavComponent(active_module=MODULE_MINIMAX)
            comp.render()

            assert isinstance(comp.sidebar, gr.Sidebar)
            assert comp.links_html is not None

            html = comp.links_html.value
            # one anchor link per routed page (5 as of 2026-11-21)
            assert html.count('<a class="dashboard-link') == 5
            for href in ('href="/minimax"', 'href="/comfy_image"', 'href="/comfy_mss"',
                         'href="/upscaler"', 'href="/strata"'):
                assert href in html
            # the page rendering the sidebar highlights its own link
            assert 'dashboard-link active" href="/minimax"' in html
            assert 'dashboard-link active" href="/upscaler"' not in html




class TestAdminTaskFilter:
    """Regression (2026-11-01): the filter triggers returned the raw choices LIST as
    the dropdown's *value* — menu never re-filtered and gradio raised
    "'…' is not in the list of choices". apply_task_filter must return
    gr.update(choices=…, value=…) with value always inside choices."""

    ADMIN_REQ = MagicMock(client=MagicMock(host="127.0.0.1"))

    def _mk_task(self, device_id, status):
        from task_manager import task_manager
        t = task_manager.create_task("I2V", f"prompt {device_id} {status}", {"prompt": "x"}, device_id=device_id)
        t.status = status
        return t.task_id

    def _ids(self, upd):
        return [c[1] for c in upd["choices"]]

    def test_apply_task_filter_returns_update_dict(self):
        id_a = self._mk_task("dev_alpha", "completed")
        id_b = self._mk_task("dev_beta", "failed")

        upd, dev_upd = AdminManager.apply_task_filter("全部裝置", "全部狀態", request=self.ADMIN_REQ)
        assert isinstance(upd, dict) and upd.get("__type__") == "update"
        assert dev_upd.get("choices") == AdminManager.get_admin_device_filter_choices()
        ids = self._ids(upd)
        assert id_a in ids and id_b in ids
        assert upd["value"] in ids

    def test_device_filter_filters_and_snaps_invalid_value(self):
        id_a = self._mk_task("dev_alpha", "completed")
        id_b = self._mk_task("dev_beta", "failed")

        upd, _dev = AdminManager.apply_task_filter("dev_alpha", "全部狀態", current_task_id=id_b, request=self.ADMIN_REQ)
        ids = self._ids(upd)
        assert id_a in ids and id_b not in ids
        assert upd["value"] in ids  # snapped: previous selection no longer offered

    def test_status_filter_keeps_valid_selection(self):
        id_a = self._mk_task("dev_alpha", "completed")
        id_b = self._mk_task("dev_beta", "failed")

        upd, _dev = AdminManager.apply_task_filter("全部裝置", "失敗/中斷", current_task_id=id_b, request=self.ADMIN_REQ)
        ids = self._ids(upd)
        assert id_b in ids and id_a not in ids
        assert upd["value"] == id_b

    def test_empty_result_value_is_placeholder(self):
        self._mk_task("dev_alpha", "completed")
        upd, _dev = AdminManager.apply_task_filter("dev_ghost", "全部狀態", request=self.ADMIN_REQ)
        assert self._ids(upd) == [""]
        assert upd["value"] == ""  # value "" is a real (placeholder) choice -> no error

    def test_non_admin_gets_noop_update(self):
        upd, dev_upd = AdminManager.apply_task_filter("全部裝置", "全部狀態", request=None)
        assert isinstance(upd, dict) and upd.get("__type__") == "update"
        assert "choices" not in upd and "choices" not in dev_upd
