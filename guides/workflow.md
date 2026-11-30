# Studio Workflow Loop

Follow this loop to minimize vision tokens and maximize 3D quality:

1. **Orient:** Call `orient()` at session start to load `CLAUDE.md`, next `PLAN.md` stage, pins, and active branch.
2. **Branch:** For risky experiments, call `git(op="branch", name="cockpit_v2")` so `main` stays safe.
3. **Edit & Text Lint (0 vision tokens):** Patch `scenes/<name>.py`. The post-edit hook automatically checks Python syntax and runs a quick spatial lint. Fix all `floating`, `overlaps`, `hygiene`, and `budget_issues` before rendering any pixels.
4. **Clay Sheet:** Call `look(op="sheet", scene="scenes/<name>.py", shade="clay")` to verify silhouette and proportions across Front, Side, Top, and 3/4 views.
5. **Zoom on Worst Part:** Call `look(op="zoom", scene=..., target="<part_name>", shade="full")` to inspect the single weakest detail at 100% resolution.
6. **Reference Diff:** Lock a reference (`look(op="lock", cam="hero", ref_path="refs/concept.png")`), then call `look(op="diff", scene=..., cam="hero")` to check IoU, centroid offset, and worst-matching crop. Fix only the worst issue each round.
7. **Final Render (Async):** Call `render(scene=..., cam="hero", preset="plate_mobile", samples=48, look="cockpit_glow")`, then poll `job(op="status", job_id=...)` and `job(op="result", job_id=...)`.
8. **Snapshot:** Call `git(op="snapshot", msg="...")` to commit and push.
