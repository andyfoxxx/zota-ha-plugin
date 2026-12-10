"""Create GitHub Releases for every version in CHANGELOG.md.

Usage:
    python tools/make_releases.py <token-file>

The token is read from the given file (or GITHUB_TOKEN env) and never printed.
Requires a fine-grained PAT with Contents: read/write on the repo
(or a classic PAT with `public_repo`).
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = "andyfoxxx/zota-ha-plugin"
API = f"https://api.github.com/repos/{REPO}/releases"
CHANGELOG = Path(__file__).resolve().parents[1] / "CHANGELOG.md"


def parse_changelog() -> list[tuple[str, str]]:
    """(version, body) из CHANGELOG.md, от старых к новым."""
    text = CHANGELOG.read_text(encoding="utf-8")
    # секции вида "## [0.6.2] — 2026-12-10"
    parts = re.split(r"^## \[([^\]]+)\][^\n]*\n", text, flags=re.M)
    out: list[tuple[str, str]] = []
    for i in range(1, len(parts) - 1, 2):
        version = parts[i]
        body = parts[i + 1].split("\n---\n")[0].strip()
        out.append((version, body))
    out.reverse()  # сначала старые версии
    return out


def api(method: str, url: str, token: str, payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode() if payload else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"{}")


def main() -> int:
    if len(sys.argv) < 2 and not os.environ.get("GITHUB_TOKEN"):
        print(__doc__)
        return 2
    token = (
        Path(sys.argv[1]).read_text(encoding="utf-8").strip()
        if len(sys.argv) > 1
        else os.environ["GITHUB_TOKEN"]
    )

    # существующие релизы — чтобы не задваивать
    status, data = api("GET", API, token)
    if status != 200:
        print(f"ошибка доступа к репозиторию: HTTP {status} {str(data)[:200]}")
        return 1
    existing = {rel.get("tag_name") for rel in data}

    ok = fail = skip = 0
    for version, body in parse_changelog():
        tag = f"v{version}"
        if "." not in version or "test" in version or version.count(".") > 2:
            skip += 1
            continue
        if tag in existing:
            print(f"пропущен (уже есть): {tag}")
            skip += 1
            continue
        status, resp = api(
            "POST",
            API,
            token,
            {
                "tag_name": tag,
                "name": f"{tag}",
                "body": body,
                "draft": False,
                "prerelease": False,
            },
        )
        if status in (200, 201):
            print(f"создан релиз: {tag}")
            ok += 1
        else:
            print(f"ошибка {tag}: HTTP {status} {str(resp)[:200]}")
            fail += 1

    print(f"\nитого: создано {ok}, пропущено {skip}, ошибок {fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
