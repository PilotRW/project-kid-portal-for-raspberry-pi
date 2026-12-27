import json
from pathlib import Path

from fastapi.testclient import TestClient

import app.main as main_module
from app.main import app
from app.services.display_manager import DisplayStatus
from app.services.filtering_engine import VideoCandidate
from app.services.usage_tracker import UsageTrackerService
from app.services.wifi_manager import WifiConnectResult, WifiNetwork, WifiStatus
from app.services.youtube_key_manager import YouTubeKeyUpdateResult


def setup_function():
    main_module.admin_pin_attempts.clear()
    main_module.approved_youtube_videos.clear()


class FakeYouTubeLookup:
    def __init__(self, candidates):
        self.candidates = candidates

    async def get_video(self, video_id):
        return self.candidates.get(video_id)


class FakeApprovalLog:
    def __init__(self):
        self.entries = []

    def add(self, evaluated):
        self.entries.append(evaluated)

    def list_entries(self):
        return self.entries


class FakeBlockedLog:
    def __init__(self):
        self.entries = []

    def add(self, evaluated):
        self.entries.append(evaluated)

    def list_entries(self):
        return self.entries


class FakeSearchCache:
    def __init__(self):
        self.saved = []

    def get(self, query, limit, safe_search):
        return None

    def set(self, query, limit, safe_search, results):
        self.saved.append((query, limit, safe_search, results))

    def clear(self):
        self.saved.clear()


class FakeSearchHistory:
    def __init__(self):
        self.entries = []

    def add(self, query, result_count, mode):
        self.entries.append((query, result_count, mode))

    def list_entries(self):
        return []

    def clear(self):
        self.entries.clear()


class FakeFilterInsights:
    def __init__(self):
        self.gaps = []
        self.approvals = []

    def record_gap(self, channel_title, title):
        self.gaps.append((channel_title, title))

    def record_approval(self, channel_title, title):
        self.approvals.append((channel_title, title))

    def top(self, kind=None):
        return []


def video_candidate(video_id: str, title: str = "Science lesson for kids") -> VideoCandidate:
    return VideoCandidate(
        video_id=video_id,
        title=title,
        description="A calm educational video.",
        channel_id="safe-channel",
        channel_title="Safe Learning",
        category="27",
        duration_seconds=600,
    )


def test_admin_page_loads():
    client = TestClient(app)

    response = client.get("/admin")

    assert response.status_code == 200
    assert "Settings" in response.text
    assert "/static/admin.js" in response.text


def test_remote_page_loads():
    client = TestClient(app)

    response = client.get("/remote")

    assert response.status_code == 200
    assert "Kid Portal Remote" in response.text
    assert "/static/remote.js" in response.text


def test_admin_state_rejects_invalid_pin():
    client = TestClient(app)

    response = client.post("/api/admin/state", json={"pin": "0000"})

    assert response.status_code == 403


def test_admin_pin_lockout_after_repeated_failures(monkeypatch):
    monkeypatch.setattr(main_module, "ADMIN_PIN_MAX_ATTEMPTS", 2)
    monkeypatch.setattr(main_module, "ADMIN_PIN_FINDTIME_SECONDS", 600)
    monkeypatch.setattr(main_module, "ADMIN_PIN_LOCKOUT_SECONDS", 600)
    client = TestClient(app)

    first = client.post("/api/admin/state", json={"pin": "0000"})
    second = client.post("/api/admin/state", json={"pin": "0000"})
    locked = client.post("/api/admin/state", json={"pin": "1234"})

    assert first.status_code == 403
    assert second.status_code == 403
    assert locked.status_code == 429
    assert "Retry-After" in locked.headers


def test_admin_state_accepts_parent_pin_without_exposing_key():
    client = TestClient(app)

    response = client.post("/api/admin/state", json={"pin": "1234"})

    assert response.status_code == 200
    payload = response.json()
    assert "config" in payload
    assert "network" in payload
    assert "zerotier" in payload
    assert "storage" in payload
    assert "monitoring" in payload
    assert "youtube" in payload
    assert "history" in payload
    assert "approvals" in payload
    assert "blocked" in payload
    assert "usage" in payload
    assert "network_access" in payload
    assert "api_key" not in payload["youtube"]


