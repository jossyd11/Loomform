import numpy as np
import pytest

from loomform import windsim


def tower(n=4, size=0.5, material="wood", fragility="normal", ground="resting"):
    """n blocks stacked: joints between neighbours, built the same way real Blender output is turned into props."""
    parts_raw, joints_raw, geom = [], [], {}
    for i in range(n):
        lo, hi = [-size / 2, i * size, -size / 2], [size / 2, (i + 1) * size, size / 2]
        parts_raw.append({"id": f"part_{i:02d}", "volume": size ** 3, "com": [0, (i + 0.5) * size, 0], "bbox": {"min": lo, "max": hi}, "faces": 12, "closed": True})
        box = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])], dtype=np.float32)
        geom[f"v{i}"] = box
        if i:
            joints_raw.append({"a": i - 1, "b": i, "area": size ** 2, "anchor": [0, i * size, 0], "normal": [0, 1, 0]})
    return windsim.build_props({"parts": parts_raw, "joints": joints_raw}, geom, height_m=n * size, material=material, fragility=fragility, ground=ground)


def test_units_mass_and_strength_follow_from_the_material():
    p = tower()
    assert p["height_m"] == 2.0 and p["scale_to_m"] == pytest.approx(1.0)
    assert p["parts"][0]["mass_kg"] == pytest.approx(0.5 ** 3 * 600, rel=1e-3)
    assert p["joints"][0]["strength_n"] == pytest.approx(0.25 * 40e6 * 2e-4, rel=1e-3)
    assert min(pt["bbox"]["min"][1] for pt in p["parts"]) == 0 and all(pt["collider"] for pt in p["parts"])
    assert windsim.build_props.__doc__
    stone = tower(material="stone")
    assert stone["parts"][0]["mass_kg"] > p["parts"][0]["mass_kg"] * 4  # stone is heavier than wood
    sturdy, fragile = tower(fragility="sturdy"), tower(fragility="fragile")
    assert sturdy["joints"][0]["strength_n"] > p["joints"][0]["strength_n"] > fragile["joints"][0]["strength_n"]


def test_scaling_to_real_height_scales_mass_by_the_cube_and_area_by_the_square():
    a = tower()
    tall = windsim.build_props({"parts": [{"id": q["id"], "volume": 0.125, "com": q["com"], "bbox": q["bbox"], "faces": 12, "closed": True} for q in a["parts"]],
                                "joints": []}, {f"v{i}": np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=np.float32) for i in range(4)},
                               height_m=4.0, material="wood", fragility="normal", ground="resting")
    assert tall["scale_to_m"] == pytest.approx(2.0)
    assert tall["parts"][0]["mass_kg"] == pytest.approx(a["parts"][0]["mass_kg"] * 8, rel=1e-3)


def test_a_light_breeze_does_nothing_and_a_gale_breaks_the_prop_apart():
    p = tower()
    assert windsim.intact_after(p, 5.0) == set()
    assert windsim.intact_after(p, 120.0)  # some joint gives
    calm = windsim.simulate(p, 5.0)
    storm = windsim.simulate(p, 70.0)
    assert calm["verdict"] == "intact" and not calm["events"]
    assert storm["verdict"] in ("partial", "collapsed") and storm["detached"] and storm["events"]
    assert storm["max_displacement_m"] > 0.5  # the loose pieces were blown away from where they stood
    assert all(e["t"] > 0 for e in storm["events"])
    assert storm["frames"] and storm["frames"][0]["t"] == 0


def test_the_breaking_speed_orders_sturdy_normal_fragile_and_is_monotonic():
    speeds = [windsim.breaking_wind(tower(fragility=f)) for f in ("sturdy", "normal", "fragile")]
    assert all(s is not None for s in speeds) and speeds[0] > speeds[1] > speeds[2]
    p = tower()
    bw = windsim.breaking_wind(p)
    assert not windsim.intact_after(p, bw * 0.95) and windsim.intact_after(p, bw * 1.05)
    assert windsim.breaking_wind(tower(material="metal", fragility="sturdy"), top=100) is None  # nothing gives below 100 m/s


def test_rooted_props_can_be_uprooted_and_bolts_hold_better():
    free = tower(n=3, ground="rooted")
    bolted = tower(n=3, ground="bolted")
    assert any(j["b"] == windsim.GROUND for j in free["joints"])
    r = windsim.simulate(free, 150.0, gust=0.0)
    assert any(e["kind"] == "uproot" for e in r["events"])
    assert (windsim.breaking_wind(bolted) or 1e9) >= (windsim.breaking_wind(free) or 0)


def test_taller_means_it_goes_sooner_because_of_the_lever():
    short, tall = tower(n=2, ground="rooted"), tower(n=6, ground="rooted")
    assert windsim.breaking_wind(tall) < windsim.breaking_wind(short)


def test_loose_pieces_fall_and_stop_on_the_ground():
    p = tower()
    r = windsim.simulate(p, 120.0, duration=8.0)
    last = r["frames"][-1]["parts"]
    for pid in r["detached"]:
        y = p["parts"][int(pid[-2:])]["com"][1] + last[pid][1]
        assert y >= 0.24  # never below the ground (half a block)
