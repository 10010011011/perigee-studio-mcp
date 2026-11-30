# PERIGEE Studio — Project Rules (`CLAUDE.md`)

## Studio Conventions
- **Units & Axes:** 1 Blender unit = 1 metre. Z-up in Blender; glTF export converts to Y-up with all transforms applied.
- **Source of Truth:** Author every 3D scene as `scenes/<name>.py` defining `build(kit)`. Never commit `.blend` or `.cache/`.
- **Naming:** Give every part, anchor, camera, and clip a stable, descriptive name (`crate_body`, `latch_top`, `cam_comms`).
- **Workflow Loop:** `orient` → `edit` (auto-lints) → `lint` (fix floating/overlap/budget with 0 vision tokens) → `look(op="sheet", shade="clay")` → `look(op="zoom")` on worst part → `look(op="diff")` vs locked ref → async `render`.

## Folder Map
- `scenes/` — Blender Python scene scripts (`build(kit)`)
- `kit/` — Editable studio helper library (seeded on first boot)
- `refs/` — Locked 2D reference images for `look(op="diff")`
- `plates/` — Final 2D rendered WebP/PNG plates & sprite-sheet atlases
- `assets/` — `.vrm` characters, generated `.glb` meshes, optimized mobile `.glb`s
- `ext/` — Promoted permanent extensions

## PERIGEE Art Direction (Fill / Refine as Needed)
- **Tone:** Stylized sci-fi (*Cowboy Bebop* + *Evangelion* + *Project Hail Mary*), warm burnt-sienna/amber accretion rim light vs cold teal cockpit consoles.
- **2D Comms Plates:** Leave right 40% (`safe_zone`) uncluttered for 2D character portrait overlays.
- **Mobile Budgets:** See `budgets.json` (props <= 4k tris, ships <= 25k tris, textures <= 1024px).
