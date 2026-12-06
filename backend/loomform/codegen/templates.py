"""Template code generator: turns a small spec into Three.js code in three passes (materials,
blockout, details). It is a rule-based generator, not a model. It covers a handful of everyday
hard-surface objects and shapes spun around an axis (taken from a picture's outline)."""
import re

CATEGORIES = ("crate", "barrel", "lamp", "table", "mug", "vase")
KEYWORDS = {
    "crate": r"crate|box|chest|case|cube|container|trunk",
    "barrel": r"barrel|drum|keg|cask",
    "lamp": r"lamp|lantern|light|torch",
    "table": r"table|desk|stool|bench|shelf",
    "mug": r"mug|cup|tankard|glass|beaker",
    "vase": r"vase|bottle|jar|pot|bowl|vessel|urn|flask",
}
COLOURS = {"red": "#b3362e", "blue": "#2f5fb3", "green": "#3a8a4a", "yellow": "#d8b92e", "orange": "#d9772b", "purple": "#7a3fa0",
           "black": "#222222", "white": "#e8e8e4", "grey": "#808080", "gray": "#808080", "brown": "#7a5230", "pink": "#d9709a",
           "gold": "#c9a227", "silver": "#b8bcc2", "wooden": "#a0723c", "wood": "#a0723c", "metal": "#8a9099", "iron": "#4a4d52", "stone": "#8d8a84"}
DEFAULT_PALETTE = {
    "crate": ("#a0723c", "#6e4a24", "#4a4d52"), "barrel": ("#8a5a2b", "#5d3a1a", "#3d4147"), "lamp": ("#3d4147", "#e6dcc3", "#ffd98a"),
    "table": ("#9b6b3a", "#6e4a24", "#4a4d52"), "mug": ("#d8d4c8", "#b7b2a4", "#7d786c"), "vase": ("#4f7ea8", "#2f4f6c", "#d8d4c8"),
}


def _n(x: float) -> str:
    s = f"{x:.3f}".rstrip("0").rstrip(".")
    return s if s not in ("", "-0") else "0"


def _hex(c: str) -> str:
    return "0x" + c.lstrip("#").lower()


def choose_category(prompt: str | None, analysis: dict | None) -> str:
    text = (prompt or "").lower()
    for cat, pat in KEYWORDS.items():
        if re.search(rf"\b({pat})s?\b", text):
            return cat
    if analysis:
        if analysis["rotational_likely"]:
            return "vase"
        if analysis["straight_edges"] > 0.4:
            return "crate"
    return "crate"


def make_spec(prompt: str | None, analysis: dict | None) -> dict:
    cat = choose_category(prompt, analysis)
    pal = list(DEFAULT_PALETTE[cat])
    if analysis and analysis.get("palette"):
        pal[0] = analysis["palette"][0]
        if len(analysis["palette"]) > 1:
            pal[1] = analysis["palette"][1]
    for word, col in COLOURS.items():
        if re.search(rf"\b{word}\b", (prompt or "").lower()):
            pal[0] = col
            break
    aspect = analysis["aspect_h_over_w"] if analysis else None
    text = (prompt or "").lower()
    if aspect is None:
        aspect = 1.6 if re.search(r"\btall|slender\b", text) else 0.55 if re.search(r"\bwide|low|flat\b", text) else None
    default_aspect = {"crate": 0.8, "barrel": 1.3, "lamp": 3.2, "table": 0.8, "mug": 1.0, "vase": 1.5}[cat]
    height = min(max(aspect if aspect else default_aspect, 0.25), 4.0)
    spec = {"version": 1, "category": cat, "name": cat, "source": "image" if analysis and prompt else "image" if analysis else "prompt",
            "size": {"width": 1.0, "height": round(height, 3), "depth": 0.8 if cat in ("crate", "table") else 1.0},
            "palette": {"primary": pal[0], "secondary": pal[1], "accent": pal[2]}}
    if cat == "vase" or (cat in ("mug", "barrel") and analysis and analysis["rotational_likely"]):
        if analysis:
            prof = analysis["profile_top_to_bottom"][::-1]  # bottom to top
            spec["profile"] = [[max(round(r * 0.5, 3), 0.03), round(i / (len(prof) - 1) * height, 3)] for i, r in enumerate(prof)]
        else:
            spec["profile"] = [[0.2, 0.0], [0.34, 0.15 * height], [0.42, 0.45 * height], [0.3, 0.8 * height], [0.2, 0.95 * height], [0.24, height]]
    return spec


