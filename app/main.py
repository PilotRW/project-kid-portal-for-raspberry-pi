import json
import os
import re
import shutil
import subprocess
import time
from html import escape
from pathlib import Path
from urllib.parse import urlparse

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.services.config_service import ConfigService, PortalConfig
from app.services.display_manager import DisplayManager, DisplayStatus
from app.services.filter_insights import FilterInsightsService
from app.services.filtering_engine import Decision, EvaluatedVideo, FilteringEngine, VideoCandidate
from app.services.network_info import NetworkInfoService
from app.services.policy_manager import PolicyManager
from app.services.remote_control import RemoteControlService
from app.services.search_history import SearchHistoryService
from app.services.usage_tracker import UsageTrackerService
from app.services.wifi_manager import WifiConnectResult, WifiManager, WifiNetwork, WifiStatus
from app.services.zerotier_status import ZeroTierStatusService
from app.services.youtube_api import YouTubeApiError, YouTubeApiService
from app.services.youtube_approval_log import YouTubeApprovalLogService
from app.services.youtube_blocked_log import YouTubeBlockedLogService
from app.services.youtube_key_manager import YouTubeKeyManager, YouTubeKeyUpdateResult
from app.services.youtube_search_cache import YouTubeSearchCacheService

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

config_service = ConfigService()
youtube_service = YouTubeApiService()
search_history_service = SearchHistoryService()
youtube_search_cache_service = YouTubeSearchCacheService()
youtube_approval_log_service = YouTubeApprovalLogService()
youtube_blocked_log_service = YouTubeBlockedLogService()
filter_insights_service = FilterInsightsService()
network_info_service = NetworkInfoService()
zerotier_status_service = ZeroTierStatusService()
usage_tracker_service = UsageTrackerService()
wifi_manager = WifiManager()
display_manager = DisplayManager()
youtube_key_manager = YouTubeKeyManager()
remote_control_service = RemoteControlService()
THUMBNAIL_HOSTS = {"i.ytimg.com", "s.ytimg.com"}
YOUTUBE_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,32}$")
NETWORK_ACCESS_REQUEST_PATH = Path(os.environ.get("KID_PORTAL_NETWORK_ACCESS_REQUEST", "/run/kid-portal/network-access.request"))
NETWORK_ACCESS_STATE_PATH = Path(os.environ.get("KID_PORTAL_NETWORK_ACCESS_STATE", "/run/kid-portal/network-access.state"))
SOFTWARE_UPDATE_REQUEST_PATH = Path(os.environ.get("KID_PORTAL_SOFTWARE_UPDATE_REQUEST", "/run/kid-portal/software-update.request"))
SOFTWARE_UPDATE_LOG_PATH = Path(os.environ.get("KID_PORTAL_SOFTWARE_UPDATE_LOG", "/var/log/kid-portal-software-update.log"))
GPU_STATS_PATH = Path(os.environ.get("KID_PORTAL_GPU_STATS_PATH", "/sys/class/drm/card0/device/gpu_stats"))
KIOSK_INTERNAL_URL = os.environ.get("KID_PORTAL_KIOSK_INTERNAL_URL", "http://127.0.0.1:8080").rstrip("/")
ADMIN_PIN_MAX_ATTEMPTS = int(os.environ.get("KID_PORTAL_ADMIN_PIN_MAX_ATTEMPTS", "8"))
ADMIN_PIN_FINDTIME_SECONDS = int(os.environ.get("KID_PORTAL_ADMIN_PIN_FINDTIME_SECONDS", "600"))
ADMIN_PIN_LOCKOUT_SECONDS = int(os.environ.get("KID_PORTAL_ADMIN_PIN_LOCKOUT_SECONDS", "600"))
VIEWING_APPROVAL_SECONDS = int(os.environ.get("KID_PORTAL_VIEWING_APPROVAL_SECONDS", "1800"))
admin_pin_attempts: dict[str, dict[str, object]] = {}
approved_youtube_videos: dict[str, float] = {}
gpu_stats_sample: tuple[int, int] | None = None

