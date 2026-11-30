# Visual QA Checklist (Fix Only the Worst Issue Per Round)

Judge renders strictly in this order—do not polish textures while proportions are broken:

1. **Spatial Integrity (`lint`):** Zero unintended `floating` parts, zero unexpected `overlaps`, within mobile triangle/draw budget.
2. **Silhouette (`look sheet` clay):** Does the 3/4 and side silhouette read unmistakably at thumbnail size?
3. **Proportions & Scale (`look diff`):** Compare against locked reference; fix centroid offset or scale ratio before adding small greebles.
4. **Zoom Worst Detail (`look zoom`):** Inspect the single worst-matching region at 100% and fix only that object.
5. **Materials & Lighting (`shade="full"`):** Check roughness contrast (matte vs metallic), rim separation from background, and readable emissives.
6. **Motion (`look motion` + `look strip`):** Verify `loop_seam_m` is near `0.0` for looping clips and no parts clip mid-animation.
