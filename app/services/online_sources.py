"""Read-only HTTP provider probe; no child-facing playback authorization is granted here."""

import ipaddress
import json
import re
from typing import Literal
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field, model_validator


class SourceError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class OnlineSourceConfig(BaseModel):
    id: str
    base_url: str
    catalog_paths: dict[str, str]
    player_hosts: list[str] = Field(default_factory=list)
    stream_hosts: list[str] = Field(default_factory=list)
    media_referer: str
    request_timeout_seconds: float = Field(default=15, gt=0, le=60)
    max_response_bytes: int = Field(default=2 * 1024 * 1024, ge=1024, le=8 * 1024 * 1024)
    max_results: int = Field(default=20, ge=1, le=50)
    enabled: bool = False
    rights_verified: bool = False

    @model_validator(mode="after")
    def validate_source(self):
        parsed = urlsplit(self.base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Source must be an HTTP(S) origin")
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            raise ValueError("Source must be an origin without a path")
        if self.enabled and not self.rights_verified:
            raise ValueError("Enabling a source requires a separate rights review")
        return self


class CatalogTitle(BaseModel):
    provider: str
    source_url: str
    title: str
    poster_url: str | None = None


class TitleDetails(CatalogTitle):
    description: str = ""
    year: int | None = None
    age_label: str | None = None
    genres: list[str] = Field(default_factory=list)
    player_url: str | None = None


class StreamChoice(BaseModel):
    url: str
    audio: str | None = None
    season: int | None = None
    episode: int | None = None
    label: str | None = None


class PlayerProbe(BaseModel):
    status: Literal["hls", "geo_blocked", "no_player", "unsupported", "unavailable"]
    message: str
    streams: list[StreamChoice] = Field(default_factory=list)


def checked_url(url: str, base: str, hosts: list[str]) -> str:
    resolved = urljoin(base, url.strip())
    try:
        parsed = urlsplit(resolved)
        port = parsed.port
    except ValueError as error:
        raise SourceError("unsafe_url", "Invalid source URL") from error
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.hostname not in hosts
        or parsed.username or parsed.password
        or port not in {None, 80, 443}
    ):
        raise SourceError("unsafe_url", "URL is outside the configured HTTP host allowlist")
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise SourceError("unsafe_url", "Private network URLs are not supported")
    return resolved


def player_file_value(script: str) -> str | None:
    """Read a quoted PlayerJS file property as data, without executing JavaScript."""
    match = re.search(r"\bfile\s*:\s*(['\"])", script)
    if not match:
        return None
    quote = match[1]
    position = match.end()
    value = []
    escapes = {"n": "\n", "r": "\r", "t": "\t", "/": "/", "\\": "\\", "'": "'", '"': '"'}
    while position < len(script):
        char = script[position]
        position += 1
        if char == quote:
            return "".join(value)
        if char == "\\":
            if position >= len(script):
                break
            char = script[position]
            position += 1
            if char == "u" and re.fullmatch(r"[0-9a-fA-F]{4}", script[position:position + 4]):
                value.append(chr(int(script[position:position + 4], 16)))
                position += 4
                continue
            if char not in escapes:
                raise SourceError("unsupported_player", "Unsupported JavaScript string escape")
            char = escapes[char]
        value.append(char)
    raise SourceError("unsupported_player", "Unterminated player file property")


