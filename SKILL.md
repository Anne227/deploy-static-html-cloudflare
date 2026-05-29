---
name: deploy-static-html-cloudflare
description: Deploy and maintain a single static HTML page or small static site on Cloudflare Workers/Pages using Wrangler. Use when Codex needs to publish a local index.html as a public URL, update an existing workers.dev static HTML site after edits, avoid manual uploads, verify the live page changed, or set up a repeatable Cloudflare deployment workflow.
---

# Deploy Static HTML to Cloudflare

## Core Idea

Use Wrangler to deploy a clean static-assets directory to Cloudflare. Do not deploy a working Git directory directly, because Wrangler will upload every file under the assets path, including `.git` and temporary files.

Recommended flow:

```text
edit local HTML
-> copy only deployable assets to a clean deploy directory
-> wrangler deploy --assets <clean-dir>
-> verify the live URL with cache-busting query params
```

## Preconditions

Check these before deploying:

- A Cloudflare account is available.
- Wrangler is installed or can be installed.
- The target HTML page is named `index.html`, or the deploy directory contains an `index.html`.
- The deploy target is known, usually a Worker name such as `bi-dashboard`.
- The desired public URL is known or expected, usually `https://<worker-name>.<subdomain>.workers.dev/`.

If Wrangler is missing, install it with the user's available package manager. If no package manager exists but Node is available, bootstrap npm or install Wrangler into a user-local directory. Do not require global system changes unless the user asks.

## Deploy Workflow

1. Locate the source HTML.

   Prefer an explicit path from the user. If the user only says "this page" or "current dashboard", inspect the workspace for `index.html` and confirm the likely source by checking title text.

2. Create a clean deploy directory.

   Use a directory outside the Git repo when possible, for example:

   ```text
   /path/to/project-deploy-clean
   ```

   Copy only public assets:

   - `index.html`
   - referenced CSS/JS/image files, if any

   Exclude:

   - `.git/`
   - `.wrangler/`
   - `node_modules/`
   - source notes, private docs, exports, screenshots, credentials, tokens, and local caches

3. Log in to Cloudflare if needed.

   Run:

   ```bash
   wrangler whoami
   ```

   If unauthenticated, run:

   ```bash
   wrangler login
   ```

   Ask the user to complete browser OAuth. Continue only after `wrangler whoami` succeeds.

4. Deploy.

   For static HTML on Workers:

   ```bash
   wrangler deploy --name <worker-name> --assets <clean-deploy-dir> --compatibility-date <YYYY-MM-DD> --message "<short message>"
   ```

   Example:

   ```bash
   wrangler deploy --name bi-dashboard --assets /Users/me/project-deploy-clean --compatibility-date 2026-05-28 --message "Update BI value dashboard"
   ```

5. Verify.

   Use a cache-busting query string:

   ```bash
   curl -sS -D headers.txt -o live.html 'https://<url>/?t=<timestamp>'
   ```

   Check:

   - `HTTP 200`
   - `content-type: text/html`
   - expected title or text appears in `live.html`
   - old title or old text no longer appears
   - sensitive files are not exposed:

   ```bash
   curl -sS -o /dev/null -w '%{http_code}\n' 'https://<url>/.git/config'
   ```

   This should return `404`.

## GitHub Sync

If the user wants version history or future Git-based automation, also maintain a GitHub repository.

Minimum commands after edits:

```bash
git status --short
git add index.html
git commit -m "Update dashboard"
git push
```

GitHub sync alone does not update an existing manual Worker unless Cloudflare Git integration is configured. If the live URL is a manual Worker deployment, still run `wrangler deploy`.

## When the Live Page Does Not Change

Diagnose in this order:

1. Fetch the live HTML with a cache-busting URL and inspect text markers.
2. Confirm the local source file has the new text.
3. Confirm the clean deploy directory has the same file.
4. Confirm Wrangler deployed to the expected Worker name.
5. Confirm the user is visiting the correct URL.
6. If a GitHub repo was pushed, confirm Cloudflare is actually connected to that repo. If not, GitHub changes will not update the Worker.

## Use the Script

For a standard deploy, prefer the bundled script:

```bash
python3 scripts/deploy_static_html_cloudflare.py \
  --source /path/to/index.html \
  --worker-name bi-dashboard \
  --url https://bi-dashboard.example.workers.dev/
```

The script creates a clean deploy directory, runs Wrangler, verifies live markers, and checks that `/.git/config` is not exposed.