def test_parent_config_can_change_parent_pin(monkeypatch, tmp_path):
    config_path = tmp_path / "config.json"
    original_config = main_module.config_service.load()
    config_path.write_text(original_config.model_dump_json(), encoding="utf-8")
    monkeypatch.setattr(main_module.config_service, "config_path", config_path)
    client = TestClient(app)

    response = client.put(
        "/api/parent/config",
        json={"pin": "1234", "config": original_config.model_dump(mode="json"), "parent_pin": "2468"},
    )

    assert response.status_code == 200
    assert client.post("/api/admin/state", json={"pin": "1234"}).status_code == 403
    assert client.post("/api/admin/state", json={"pin": "2468"}).status_code == 200
    saved_config = main_module.config_service.load()
    assert saved_config.parent.verify_pin("2468")
    assert not saved_config.parent.verify_pin("1234")


def test_parent_config_can_change_remote_pin(monkeypatch, tmp_path):
    config_path = tmp_path / "config.json"
    original_config = main_module.config_service.load()
    config_path.write_text(original_config.model_dump_json(), encoding="utf-8")
    monkeypatch.setattr(main_module.config_service, "config_path", config_path)
    client = TestClient(app)

    response = client.put(
        "/api/parent/config",
        json={"pin": "1234", "config": original_config.model_dump(mode="json"), "remote_pin": "2468"},
    )

    assert response.status_code == 200
    saved_config = main_module.config_service.load()
    assert saved_config.parent.verify_remote_pin("2468")
    assert not saved_config.parent.verify_remote_pin("2580")


def test_parent_config_rejects_matching_parent_and_viewing_pins(monkeypatch, tmp_path):
    config_path = tmp_path / "config.json"
    original_config = main_module.config_service.load()
    config_path.write_text(original_config.model_dump_json(), encoding="utf-8")
    monkeypatch.setattr(main_module.config_service, "config_path", config_path)
    client = TestClient(app)

    response = client.put(
        "/api/parent/config",
        json={
            "pin": "1234",
            "config": original_config.model_dump(mode="json"),
            "parent_pin": "2468",
            "view_pin": "2468",
        },
    )

    assert response.status_code == 400
    assert "different" in response.json()["detail"]


def test_parent_config_rejects_matching_remote_pin(monkeypatch, tmp_path):
    config_path = tmp_path / "config.json"
    original_config = main_module.config_service.load()
    config_path.write_text(original_config.model_dump_json(), encoding="utf-8")
    monkeypatch.setattr(main_module.config_service, "config_path", config_path)
    client = TestClient(app)

    response = client.put(
        "/api/parent/config",
        json={
            "pin": "1234",
            "config": original_config.model_dump(mode="json"),
            "remote_pin": "4321",
        },
    )

    assert response.status_code == 400
    assert "Remote PIN" in response.json()["detail"]


def test_parent_config_ignores_direct_pin_hash_overwrite(monkeypatch, tmp_path):
    config_path = tmp_path / "config.json"
    original_config = main_module.config_service.load()
    config_path.write_text(original_config.model_dump_json(), encoding="utf-8")
    monkeypatch.setattr(main_module.config_service, "config_path", config_path)
    payload_config = original_config.model_copy(deep=True)
    payload_config.parent.set_pin("9999")
    payload_config.parent.set_view_pin("8888")
    payload_config.parent.set_remote_pin("7777")
    client = TestClient(app)

    response = client.put(
        "/api/parent/config",
        json={"pin": "1234", "config": payload_config.model_dump(mode="json")},
    )

    assert response.status_code == 200
    saved_config = main_module.config_service.load()
    assert saved_config.parent.verify_pin("1234")
    assert not saved_config.parent.verify_pin("9999")
    assert not saved_config.parent.verify_view_pin("8888")
    assert not saved_config.parent.verify_remote_pin("7777")


