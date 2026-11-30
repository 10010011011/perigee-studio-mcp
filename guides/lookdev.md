# Compositor Look-Dev Presets (`kit.look`)

Final renders apply Blender Compositor node graphs automatically via `kit.look(name)` or `render(..., look=...)`:

- `clean_studio` — Direct neutral pass, no glare or tint. Best for technical props and reference diffs.
- `cold_scifi` — Subtle `FOG_GLOW` bloom (threshold 1.0) + cool cyan/blue lift & gain. Ideal for Research Dept labs and Mariner Station.
- `hot_alert` — Red-amber danger tint + glow on warning beacons. Ideal for combat / IA Field countdown cutscenes.
- `cockpit_glow` — Lower bloom threshold (0.85) so `emissive_cyan` / `emissive_amber` displays softly halo against cool shadows and warm highlights.

## Avoiding Plastic CG Look
- Pair `cockpit_glow` or `cold_scifi` with at least one real Poly Haven roughness/normal map on the largest visible surface.
- Add small bevels (`0.01–0.03m`) to every sharp box edge so rim lights catch highlights.
