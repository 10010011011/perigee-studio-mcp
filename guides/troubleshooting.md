# Troubleshooting Common Studio Errors

- **`blender_missing` / component down:** Call `orient(check=true)` or open `/<MCP_TOKEN>/health` to see which binary failed self-check.
- **VRM add-on unavailable:** Blender 4.2+ ships it only on extensions.blender.org (the GitHub tags are notice-only stubs). `scripts/install_system.sh` installs it from there at build time; the build log prints `VRM_OK <module>` or `VRM_NOT_ENABLED`. Rebuild after fixing network access.
- **`err: oom`:** Blender hit the memory cap (small hosts such as Render free, 512 MB). Low-memory mode is automatic: denoise off, single thread, long side capped at 1024 px (`LOWMEM`, `LOWMEM_MAX_SIDE`, `MEM_LIMIT_MB`, `BLENDER_MEM_CAP_MB` override it; `/health` shows `mem_limit_mb` and `lowmem`). For bigger or denoised renders use `render(remote=true)`.
- **`render(remote=true)`:** renders on GitHub Actions (7 GB RAM). One-time setup: copy `ops/render.yml` from the server repo to `.github/workflows/render.yml` in the workspace repo. The server pushes a `render/<id>` branch with the working tree; the workflow commits `plates/` back; results land in `plates/` like a local render. Takes about 3-6 minutes, mostly installing Blender.
- **`state: lost` on a job:** the host restarted (free-tier disks are wiped) and job records do not survive. Re-run the job.
- **`patch_mismatch`:** `edit(op="patch")` requires `old` to appear exactly once. Call `read` with a line range first and include 1–2 surrounding context lines.
- **`commit_guard` refusal:** Remove/compress oversized files (>25MB) or textures (>2048px), or pass `force=true` only when intentional.
- **Slow `render` or `timeout`:** Small hosts have 0.1-2 vCPUs. Heavy `look` ops run as jobs after 25 s (poll `job(op="result")`, then `look(op="view")` on the returned path). Use `samples=16–24` for tests and `samples=48–64` at `plate_mobile` (`1280x720`) for finals; `render` always runs async—check progress with `job(op="status", job_id=...)`.
- **`gen3d_failed`:** Public HF 2D-to-3D Spaces rate-limit or change APIs. Set `HF_TOKEN` in Space Secrets or update `spaces.json` in the workspace repo without redeploying.
