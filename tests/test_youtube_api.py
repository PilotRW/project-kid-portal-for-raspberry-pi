import asyncio

import httpx
import pytest

from app.services.youtube_api import YouTubeApiError, YouTubeApiService


def test_candidates_skip_non_embeddable_results():
    service = YouTubeApiService(api_key="test")
    search_items = [
        {
            "id": {"videoId": "allowed"},
            "snippet": {
                "title": "Allowed",
                "description": "",
                "channelId": "channel-a",
                "channelTitle": "Channel A",
                "thumbnails": {"high": {"url": "https://i.ytimg.com/high.jpg"}},
            },
        },
        {
            "id": {"videoId": "blocked"},
            "snippet": {
                "title": "Blocked",
                "description": "",
                "channelId": "channel-b",
                "channelTitle": "Channel B",
                "thumbnails": {},
            },
        },
    ]
    details_by_id = {
        "allowed": {"status": {"embeddable": True}, "contentDetails": {"duration": "PT3M"}},
        "blocked": {"status": {"embeddable": False}, "contentDetails": {"duration": "PT3M"}},
    }

    candidates = [
        service._candidate_from_item(item, details_by_id)
        for item in search_items
        if details_by_id.get(item.get("id", {}).get("videoId"), {}).get("status", {}).get("embeddable", True)
    ]

    assert [candidate.video_id for candidate in candidates] == ["allowed"]
    assert candidates[0].thumbnail_url == "https://i.ytimg.com/high.jpg"


def test_quota_error_is_redacted_and_actionable():
    response = httpx.Response(
        429,
        request=httpx.Request("GET", "https://www.googleapis.com/youtube/v3/search?key=secret"),
        json={"error": {"message": "Quota exceeded"}},
    )

    with pytest.raises(YouTubeApiError) as error:
        YouTubeApiService._raise_for_api_error(response, "search")

    assert error.value.status_code == 429
    assert "quota" in error.value.detail.lower()
    assert "secret" not in error.value.detail


@pytest.mark.parametrize(
    ("failure", "message"),
    [(httpx.ConnectTimeout, "respond in time"), (httpx.ConnectError, "network connection")],
)
@pytest.mark.parametrize("operation", ["search", "get_video"])
def test_network_failure_is_actionable_without_exposing_key(monkeypatch, failure, message, operation):
    def reject(request):
        raise failure(str(request.url), request=request)

    client = httpx.AsyncClient
    transport = httpx.MockTransport(reject)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client(transport=transport, **kwargs))

    service = YouTubeApiService(api_key="secret-test-key")
    with pytest.raises(YouTubeApiError) as error:
        asyncio.run(getattr(service, operation)("example"))

    assert error.value.status_code == 503
    assert message in error.value.detail
    assert "secret-test-key" not in error.value.detail
