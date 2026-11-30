# 2D Plates, Safe Zones & Animated Sprite Sheets

PERIGEE renders 3D sets offline into lightweight 2D images and sprite-sheet atlases for in-game comms and cutscenes.

## Named Cameras & Safe Zones
```python
kit.cam("comms_left", loc=(0.8, -1.8, 1.25), look_at=(0.0, 0.4, 1.15), lens=35.0)
kit.safe_zone("comms_left", character=(0.55, 0.15, 0.95, 0.95), hud=(0.05, 0.05, 0.95, 0.95))
```
Pass `safe_zone=True` to `render(...)` to save a separate `*_safezone.png` overlay showing where your 2D character portrait sits without polluting the final `.webp` plate.

## Resolution Presets
- `plate_mobile` (`1280x720`) — Default for mobile comms backdrops & cutscenes.
- `plate_hd` (`1920x1080`) — Hero title/cutscene plates.
- `portrait_comms` (`720x960`) — Vertical comms window.
- `square_512` (`512x512`) — Icons and sprite-sheet frames.

## Pre-Rendered 2D Animations
1. Define clips in `build(kit)`: `kit.clip("idle", 1, 12, fps=12)` or `kit.turntable(obj, frames=12)`.
2. Check motion cheaply first: `look(op="motion", scene=..., clip="idle")` (0 vision tokens) then `look(op="strip", scene=..., clip="idle", frames=6)`.
3. Render async: `render(scene=..., cam="hero", clip="idle", preset="square_512", package="atlas", transparent=True)`. Existing frames are skipped on restart.
