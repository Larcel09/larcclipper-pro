"""Integration tests for Task 4: JSON-Lines sidecar stdio IPC protocol."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from larcclipper_core import sidecar


def test_sidecar_subprocess_ping_probe_and_error(tmp_path: Path) -> None:
    """Spawn `python -m larcclipper_core.sidecar` and verify real JSON-Lines round-trip."""
    env = os.environ.copy()
    env["LARCCLIPPER_DATA_DIR"] = str(tmp_path / "appdata")
    env["PYTHONIOENCODING"] = "utf-8"

    requests_lines = "\n".join(
        [
            json.dumps({"id": "1", "command": "ping", "params": {}}),
            json.dumps({"id": "2", "command": "probe_dependencies", "params": {}}),
            json.dumps({"id": "3", "command": "detect_gpu", "params": {}}),
            json.dumps({"id": "4", "command": "unknown_cmd_xyz", "params": {}}),
            json.dumps({"id": "5", "command": "shutdown", "params": {}}),
        ]
    ) + "\n"

    proc = subprocess.run(
        [sys.executable, "-m", "larcclipper_core.sidecar"],
        input=requests_lines,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr

    lines = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip()]
    responses = {item["id"]: item for item in lines if item.get("type") == "response"}

    assert responses["1"]["ok"] is True
    assert responses["1"]["data"]["version"] == "0.5.0"
    assert responses["1"]["data"]["status"] == "ok"

    assert responses["2"]["ok"] is True
    assert responses["2"]["data"]["all_core_ready"] is False
    assert responses["2"]["data"]["yt_dlp"]["installed"] is False

    assert responses["3"]["ok"] is True
    assert "encoder" in responses["3"]["data"]
    assert "hardware_gpus" in responses["3"]["data"]

    assert responses["4"]["ok"] is False
    assert "Unknown sidecar command" in responses["4"]["error"]

    assert responses["5"]["ok"] is True


def test_sidecar_dispatch_cookies_lifecycle(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path / "appdata"))
    res_empty = sidecar.dispatch_command("load_cookies_status")
    assert res_empty["configured"] is False

    saved = sidecar.dispatch_command(
        "save_cookies",
        {
            "content": "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t2147483647\tSID\tok\n"
        },
    )
    assert saved["saved"] is True

    loaded = sidecar.dispatch_command("load_cookies_status")
    assert loaded["configured"] is True
    assert loaded["has_youtube"] is True

    sidecar.dispatch_command("clear_cookies")
    assert sidecar.dispatch_command("load_cookies_status")["configured"] is False
