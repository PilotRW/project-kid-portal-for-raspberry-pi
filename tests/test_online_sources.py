import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from app.services.online_sources import (
    KlonTVAdapter, OnlineSourceConfig, SourceError, checked_url, player_file_value,
)


def source_config(**changes):
    values = {
        "id": "fixture", "base_url": "https://catalog.example",
        "catalog_paths": {"cartoons": "/cartoons/"},
        "player_hosts": ["player.example"], "stream_hosts": ["cdn.example"],
        "media_referer": "https://player.example/",
    }
    return OnlineSourceConfig(**(values | changes))


def adapter(**changes):
    return KlonTVAdapter(source_config(**changes), httpx.AsyncClient())


def test_catalog_normalizes_images_deduplicates_and_ignores_external_links():
    card = '''<div class="short-news__slide-item">
        <img class="card-poster__img" data-src="/cover.webp">
        <a class="card-link__style" href="/film/1-story.html"><div>Story &amp; Friends</div></a></div>'''
    foreign = card.replace("/film/1-story.html", "https://ads.example/film")
    results = adapter().parse_catalog(card + card + foreign)
    assert len(results) == 1
    assert results[0].title == "Story & Friends"
    assert results[0].poster_url == "https://catalog.example/cover.webp"


def test_details_tolerates_empty_jsonld_and_missing_age():
    page = '''<script type="application/ld+json">{}</script>
        <h1 class="seo-h1__position">Family Story (2002)</h1>
        <div class="table-info__item"><div class="table__category">Рік:</div><a>2002</a></div>
        <div class="table-info__item"><div class="table__category">Жанр:</div><a>Мультфільми</a></div>
        <div class="info-clamp__hid"><p>Family &amp; friends.</p></div>
        <div class="film-player"><iframe data-src="https://player.example/vod/1"></iframe></div>'''
    detail = adapter().parse_details(page, "https://catalog.example/1-story.html")
    assert detail.title == "Family Story (2002)"
    assert detail.year == 2002
    assert detail.age_label is None
    assert detail.genres == ["Мультфільми"]
    assert detail.description == "Family & friends."
    assert detail.player_url == "https://player.example/vod/1"


def test_geo_denial_with_http_200_is_not_reported_as_working_playback():
    page = "<html><h1>Плеєр недоступний для перегляду</h1><p>в цій країні</p></html>"
    result = adapter().parse_player(page)
    assert result.status == "geo_blocked"
    assert result.streams == []


def test_player_file_is_parsed_as_data_with_escaped_quotes():
    assert player_file_value('new Player({file: "https:\\/\\/cdn.example/a.m3u8"})') == "https://cdn.example/a.m3u8"
    assert player_file_value("new Player({file: '[{\"title\":\"A\\'B\"}]'})") == '[{"title":"A\'B"}]'
    with pytest.raises(SourceError):
        player_file_value("file: 'unterminated")


@pytest.mark.parametrize("season_first", [False, True])
def test_episode_parsing_keeps_dubs_without_duplicate_choices(season_first):
    episode = {"title": "Серія 2", "file": "https://cdn.example/episode2.m3u8"}
    dub = {"title": "Ukrainian", "folder": [episode]}
    tree = [{"title": "Сезон 1", "folder": [dub]}] if season_first else [
        {"title": "Ukrainian", "folder": [{"title": "Сезон 1", "folder": [episode, episode]}]}
    ]
    raw = json.dumps(tree, ensure_ascii=False)
    result = adapter().parse_player(f"<script>new Player({{file: {json.dumps(raw)}}})</script>")
    assert result.status == "hls"
    assert len(result.streams) == 1
    assert result.streams[0].season == 1
    assert result.streams[0].episode == 2
    assert result.streams[0].audio == "Ukrainian"


@pytest.mark.parametrize("url", [
    "magnet:?xt=urn:btih:example", "wss://cdn.example/socket", "file:///etc/passwd",
    "https://127.0.0.1/", "https://cdn.example.evil.test/a.m3u8",
    "https://user:secret@cdn.example/a.m3u8", "http://cdn.example:8080/a.m3u8",
])
def test_non_http_and_unconfigured_destinations_are_rejected(url):
    with pytest.raises(SourceError):
        checked_url(url, "https://catalog.example", ["cdn.example"])


def test_enabling_source_requires_rights_review():
    with pytest.raises(ValidationError):
        source_config(enabled=True)
    assert source_config().enabled is False


def test_hls_probe_checks_referer_and_all_playlist_destinations():
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(200, text='#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="https://evil.example/key"\n#EXTINF:6,\npart.ts\n')

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            a = KlonTVAdapter(source_config(), client)
            player = a.parse_player('<script>new Player({file: "https://cdn.example/master.m3u8"})</script>')
            with pytest.raises(SourceError, match="allowlist"):
                await a.probe_manifest(player.streams[0])

    asyncio.run(run())
    assert len(calls) == 1
    assert calls[0].headers["referer"] == "https://player.example/"


def test_hls_probe_reads_only_manifest_and_resolves_relative_resources():
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(200, text='#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="key.bin"\n#EXTINF:6,\npart.ts\n')

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            a = KlonTVAdapter(source_config(), client)
            player = a.parse_player('<script>new Player({file: "https://cdn.example/path/master.m3u8"})</script>')
            result = await a.probe_manifest(player.streams[0])
            assert result == {
                "valid_playlist": True, "resource_hosts": ["cdn.example"],
                "segment_count": 1, "video_downloaded": False,
            }

    asyncio.run(run())
    assert len(calls) == 1


def test_unknown_stream_host_is_not_fetched():
    a = adapter(stream_hosts=[])
    with pytest.raises(SourceError, match="allowlist"):
        a.parse_player('<script>new Player({file: "https://cdn.example/master.m3u8"})</script>')


def test_redirect_cannot_turn_provider_into_a_private_network_proxy():
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(302, headers={"Location": "http://127.0.0.1/admin"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            with pytest.raises(SourceError):
                await KlonTVAdapter(source_config(), client).catalog()

    asyncio.run(run())
    assert len(calls) == 1


def test_search_uses_encoded_query_and_bounds_response_size():
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(200, text="x" * 1025)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            with pytest.raises(SourceError, match="size limit"):
                await KlonTVAdapter(source_config(max_response_bytes=1024), client).search("Кіт & пес")

    asyncio.run(run())
    assert calls[0].url.params["story"] == "Кіт & пес"
