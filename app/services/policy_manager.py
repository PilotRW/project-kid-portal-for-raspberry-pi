from app.services.config_service import PortalConfig


KIOSK_HOME_URL = "http://127.0.0.1:8080/"

# Chromium matches query parameters after '?' in this URLAllowlist filter.
HDREZKA_PLAYER = "https://.kurolesya.link:443/balancer-api/iframe?movie_id=*&token=*"

LOCAL_KIOSK_ALLOWLIST = [
    "http://127.0.0.1:8080",
    "http://127.0.0.1:8080/*",
    "http://localhost:8080",
    "http://localhost:8080/*",
    "http://[::1]:8080",
    "http://[::1]:8080/*",
]

YOUTUBE_RESERVED_DOMAINS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
}

YOUTUBE_PLAYER_ALLOWLIST = [
    "googlevideo.com",
    ".googlevideo.com",
    "apis.google.com",
    "gstatic.com",
    ".gstatic.com",
    "i.ytimg.com",
    "s.ytimg.com",
    "www.gstatic.com",
    "www.youtube-nocookie.com",
    "youtube-nocookie.com",
    ".youtube-nocookie.com",
    "ytimg.com",
    ".ytimg.com",
    "https://www.googleapis.com/*",
    "https://i.ytimg.com/*",
    "https://s.ytimg.com/*",
    "https://youtube-nocookie.com/*",
    "https://www.youtube-nocookie.com/*",
    "https://*.youtube-nocookie.com/*",
    "https://www.youtube.com/iframe_api",
    "https://www.youtube.com/s/player/*",
    "https://www.gstatic.com/youtube/*",
    "https://apis.google.com/*",
    "https://*.googlevideo.com/*",
]


class PolicyManager:
    def __init__(self, config: PortalConfig) -> None:
        self.config = config

    def build_policy(self) -> dict[str, object]:
        allowlist = [*LOCAL_KIOSK_ALLOWLIST]
        for site in self.config.allowed_sites:
            if not self._is_reserved_youtube_domain(site.domain):
                allowlist.extend(self._domain_patterns(site.domain))
        for domain in self.config.web_allowlist:
            if not self._is_reserved_youtube_domain(domain):
                allowlist.extend(self._domain_patterns(domain))
        if "nd.hdrezka.pl" in allowlist:
            allowlist.append(HDREZKA_PLAYER)
        allowlist.extend(YOUTUBE_PLAYER_ALLOWLIST)

        return {
            "URLBlocklist": ["http://*", "http://*/*", "https://*", "https://*/*"],
            "URLAllowlist": allowlist,
            "DefaultPopupsSetting": 2,
            "DownloadRestrictions": 3,
            "DeveloperToolsAvailability": 2,
            "BrowserAddPersonEnabled": False,
            "BrowserGuestModeEnabled": False,
            "IncognitoModeAvailability": 1,
            "HomepageIsNewTabPage": False,
            "HomepageLocation": KIOSK_HOME_URL,
            "RestoreOnStartup": 4,
            "RestoreOnStartupURLs": [KIOSK_HOME_URL],
            "SavingBrowserHistoryDisabled": False,
            "TranslateEnabled": False,
        }

    @staticmethod
    def _domain_patterns(domain: str) -> list[str]:
        normalized = domain.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
        normalized = normalized.removeprefix("www.")
        return [
            normalized,
            f"www.{normalized}",
            f".{normalized}",
            f"https://{normalized}/*",
            f"https://www.{normalized}/*",
            f"https://*.{normalized}/*",
        ]

    @staticmethod
    def _is_reserved_youtube_domain(domain: str) -> bool:
        normalized = domain.strip().lower().removeprefix("https://").removeprefix("http://").rstrip("/")
        normalized = normalized.split("/", 1)[0].removeprefix("www.")
        return normalized in YOUTUBE_RESERVED_DOMAINS or normalized.endswith(".youtube.com")