# ---------------------------------------------------------------------------------------------
# Passes. Each returns lines of code that go inside build(). `root` is the group being built.
# ---------------------------------------------------------------------------------------------
def pass_materials(spec: dict) -> list[str]:
    p = spec["palette"]
    metal = spec["category"] in ("lamp",)
    return [
        f"const primary = new THREE.MeshStandardMaterial({{ color: {_hex(p['primary'])}, roughness: 0.75, metalness: {'0.3' if metal else '0.0'} }});",
        f"const secondary = new THREE.MeshStandardMaterial({{ color: {_hex(p['secondary'])}, roughness: 0.8, metalness: 0.0 }});",
        f"const accent = new THREE.MeshStandardMaterial({{ color: {_hex(p['accent'])}, roughness: 0.45, metalness: 0.6 }});",
    ]


def _lathe_points(profile: list[list[float]]) -> str:
    return ", ".join(f"new THREE.Vector2({_n(r)}, {_n(y)})" for r, y in profile)


def pass_blockout(spec: dict) -> list[str]:
    s, cat = spec["size"], spec["category"]
    w, h, d = s["width"], s["height"], s["depth"]
    if cat == "crate":
        return [f"const body = new THREE.Mesh(new THREE.BoxGeometry({_n(w)}, {_n(h)}, {_n(d)}), primary);",
                f"body.position.y = {_n(h / 2)};", "root.add(body);"]
    if cat == "table":
        top = 0.08 * h
        return [f"const slab = new THREE.Mesh(new THREE.BoxGeometry({_n(w)}, {_n(top)}, {_n(d)}), primary);",
                f"slab.position.y = {_n(h - top / 2)};", "root.add(slab);"]
    if cat == "barrel":
        r = w / 2
        pts = [[0.8 * r, 0], [0.97 * r, 0.15 * h], [r, 0.5 * h], [0.97 * r, 0.85 * h], [0.8 * r, h]]
        return [f"const body = new THREE.Mesh(new THREE.LatheGeometry([{_lathe_points(pts)}], 32), primary);", "root.add(body);"]
    if cat == "lamp":
        r = 0.12 * w
        return [f"const base = new THREE.Mesh(new THREE.CylinderGeometry({_n(r * 2)}, {_n(r * 2.4)}, {_n(0.04 * h)}, 32), secondary);",
                f"base.position.y = {_n(0.02 * h)};", "root.add(base);",
                f"const pole = new THREE.Mesh(new THREE.CylinderGeometry({_n(r * 0.12)}, {_n(r * 0.12)}, {_n(0.78 * h)}, 12), primary);",
                f"pole.position.y = {_n(0.04 * h + 0.39 * h)};", "root.add(pole);"]
    if cat == "mug":
        r = w / 2
        pts = [[0.001, 0], [r * 0.9, 0], [r, 0.04 * h], [r, h], [r * 0.9, h], [r * 0.86, 0.94 * h], [r * 0.86, 0.1 * h], [0.001, 0.1 * h]]
        return [f"const body = new THREE.Mesh(new THREE.LatheGeometry([{_lathe_points(pts)}], 32), primary);", "root.add(body);"]
    prof = spec.get("profile") or [[0.2, 0], [0.4, 0.5 * h], [0.2, h]]
    return [f"const body = new THREE.Mesh(new THREE.LatheGeometry([{_lathe_points(prof)}], 40), primary);", "root.add(body);"]


