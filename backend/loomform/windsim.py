"""A small wind test for breakable props. Original code.

This is a sanity check, not a physics engine. It answers: at what wind speed does this prop
start to come apart, which pieces go first, and does it uproot? Your game engine does the real
physics; the numbers in props.json (mass, joint strength, colliders) are what you feed to it.

Model: every piece feels wind drag on its bounding-box face. A joint (or the roots) holds a
group of pieces if its strength is bigger than the push on that group, with a lever factor for
tall groups (overturning). Groups that lose their hold become free bodies pushed by the wind
and pulled down by gravity."""
import math
from dataclasses import dataclass

import numpy as np
from scipy.spatial import QhullError

from . import colliders

AIR = 1.225
CD = 1.05
G = 9.81
MATERIALS = {  # density kg/m3, tensile strength Pa (rough textbook numbers)
    "wood": (600.0, 40e6), "stone": (2600.0, 5e6), "glass": (2500.0, 30e6), "metal": (7800.0, 250e6),
    "plastic": (1000.0, 40e6), "plant": (300.0, 5e6), "ceramic": (2300.0, 20e6),
}
FRAGILITY = {"sturdy": 1e-3, "normal": 2e-4, "fragile": 5e-5}  # share of material strength a cut surface keeps
GROUND = "ground"


def build_props(blender_result: dict, parts_geom: dict, *, height_m: float, material: str, fragility: str, ground: str) -> dict:
    """Turn Blender's pieces (model units) into meters, kilograms and newtons.
    parts_geom: {"v<k>": float32 (n,3) in glTF Y-up model units} for each piece."""
    density, strength = MATERIALS[material]
    k = FRAGILITY[fragility]
    parts_raw, joints_raw = blender_result["parts"], blender_result["joints"]
    ymin = min(p["bbox"]["min"][1] for p in parts_raw)
    ymax = max(p["bbox"]["max"][1] for p in parts_raw)
    model_h = max(ymax - ymin, 1e-9)
    s = height_m / model_h

    def m(p):  # model units -> meters, with the base of the prop at y = 0
        return [round(float(p[0]) * s, 5), round((float(p[1]) - ymin) * s, 5), round(float(p[2]) * s, 5)]

    parts = []
    for i, p in enumerate(parts_raw):
        verts = parts_geom[f"v{i}"].astype(np.float64)
        try:
            hull_v, hull_f, _ = colliders.convex_hull(verts, max_vertices=32)
            col = {"vertices": [m(v) for v in hull_v], "faces": hull_f.tolist()}
        except (QhullError, ValueError):
            col = None
        vol_m3 = p["volume"] * s ** 3
        parts.append({"id": p["id"], "mass_kg": round(vol_m3 * density, 4), "volume_m3": round(vol_m3, 8), "com": m(p["com"]),
                      "bbox": {"min": m(p["bbox"]["min"]), "max": m(p["bbox"]["max"])}, "faces": p["faces"], "closed": p["closed"],
                      "collider": col})
    joints = []
    for j in joints_raw:
        area = j["area"] * s ** 2
        joints.append({"a": parts_raw[j["a"]]["id"], "b": parts_raw[j["b"]]["id"], "type": "fracture", "anchor": m(j["anchor"]),
                       "normal": [round(x, 4) for x in j["normal"]], "area_m2": round(area, 6), "strength_n": round(area * strength * k, 3)})
    notes = []
    if ground != "resting":
        # pieces touching the ground are held by roots (or bolts): about the area of their lowest layer
        floor = 0.03 * height_m
        for i, p in enumerate(parts):
            if p["bbox"]["min"][1] > floor:
                continue
            vy = parts_geom[f"v{i}"][:, 1]
            foot = (vy <= ymin + 0.03 * model_h)
            area = max(_footprint(parts_geom[f"v{i}"], parts_raw[i], ymin, model_h), 0.01 * s ** 2 * model_h ** 2) * s ** 2
            factor = 10.0 if ground == "bolted" else 1.0
            joints.append({"a": p["id"], "b": GROUND, "type": ground, "anchor": [p["com"][0], 0.0, p["com"][2]],
                           "normal": [0.0, 1.0, 0.0], "area_m2": round(area, 6), "strength_n": round(area * strength * k * factor, 3)})
    else:
        notes.append("Resting props can slide or tip. The wind test treats pieces on the ground as held in place.")
    return {"version": 1, "units": "meters", "up": "Y", "scale_to_m": round(s, 6), "height_m": height_m, "ground": ground,
            "material": {"name": material, "density_kg_m3": density, "strength_pa": strength, "fragility": fragility, "joint_factor": k},
            "parts": parts, "joints": joints, "total_mass_kg": round(sum(p["mass_kg"] for p in parts), 3), "notes": notes,
            "assumptions": ["Pieces are solid.", "Joint strength = cut area x material strength x fragility factor. Tune the factor in your engine.",
                            "Numbers are for the wind sanity test, not a safety calculation."]}


