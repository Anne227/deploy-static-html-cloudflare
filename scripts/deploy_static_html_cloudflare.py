#!/usr/bin/env python3
"""Deploy static HTML and return a verified public URL."""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import os
import shutil
import subprocess
import sys
import tempfile
import time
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


def verify_url(url: str, must_contain: list[str], must_not_contain: list[str], require_git_404: bool = True) -> None:
    live_url = url.rstrip("/") + f"/?t={dt.datetime.now().strftime('%Y%m%d%H%M%S')}"
    status, body = fetch_text(live_url)
    if status != 200:
        raise RuntimeError(f"Expected HTTP 200 from {live_url}, got {status}")

    for marker in must_contain:
        if marker not in body:
            raise RuntimeError(f"Live page is missing expected marker: {marker}")
    for marker in must_not_contain:
        if marker in body:
            raise RuntimeError(f"Live page still contains old marker: {marker}")

    if require_git_404:
        git_status, _ = fetch_text(url.rstrip("/") + "/.git/config")
        if git_status != 404:
            raise RuntimeError(f"Expected /.git/config to return 404, got {git_status}")


def verify_with_retries(
    url: str,
    must_contain: list[str],
    must_not_contain: list[str],
    attempts: int,
    delay_seconds: int,
    require_git_404: bool = True,
) -> None:
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            verify_url(url, must_contain, must_not_contain, require_git_404=require_git_404)
            return
        except Exception as exc:
            last_error = exc
            if attempt == attempts:
                break
            print(f"Verification attempt {attempt}/{attempts} failed for {url}: {exc}")
            time.sleep(delay_seconds)
    assert last_error is not None
    raise last_error


def parse_github_repo(repo: str) -> tuple[str, str]:
    parts = repo.strip().strip("/").split("/")
    if len(parts) != 2 or not all(parts):
        raise ValueError("--github-pages-repo must look like OWNER/REPO")
    return parts[0], parts[1]


def github_pages_url(repo: str, path: str) -> str:
    owner, name = parse_github_repo(repo)
    clean_path = path.strip("/")
    base = f"https://{owner.lower()}.github.io/{name}/"
    return base + (clean_path + "/" if clean_path else "")


def ensure_git_repo(repo: str, repo_dir: Path, branch: str) -> None:
    if repo_dir.exists():
        run(["git", "fetch", "origin", branch], cwd=repo_dir)
        run(["git", "checkout", branch], cwd=repo_dir)
        run(["git", "pull", "--ff-only", "origin", branch], cwd=repo_dir)
        return

    repo_dir.parent.mkdir(parents=True, exist_ok=True)
    run(["git", "clone", f"https://github.com/{repo}.git", str(repo_dir)])
    run(["git", "checkout", branch], cwd=repo_dir)


def publish_to_github_repo(source: Path, repo: str, repo_dir: Path, branch: str, publish_path: str, message: str) -> str:
    ensure_git_repo(repo, repo_dir, branch)

    target_dir = repo_dir / publish_path.strip("/")
    copy_clean(source, target_dir)

    run(["git", "add", str(target_dir.relative_to(repo_dir))], cwd=repo_dir)
    diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=repo_dir)
    if diff.returncode == 0:
        print("No GitHub Pages file changes to commit.")
    else:
        run(["git", "commit", "-m", message], cwd=repo_dir)
    run(["git", "push", "origin", branch], cwd=repo_dir)
    return github_pages_url(repo, publish_path)


def github_credentials() -> tuple[str, str]:
    completed = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        text=True,
        capture_output=True,
        check=True,
    )
    fields: dict[str, str] = {}
    for line in completed.stdout.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            fields[key] = value
    username = fields.get("username")
    password = fields.get("password")
    if not username or not password:
        raise RuntimeError("GitHub credentials are unavailable. Log in to GitHub for git push first.")
    return username, password