def pass_details(spec: dict) -> list[str]:
    s, cat = spec["size"], spec["category"]
    w, h, d = s["width"], s["height"], s["depth"]
    if cat == "crate":
        return [
            "for (let i = 0; i < 4; i++) {",
            f"  const post = new THREE.Mesh(new THREE.BoxGeometry({_n(0.1 * w)}, {_n(h * 1.02)}, {_n(0.1 * d)}), secondary);",
            f"  post.position.set(({_n(w / 2)}) * (i % 2 === 0 ? 1 : -1), {_n(h / 2)}, ({_n(d / 2)}) * (i < 2 ? 1 : -1));",
            "  root.add(post);", "}",
            "for (let i = 0; i < 3; i++) {",
            f"  const slat = new THREE.Mesh(new THREE.BoxGeometry({_n(w * 1.01)}, {_n(h * 0.07)}, {_n(d * 1.01)}), secondary);",
            f"  slat.position.y = {_n(h * 0.2)} + i * {_n(h * 0.3)};", "  root.add(slat);", "}",
            f"const label = new THREE.Mesh(new THREE.BoxGeometry({_n(w * 0.3)}, {_n(h * 0.18)}, 0.01), accent);",
            f"label.position.set(0, {_n(h * 0.55)}, {_n(d / 2 + 0.006)});", "root.add(label);"]
    if cat == "table":
        leg_h = h * 0.92
        return ["for (let i = 0; i < 4; i++) {",
                f"  const leg = new THREE.Mesh(new THREE.BoxGeometry({_n(0.08 * w)}, {_n(leg_h)}, {_n(0.08 * w)}), secondary);",
                f"  leg.position.set(({_n(w / 2 - 0.07 * w)}) * (i % 2 === 0 ? 1 : -1), {_n(leg_h / 2)}, ({_n(d / 2 - 0.07 * w)}) * (i < 2 ? 1 : -1));",
                "  root.add(leg);", "}",
                f"const rail = new THREE.Mesh(new THREE.BoxGeometry({_n(w * 0.84)}, {_n(0.05 * h)}, {_n(0.04 * w)}), secondary);",
                f"rail.position.set(0, {_n(h * 0.8)}, {_n(d / 2 - 0.07 * w)});", "root.add(rail);"]
    if cat == "barrel":
        r = w / 2
        return ["for (let i = 0; i < 3; i++) {",
                f"  const hoop = new THREE.Mesh(new THREE.TorusGeometry({_n(r * 0.99)}, {_n(0.018 * w)}, 8, 40), accent);",
                f"  hoop.rotation.x = {_n(1.5708)};", f"  hoop.position.y = {_n(h * 0.2)} + i * {_n(h * 0.3)};", "  root.add(hoop);", "}"]
    if cat == "lamp":
        r = 0.12 * w
        return [f"const shade = new THREE.Mesh(new THREE.CylinderGeometry({_n(r * 1.1)}, {_n(r * 2.6)}, {_n(0.2 * h)}, 32, 1, true), secondary);",
                f"shade.position.y = {_n(0.9 * h)};", "root.add(shade);",
                f"const bulb = new THREE.Mesh(new THREE.SphereGeometry({_n(r * 0.7)}, 24, 16), new THREE.MeshStandardMaterial({{ color: {_hex(spec['palette']['accent'])}, emissive: {_hex(spec['palette']['accent'])}, emissiveIntensity: 1.2 }}));",
                f"bulb.position.y = {_n(0.88 * h)};", "root.add(bulb);"]
    if cat == "mug":
        r = w / 2
        return [f"const handle = new THREE.Mesh(new THREE.TorusGeometry({_n(h * 0.28)}, {_n(0.05 * w)}, 10, 24, {_n(3.1416)}), primary);",
                f"handle.position.set({_n(r)}, {_n(h * 0.52)}, 0);", f"handle.rotation.z = {_n(-1.5708)};", "root.add(handle);"]
    return [f"const rim = new THREE.Mesh(new THREE.TorusGeometry({_n((spec.get('profile') or [[0.2, 0]])[-1][0])}, 0.012, 8, 32), accent);",
            f"rim.rotation.x = {_n(1.5708)};", f"rim.position.y = {_n(h)};", "root.add(rim);"]


PASSES = {"materials": pass_materials, "blockout": pass_blockout, "details": pass_details}
ORDER = ("materials", "blockout", "details")


def assemble(spec: dict, snippets: dict[str, list[str]], upto: str | None = None, backend: str = "template/1") -> str:
    """Join the passes (up to and including `upto`) into one module."""
    lines = [f"// Loomform procedural model: {spec['name']} (backend {backend})",
             "// Edit freely. Keep it a single `build(THREE)` function; the checker only allows plain THREE classes and short loops.",
             "export function build(THREE) {", "  const root = new THREE.Group();", f"  root.name = {_js_str(spec['name'])};"]
    for name in ORDER:
        if name in snippets:
            lines.append(f"  // pass: {name}")
            lines += ["  " + line for line in snippets[name]]
        if name == upto:
            break
    lines += ["  return root;", "}"]
    return "\n".join(lines) + "\n"


def _js_str(s: str) -> str:
    return '"' + re.sub(r'[^A-Za-z0-9 _.-]', "", s)[:60] + '"'