def _footprint(verts: np.ndarray, raw: dict, ymin: float, model_h: float) -> float:
    """Horizontal extent of the lowest 3% of the piece (bounding-box area of those vertices)."""
    low = verts[verts[:, 1] <= ymin + 0.03 * model_h]
    if len(low) < 3:
        return 0.0
    return float(np.ptp(low[:, 0]) * np.ptp(low[:, 2])) * 0.6


# ---------------------------------------------------------------------------------------------
@dataclass
class Body:
    id: str
    mass: float
    com: np.ndarray
    area_x: float  # cross-section facing a wind that blows along +x (m2)
    bottom: float
    half_h: float


def _bodies(props: dict) -> dict[str, Body]:
    out = {}
    for p in props["parts"]:
        lo, hi = np.array(p["bbox"]["min"]), np.array(p["bbox"]["max"])
        d = hi - lo
        out[p["id"]] = Body(p["id"], max(p["mass_kg"], 1e-3), np.array(p["com"], dtype=float), max(d[1] * d[2], 1e-6), lo[1], d[1] / 2)
    return out


def drag(area: float, wind: float, vel: float = 0.0) -> float:
    rel = wind - vel
    return 0.5 * AIR * CD * area * rel * abs(rel)


def intact_after(props: dict, wind: float, broken: set[int] | None = None) -> set[int]:
    """Indices of joints that are broken by a steady wind, found by repeated tree cuts until nothing else gives."""
    bodies = _bodies(props)
    joints = props["joints"]
    broken = set(broken or ())
    ids = list(bodies)
    force = {i: drag(bodies[i].area_x, wind) for i in ids}
    for _ in range(len(joints) + 1):
        adj: dict[str, list[tuple[int, str]]] = {n: [] for n in ids + [GROUND]}
        for k, j in enumerate(joints):
            if k in broken:
                continue
            adj[j["a"]].append((k, j["b"]))
            adj[j["b"]].append((k, j["a"]))
        # parts held by the ground: those on the floor when the prop is only resting
        resting = props["ground"] == "resting"
        anchors = [GROUND] + ([i for i in ids if bodies[i].bottom <= 0.03 * props["height_m"]] if resting else [])
        parent: dict[str, tuple[str | None, int | None]] = {a: (None, None) for a in anchors}
        order, queue = [], list(anchors)
        while queue:
            n = queue.pop(0)
            for k, other in adj[n]:
                if other not in parent:
                    parent[other] = (n, k)
                    order.append(other)
                    queue.append(other)
        subtree: dict[str, set[str]] = {n: {n} for n in order}
        for n in reversed(order):
            p = parent[n][0]
            if p in subtree:
                subtree[p] |= subtree[n]
        worst, worst_ratio = None, 1.0
        for n in order:
            group = subtree[n] - {GROUND}
            if not group:
                continue
            cut = [k for k, j in enumerate(joints) if k not in broken and ((j["a"] in group) != (j["b"] in group))]
            if not cut:
                continue
            total = sum(force[g] for g in group)
            strength = sum(joints[k]["strength_n"] for k in cut)
            area = sum(joints[k]["area_m2"] for k in cut)
            anchor_y = float(np.mean([joints[k]["anchor"][1] for k in cut]))
            push_y = sum(force[g] * bodies[g].com[1] for g in group) / max(total, 1e-9)
            radius = max(math.sqrt(area / math.pi), 1e-3)
            lever = max(abs(push_y - anchor_y), radius)
            load = abs(total) * max(lever / radius, 1.0)
            ratio = load / max(strength, 1e-9)
            if ratio > worst_ratio:
                worst, worst_ratio = cut, ratio
        if worst is None:
            break
        broken |= set(worst)
    return broken


