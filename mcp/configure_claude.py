"""Prepare the S22 Claude Desktop entry and optionally merge it locally."""

import argparse
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = "chicago-air-planner"
CONFIG = Path.home() / "Library/Application Support/Claude/claude_desktop_config.json"


def document(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def install(path, entry):
    previous = path.read_bytes() if path.is_file() else b""
    current = json.loads(previous) if previous else {}
    servers = current.setdefault("mcpServers", {})
    if servers.get(SERVER) == entry:
        return "unchanged"
    if SERVER in servers:
        raise ValueError(f"An unrelated {SERVER!r} entry already exists")
    servers[SERVER] = entry
    if previous:
        backup = (
            ROOT
            / "tmp"
            / "mcp"
            / f"claude-config-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
        )
        backup.parent.mkdir(parents=True, exist_ok=True)
        with os.fdopen(
            os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
        ) as handle:
            handle.write(previous)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        tmp = Path(temp.name)
        try:
            temp.write(document(current))
            temp.flush()
            if (path.read_bytes() if path.is_file() else b"") != previous:
                raise ValueError("Claude config changed concurrently. Retry the merge.")
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    return "installed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true")
    args = parser.parse_args()
    python = ROOT / ".venv/bin/python"
    if not python.is_file():
        raise FileNotFoundError(
            "Create the project Python 3.15 virtual environment first"
        )
    entry = {"command": str(python), "args": ["-I", str(ROOT / "mcp/server.py")]}
    output = ROOT / "output/mcp"
    output.mkdir(parents=True, exist_ok=True)
    fragment = output / "claude_desktop_entry.json"
    fragment.write_bytes(document({"mcpServers": {SERVER: entry}}))
    if args.install:
        status = install(CONFIG, entry)
        (output / "claude_desktop_install.json").write_bytes(
            document({"status": status, "server": SERVER, "config_path": str(CONFIG)})
        )
        print(f"{SERVER}: {status}")
    else:
        print(fragment)


if __name__ == "__main__":
    main()
