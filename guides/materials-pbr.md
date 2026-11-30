# Real PBR Materials (`kit.mat` & Poly Haven)

Pure procedural noise/Voronoi looks plastic. Use curated presets for quick blockouts, then swap hero surfaces to real CC0 PBR textures from Poly Haven.

## Built-In Curated Presets
- `hull_metal` (metallic 0.85, roughness 0.38)
- `painted_panel` (warm off-white industrial hull paint)
- `warning_orange` (high-visibility latch/trim accent)
- `dark_rubber` (cables, gaskets, seat bolsters)
- `glass` (transmissive viewport glass)
- `emissive_cyan`, `emissive_amber` (console displays, beacons)

## Fetching Real CC0 Poly Haven PBR Maps
1. `assets(op="search", query="scratched metal", asset_type="textures")`
2. `assets(op="get", asset_id="rusty_metal_02", res="1k")` (cached in `.cache/polyhaven/` and logged in `ASSETS.md`)
3. In your scene script:
```python
mat = kit.ph_mat("rusty_metal_02", res="1k")
kit.part("bulkhead", "cube", size=(2.0, 0.2, 2.0), mat=mat)
```
Always prefer `1k` textures for mobile assets and 2D comms plates—never commit 4K maps.