def test_parent_storage_requires_valid_pin():
    client = TestClient(app)

    rejected = client.post("/api/parent/storage", json={"pin": "0000"})
    accepted = client.post("/api/parent/storage", json={"pin": "1234"})

    assert rejected.status_code == 403
    assert accepted.status_code == 200
    payload = accepted.json()
    assert payload["path"] == "/"
    assert payload["total_bytes"] >= payload["free_bytes"]
    assert payload["percent_used"] >= 0


def test_parent_monitoring_requires_valid_pin():
    client = TestClient(app)

    rejected = client.post("/api/parent/monitoring", json={"pin": "0000"})
    accepted = client.post("/api/parent/monitoring", json={"pin": "1234"})

    assert rejected.status_code == 403
    assert accepted.status_code == 200
    payload = accepted.json()
    assert "top_processes" in payload
    assert "hottest_process" in payload
    assert "temperature_c" in payload
    assert "throttled_state" in payload
    assert "gpu_render_percent" in payload


def test_gpu_render_percent_uses_gpu_stats_delta(tmp_path, monkeypatch):
    import app.main as main_module

    stats_path = tmp_path / "gpu_stats"
    monkeypatch.setattr(main_module, "GPU_STATS_PATH", stats_path)
    monkeypatch.setattr(main_module, "gpu_stats_sample", None)

    stats_path.write_text(
        "queue\ttimestamp\tjobs\truntime\n"
        "render\t1000\t10\t200\n",
        encoding="utf-8",
    )
    assert main_module.read_gpu_render_percent() is None

    stats_path.write_text(
        "queue\ttimestamp\tjobs\truntime\n"
        "render\t3000\t12\t700\n",
        encoding="utf-8",
    )
    assert main_module.read_gpu_render_percent() == 25.0


def test_terminal_controls_are_pin_protected():
    client = TestClient(app)

    terminal = client.post("/api/parent/terminal/start", json={"pin": "0000"})
    kiosk = client.post("/api/parent/kiosk/start", json={"pin": "0000"})
    restart = client.post("/api/parent/kiosk/restart", json={"pin": "0000"})
    reboot = client.post("/api/parent/system/reboot", json={"pin": "0000"})

    assert terminal.status_code == 403
    assert kiosk.status_code == 403
    assert restart.status_code == 403
    assert reboot.status_code == 403


def test_terminal_controls_use_kiosk_control_wrapper(monkeypatch):
    actions = []

    def fake_kiosk_control(action):
        actions.append(action)

    monkeypatch.setattr(main_module, "run_kiosk_control", fake_kiosk_control)
    client = TestClient(app)

    terminal = client.post("/api/parent/terminal/start", json={"pin": "1234"})
    kiosk = client.post("/api/parent/kiosk/start", json={"pin": "1234"})
    restart = client.post("/api/parent/kiosk/restart", json={"pin": "1234"})
    reboot = client.post("/api/parent/system/reboot", json={"pin": "1234"})

    assert terminal.status_code == 200
    assert kiosk.status_code == 200
    assert restart.status_code == 200
    assert reboot.status_code == 200
    assert actions == ["terminal", "kiosk", "restart-kiosk", "reboot"]


def test_kiosk_settings_link_to_shared_admin_interface():
    client = TestClient(app)

    response = client.get("/")

    assert response.status_code == 200
    assert 'href="/admin?source=kiosk"' in response.text
    assert 'id="settings"' not in response.text
    assert 'id="legacy-settings"' not in response.text
    assert "view-approval-form" in response.text
    assert 'id="keyboard"' in response.text
    assert "styles.css?v=20260927-01" in response.text
    assert "/static/app.js?v=" in response.text
    assert "/static/portal.css?v=" in response.text
    assert 'id="recently-watched"' in response.text
    assert 'id="favorite-videos"' in response.text


