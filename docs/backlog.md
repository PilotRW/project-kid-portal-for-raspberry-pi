# Backlog

## Bugs

- On-screen keyboard stays open after entering a PIN. After a successful PIN submit, the keyboard should hide and return focus to the active settings/admin view.

## Current Priority: third-party online sources

- Use ordinary HTTP/HLS streaming without torrents, P2P seeding or a local video library. Local storage is limited to configuration, parental approvals and bounded metadata/cover caches.
- Start with one independently implemented source adapter and one verified playback path. The current KlonTV probe covers catalog/search/metadata and detects regional player denial; it does not yet enable child access. See [online-sources-poc.md](online-sources-poc.md).
- Before enabling a source, verify content rights separately, obtain a playable source in the device network, validate manifest/segment hosts and Referer requirements, and test actual HLS playback on Chromium/Pi.
- Build the parent-approved title/episode catalog only after the playback probe succeeds. Unknown titles remain unavailable to children; source age labels and cartoon categories are metadata, not permission.
- Reuse parent/admin PIN checks, the common settings page, remote navigation and playback usage limits. Do not copy the existing external-site tile approach as a curated-content boundary.
- Add another source only after the first adapter and approval/playback flow are validated. Eneyida is a candidate, not an installed connector.

## Future: personal media library (Lower Priority)

- Add an optional personal media library to the kiosk, with a remote-friendly catalog and playback of parent-approved videos.
- Evaluate Jellyfin as a self-hosted media engine and integrate its catalog and playback into the existing kiosk UI. Keep the provider replaceable; choose the implementation after investigating device and browser compatibility.
- Plan file storage and a way for parents to add and manage media: evaluate a NAS or a USB drive on an always-on host, exposed via a local network file share (e.g. SMB). A separate file server may not be necessary if storage is attached to the media server.
- Parent portal: configure the media server and storage, select approved libraries or titles, and manage access without exposing file administration to children.
- Check Raspberry Pi playback, direct play versus transcoding, subtitles and audio languages, remote navigation, local-network availability, offline behavior, storage capacity and backups. Consider running the media server on a more capable separate host if needed.
- Use content the family is entitled to store and play. Media server and file storage are future options; do not assume torrent acquisition or subscription-service downloads.
