# PERIGEE Studio Build Plan (`PLAN.md`)

- [ ] **Stage 1: Self-Test & Loop Verification**
  Run `orient(check=true)`, lint `scenes/crate_demo.py`, inspect clay `look(op="sheet")`, `look(op="zoom")`, and render one test plate.
- [ ] **Stage 2: First Hero Prop**
  Build a modular Kagomite cargo canister / console prop with CSG vents, Poly Haven PBR material, and mobile `.glb` export.
- [ ] **Stage 3: Ship Cockpit Interior**
  Assemble player cockpit interior with semantic anchors, glowing console screens, and `cockpit_glow` compositor look.
- [ ] **Stage 4: Video-Call Comms Backdrops (2D Plates)**
  Render 1280x720 2D WebP plates for cockpit, Research Dept lab, and Mariner Station with `safe_zone` character guides.
- [ ] **Stage 5: VRM Character Framing & Comms Loops**
  Import `.vrm` character, test `call_idle` / `talking` poses + facial expression blendshapes, and export a 2D sprite-sheet atlas.
- [ ] **Stage 6: Mobile GLB Optimization & Integration**
  Run `assets(op="optimize")` (`gltf-transform` meshopt + WebP) and verify all live 3D assets pass `budgets.json`.