def test_remote_admin_includes_viewing_pin_control():
    client = TestClient(app)

    response = client.get("/admin")

    assert response.status_code == 200
    assert 'data-tab-target="security"' in response.text
    assert "Admin Access" in response.text
    assert "Viewing Approval PIN" in response.text
    assert "parent-pin" in response.text
    assert "view-pin" in response.text
    assert "Remote Control PIN" in response.text
    assert "remote-pin" in response.text
    assert "Time Limits" in response.text
    assert "YouTube Search" in response.text
    assert "YouTube API Key" in response.text
    assert "youtube-key-form" in response.text
    assert "Short video threshold" in response.text
    assert "Parent Approval Log" in response.text
    assert "Blocked Video Log" in response.text
    assert "Unmatched" in response.text
    assert "Default-Allow Gaps" in response.text
    assert "tab-nav" in response.text
    assert "Blocked Categories" in response.text
    assert "Debug Terminal" in response.text
    assert "restart-kiosk" in response.text
    assert "reboot-system" in response.text
    assert "Raspberry Pi Software" in response.text
    assert "update-system-software" in response.text
    assert "software-update-state" in response.text
    assert "software-update-log" in response.text
    assert "Display" in response.text
    assert "display-mode" in response.text
    assert "Sign out" in response.text
    assert "lock-admin" not in response.text
    assert "content-lan-toggle" in response.text
    assert "content-lan-url" in response.text
    assert "data-rule-filter=\"blocked_keywords\"" in response.text
    assert "data-rule-count=\"blocked_keywords\"" in response.text
    assert "wifi-form" in response.text
    assert "scan-wifi" in response.text
    assert "wifi-ssid" in response.text
    assert "wifi-password" in response.text
    assert "kiosk-home-link" in response.text
    assert "admin-keyboard" in response.text
    assert "admin.css?v=20260927-03" in response.text
    assert "admin.js?v=20260927-03" in response.text
    assert 'href="/remote"' in response.text
    assert 'id="admin-page-title"' in response.text


def test_admin_surface_uses_admin_as_default(monkeypatch):
    monkeypatch.setenv("KID_PORTAL_SURFACE", "admin")
    client = TestClient(app)

    response = client.get("/")

    assert response.status_code == 200
    assert "Admin" in response.text
    assert "login-form" in response.text


def test_default_sites_include_hd_rezka():
    config = json.loads(Path("config/kid-portal.json").read_text())

    assert {
        "domain": "nd.hdrezka.pl",
        "label": "HD Rezka",
        "url": "https://nd.hdrezka.pl/",
    } in config["allowed_sites"]
    assert "garri-potter.net" in config["web_allowlist"]


def test_admin_surface_blocks_content_routes(monkeypatch):
    monkeypatch.setenv("KID_PORTAL_SURFACE", "admin")
    client = TestClient(app)

    response = client.get("/youtube/watch/video-123")

    assert response.status_code == 404


def test_admin_surface_allows_remote(monkeypatch):
    monkeypatch.setenv("KID_PORTAL_SURFACE", "admin")
    client = TestClient(app)

    response = client.get("/remote")

    assert response.status_code == 200
    assert "Kid Portal Remote" in response.text


def test_remote_key_requires_valid_pin(monkeypatch):
    pressed = []

    class FakeRemoteControl:
        def press_key(self, key):
            pressed.append(key)

    monkeypatch.setattr(main_module, "remote_control_service", FakeRemoteControl())
    client = TestClient(app)

    admin_pin = client.post("/api/remote/key", json={"pin": "1234", "key": "up"})
    rejected = client.post("/api/remote/key", json={"pin": "0000", "key": "up"})
    accepted = client.post("/api/remote/key", json={"pin": "2580", "key": "up"})

    assert admin_pin.status_code == 403
    assert rejected.status_code == 403
    assert accepted.status_code == 200
    assert pressed == ["up"]


def test_remote_unlock_uses_remote_pin():
    client = TestClient(app)

    admin_pin = client.post("/api/remote/unlock", json={"pin": "1234"})
    remote_pin = client.post("/api/remote/unlock", json={"pin": "2580"})

    assert admin_pin.status_code == 403
    assert remote_pin.status_code == 200


def test_remote_key_rejects_unsupported_key(monkeypatch):
    class FakeRemoteControl:
        def press_key(self, key):
            raise ValueError("Unsupported remote key")

    monkeypatch.setattr(main_module, "remote_control_service", FakeRemoteControl())
    client = TestClient(app)

    response = client.post("/api/remote/key", json={"pin": "2580", "key": "ctrl_l"})

    assert response.status_code == 400


