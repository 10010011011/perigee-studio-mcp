"""Seeded acceptance-test scene: beveled sci-fi cargo crate with anchored latch, camera, and turntable clip."""
from kit import StudioKit


def build(kit: StudioKit) -> None:
    body = kit.part("crate_body", "cube", size=(1.2, 0.8, 0.7), mat="hull_metal")
    kit.bevel(body, width=0.03, segments=3)
    kit.panel(body, inset=0.06, depth=-0.02)
    kit.snap_to_ground(body)

    latch = kit.part("crate_latch", "cube", size=(0.35, 0.12, 0.08), mat="warning_orange")
    kit.bevel(latch, width=0.01, segments=2)
    kit.attach(latch, to="crate_body.top", at="bottom", offset=(0.0, -0.25, 0.0), parent=True)

    beacon = kit.part("status_beacon", "cylinder", size=(0.08, 0.08, 0.05), mat="emissive_cyan")
    kit.attach(beacon, to="crate_body.top", at="bottom", offset=(0.42, 0.22, 0.0), parent=True)

    kit.rig("cold_scifi_interior")
    kit.look("cockpit_glow")
    kit.cam("hero", loc=(1.9, -2.1, 1.35), look_at=(0.0, 0.0, 0.38), lens=42.0)
    kit.safe_zone("hero")
    kit.turntable(body, frames=12, name="idle_spin")
