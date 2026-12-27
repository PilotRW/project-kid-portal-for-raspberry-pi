# Online Sources: First Probe

Status: diagnostic adapter only, 2026-12-08. No new source has been enabled in the child kiosk or deployed into the running application.

## Existing Integration

HDRezka/Rezka is currently an external-site tile: `/api/sites` supplies the configured URL and `app/static/app.js` navigates Chromium to it. `PolicyManager` builds the domain allowlist. There is no existing Rezka catalog adapter, title approval store or application-controlled HLS player to reuse.

Reusable parts are the parent/admin PIN verification and lockout, unified admin page, remote navigation and daily playback usage tracker. The YouTube iframe guard is provider-specific; its iframe playback code is not an HTTP/HLS player.

## Measured Results

These observations were made from the Mac and, where stated, from the home Raspberry Pi on its existing network. An HTTP 200 response is not evidence that a player or video works.

| Check | Result |
| --- | --- |
| KlonTV catalog at `https://klonua.com/multfilmy/` | HTTP 200 on Mac and Pi; the adapter returns 20 titles with normalized cover URLs. |
| KlonTV search for `Острів` | HTTP GET search works on Mac and Pi; results are parsed as catalog metadata. |
| Movie metadata | `https://klonua.com/multfilmy/25531-ostriv-skarbiv.html` returns title, poster, description, year 2002 and genres. No age label was returned. |
| Movie player | The page points to `https://ashdi.vip/vod/308911?multivoice`. On both Mac and Pi its HTML explicitly says the player is unavailable in this country. Adapter status: `geo_blocked`, zero streams. |
| Series metadata | `https://klonua.com/multserialy/16341-volt-disnei-kolekciia-multfilmiv.html` returns metadata on Mac. Its player is `https://ashdi.vip/serial/4458?multivoice`. |
| Live seasons/episodes | The series player returns the same regional denial on Mac. No live episode list was verified. Nested season/audio/episode parsing is covered by synthetic tests only. |
| Eneyida catalog | `https://eneyida.tv/cartoon/` returns HTTP 200 on Mac and Pi. |
| Eneyida title pages | On Mac the checked pages `10070-snigova-koroleva.html`, `10136-frankelda.html` and `6320-shrek-nazavzhdy.html` returned metadata but no source playback iframe. The reason is not established; no Eneyida connector has been implemented. |
| HLS manifests/segments | Not obtained from the checked source players. Actual browser playback, codecs, subtitles, live dubs, Referer requirements, CORS and CDN hosts remain unverified. |
| Chromium capability probe | A separate headless browser probe timed out. It is not evidence for or against HLS support. It did not control the HDMI browser. |
| Content rights | Not established for the checked titles. Category and age labels are not treated as either permission to watch or licensing evidence. |

The probe sent a normal source-page Referer when requesting the player. It did not change region, solve challenges, execute provider JavaScript, or open any new domains in Chromium policy.

The Raspberry Pi also reported `ValueError: bad marshal data` while pip imported the standard-library HTML parser. A separate temporary `PYTHONPYCACHEPREFIX` let the diagnostic code run without changing system files. This is a separate device-health observation, not an explanation for the provider's country-denial page.

## Diagnostic Adapter

- `app/services/online_sources.py`: independently implemented KlonTV catalog/search/details and plain PlayerJS metadata reader, HTTP-only host validation, size/time/redirect limits, explicit player availability results and an HLS playlist probe.
- `app/probe_online_source.py`: repeatable command-line probe. Output contains metadata and a readiness report; short-lived stream URLs are omitted from the report. Exit code `2` means playback readiness was not established.
- `config/online-sources.example.json`: separate opt-in example. `enabled` and `rights_verified` are false, and `stream_hosts` is empty until a CDN is observed and reviewed. This file is not merged into the production config or loaded by an API route.
- `tests/test_online_sources.py`: synthetic fixtures for metadata, both season/dub hierarchies, duplicate choices, denied geography, HTTP host restrictions, redirects, search encoding, response bounds and HLS resources.

The adapter retrieves HTML, images' URLs and small playlists only. It does not retrieve or save a movie, run a torrent/P2P client, follow `magnet:`/WebSocket URLs, or execute a remote embed. A future adapter can use the same metadata/result models; the current CLI intentionally instantiates only KlonTV.

Run after installing the project's dependencies:

```bash
.venv/bin/python -m app.probe_online_source \
  --config config/online-sources.example.json \
  --query 'Острів' \
  --title-url https://klonua.com/multfilmy/25531-ostriv-skarbiv.html

.venv/bin/python -m app.probe_online_source \
  --config config/online-sources.example.json \
  --category cartoon_series \
  --title-url https://klonua.com/multserialy/16341-volt-disnei-kolekciia-multfilmiv.html
```

`hls` means the adapter found HTTP HLS sources, not that a title is child-approved, licensed, decoded correctly or ready for production. The manifest probe verifies the playlist header and allowlists each referenced URI before making any further resource access. It does not fetch keys or media segments. Further playlists, redirects and segments need the same validation in a production relay.

## Next Gate: One Playable, Reviewed Title

1. Establish an authorized, directly accessible source/title in the actual device network. A different reachable catalog is insufficient if it embeds the same blocked player host.
2. Obtain its manifest and one bounded test segment. Record actual codec, MIME, CORS, Referer/Origin and subtitle behavior. Do not copy CloudStream's Referer assumption into production without measuring it.
3. Test an application-owned player on the Pi. Use a maintained HLS playback library where native support is absent, unload the source on Home/Back, and feed active playback into the existing daily limit tracker. Keep HLS assets local and pin their dependency versions.
4. Choose direct playback only if CORS and request headers permit it. Otherwise build a bounded streaming relay that validates every URL and redirect against configured hosts, carries only required upstream headers and never stores the video. Do not expose a generic `?url=` network proxy.
5. Add a parent-only catalog/search tab to the common Settings/Admin page. Parent approval is per stable provider/title ID, with a separate explicit choice if approval should cover an entire series. Store approvals separately from the transient stream URLs; support revocation and an approval audit trail.
6. Children see only approved titles. Re-check approval and daily limits when opening the watch page and issuing any playback resource. Do not grant access just because an item is in a cartoon category or because the source reports a low age rating.
7. Prefer same-origin metadata/cover and controlled playback endpoints. Update Chromium policies with measured, narrowly scoped hosts only if direct requests are needed. Do not add a direct source-site tile as an alternative route around parental approval.

No admin UI, parental title approval or child catalog was added by this probe. Those are the next implementation stage after the live playback gate, not implied features of the diagnostic adapter.

## References and Licensing

- [CloudStream Ukrainian extensions](https://github.com/CakesTwix/cloudstream-extensions-uk), [GPL-3.0 license](https://github.com/CakesTwix/cloudstream-extensions-uk/blob/master/LICENSE).
- [KlonTV reference](https://github.com/CakesTwix/cloudstream-extensions-uk/blob/master/KlonTVProvider/src/main/kotlin/com/lagradost/KlonTVProvider.kt).
- [Eneyida reference](https://github.com/CakesTwix/cloudstream-extensions-uk/blob/master/EneyidaProvider/src/main/kotlin/com/lagradost/EneyidaProvider.kt).

The Kotlin files were inspected as references; no Kotlin implementation, extraction function or external fixture was copied into this repository. The Python probe was written against observed HTML and synthetic fixtures. Any future reuse of GPL-covered implementation needs a separate license decision for the project. Software licensing and the rights to each video remain separate questions.
