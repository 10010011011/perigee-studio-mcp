# Mobile Asset Budgets (`budgets.json`)

PERIGEE targets 30–60 FPS on mid-range mobile TBDR GPUs (Adreno 618+ / Mali-G57+). Default limits enforced by `lint`, `assets(op="budget")`, and the commit guard:

| Asset Type | Max Triangles | Max Draw Calls | Max Texture |
| --- | --- | --- | --- |
| `prop` | 4,000 | 2 | 1024 px |
| `ship` | 25,000 | 6 | 1024 px |
| `interior` | 60,000 | 15 | 2048 px |
| `character` | 20,000 | 5 | 1024 px |

- **Commit Guard:** Blocks files > 25 MB, non-plate textures > 2048 px, `.blend` files, and `.cache/`.
- **Optimization:** Run `assets(op="optimize", src="assets/ship.glb")` to apply `gltf-transform` meshopt + WebP (or KTX2 when `toktx` is installed) and downscale textures to 1024 px.