def enable_github_pages(repo: str, branch: str) -> None:
    username, password = github_credentials()
    auth = base64.b64encode(f"{username}:{password}".encode()).decode()
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Basic {auth}",
        "Content-Type": "application/json",
        "User-Agent": "codex-static-html-deploy",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    data = (f'{{"source":{{"branch":"{branch}","path":"/"}}}}').encode()
    url = f"https://api.github.com/repos/{repo}/pages"
    req = Request(url, data=data, headers=headers, method="POST")
    try:
        with urlopen(req, timeout=30) as resp:
            print(f"GitHub Pages enabled: HTTP {resp.status}")
            return
    except HTTPError as exc:
        if exc.code not in {409, 422}:
            raise RuntimeError(f"Failed to enable GitHub Pages: HTTP {exc.code} {exc.read().decode(errors='replace')}")

    req = Request(url, data=data, headers=headers, method="PUT")
    try:
        with urlopen(req, timeout=30) as resp:
            print(f"GitHub Pages source confirmed: HTTP {resp.status}")
    except HTTPError as exc:
        if exc.code not in {204, 409, 422}:
            raise RuntimeError(f"Failed to update GitHub Pages: HTTP {exc.code} {exc.read().decode(errors='replace')}")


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
    parser.add_argument("--fallback-url", help="Already-published fallback URL to verify if Cloudflare is inaccessible")
    parser.add_argument("--github-pages-repo", help="GitHub repo OWNER/REPO to publish as an automatic fallback")
    parser.add_argument("--github-pages-dir", help="Local checkout path for the GitHub Pages repo")
    parser.add_argument("--github-pages-branch", default="main")
    parser.add_argument("--github-pages-path", default="", help="Repo subdirectory to publish into, for example customer-usage")
    parser.add_argument("--github-pages-url", help="Override the computed GitHub Pages URL")
    parser.add_argument(
        "--allow-github-pages-fallback",
        action="store_true",
        help="Explicitly allow publishing to GitHub Pages if Cloudflare delivery fails",
    )
    parser.add_argument("--verify-attempts", type=int, default=2)
    parser.add_argument("--verify-delay-seconds", type=int, default=5)
    args = parser.parse_args()

    if args.github_pages_repo and not args.allow_github_pages_fallback:
        raise RuntimeError(
            "GitHub Pages fallback was requested but not explicitly allowed. "
            "Add --allow-github-pages-fallback only when the user wants GitHub Pages."
        )

    source = Path(args.source).expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(source)

    deploy_dir = Path(args.deploy_dir).expanduser().resolve() if args.deploy_dir else Path(
        tempfile.mkdtemp(prefix=f"{args.worker_name}-deploy-")
    )
    copy_clean(source, deploy_dir)

    if not (deploy_dir / "index.html").exists():
        raise FileNotFoundError(f"{deploy_dir}/index.html is required")

    cloudflare_deployed = False
    try:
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
        cloudflare_deployed = True
    except Exception as exc:
        if not (args.fallback_url or args.github_pages_repo):
            raise
        print(f"Cloudflare deploy failed, continuing to fallback delivery: {exc}")

    public_url = args.url
    try:
        if not cloudflare_deployed:
            raise RuntimeError("Cloudflare deployment did not complete")
        verify_with_retries(
            args.url,
            args.must_contain,
            args.must_not_contain,
            args.verify_attempts,
            args.verify_delay_seconds,
        )
        print(f"Cloudflare URL verified: {args.url}")
    except Exception as primary_exc:
        print(f"Cloudflare URL verification failed: {primary_exc}")
        if args.fallback_url:
            verify_with_retries(
                args.fallback_url,
                args.must_contain,
                args.must_not_contain,
                args.verify_attempts,
                args.verify_delay_seconds,
            )
            public_url = args.fallback_url
            print(f"Fallback URL verified: {args.fallback_url}")
        elif args.github_pages_repo:
            repo_dir = Path(args.github_pages_dir).expanduser().resolve() if args.github_pages_dir else Path(
                tempfile.gettempdir()
            ) / f"{args.github_pages_repo.replace('/', '-')}-pages"
            github_url = args.github_pages_url or publish_to_github_repo(
                source,
                args.github_pages_repo,
                repo_dir,
                args.github_pages_branch,
                args.github_pages_path,
                args.message,
            )
            try:
                enable_github_pages(args.github_pages_repo, args.github_pages_branch)
            except Exception as exc:
                print(f"Could not confirm GitHub Pages settings via API: {exc}")
                print("Continuing to live URL verification; if it fails, enable GitHub Pages from the repo settings.")
            verify_with_retries(
                github_url,
                args.must_contain,
                args.must_not_contain,
                max(args.verify_attempts, 12),
                args.verify_delay_seconds,
                require_git_404=False,
            )
            public_url = github_url
            print(f"GitHub Pages URL verified: {github_url}")
        else:
            raise RuntimeError(
                "Cloudflare deployed, but the URL could not be verified. "
                "Provide --fallback-url or --github-pages-repo so the skill can return an accessible public URL."
            ) from primary_exc

    print(f"Public URL: {public_url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
