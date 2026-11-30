# Sci-Fi Lighting Rigs (`kit.rig` & `kit.hdri`)

## Built-In Named Rigs
- `kit.rig("studio_3pt")` — Neutral 3-point key/fill/rim for prop inspection and silhouette checks.
- `kit.rig("cold_scifi_interior")` — Cool cyan-white overhead key, teal fill, warm amber back rim. Best for Mariner Station bays and Research Dept labs.
- `kit.rig("black_hole_rim")` — High-contrast burnt-sienna/amber accretion rim from one side with dim cold void fill. Best for exterior ships and dramatic PERIGEE cutscenes.
- `kit.rig("videocall_backdrop")` — Console screen front-fill + warm overhead cabin practical light. Keeps background readable behind a 2D character overlay.

## Combining HDRI + Practical Lights
```python
# First download once via assets(op="get", asset_id="studio_small_09", res="1k")
kit.hdri("studio_small_09", rotation=120.0, strength=0.35)
kit.rig("videocall_backdrop")
```
Keep HDRI `strength` low (`0.2–0.5`) for sci-fi interiors so directional rim lights and emissive console displays drive the mood.
