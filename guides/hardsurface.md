# Hard-Surface Modeling Recipes (`kit`)

## Semantic Placement (Never Guess Raw Coordinates)
```python
desk = kit.part("console_desk", "cube", size=(1.6, 0.7, 0.8), mat="hull_metal")
kit.snap_to_ground(desk)
screen = kit.part("crt_monitor", "cube", size=(0.5, 0.25, 0.35), mat="emissive_cyan")
kit.attach(screen, to="console_desk.top", at="bottom", offset=(0.0, 0.1, 0.0), parent=True)
```
Attaching parts automatically registers them in `attached_pairs` so `lint` won't flag intentional contact as interpenetration.

## Bevels, Panels, and CSG Booleans
```python
hull = kit.part("bulkhead", "cube", size=(3.0, 0.3, 2.4), mat="painted_panel")
cut = kit.part("viewport_cut", "cube", size=(1.1, 0.5, 0.6), loc=(0, 0, 1.3))
kit.boolean(hull, cut, op="DIFFERENCE", solver="FAST")  # use solver="EXACT" for finals
kit.bevel(hull, width=0.02, segments=3)
```
**Common failure modes:**
- Boolean cutter must fully penetrate the target (make cutter thicker than the wall).
- Keep bevel `width` smaller than half the shortest adjacent edge to avoid inverted faces.

## Arrays, Symmetry, and Cables
```python
rib = kit.part("hull_rib", "cube", size=(0.08, 0.12, 2.2), loc=(-1.2, 0.1, 1.1), mat="hull_metal")
kit.array(rib, count=5, step=(0.6, 0.0, 0.0))
kit.pipe("power_cable", [(-1.0, 0.0, 0.2), (-0.5, -0.1, 0.1), (0.4, 0.0, 0.35)], radius=0.025, mat="dark_rubber")
```