app = FastAPI(title="Kid Portal", version="0.1.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class ParentConfigUpdate(BaseModel):
    pin: str
    config: PortalConfig
    parent_pin: str | None = None
    view_pin: str | None = None
    remote_pin: str | None = None


class ParentPinRequest(BaseModel):
    pin: str


class ViewPinRequest(BaseModel):
    pin: str
    video_id: str


class PlaybackStartRequest(BaseModel):
    video_id: str


class PlaybackHeartbeatRequest(BaseModel):
    session_id: str
    state: str = "paused"


class PlaybackStopRequest(BaseModel):
    session_id: str


class StorageInfo(BaseModel):
    path: str
    total_bytes: int
    used_bytes: int
    free_bytes: int
    percent_used: float


class ProcessInfo(BaseModel):
    pid: int
    user: str
    cpu_percent: float
    memory_percent: float
    command: str
    args: str


class SystemMonitoring(BaseModel):
    top_processes: list[ProcessInfo]
    hottest_process: ProcessInfo | None
    temperature_c: float | None = None
    throttled_state: str | None = None
    gpu_render_percent: float | None = None


class SystemActionResult(BaseModel):
    status: str


class SoftwareUpdateStatus(BaseModel):
    running: bool
    log: str
    log_path: str
    exists: bool


class NetworkAccessState(BaseModel):
    content_port: int = 8080
    content_lan_enabled: bool
    admin_port: int = 80


class NetworkAccessUpdate(ParentPinRequest):
    enabled: bool


class DisplayModeUpdate(ParentPinRequest):
    mode: str


class YouTubeKeyUpdate(ParentPinRequest):
    api_key: str


class WifiConnectRequest(ParentPinRequest):
    ssid: str
    password: str | None = None


class RemoteKeyRequest(ParentPinRequest):
    key: str


class RemoteTextRequest(ParentPinRequest):
    text: str


class RemotePointerRequest(ParentPinRequest):
    action: str


ADMIN_SURFACE_ALLOWED_PATHS = {
    "/",
    "/admin",
    "/remote",
    "/api/admin/state",
    "/api/admin/youtube/history/clear",
    "/api/remote/unlock",
    "/api/remote/key",
    "/api/remote/pointer",
    "/api/remote/type",
    "/api/parent/youtube/key",
    "/api/parent/config",
    "/api/parent/network-access",
    "/api/parent/display",
    "/api/parent/storage",
    "/api/parent/monitoring",
    "/api/parent/wifi/status",
    "/api/parent/wifi/scan",
    "/api/parent/wifi/connect",
    "/api/parent/terminal/start",
    "/api/parent/kiosk/start",
    "/api/parent/kiosk/restart",
    "/api/parent/system/reboot",
    "/api/parent/software/update",
    "/api/parent/software/update/status",
}
ADMIN_SURFACE_ALLOWED_PREFIXES = ("/static/admin.", "/static/remote.")


def is_admin_surface() -> bool:
    return os.environ.get("KID_PORTAL_SURFACE") == "admin"


def is_admin_surface_path_allowed(path: str) -> bool:
    return path in ADMIN_SURFACE_ALLOWED_PATHS or path.startswith(ADMIN_SURFACE_ALLOWED_PREFIXES)


async def proxy_wifi_request(path: str, payload: dict[str, object]) -> object:
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(f"{KIOSK_INTERNAL_URL}{path}", json=payload)
    except httpx.RequestError as error:
        raise HTTPException(status_code=503, detail="The local kiosk service is unavailable.") from error

    if response.is_error:
        try:
            detail = response.json().get("detail")
        except (ValueError, AttributeError):
            detail = None
        raise HTTPException(status_code=response.status_code, detail=detail or "Wi-Fi operation failed.")
    return response.json()


@app.middleware("http")
async def restrict_admin_surface(request: Request, call_next):
    if is_admin_surface() and request.method != "OPTIONS" and not is_admin_surface_path_allowed(request.url.path):
        return Response(status_code=404)
    return await call_next(request)


def client_identifier(request: Request | None) -> str:
    if request is None or request.client is None:
        return "local"
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for:
        return forwarded_for.split(",", 1)[0].strip()
    return request.client.host


def check_admin_pin_lockout(client_id: str) -> None:
    attempt = admin_pin_attempts.get(client_id)
    if not attempt:
        return
    locked_until = float(attempt.get("locked_until") or 0)
    now = time.time()
    if locked_until > now:
        retry_after = max(1, int(locked_until - now))
        raise HTTPException(
            status_code=429,
            detail=f"Too many invalid PIN attempts. Try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )
    if locked_until:
        admin_pin_attempts.pop(client_id, None)


def record_admin_pin_failure(client_id: str) -> None:
    now = time.time()
    attempt = admin_pin_attempts.setdefault(client_id, {"failures": [], "locked_until": 0.0})
    failures = [
        float(item)
        for item in attempt.get("failures", [])
        if now - float(item) <= ADMIN_PIN_FINDTIME_SECONDS
    ]
    failures.append(now)
    attempt["failures"] = failures
    if len(failures) >= ADMIN_PIN_MAX_ATTEMPTS:
        attempt["locked_until"] = now + ADMIN_PIN_LOCKOUT_SECONDS


def reset_admin_pin_failures(client_id: str) -> None:
    admin_pin_attempts.pop(client_id, None)


def verify_parent_pin(pin: str, request: Request | None = None) -> PortalConfig:
    client_id = client_identifier(request)
    check_admin_pin_lockout(client_id)
    config = get_config()
    if not config.parent.verify_pin(pin):
        record_admin_pin_failure(client_id)
        raise HTTPException(status_code=403, detail="Invalid PIN")
    reset_admin_pin_failures(client_id)
    return config


def verify_view_pin(pin: str) -> PortalConfig:
    config = get_config()
    if not config.parent.verify_view_pin(pin):
        raise HTTPException(status_code=403, detail="Invalid viewing PIN")
    return config


def verify_remote_pin(pin: str) -> PortalConfig:
    config = get_config()
    if not config.parent.verify_remote_pin(pin):
        raise HTTPException(status_code=403, detail="Invalid remote PIN")
    return config


def validate_new_pin(label: str, pin: str) -> None:
    if len(pin) < 4 or len(pin) > 12 or not pin.isdigit():
        raise HTTPException(status_code=400, detail=f"{label} PIN must be 4-12 digits")


def get_config() -> PortalConfig:
    return config_service.load()


def run_software_update() -> None:
    SOFTWARE_UPDATE_REQUEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    SOFTWARE_UPDATE_REQUEST_PATH.write_text(f"start {int(time.time())}\n", encoding="utf-8")


def is_software_update_running() -> bool:
    try:
        output = subprocess.check_output(["ps", "-eo", "args"], text=True, timeout=10)
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return False
    return any("/usr/local/sbin/kid-portal-software-update" in line for line in output.splitlines())


def read_software_update_status(max_bytes: int = 24000) -> SoftwareUpdateStatus:
    exists = SOFTWARE_UPDATE_LOG_PATH.exists()
    log = ""
    if exists:
        try:
            with SOFTWARE_UPDATE_LOG_PATH.open("rb") as handle:
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                handle.seek(max(0, size - max_bytes))
                log = handle.read().decode("utf-8", errors="replace")
            if size > max_bytes:
                log = "... earlier output omitted ...\n" + log
        except OSError as error:
            log = f"Unable to read software update log: {error}"
    return SoftwareUpdateStatus(
        running=is_software_update_running(),
        log=log,
        log_path=str(SOFTWARE_UPDATE_LOG_PATH),
        exists=exists,
    )


def run_kiosk_control(action: str) -> None:
    subprocess.run(["sudo", "-n", "/usr/local/sbin/kid-portal-kiosk-control", action], check=True, timeout=60)


def read_storage_info() -> StorageInfo:
    usage = shutil.disk_usage("/")
    used = usage.total - usage.free
    return StorageInfo(
        path="/",
        total_bytes=usage.total,
        used_bytes=used,
        free_bytes=usage.free,
        percent_used=round((used / usage.total) * 100, 1) if usage.total else 0,
    )


def read_system_monitoring() -> SystemMonitoring:
    temperature_c = read_temperature_c()
    throttled_state = read_throttled_state()
    gpu_render_percent = read_gpu_render_percent()
    try:
        output = subprocess.check_output(
            ["ps", "-eo", "pid,user,pcpu,pmem,comm,args", "--sort=-pcpu"],
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return SystemMonitoring(
            top_processes=[],
            hottest_process=None,
            temperature_c=temperature_c,
            throttled_state=throttled_state,
            gpu_render_percent=gpu_render_percent,
        )
    rows = []
    for line in output.splitlines()[1:11]:
        parts = line.split(None, 5)
        if len(parts) < 6:
            continue
        pid, user, cpu, memory, command, args = parts
        rows.append(
            ProcessInfo(
                pid=int(pid),
                user=user,
                cpu_percent=float(cpu),
                memory_percent=float(memory),
                command=command,
                args=args,
            )
        )
    return SystemMonitoring(
        top_processes=rows,
        hottest_process=rows[0] if rows else None,
        temperature_c=temperature_c,
        throttled_state=throttled_state,
        gpu_render_percent=gpu_render_percent,
    )


def read_temperature_c() -> float | None:
    try:
        output = subprocess.check_output(["vcgencmd", "measure_temp"], text=True, timeout=5).strip()
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None
    prefix = "temp="
    suffix = "'C"
    if not output.startswith(prefix) or not output.endswith(suffix):
        return None
    try:
        return float(output.removeprefix(prefix).removesuffix(suffix))
    except ValueError:
        return None


def read_throttled_state() -> str | None:
    try:
        output = subprocess.check_output(["vcgencmd", "get_throttled"], text=True, timeout=5).strip()
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None
    return output.split("=", 1)[1] if "=" in output else output


def read_gpu_render_percent() -> float | None:
    global gpu_stats_sample
    sample = read_gpu_render_sample(GPU_STATS_PATH)
    if sample is None:
        gpu_stats_sample = None
        return None
    previous = gpu_stats_sample
    gpu_stats_sample = sample
    if previous is None:
        return None
    previous_timestamp, previous_runtime = previous
    timestamp, runtime = sample
    elapsed = timestamp - previous_timestamp
    busy = runtime - previous_runtime
    if elapsed <= 0 or busy < 0:
        return None
    return round(max(0, min(100, (busy / elapsed) * 100)), 1)


def read_gpu_render_sample(path: Path) -> tuple[int, int] | None:
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return None
    timestamp: int | None = None
    render_runtime: int | None = None
    for line in content.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        if parts[0] == "render":
            try:
                timestamp = int(parts[1])
                render_runtime = int(parts[3])
            except ValueError:
                return None
            break
    if timestamp is None or render_runtime is None:
        return None
    return timestamp, render_runtime


def read_network_access_state() -> NetworkAccessState:
    try:
        state = NETWORK_ACCESS_STATE_PATH.read_text(encoding="utf-8").strip()
    except OSError:
        return NetworkAccessState(content_lan_enabled=False)
    return NetworkAccessState(content_lan_enabled=state == "enabled")


def set_network_access_state(enabled: bool) -> NetworkAccessState:
    NETWORK_ACCESS_REQUEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    NETWORK_ACCESS_REQUEST_PATH.write_text("enabled\n" if enabled else "disabled\n", encoding="utf-8")
    return NetworkAccessState(content_lan_enabled=enabled)


def render_watch_page(
    video_id: str,
    limit_reached: bool = False,
    blocked_message: str | None = None,
    evaluated: EvaluatedVideo | None = None,
    start: int = 0,
) -> str:
    safe_video_id = escape(video_id, quote=True)
    iframe_src = "" if limit_reached or blocked_message else (
        f"https://www.youtube-nocookie.com/embed/{safe_video_id}"
        "?autoplay=1&rel=0&modestbranding=1&playsinline=1&disablekb=1&fs=1&enablejsapi=1&origin=http://127.0.0.1:8080"
    )
    metadata = {}
    if iframe_src and evaluated:
        metadata = evaluated.video.model_dump(
            include={"video_id", "title", "channel_title", "thumbnail_url", "duration_seconds"}
        )
        metadata["requires_approval"] = evaluated.decision == Decision.REQUIRE_PARENT_APPROVAL
        duration = evaluated.video.duration_seconds or 0
        if 5 <= start < duration - 5:
            iframe_src += f"&start={start}"
    return (
        (STATIC_DIR / "watch.html")
        .read_text(encoding="utf-8")
        .replace("__VIDEO_ID__", safe_video_id)
        .replace("__IFRAME_SRC__", iframe_src)
        .replace("__LIMIT_REACHED__", "true" if limit_reached else "false")
        .replace("__BLOCKED_MESSAGE_JSON__", json.dumps(blocked_message or ""))
        .replace("__VIDEO_METADATA__", escape(json.dumps(metadata), quote=True))
    )


def approve_youtube_video(video_id: str) -> None:
    approved_youtube_videos[video_id] = time.time() + VIEWING_APPROVAL_SECONDS


def is_youtube_video_approved(video_id: str) -> bool:
    expires_at = approved_youtube_videos.get(video_id)
    if not expires_at:
        return False
    if expires_at <= time.time():
        approved_youtube_videos.pop(video_id, None)
        return False
    return True


async def load_youtube_candidate(video_id: str) -> VideoCandidate | None:
    cached = youtube_search_cache_service.find_video(video_id)
    if cached:
        return cached
    try:
        return await youtube_service.get_video(video_id)
    except YouTubeApiError as error:
        raise HTTPException(status_code=503, detail=error.detail) from error


async def evaluate_youtube_video_for_playback(video_id: str) -> EvaluatedVideo:
    if not YOUTUBE_VIDEO_ID_RE.match(video_id):
        raise HTTPException(status_code=400, detail="Invalid YouTube video id")
    candidate = await load_youtube_candidate(video_id)
    if not candidate:
        raise HTTPException(status_code=404, detail="YouTube video is not available")
    return FilteringEngine(get_config().filtering).evaluate_video(candidate)


@app.get("/", response_class=HTMLResponse)
async def home() -> str:
    if is_admin_surface():
        return (STATIC_DIR / "admin.html").read_text(encoding="utf-8")
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")


@app.get("/admin", response_class=HTMLResponse)
async def admin() -> str:
    return (STATIC_DIR / "admin.html").read_text(encoding="utf-8")


@app.get("/remote", response_class=HTMLResponse)
async def remote() -> str:
    return (STATIC_DIR / "remote.html").read_text(encoding="utf-8")


@app.get("/api/config")
async def read_config() -> PortalConfig:
    return get_config()


@app.put("/api/config")
async def write_config(config: PortalConfig) -> dict[str, str]:
    config_service.save(config)
    return {"status": "saved"}


@app.put("/api/parent/config")
async def write_parent_config(update: ParentConfigUpdate, http_request: Request) -> dict[str, str]:
    verify_parent_pin(update.pin, http_request)
    current_config = get_config()
    parent_pin = update.parent_pin.strip() if update.parent_pin else ""
    view_pin = update.view_pin.strip() if update.view_pin else ""
    remote_pin = update.remote_pin.strip() if update.remote_pin else ""

    if parent_pin:
        validate_new_pin("Parent", parent_pin)
    if view_pin:
        validate_new_pin("Viewing", view_pin)
    if remote_pin:
        validate_new_pin("Remote", remote_pin)

    if parent_pin and view_pin and parent_pin == view_pin:
        raise HTTPException(status_code=400, detail="Parent PIN and viewing PIN must be different")
    if parent_pin and remote_pin and parent_pin == remote_pin:
        raise HTTPException(status_code=400, detail="Parent PIN and remote PIN must be different")
    if view_pin and remote_pin and view_pin == remote_pin:
        raise HTTPException(status_code=400, detail="Viewing PIN and remote PIN must be different")

    if parent_pin and current_config.parent.verify_view_pin(parent_pin):
        raise HTTPException(status_code=400, detail="Parent PIN must be different from viewing PIN")
    if parent_pin and current_config.parent.verify_remote_pin(parent_pin):
        raise HTTPException(status_code=400, detail="Parent PIN must be different from remote PIN")

    if view_pin and current_config.parent.verify_pin(view_pin):
        raise HTTPException(status_code=400, detail="Viewing PIN must be different from parent PIN")
    if view_pin and current_config.parent.verify_remote_pin(view_pin):
        raise HTTPException(status_code=400, detail="Viewing PIN must be different from remote PIN")

    if remote_pin and current_config.parent.verify_pin(remote_pin):
        raise HTTPException(status_code=400, detail="Remote PIN must be different from parent PIN")
    if remote_pin and current_config.parent.verify_view_pin(remote_pin):
        raise HTTPException(status_code=400, detail="Remote PIN must be different from viewing PIN")

    update.config.parent.pin_sha256 = current_config.parent.pin_sha256
    update.config.parent.view_pin_sha256 = current_config.parent.view_pin_sha256
    update.config.parent.remote_pin_sha256 = current_config.parent.remote_pin_sha256

    if parent_pin:
        update.config.parent.set_pin(parent_pin)

    if view_pin:
        update.config.parent.set_view_pin(view_pin)

    if remote_pin:
        update.config.parent.set_remote_pin(remote_pin)
    config_service.save(update.config)
    return {"status": "saved"}


@app.get("/api/sites")
async def read_sites() -> list[dict[str, str]]:
    return [site.model_dump() for site in get_config().allowed_sites]


@app.get("/api/system/network")
async def read_network_info() -> dict[str, object]:
    return network_info_service.get_info().model_dump(mode="json")


@app.get("/api/youtube/status")
async def read_youtube_status() -> dict[str, str | bool]:
    return youtube_service.status()


@app.get("/api/youtube/search")
async def search_youtube(q: str = Query(min_length=1, max_length=120)) -> dict[str, object]:
    config = get_config()
    filtering = FilteringEngine(config.filtering)
    mode = youtube_service.status()["mode"]
    raw_results = youtube_search_cache_service.get(q, config.youtube.max_results, config.youtube.safe_search)
    if raw_results is not None:
        mode = "cache"
    else:
        try:
            raw_results = await youtube_service.search(
                q,
                limit=config.youtube.max_results,
                safe_search=config.youtube.safe_search,
            )
        except YouTubeApiError as error:
            raise HTTPException(status_code=503, detail=error.detail) from error
        if mode == "live":
            youtube_search_cache_service.set(q, config.youtube.max_results, config.youtube.safe_search, raw_results)
    evaluated_models = [filtering.evaluate_video(item) for item in raw_results]
    for item in evaluated_models:
        if item.decision == Decision.ALLOW and item.reasons == ["default decision: allow"]:
            filter_insights_service.record_gap(item.video.channel_title, item.video.title)
        if item.decision == Decision.BLOCK:
            youtube_blocked_log_service.add(item)
    evaluated = [item.model_dump() for item in evaluated_models]
    search_history_service.add(q, result_count=len(evaluated_models), mode=mode)
    return {
        "query": q,
        "mode": mode,
        "notice": search_notice(mode),
        "results": evaluated,
    }


def search_notice(mode: str) -> str | None:
    if mode == "demo":
        return "YOUTUBE_API_KEY is not configured. Showing demo results."
    if mode == "cache":
        return "Showing cached YouTube results."
    return None


@app.get("/api/youtube/history")
async def read_youtube_history() -> dict[str, object]:
    return {"items": [entry.model_dump(mode="json") for entry in search_history_service.list_entries()]}


@app.get("/api/youtube/thumbnail")
async def proxy_youtube_thumbnail(url: str = Query(min_length=1, max_length=500)) -> Response:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in THUMBNAIL_HOSTS:
        raise HTTPException(status_code=400, detail="Thumbnail host is not allowed")

    async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
        response = await client.get(url)
    response.raise_for_status()
    content_type = response.headers.get("content-type", "image/jpeg")
    if not content_type.startswith("image/"):
        raise HTTPException(status_code=502, detail="Thumbnail response is not an image")
    return Response(content=response.content, media_type=content_type)


@app.delete("/api/youtube/history")
async def clear_youtube_history(request: ParentPinRequest, http_request: Request) -> dict[str, str]:
    verify_parent_pin(request.pin, http_request)
    search_history_service.clear()
    return {"status": "cleared"}


@app.post("/api/youtube/approval/unlock")
async def unlock_youtube_approval(request: ViewPinRequest) -> dict[str, str]:
    verify_view_pin(request.pin)
    if request.video_id.startswith("demo-"):
        raise HTTPException(status_code=400, detail="Demo result cannot be played")
    evaluated = await evaluate_youtube_video_for_playback(request.video_id)
    if evaluated.decision == Decision.BLOCK:
        raise HTTPException(status_code=403, detail="Video is blocked by Kid Portal filters")
    approve_youtube_video(request.video_id)
    youtube_approval_log_service.add(evaluated)
    filter_insights_service.record_approval(evaluated.video.channel_title, evaluated.video.title)
    return {"status": "unlocked", "watch_url": f"/youtube/watch/{request.video_id}"}


@app.get("/api/usage/status")
async def read_usage_status() -> dict[str, object]:
    config = get_config()
    return usage_tracker_service.status(config.limits.daily_minutes).model_dump(mode="json")


@app.post("/api/usage/playback/start")
async def start_playback_usage(request: PlaybackStartRequest) -> dict[str, object]:
    config = get_config()
    try:
        session = usage_tracker_service.start_session(request.video_id, config.limits.daily_minutes)
    except RuntimeError:
        raise HTTPException(status_code=429, detail="Daily viewing limit reached") from None
    return {
        "session_id": session.session_id,
        "usage": usage_tracker_service.status(config.limits.daily_minutes).model_dump(mode="json"),
    }


@app.post("/api/usage/playback/heartbeat")
async def heartbeat_playback_usage(request: PlaybackHeartbeatRequest) -> dict[str, object]:
    config = get_config()
    player_state = "playing" if request.state == "playing" else "paused"
    usage = usage_tracker_service.heartbeat(request.session_id, player_state, config.limits.daily_minutes)
    return {"usage": usage.model_dump(mode="json")}


@app.post("/api/usage/playback/stop")
async def stop_playback_usage(request: PlaybackStopRequest) -> dict[str, str]:
    usage_tracker_service.stop_session(request.session_id)
    return {"status": "stopped"}


@app.post("/api/admin/state")
async def read_admin_state(request: ParentPinRequest, http_request: Request) -> dict[str, object]:
    config = verify_parent_pin(request.pin, http_request)
    return {
        "config": config.model_dump(mode="json"),
        "network": network_info_service.get_info().model_dump(mode="json"),
        "zerotier": zerotier_status_service.get_status().model_dump(mode="json"),
        "network_access": read_network_access_state().model_dump(mode="json"),
        "storage": read_storage_info().model_dump(mode="json"),
        "monitoring": read_system_monitoring().model_dump(mode="json"),
        "youtube": youtube_service.status(),
        "usage": usage_tracker_service.status(config.limits.daily_minutes).model_dump(mode="json"),
        "history": [entry.model_dump(mode="json") for entry in search_history_service.list_entries()],
        "approvals": [entry.model_dump(mode="json") for entry in youtube_approval_log_service.list_entries()],
        "blocked": [entry.model_dump(mode="json") for entry in youtube_blocked_log_service.list_entries()],
        "filter_insights": {
            "gaps": [entry.model_dump(mode="json") for entry in filter_insights_service.top("gap")],
            "approvals": [entry.model_dump(mode="json") for entry in filter_insights_service.top("approval")],
        },
    }


@app.post("/api/admin/youtube/history/clear")
async def clear_admin_youtube_history(request: ParentPinRequest, http_request: Request) -> dict[str, str]:
    verify_parent_pin(request.pin, http_request)
    search_history_service.clear()
    return {"status": "cleared"}


@app.post("/api/remote/unlock")
async def unlock_remote(request: ParentPinRequest) -> dict[str, str]:
    verify_remote_pin(request.pin)
    return {"status": "unlocked"}


@app.post("/api/remote/key")
async def send_remote_key(request: RemoteKeyRequest, http_request: Request) -> dict[str, str]:
    verify_remote_pin(request.pin)
    try:
        remote_control_service.press_key(request.key)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return {"status": "sent"}


@app.post("/api/remote/type")
async def send_remote_text(request: RemoteTextRequest, http_request: Request) -> dict[str, str]:
    verify_remote_pin(request.pin)
    try:
        remote_control_service.type_text(request.text)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return {"status": "sent"}


@app.post("/api/remote/pointer")
async def send_remote_pointer(request: RemotePointerRequest, http_request: Request) -> dict[str, str]:
    verify_remote_pin(request.pin)
    try:
        remote_control_service.control_pointer(request.action)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return {"status": "sent"}


@app.put("/api/parent/youtube/key")
async def update_youtube_key(request: YouTubeKeyUpdate, http_request: Request) -> dict[str, object]:
    verify_parent_pin(request.pin, http_request)
    try:
        result = youtube_key_manager.set_key(request.api_key)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    youtube_search_cache_service.clear()
    return {"key": result.model_dump(mode="json"), "youtube": youtube_service.status()}


@app.delete("/api/parent/youtube/key")
async def clear_youtube_key(request: ParentPinRequest, http_request: Request) -> dict[str, object]:
    verify_parent_pin(request.pin, http_request)
    try:
        result = youtube_key_manager.clear_key()
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    youtube_search_cache_service.clear()
    return {"key": result.model_dump(mode="json"), "youtube": youtube_service.status()}


@app.post("/api/parent/network-access")
async def update_parent_network_access(request: NetworkAccessUpdate, http_request: Request) -> NetworkAccessState:
    verify_parent_pin(request.pin, http_request)
    try:
        return set_network_access_state(request.enabled)
    except OSError:
        raise HTTPException(status_code=500, detail="Network access update failed") from None


@app.post("/api/parent/display")
async def update_parent_display(request: DisplayModeUpdate, http_request: Request) -> DisplayStatus:
    config = verify_parent_pin(request.pin, http_request)
    if request.mode not in {"1080p", "4k"}:
        raise HTTPException(status_code=400, detail="Unsupported display mode")
    config.display.mode = request.mode
    config_service.save(config)
    try:
        return display_manager.apply(request.mode)
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.post("/api/parent/storage")
async def read_parent_storage(request: ParentPinRequest, http_request: Request) -> StorageInfo:
    verify_parent_pin(request.pin, http_request)
    return read_storage_info()


@app.post("/api/parent/monitoring")
async def read_parent_monitoring(request: ParentPinRequest, http_request: Request) -> SystemMonitoring:
    verify_parent_pin(request.pin, http_request)
    return read_system_monitoring()


@app.post("/api/parent/wifi/status")
async def read_parent_wifi_status(request: ParentPinRequest, http_request: Request) -> WifiStatus:
    verify_parent_pin(request.pin, http_request)
    if is_admin_surface():
        return await proxy_wifi_request("/api/parent/wifi/status", request.model_dump())
    try:
        return wifi_manager.status()
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.post("/api/parent/wifi/scan")
async def scan_parent_wifi(request: ParentPinRequest, http_request: Request) -> dict[str, list[WifiNetwork]]:
    verify_parent_pin(request.pin, http_request)
    if is_admin_surface():
        return await proxy_wifi_request("/api/parent/wifi/scan", request.model_dump())
    try:
        return {"networks": wifi_manager.scan()}
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.post("/api/parent/wifi/connect")
async def connect_parent_wifi(request: WifiConnectRequest, http_request: Request) -> WifiConnectResult:
    verify_parent_pin(request.pin, http_request)
    if is_admin_surface():
        return await proxy_wifi_request("/api/parent/wifi/connect", request.model_dump())
    try:
        return wifi_manager.connect(request.ssid, request.password)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.post("/api/parent/terminal/start")
async def start_debug_terminal(request: ParentPinRequest, http_request: Request, background_tasks: BackgroundTasks) -> SystemActionResult:
    verify_parent_pin(request.pin, http_request)
    background_tasks.add_task(run_kiosk_control, "terminal")
    return SystemActionResult(status="terminal_starting")


@app.post("/api/parent/kiosk/start")
async def return_to_kiosk(request: ParentPinRequest, http_request: Request, background_tasks: BackgroundTasks) -> SystemActionResult:
    verify_parent_pin(request.pin, http_request)
    background_tasks.add_task(run_kiosk_control, "kiosk")
    return SystemActionResult(status="kiosk_starting")


@app.post("/api/parent/kiosk/restart")
async def restart_kiosk(request: ParentPinRequest, http_request: Request, background_tasks: BackgroundTasks) -> SystemActionResult:
    verify_parent_pin(request.pin, http_request)
    background_tasks.add_task(run_kiosk_control, "restart-kiosk")
    return SystemActionResult(status="kiosk_restarting")


@app.post("/api/parent/system/reboot")
async def reboot_system(request: ParentPinRequest, http_request: Request, background_tasks: BackgroundTasks) -> SystemActionResult:
    verify_parent_pin(request.pin, http_request)
    background_tasks.add_task(run_kiosk_control, "reboot")
    return SystemActionResult(status="system_rebooting")


@app.post("/api/parent/software/update")
async def update_system_software(request: ParentPinRequest, http_request: Request, background_tasks: BackgroundTasks) -> SystemActionResult:
    verify_parent_pin(request.pin, http_request)
    background_tasks.add_task(run_software_update)
    return SystemActionResult(status="software_update_started")


@app.post("/api/parent/software/update/status")
async def read_software_update(request: ParentPinRequest, http_request: Request) -> SoftwareUpdateStatus:
    verify_parent_pin(request.pin, http_request)
    return read_software_update_status()


@app.get("/youtube/watch/{video_id}", response_class=HTMLResponse)
async def watch_youtube(video_id: str, start: int = Query(default=0, ge=0)) -> str:
    if not YOUTUBE_VIDEO_ID_RE.match(video_id):
        raise HTTPException(status_code=400, detail="Invalid YouTube video id")
    config = get_config()
    if usage_tracker_service.status(config.limits.daily_minutes).limit_reached:
        return render_watch_page(video_id, limit_reached=True)
    evaluated = await evaluate_youtube_video_for_playback(video_id)
    if evaluated.decision == Decision.BLOCK:
        youtube_blocked_log_service.add(evaluated)
        return render_watch_page(video_id, blocked_message="This video is blocked by Kid Portal filters.")
    if evaluated.decision == Decision.REQUIRE_PARENT_APPROVAL and not is_youtube_video_approved(video_id):
        return render_watch_page(video_id, blocked_message="Parent approval is required for this video.")
    return render_watch_page(video_id, evaluated=evaluated, start=start)


@app.get("/api/policies/chromium")
async def chromium_policy() -> dict[str, object]:
    return PolicyManager(get_config()).build_policy()


@app.post("/api/parent/unrestricted/start")
async def start_unrestricted_mode(request: Request) -> dict[str, object]:
    body = await request.json()
    pin = str(body.get("pin", ""))
    config = verify_parent_pin(pin, request)
    minutes = int(body.get("minutes") or config.parent.default_unrestricted_minutes)
    return {"status": "enabled", "minutes": minutes}


@app.post("/api/parent/unlock")
async def unlock_parent_settings(request: Request) -> dict[str, str]:
    body = await request.json()
    pin = str(body.get("pin", ""))
    config = verify_parent_pin(pin, request)
    return {"status": "unlocked"}
