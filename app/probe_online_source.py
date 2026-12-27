"""Run with python -m app.probe_online_source --config config/online-sources.example.json."""

import argparse
import asyncio
import json
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app.services.online_sources import KlonTVAdapter, OnlineSourceConfig, SourceError


async def probe(args) -> tuple[dict, int]:
    config = OnlineSourceConfig.model_validate_json(Path(args.config).read_text())
    result = {
        "provider": config.id,
        "source_host": urlsplit(config.base_url).hostname,
        "enabled": config.enabled,
        "rights_verified": config.rights_verified,
        "child_access": False,
        "video_downloaded": False,
    }
    async with httpx.AsyncClient() as client:
        adapter = KlonTVAdapter(config, client)
        try:
            titles = await adapter.search(args.query) if args.query else await adapter.catalog(args.category)
            result["catalog"] = [title.model_dump() for title in titles]
            source_url = args.title_url or (titles[0].source_url if titles else None)
            if not source_url:
                result["error"] = "No titles were returned; choose a different query"
                return result, 2
            detail = await adapter.details(source_url)
            result["title"] = detail.model_dump()
            player = await adapter.probe_player(detail)
            # Keep short-lived source URLs out of durable diagnostic reports.
            result["player"] = {
                "status": player.status,
                "message": player.message,
                "stream_count": len(player.streams),
                "episodes": sorted({(s.season, s.episode) for s in player.streams}, key=str),
                "audio_tracks": sorted({s.audio for s in player.streams if s.audio}),
                "stream_hosts": sorted({urlsplit(s.url).hostname for s in player.streams}),
            }
            if player.streams:
                result["manifest"] = await adapter.probe_manifest(player.streams[0])
            return result, 0 if player.status == "hls" else 2
        except SourceError as error:
            result["error"] = {"code": error.code, "message": str(error)}
            return result, 2


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only online-source connectivity probe (HTTP only)")
    parser.add_argument("--config", required=True)
    parser.add_argument("--query")
    parser.add_argument("--category", default="cartoons")
    parser.add_argument("--title-url")
    args = parser.parse_args()
    result, status = asyncio.run(probe(args))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