class KlonTVAdapter:
    def __init__(self, config: OnlineSourceConfig, client: httpx.AsyncClient):
        self.config = config
        self.client = client
        self.site_hosts = [urlsplit(config.base_url).hostname]

    async def _get_text(self, url: str, hosts: list[str], referer: str | None = None) -> str:
        for _ in range(5):
            url = checked_url(url, self.config.base_url, hosts)
            headers = {"Referer": referer} if referer else {}
            try:
                async with self.client.stream(
                    "GET", url, headers=headers,
                    timeout=self.config.request_timeout_seconds, follow_redirects=False,
                ) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise SourceError("redirect", "Source returned a redirect without a location")
                        url = checked_url(location, url, hosts)
                        continue
                    if response.status_code != 200:
                        raise SourceError("http_error", f"Source returned HTTP {response.status_code}")
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        content.extend(chunk)
                        if len(content) > self.config.max_response_bytes:
                            raise SourceError("too_large", "Source response exceeds the configured size limit")
                    return content.decode("utf-8", errors="replace")
            except httpx.RequestError as error:
                raise SourceError("network_error", "Source request failed or timed out") from error
        raise SourceError("redirect", "Too many source redirects")

    def _poster(self, url: str | None) -> str | None:
        if not url:
            return None
        try:
            return checked_url(url, self.config.base_url, self.site_hosts)
        except SourceError:
            return None

    def parse_catalog(self, html: str) -> list[CatalogTitle]:
        soup = BeautifulSoup(html, "html.parser")
        results = []
        seen = set()
        for card in soup.select(".short-news__slide-item"):
            link = card.select_one("a.card-link__style[href]")
            if not link:
                continue
            try:
                url = checked_url(link["href"], self.config.base_url, self.site_hosts)
            except SourceError:
                continue
            title = link.get_text(" ", strip=True)
            if not title or url in seen:
                continue
            seen.add(url)
            poster = card.select_one("img.card-poster__img, img.cover-image, [data-poster-src]")
            poster_url = None if not poster else self._poster(
                poster.get("data-src") or poster.get("data-poster-src") or poster.get("src")
            )
            results.append(CatalogTitle(provider=self.config.id, source_url=url, title=title, poster_url=poster_url))
            if len(results) >= self.config.max_results:
                break
        if not results:
            if soup.select_one("#cf-challenge-running, .cf-turnstile") or "Just a moment" in html:
                raise SourceError("challenge", "Source requires an interactive browser challenge")
            if not soup.select_one("html"):
                raise SourceError("layout_changed", "Source returned an unexpected catalog format")
        return results

    async def catalog(self, category: str = "cartoons") -> list[CatalogTitle]:
        if category not in self.config.catalog_paths:
            raise SourceError("category", "Unknown configured catalog category")
        html = await self._get_text(self.config.catalog_paths[category], self.site_hosts)
        return self.parse_catalog(html)

    async def search(self, query: str) -> list[CatalogTitle]:
        query = query.strip()
        if not query or len(query) > 160:
            raise SourceError("query", "Search must contain between 1 and 160 characters")
        url = httpx.URL(urljoin(self.config.base_url, "/index.php"), params={
            "do": "search", "subaction": "search", "story": query,
        })
        return self.parse_catalog(await self._get_text(str(url), self.site_hosts))

    def parse_details(self, html: str, source_url: str) -> TitleDetails:
        source_url = checked_url(source_url, self.config.base_url, self.site_hosts)
        soup = BeautifulSoup(html, "html.parser")
        heading = soup.select_one("h1.seo-h1__position")
        if not heading or not heading.get_text(strip=True):
            raise SourceError("layout_changed", "Source title metadata was not found")
        title = heading.get_text(" ", strip=True)
        poster = soup.select_one("img.cover-image, img.card-poster__img, [data-poster-src]")
        description = soup.select_one(".info-clamp__hid")
        age = soup.select_one(".info-title__age-icon")
        year = None
        genres = []
        for row in soup.select(".table-info__item"):
            category = row.select_one(".table__category")
            label = category.get_text(strip=True) if category else ""
            if label == "Рік:":
                value = row.select_one("a")
                if value and re.fullmatch(r"\d{4}", value.get_text(strip=True)):
                    year = int(value.get_text(strip=True))
            elif label == "Жанр:":
                genres = [a.get_text(strip=True) for a in row.select("a")]
        iframe = soup.select_one(".film-player iframe")
        player_url = iframe.get("data-src") or iframe.get("src") if iframe else None
        if player_url:
            player_url = checked_url(player_url, source_url, self.config.player_hosts)
        return TitleDetails(
            provider=self.config.id, source_url=source_url, title=title,
            poster_url=self._poster(poster.get("data-src") or poster.get("data-poster-src") or poster.get("src")) if poster else None,
            description=description.get_text(" ", strip=True) if description else "",
            age_label=age.get_text(strip=True) if age else None, year=year, genres=genres,
            player_url=player_url,
        )

    async def details(self, source_url: str) -> TitleDetails:
        return self.parse_details(await self._get_text(source_url, self.site_hosts), source_url)

    def parse_player(self, html: str) -> PlayerProbe:
        text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True).casefold()
        if "недоступний для перегляду" in text and "країн" in text:
            return PlayerProbe(status="geo_blocked", message="The player is unavailable in this country")
        soup = BeautifulSoup(html, "html.parser")
        streams: dict[tuple, StreamChoice] = {}
        for script in soup.select("script"):
            raw = player_file_value(script.get_text())
            if not raw:
                continue
            try:
                tree = json.loads(raw)
            except ValueError:
                tree = raw
            self._collect_streams(tree, streams)
        if not streams:
            return PlayerProbe(status="unsupported", message="No plain HTTP HLS sources were found")
        return PlayerProbe(status="hls", message="HLS sources found; playback and rights are not yet verified", streams=list(streams.values()))

    def _collect_streams(self, node, streams: dict, audio=None, season=None, episode=None, depth=0):
        if depth > 12:
            raise SourceError("unsupported_player", "Player metadata is nested too deeply")
        if isinstance(node, list):
            for child in node:
                self._collect_streams(child, streams, audio, season, episode, depth + 1)
        elif isinstance(node, dict):
            label = str(node.get("title", ""))
            number = re.search(r"\d+", label)
            if "сезон" in label.casefold() and number:
                season = int(number[0])
            elif re.search(r"сері[яї]|серия|episode", label, re.I) and number:
                episode = int(number[0])
            elif label and node.get("folder"):
                audio = label
            if node.get("file"):
                self._collect_streams(node["file"], streams, audio or label or None, season, episode, depth + 1)
            if node.get("folder"):
                self._collect_streams(node["folder"], streams, audio, season, episode, depth + 1)
        elif isinstance(node, str):
            for value in node.split(","):
                label_match = re.match(r"^\[([^]]+)\]", value)
                label = label_match[1] if label_match else None
                url = value[label_match.end():] if label_match else value
                url = checked_url(url, self.config.base_url, self.config.stream_hosts)
                if not urlsplit(url).path.lower().endswith(".m3u8"):
                    raise SourceError("unsupported_transport", "Only HTTP HLS manifests are supported")
                key = (audio, season, episode, url)
                streams[key] = StreamChoice(url=url, audio=audio, season=season, episode=episode, label=label)

    async def probe_player(self, title: TitleDetails) -> PlayerProbe:
        if not title.player_url:
            return PlayerProbe(status="no_player", message="No source player is available for this title")
        try:
            html = await self._get_text(title.player_url, self.config.player_hosts, title.source_url)
            return self.parse_player(html)
        except SourceError as error:
            return PlayerProbe(status="unavailable", message=f"{error.code}: {error}")

    async def probe_manifest(self, stream: StreamChoice) -> dict:
        body = await self._get_text(stream.url, self.config.stream_hosts, self.config.media_referer)
        if not body.lstrip().startswith("#EXTM3U"):
            raise SourceError("invalid_hls", "The source did not return an HLS playlist")
        resources = []
        for line in body.splitlines():
            value = line.strip()
            if value and not value.startswith("#"):
                resources.append(checked_url(value, stream.url, self.config.stream_hosts))
            for value in re.findall(r'URI="([^"]+)"', line):
                resources.append(checked_url(value, stream.url, self.config.stream_hosts))
        return {
            "valid_playlist": True,
            "resource_hosts": sorted({urlsplit(url).hostname for url in resources}),
            "segment_count": sum(1 for line in body.splitlines() if line.startswith("#EXTINF:")),
            "video_downloaded": False,
        }
