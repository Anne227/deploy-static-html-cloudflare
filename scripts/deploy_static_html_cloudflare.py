#!/usr/bin/env python3
"""Deploy a static index.html directory to Cloudflare Workers via Wrangler."""

from __future__ import annotations

import argparse
import datetime as dt
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


EXCLUDE_DIRS = {".git", ".wrangler", "node_modules", "__pycache__"}


def run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    print("+", " ".join(cmd))
    return subprocess.run(cmd, cwd=cwd, check=True, text=True)


def copy_clean(src: Path, dst: Path) -> None:
    if src.is_file():
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst / "index.html")
        return

    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)

    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith(".")]
        root_path = Path(root)
        rel = root_path.relative_to(src)
        target_root = dst / rel
        target_root.mkdir(parents=True, exist_ok=True)
        for name in files:
            if name.startswith("."):
                continue
            shutil.copy2(root_path / name, target_root / name)


def fetch_text(url: str) -> tuple[int, str]:
    req = Request(url, headers={"User-Agent": "codex-cloudflare-deploy-skill"})
    try:
        with urlopen(req, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")
    except Exception as exc:
        raise RuntimeError(f"Failed to fetch {url}: {exc}") from exc


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, help="Path to index.html or static site directory")
    parser.add_argument("--worker-name", required=True, help="Cloudflare Worker name")
    parser.add_argument("--url", required=True, help="Live URL to verify")
    parser.add_argument("--wrangler", default="wrangler", help="Path to wrangler executable")
    parser.add_argument("--compatibility-date", default=dt.date.today().isoformat())
    parser.add_argument("--message", default="Update static HTML")
    parser.add_argument("--must-contain", action="append", default=[])
    parser.add_argument("--must-not-contain", action="append", default=[])
    parser.add_argument("--deploy-dir", help="Optional clean deploy directory to reuse")
    args = parser.parse_args()

    source = Path(args.source).expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(source)

    deploy_dir = Path(args.deploy_dir).expanduser().resolve() if args.deploy_dir else Path(
        tempfile.mkdtemp(prefix=f"{args.worker_name}-deploy-")
    )
    copy_clean(source, deploy_dir)

    if not (deploy_dir / "index.html").exists():
        raise FileNotFoundError(f"{deploy_dir}/index.html is required")

    run([args.wrangler, "whoami"])
    run([
        args.wrangler,
        "deploy",
        "--name",
        args.worker_name,
        "--assets",
        str(deploy_dir),
        "--compatibility-date",
        args.compatibility_date,
        "--message",
        args.message,
    ])

    live_url = args.url.rstrip("/") + f"/?t={dt.datetime.now().strftime('%Y%m%d%H%M%S')}"
    status, body = fetch_text(live_url)
    if status != 200:
        raise RuntimeError(f"Expected HTTP 200 from {live_url}, got {status}")

    for marker in args.must_contain:
        if marker not in body:
            raise RuntimeError(f"Live page is missing expected marker: {marker}")
    for marker in args.must_not_contain:
        if marker in body:
            raise RuntimeError(f"Live page still contains old marker: {marker}")

    git_status, _ = fetch_text(args.url.rstrip("/") + "/.git/config")
    if git_status != 404:
        raise RuntimeError(f"Expected /.git/config to return 404, got {git_status}")

    print(f"Deployed and verified: {args.url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
