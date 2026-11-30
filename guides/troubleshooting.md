# Troubleshooting Common Studio Errors

- **`blender_missing` / component down:** Call `orient(check=true)` or open `/<MCP_TOKEN>/health` to see which binary failed self-check.
- **`io_scene_vrm unavailable`:** VRM add-on zip did not match Blender 4.5 LTS or failed download during Docker build. Check Dockerfile VRM install step and rebuild Space.
- **`patch_mismatch`:** `edit(op="patch")` requires `old` to appear exactly once. Call `read` with a line range first and include 1–2 surrounding context lines.
- **`commit_guard` refusal:** Remove/compress oversized files (>25MB) or textures (>2048px), or pass `force=true` only when intentional.
- **Slow `render` or `timeout`:** Free HF Spaces has 2 vCPUs. Use `samples=16–24` for tests and `samples=48–64` at `plate_mobile` (`1280x720`) for finals; `render` always runs async—check progress with `job(op="status", job_id=...)`.
- **`gen3d_failed`:** Public HF 2D-to-3D Spaces rate-limit or change APIs. Set `HF_TOKEN` in Space Secrets or update `spaces.json` in the workspace repo without redeploying.