def breaking_wind(props: dict, top: float = 150.0) -> float | None:
    """Lowest steady wind speed (m/s) at which any joint gives. None if nothing breaks below `top`."""
    if not intact_after(props, top):
        return None
    lo, hi = 0.0, top
    for _ in range(24):
        mid = (lo + hi) / 2
        if intact_after(props, mid):
            hi = mid
        else:
            lo = mid
    return round(hi, 2)


def groups(props: dict, broken: set[int]) -> list[set[str]]:
    """Pieces that are still joined together, as sets of ids (the ground counts as a piece)."""
    ids = [p["id"] for p in props["parts"]] + [GROUND]
    parent = {i: i for i in ids}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for k, j in enumerate(props["joints"]):
        if k not in broken:
            parent[find(j["a"])] = find(j["b"])
    if props["ground"] == "resting":
        for p in props["parts"]:
            if p["bbox"]["min"][1] <= 0.03 * props["height_m"]:
                parent[find(p["id"])] = find(GROUND)
    out: dict[str, set[str]] = {}
    for i in ids:
        out.setdefault(find(i), set()).add(i)
    return list(out.values())


def simulate(props: dict, wind_ms: float, duration: float = 6.0, gust: float = 0.25, dt: float = 1 / 60, frame_every: int = 6) -> dict:
    """Blow a (gusty) wind along +x. Pieces that come loose are pushed by the wind, fall, and land."""
    bodies = _bodies(props)
    pos = {i: b.com.copy() for i, b in bodies.items()}
    vel = {i: np.zeros(3) for i in bodies}
    home = {i: b.com.copy() for i, b in bodies.items()}
    broken: set[int] = set()
    events, frames, free = [], [], set()
    steps = int(duration / dt)
    for step in range(steps + 1):
        t = step * dt
        ramp = min(1.0, t / 1.0)
        wind = wind_ms * ramp * (1 + gust * math.sin(2 * math.pi * t / 3.7) * math.sin(2 * math.pi * t / 1.3 + 1.0))
        if step % 3 == 0:
            now = intact_after(props, max(wind, 0.0), broken)
            if now - broken:
                new = now - broken
                broken = now
                comps = [g for g in groups(props, broken) if GROUND not in g]
                newly_free = set().union(*comps) - free if comps else set()
                kinds = {props["joints"][k]["type"] for k in new}
                events.append({"t": round(t, 2), "wind_ms": round(wind, 1), "joints": sorted(new), "parts": sorted(newly_free),
                               "kind": "uproot" if kinds & {"rooted", "bolted"} else "break"})
                free |= newly_free
        for i in free:
            b = bodies[i]
            f = drag(b.area_x, wind, vel[i][0])
            acc = np.array([f / b.mass, -G, 0.0])
            vel[i] += acc * dt
            pos[i] += vel[i] * dt
            floor = b.half_h
            if pos[i][1] < floor:
                pos[i][1] = floor
                vel[i][1] = -vel[i][1] * 0.25 if abs(vel[i][1]) > 0.5 else 0.0
                vel[i][0] *= 0.9  # friction
                vel[i][2] *= 0.9
        if step % frame_every == 0:
            frames.append({"t": round(t, 2), "parts": {i: [round(float(x), 3) for x in pos[i] - home[i]] for i in free}})
    total = len(bodies)
    verdict = "intact" if not free else "collapsed" if len(free) == total else "partial"
    if any(e["kind"] == "uproot" for e in events):
        verdict = "uprooted" if len(free) == total else verdict
    moved = max((float(np.linalg.norm(pos[i] - home[i])) for i in free), default=0.0)
    return {"wind_ms": wind_ms, "duration": duration, "verdict": verdict, "detached": sorted(free), "intact": sorted(set(bodies) - free),
            "events": events, "frames": frames, "max_displacement_m": round(moved, 2), "breaking_wind_ms": breaking_wind(props)}
