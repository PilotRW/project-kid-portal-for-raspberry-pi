import os
import subprocess
from pathlib import Path

import pytest


WATCHDOG = Path(__file__).resolve().parents[1] / "deploy/scripts/kid-portal-wifi-watchdog.sh"


@pytest.mark.parametrize(
    ("outcomes", "last_recovery", "expected_actions"),
    [
        ("ok", None, []),
        ("fail ok", None, []),
        ("fail fail", "900", []),
        ("fail fail ok", None, ["reconnect"]),
        ("fail fail fail ok", "600", ["reconnect", "restart"]),
    ],
)
def test_watchdog_confirms_failure_and_limits_recovery(tmp_path, outcomes, last_recovery, expected_actions):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "stub"
    stub.write_text(
        """#!/bin/bash
set -eu
case "${0##*/}" in
    ip) echo 'default via 192.0.2.1 dev wlan0' ;;
    ping)
        i=0
        if [[ -f "$TEST_DIR/attempts" ]]; then read -r i < "$TEST_DIR/attempts"; fi
        printf '%s\n' "$((i + 1))" > "$TEST_DIR/attempts"
        read -ra outcomes <<< "$TEST_OUTCOMES"
        [[ "${outcomes[i]}" = ok ]]
        ;;
    date) echo 1000 ;;
    nmcli)
        case "$*" in
            *'connection show --active') echo 'test-wifi:wlan0' ;;
            'connection up test-wifi') echo reconnect >> "$TEST_DIR/actions" ;;
            'radio wifi on') : ;;
            *) exit 1 ;;
        esac
        ;;
    systemctl) echo restart >> "$TEST_DIR/actions" ;;
    logger) : ;;
esac
""",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    for name in ("ip", "ping", "date", "nmcli", "systemctl", "logger"):
        (bin_dir / name).symlink_to(stub)
    stamp = tmp_path / "stamp"
    if last_recovery:
        stamp.write_text(f"{last_recovery}\n", encoding="utf-8")
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "TEST_DIR": str(tmp_path),
        "TEST_OUTCOMES": outcomes,
        "KID_PORTAL_WIFI_WATCHDOG_RECOVERY_STAMP": str(stamp),
        "KID_PORTAL_WIFI_WATCHDOG_CONFIRM_WAIT": "0",
        "KID_PORTAL_WIFI_WATCHDOG_RECOVERY_WAIT": "0",
        "KID_PORTAL_WIFI_WATCHDOG_RECOVERY_COOLDOWN": "180",
    }

    subprocess.run(["bash", str(WATCHDOG)], env=env, check=True, capture_output=True, timeout=5)

    actions = tmp_path / "actions"
    assert (actions.read_text().splitlines() if actions.exists() else []) == expected_actions
    if expected_actions:
        assert stamp.read_text().strip() == "1000"