def test_remote_text_requires_valid_pin(monkeypatch):
    typed = []

    class FakeRemoteControl:
        def type_text(self, text):
            typed.append(text)

    monkeypatch.setattr(main_module, "remote_control_service", FakeRemoteControl())
    client = TestClient(app)

    rejected = client.post("/api/remote/type", json={"pin": "0000", "text": "bluey"})
    accepted = client.post("/api/remote/type", json={"pin": "2580", "text": "bluey"})

    assert rejected.status_code == 403
    assert accepted.status_code == 200
    assert typed == ["bluey"]


def test_remote_pointer_requires_remote_pin(monkeypatch):
    actions = []

    class FakeRemoteControl:
        def control_pointer(self, action):
            actions.append(action)

    monkeypatch.setattr(main_module, "remote_control_service", FakeRemoteControl())
    client = TestClient(app)

    rejected = client.post("/api/remote/pointer", json={"pin": "1234", "action": "left"})
    accepted = client.post("/api/remote/pointer", json={"pin": "2580", "action": "click"})

    assert rejected.status_code == 403
    assert accepted.status_code == 200
    assert actions == ["click"]


def test_remote_pointer_rejects_unsupported_action(monkeypatch):
    class FakeRemoteControl:
        def control_pointer(self, action):
            raise ValueError("Unsupported pointer action")

    monkeypatch.setattr(main_module, "remote_control_service", FakeRemoteControl())
    client = TestClient(app)

    response = client.post("/api/remote/pointer", json={"pin": "2580", "action": "drag"})

    assert response.status_code == 400


def test_network_access_update_requires_valid_pin():
    client = TestClient(app)

    response = client.post("/api/parent/network-access", json={"pin": "0000", "enabled": True})

    assert response.status_code == 403


def test_display_update_requires_valid_pin():
    client = TestClient(app)

    response = client.post("/api/parent/display", json={"pin": "0000", "mode": "4k"})

    assert response.status_code == 403


