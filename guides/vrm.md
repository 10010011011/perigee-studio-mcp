# VRM Characters: Poses, Expressions & Framing

Never code organic faces or hair from scratch. Upload a `.vrm` via the phone web UI into `assets/vrm/` and control it with high-level `kit` helpers:

```python
char = kit.vrm("assets/vrm/lucy.vrm", name="lucy")
kit.pose(char, "call_idle")           # neutral | call_idle | talking | alert | salute
kit.expression(char, "happy", 0.7)    # VRM blendshapes -> shape keys
kit.expression(char, "aa", 0.5, frame=6)
kit.rig("videocall_backdrop")
cam = kit.cam("portrait", loc=(0.0, -1.2, 1.45), look_at=(0.0, 0.0, 1.45), lens=65.0)
```

## Framing & Lighting Tips for Faces
- Use `lens=55` to `85mm` for portraits to avoid wide-angle nose distortion.
- Always inspect with `look(op="zoom", target="lucy", shade="full")` before final render.
- Because the runner uses `--factory-startup`, `kit.vrm()` automatically enables `io_scene_vrm` at runtime—no saved Blender preferences required.
