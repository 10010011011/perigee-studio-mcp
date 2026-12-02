---
title: PERIGEE Studio MCP
emoji: 🛰️
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
---

# PERIGEE Studio MCP

100% free, phone-deployable remote MCP server (Python 3.11 + FastMCP stateless Streamable HTTP + Blender 4.5.14 LTS Cycles CPU + Mini-GitHub) built for Claude Web/Mobile on the free 1-connector plan.

## Environment Secrets (Set in Hugging Face Space Settings — Never Commit)

| Secret | Purpose |
| --- | --- |
| `MCP_TOKEN` | URL-path secret (at least 32 random bytes, e.g. 43+ char URL-safe string) |
| `GITHUB_PAT` | Fine-grained GitHub PAT with **Contents: Read and Write** on the private project repo only |
| `GITHUB_REPO` | `owner/name` of your private project repo |
| `HF_TOKEN` | Optional free Hugging Face token for higher 2D-to-3D Space quota |
| `GIT_USER_NAME`, `GIT_USER_EMAIL` | Optional Git commit author identity |

**Generating & Rotating `MCP_TOKEN` on a phone:** Use any password generator (43+ alphanumeric/URL-safe characters, no `/` or `?`) or `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`. To rotate it, update `MCP_TOKEN` in Space Settings and update the connector URL in Claude.

## Phone-Only Deployment (8 Steps)

1. Create a **public** GitHub repo for this server and upload all files from this archive using GitHub's web upload.
2. Create a **private** GitHub repo for your PERIGEE project workspace. Create a fine-grained PAT with **Contents: Read & Write** scoped to that private repo only.
3. Create a **Hugging Face Space**: SDK **Docker**, **Blank** template, **CPU basic (free)**, **Public** (required so Claude can connect without HF headers; safe because zero secrets live in code).
4. In the Space's **Files** tab, upload `space/README.md` as `README.md` and `space/Dockerfile` as `Dockerfile`, then edit `ARG SERVER_REPO=OWNER/PERIGEE_SERVER_REPO` inside `Dockerfile` to match your Step 1 public repo.
5. In Space **Settings → Variables and secrets**, add `MCP_TOKEN`, `GITHUB_PAT`, and `GITHUB_REPO` (plus optional `HF_TOKEN`).
6. Wait for the Docker build to finish. Open `https://<your-space>.hf.space/health` (expect `ok`), then open `https://<your-space>.hf.space/<MCP_TOKEN>/health` to verify all components and open `https://<your-space>.hf.space/<MCP_TOKEN>/` for the phone web UI.
7. In **Claude Settings → Connectors**, add a custom connector with URL:
   `https://<your-space>.hf.space/<MCP_TOKEN>/mcp`
8. To update the server later: edit files in your public GitHub server repo, then tap **Factory Reboot / Rebuild** on the Space (the GitHub API ref cache-bust step pulls the newest code automatically).

## Day-1 Acceptance Test (Run in Order in a New Claude Chat)

1. `orient(check=true)` — Verify component health, seeded `CLAUDE.md`, `PLAN.md`, and visible 64x64 test image.
2. `map()` and `read("scenes/crate_demo.py")` — Verify compact tree and line-numbered reading.
3. `edit(ops=[{"op":"patch","path":"scenes/crate_demo.py","old":"width=0.03","new":"width=0.035"}])` — Verify surgical patch + automatic post-edit syntax & lint hook.
4. `git(op="snapshot", msg="day 1 acceptance test")` — Verify commit + push to your private repo.
5. `lint(scene="scenes/crate_demo.py", asset_type="prop")` — Verify bounds, 0 floating parts, 0 overlaps, and mobile budget pass.
6. `look(op="sheet", scene="scenes/crate_demo.py", shade="clay")` — Verify 4-up clay contact sheet image renders in Claude.
7. `look(op="zoom", scene="scenes/crate_demo.py", target="crate_latch", shade="full")` — Verify 100% close-up detail crop.
8. `render(scene="scenes/crate_demo.py", cam="hero", preset="square_512", samples=24, safe_zone=true)` followed by `job(op="status", job_id=...)` and `job(op="result", job_id=...)` — Verify async Cycles render lands in `plates/crate_demo/`.

## Small hosts (Render free, 512 MB)

- The server detects its RAM limit and switches to **low-memory mode**: OIDN denoising off (it needs 0.5-1 GB), one render thread, long side capped at 1280 px. Blender also runs under a kernel memory cap, so a heavy render returns `err: oom` instead of crashing the server. Check `/health` for `mem_limit_mb` and `lowmem`.
- Only one Blender process runs at a time; slow `look` ops move to jobs automatically.
- `render(remote=true)` uses GitHub Actions for heavy renders; setup is in `guides/troubleshooting.md`.