def test_display_update_saves_and_applies(monkeypatch, tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text(main_module.config_service.load().model_dump_json(), encoding="utf-8")
    monkeypatch.setattr(main_module.config_service, "config_path", config_path)

    class FakeDisplayManager:
        def apply(self, mode):
            assert mode == "4k"
            return DisplayStatus(configured_mode=mode, current_resolution="3840x2160")

    monkeypatch.setattr(main_module, "display_manager", FakeDisplayManager())
    client = TestClient(app)

    response = client.post("/api/parent/display", json={"pin": "1234", "mode": "4k"})

    assert response.status_code == 200
    assert response.json()["current_resolution"] == "3840x2160"
    assert main_module.config_service.load().display.mode == "4k"


def test_display_update_rejects_unknown_mode():
    client = TestClient(app)

    response = client.post("/api/parent/display", json={"pin": "1234", "mode": "720p"})

    assert response.status_code == 400


def test_software_update_requires_valid_pin(monkeypatch):
    requests = []

    class FakePath:
        parent = None

        def __init__(self):
            self.parent = self

        def mkdir(self, parents=False, exist_ok=False):
            requests.append(("mkdir", parents, exist_ok))

        def write_text(self, value, encoding=None):
            requests.append(("write", value, encoding))

    monkeypatch.setattr(main_module, "SOFTWARE_UPDATE_REQUEST_PATH", FakePath())
    client = TestClient(app)

    rejected = client.post("/api/parent/software/update", json={"pin": "0000"})
    accepted = client.post("/api/parent/software/update", json={"pin": "1234"})

    assert rejected.status_code == 403
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "software_update_started"
    assert requests[0] == ("mkdir", True, True)
    assert requests[1][0] == "write"
    assert requests[1][1].startswith("start ")


def test_software_update_status_requires_pin_and_returns_log(monkeypatch, tmp_path):
    log_path = tmp_path / "software-update.log"
    log_path.write_text("apt-get update\napt-get full-upgrade\nfinished\n", encoding="utf-8")
    monkeypatch.setattr(main_module, "SOFTWARE_UPDATE_LOG_PATH", log_path)
    monkeypatch.setattr(main_module, "is_software_update_running", lambda: True)
    client = TestClient(app)

    rejected = client.post("/api/parent/software/update/status", json={"pin": "0000"})
    accepted = client.post("/api/parent/software/update/status", json={"pin": "1234"})

    assert rejected.status_code == 403
    assert accepted.status_code == 200
    assert accepted.json()["running"] is True
    assert accepted.json()["exists"] is True
    assert accepted.json()["log_path"] == str(log_path)
    assert "apt-get full-upgrade" in accepted.json()["log"]


def test_youtube_key_update_requires_valid_pin():
    client = TestClient(app)

    response = client.put("/api/parent/youtube/key", json={"pin": "0000", "api_key": "A" * 30})

    assert response.status_code == 403


def test_youtube_key_update_saves_without_exposing_key(monkeypatch):
    class FakeYouTubeKeyManager:
        def set_key(self, api_key):
            assert api_key == "A" * 30
            return YouTubeKeyUpdateResult(status="saved")

    class FakeYouTubeService:
        def status(self):
            return {"configured": True, "mode": "live", "source": "/etc/kid-portal/youtube-api-key.txt"}

    class FakeSearchCache:
        def __init__(self):
            self.cleared = False

        def clear(self):
            self.cleared = True

    cache = FakeSearchCache()
    monkeypatch.setattr(main_module, "youtube_key_manager", FakeYouTubeKeyManager())
    monkeypatch.setattr(main_module, "youtube_service", FakeYouTubeService())
    monkeypatch.setattr(main_module, "youtube_search_cache_service", cache)
    client = TestClient(app)

    response = client.put("/api/parent/youtube/key", json={"pin": "1234", "api_key": "A" * 30})

    assert response.status_code == 200
    payload = response.json()
    assert payload["youtube"]["configured"] is True
    assert "api_key" not in payload
    assert "A" * 30 not in response.text
    assert cache.cleared is True


def test_youtube_key_update_rejects_short_key():
    client = TestClient(app)

    response = client.put("/api/parent/youtube/key", json={"pin": "1234", "api_key": "short"})

    assert response.status_code == 400


def test_youtube_key_clear_uses_pin(monkeypatch):
    class FakeYouTubeKeyManager:
        def clear_key(self):
            return YouTubeKeyUpdateResult(status="cleared")

    class FakeYouTubeService:
        def status(self):
            return {"configured": False, "mode": "demo", "source": "none"}

    class FakeSearchCache:
        def __init__(self):
            self.cleared = False

        def clear(self):
            self.cleared = True

    cache = FakeSearchCache()
    monkeypatch.setattr(main_module, "youtube_key_manager", FakeYouTubeKeyManager())
    monkeypatch.setattr(main_module, "youtube_service", FakeYouTubeService())
    monkeypatch.setattr(main_module, "youtube_search_cache_service", cache)
    client = TestClient(app)

    response = client.request("DELETE", "/api/parent/youtube/key", json={"pin": "1234"})

    assert response.status_code == 200
    assert response.json()["youtube"]["mode"] == "demo"
    assert cache.cleared is True


def test_wifi_controls_require_valid_pin():
    client = TestClient(app)

    response = client.post("/api/parent/wifi/scan", json={"pin": "0000"})

    assert response.status_code == 403


def test_wifi_scan_returns_networks(monkeypatch):
    class FakeWifiManager:
        def scan(self):
            return [WifiNetwork(ssid="Home", signal=90, security="WPA2", connected=True)]

    monkeypatch.setattr(main_module, "wifi_manager", FakeWifiManager())
    client = TestClient(app)

    response = client.post("/api/parent/wifi/scan", json={"pin": "1234"})

    assert response.status_code == 200
    assert response.json()["networks"][0]["ssid"] == "Home"


def test_wifi_connect_uses_pin(monkeypatch):
    class FakeWifiManager:
        def connect(self, ssid, password=None):
            assert ssid == "Home"
            assert password == "secret"
            return WifiConnectResult(status="connecting", message="ok")

    monkeypatch.setattr(main_module, "wifi_manager", FakeWifiManager())
    client = TestClient(app)

    response = client.post("/api/parent/wifi/connect", json={"pin": "1234", "ssid": "Home", "password": "secret"})

    assert response.status_code == 200
    assert response.json()["status"] == "connecting"


def test_wifi_status_uses_pin(monkeypatch):
    class FakeWifiManager:
        def status(self):
            return WifiStatus(state="100 (connected)", connection="Home")

    monkeypatch.setattr(main_module, "wifi_manager", FakeWifiManager())
    client = TestClient(app)

    response = client.post("/api/parent/wifi/status", json={"pin": "1234"})

    assert response.status_code == 200
    assert response.json()["connection"] == "Home"


def test_admin_surface_proxies_wifi_status(monkeypatch):
    async def fake_proxy(path, payload):
        assert path == "/api/parent/wifi/status"
        assert payload == {"pin": "1234"}
        return {"state": "100 (connected)", "connection": "Home"}

    monkeypatch.setenv("KID_PORTAL_SURFACE", "admin")
    monkeypatch.setattr(main_module, "proxy_wifi_request", fake_proxy)
    client = TestClient(app)

    response = client.post("/api/parent/wifi/status", json={"pin": "1234"})

    assert response.status_code == 200
    assert response.json()["connection"] == "Home"


def test_youtube_approval_uses_separate_viewing_pin(monkeypatch):
    approval_log = FakeApprovalLog()
    insights = FakeFilterInsights()
    monkeypatch.setattr(main_module, "youtube_service", FakeYouTubeLookup({"abc123": video_candidate("abc123")}))
    monkeypatch.setattr(main_module, "youtube_approval_log_service", approval_log)
    monkeypatch.setattr(main_module, "filter_insights_service", insights)
    client = TestClient(app)

    parent_pin = client.post("/api/youtube/approval/unlock", json={"pin": "1234", "video_id": "abc123"})
    view_pin = client.post("/api/youtube/approval/unlock", json={"pin": "4321", "video_id": "abc123"})

    assert parent_pin.status_code == 403
    assert view_pin.status_code == 200
    assert view_pin.json()["watch_url"] == "/youtube/watch/abc123"
    assert [entry.video.video_id for entry in approval_log.entries] == ["abc123"]
    assert insights.approvals == [("Safe Learning", "Science lesson for kids")]


def test_youtube_search_logs_blocked_results(monkeypatch):
    class FakeYouTubeService:
        def status(self):
            return {"configured": True, "mode": "live", "source": "test"}

        async def search(self, q, limit, safe_search):
            return [video_candidate("blocked-123", title="Extreme prank challenge")]

    blocked_log = FakeBlockedLog()
    monkeypatch.setattr(main_module, "youtube_service", FakeYouTubeService())
    monkeypatch.setattr(main_module, "youtube_search_cache_service", FakeSearchCache())
    monkeypatch.setattr(main_module, "search_history_service", FakeSearchHistory())
    monkeypatch.setattr(main_module, "youtube_blocked_log_service", blocked_log)
    client = TestClient(app)

    response = client.get("/api/youtube/search?q=prank")

    assert response.status_code == 200
    payload = response.json()
    assert payload["results"][0]["decision"] == "BLOCK"
    assert [entry.video.video_id for entry in blocked_log.entries] == ["blocked-123"]


def test_admin_history_clear_requires_valid_pin():
    client = TestClient(app)

    response = client.post("/api/admin/youtube/history/clear", json={"pin": "0000"})

    assert response.status_code == 403


def test_public_history_delete_requires_valid_pin():
    client = TestClient(app)

    missing_pin = client.delete("/api/youtube/history")
    invalid_pin = client.request("DELETE", "/api/youtube/history", json={"pin": "0000"})

    assert missing_pin.status_code == 422
    assert invalid_pin.status_code == 403


def test_thumbnail_proxy_rejects_unapproved_hosts():
    client = TestClient(app)

    response = client.get("/api/youtube/thumbnail", params={"url": "https://example.com/image.jpg"})

    assert response.status_code == 400


def test_watch_page_sandboxes_youtube_embed(monkeypatch):
    monkeypatch.setattr(main_module, "youtube_service", FakeYouTubeLookup({"video-123": video_candidate("video-123")}))
    client = TestClient(app)

    response = client.get("/youtube/watch/video-123")

    assert response.status_code == 200
    assert "sandbox=\"allow-scripts allow-same-origin allow-presentation\"" in response.text
    assert "allowfullscreen" in response.text
    assert "fs=1" in response.text
    assert "enablejsapi=1" in response.text
    assert "guardCurrentVideo" in response.text
    assert "/api/usage/playback/heartbeat" in response.text


def test_watch_resume_only_uses_in_range_offsets(monkeypatch):
    monkeypatch.setattr(main_module, "youtube_service", FakeYouTubeLookup({"video-123": video_candidate("video-123")}))
    client = TestClient(app)

    resumed = client.get("/youtube/watch/video-123?start=90")
    finished = client.get("/youtube/watch/video-123?start=600")

    assert resumed.status_code == finished.status_code == 200
    assert "&start=90" in resumed.text
    assert "Science lesson for kids" in resumed.text
    assert "&start=" not in finished.text


def test_watch_page_blocks_filtered_video(monkeypatch):
    blocked_log = FakeBlockedLog()
    monkeypatch.setattr(
        main_module,
        "youtube_service",
        FakeYouTubeLookup({"video-123": video_candidate("video-123", title="Extreme prank challenge")}),
    )
    monkeypatch.setattr(main_module, "youtube_blocked_log_service", blocked_log)
    client = TestClient(app)

    response = client.get("/youtube/watch/video-123?start=90")

    assert response.status_code == 200
    assert "This video is blocked by Kid Portal filters." in response.text
    assert "youtube-nocookie.com/embed/video-123" not in response.text
    assert 'data-video-metadata="{}"' in response.text
    assert [entry.video.video_id for entry in blocked_log.entries] == ["video-123"]


def test_watch_page_requires_parent_approval_for_default_decision(monkeypatch):
    approval_log = FakeApprovalLog()
    insights = FakeFilterInsights()
    monkeypatch.setattr(
        main_module,
        "youtube_service",
        FakeYouTubeLookup(
            {
                "unknown-123": VideoCandidate(
                    video_id="unknown-123",
                    title="Plain cartoon",
                    description="",
                    channel_id="plain-channel",
                    channel_title="Plain Channel",
                    category=None,
                    duration_seconds=600,
                )
            }
        ),
    )
    monkeypatch.setattr(main_module, "youtube_approval_log_service", approval_log)
    monkeypatch.setattr(main_module, "filter_insights_service", insights)
    client = TestClient(app)

    direct = client.get("/youtube/watch/unknown-123")
    unlocked = client.post("/api/youtube/approval/unlock", json={"pin": "4321", "video_id": "unknown-123"})
    approved = client.get("/youtube/watch/unknown-123")

    assert direct.status_code == 200
    assert "Parent approval is required for this video." in direct.text
    assert unlocked.status_code == 200
    assert approved.status_code == 200
    assert "youtube-nocookie.com/embed/unknown-123" in approved.text


def test_playback_usage_api_tracks_active_play(tmp_path, monkeypatch):
    monkeypatch.setattr(main_module, "usage_tracker_service", UsageTrackerService(tmp_path / "usage.json"))
    client = TestClient(app)

    started = client.post("/api/usage/playback/start", json={"video_id": "video-123"})

    assert started.status_code == 200
    session_id = started.json()["session_id"]
    heartbeat = client.post(
        "/api/usage/playback/heartbeat",
        json={"session_id": session_id, "state": "playing"},
    )
    stopped = client.post("/api/usage/playback/stop", json={"session_id": session_id})

    assert heartbeat.status_code == 200
    assert "usage" in heartbeat.json()
    assert stopped.status_code == 200
