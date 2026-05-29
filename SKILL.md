---
name: deploy-static-html-cloudflare
description: Deploy and maintain a single static HTML page or small static site as a verified public URL. Use when Codex needs to publish a local index.html, update a Cloudflare Workers/Pages static site with Wrangler, fall back to GitHub Pages when Cloudflare default domains are inaccessible, avoid manual uploads, and verify the final page can be opened.
---

# Deploy Static HTML to Cloudflare

## Core Idea

Use Wrangler to deploy a clean static-assets directory to Cloudflare, then verify the final delivery URL. Do not deploy a working Git directory directly, because Wrangler will upload every file under the assets path, including `.git` and temporary files.

Deployment success is not delivery success. For external-facing pages, the task is complete only when the final URL returns HTML and contains the expected page text. If `workers.dev` or `pages.dev` is blocked or unstable for the user, switch to GitHub Pages or another verified fallback and give that URL.

Recommended flow:

```text
edit local HTML
-> copy only deployable assets to a clean deploy directory
-> wrangler deploy --assets <clean-dir>
-> verify the live URL with cache-busting query params
-> if Cloudflare is not accessible, publish/verify a GitHub Pages fallback
-> return only the verified public URL
```

## Preconditions

Check these before deploying:

- A Cloudflare account is available.
- Wrangler is installed or can be installed.
- The target HTML page is named `index.html`, or the deploy directory contains an `index.html`.
- The deploy target is known, usually a Worker name such as `bi-dashboard`.
- The desired public URL is known or expected, usually `https://<worker-name>.<subdomain>.workers.dev/`.
- For external sharing, have a fallback ready, preferably a GitHub repo with Pages enabled or credentials that can enable it.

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

5. Verify Cloudflare.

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

6. Verify the user-facing URL.

   If Cloudflare verification fails or the user says the link cannot open:

   - Do not keep retrying similar `workers.dev` or `pages.dev` subdomains.
   - Publish the same `index.html` to GitHub Pages, or reuse another domain already known to open.
   - Verify `HTTP 200`, `content-type: text/html`, and all expected markers on the fallback URL.
   - The final answer should make the fallback URL the primary URL.

## GitHub Pages Fallback

Use GitHub Pages when Cloudflare default domains cannot be opened by the user or target audience. This is a delivery fallback, not just version history.

Minimum manual flow:

```bash
git status --short
git add index.html path/index.html
git commit -m "Update dashboard"
git push
```

Ensure Pages is enabled from the target branch and verify:

```text
https://<owner>.github.io/<repo>/<path>/
```

The bundled script can do this automatically when `--github-pages-repo` is provided.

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

For external-facing pages, prefer passing a GitHub Pages fallback so the script can still return a working public URL when Cloudflare default domains are blocked:

```bash
python3 scripts/deploy_static_html_cloudflare.py \
  --source /path/to/index.html \
  --worker-name bi-dashboard \
  --url https://bi-dashboard.example.workers.dev/ \
  --github-pages-repo OWNER/REPO \
  --github-pages-dir /path/to/local/repo \
  --github-pages-path customer-usage \
  --must-contain "Expected page title"
```

If the fallback already exists and should only be verified:

```bash
python3 scripts/deploy_static_html_cloudflare.py \
  --source /path/to/index.html \
  --worker-name bi-dashboard \
  --url https://bi-dashboard.example.workers.dev/ \
  --fallback-url https://owner.github.io/repo/customer-usage/ \
  --must-contain "Expected page title"
```

Use the printed `Public URL` as the final answer. Do not present a Cloudflare URL as the main result if the script verified a fallback instead.
