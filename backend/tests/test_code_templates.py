import io

import pytest
from PIL import Image, ImageDraw

from loomform.codegen import analysis, gates, templates
from loomform.codegen.backends import CodeInput, TemplateCodeBackend


def build(prompt=None, image=None):
    be = TemplateCodeBackend()
    spec = be.make_spec(CodeInput(prompt, image))
    snippets = {}
    for p in templates.ORDER:
        snippets[p] = be.write_pass(spec, p, snippets)
    return spec, snippets, templates.assemble(spec, snippets)


def png(draw, size=300):
    img = Image.new("RGB", (size, size), (235, 235, 235))
    draw(ImageDraw.Draw(img))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


@pytest.mark.parametrize("prompt,cat", [("a wooden crate", "crate"), ("an old oak barrel", "barrel"), ("a tall floor lamp", "lamp"),
                                        ("a small table", "table"), ("a blue mug", "mug"), ("a ceramic vase", "vase"), ("a red chest", "crate")])
def test_every_template_passes_every_gate_after_each_pass(prompt, cat):
    spec, snippets, code = build(prompt)
    assert spec["category"] == cat
    for upto in templates.ORDER[1:]:  # the code is valid after each pass, not just at the end
        part = templates.assemble(spec, {k: v for k, v in snippets.items() if templates.ORDER.index(k) <= templates.ORDER.index(upto)}, upto)
        r = gates.check(part)
        assert r.ok, (upto, r.errors)
    assert gates.check(code).ok


def test_colour_words_and_size_words_change_the_model():
    red, _, code = build("a red crate")
    assert red["palette"]["primary"] == "#b3362e" and "0xb3362e" in code
    tall = build("a tall crate")[0]["size"]["height"]
    low = build("a wide crate")[0]["size"]["height"]
    assert tall > low


def test_a_picture_of_a_vase_gives_a_spun_shape_from_its_outline():
    def vase(d):
        # a bottle: narrow neck, wide belly
        d.ellipse([70, 120, 230, 280], fill=(60, 110, 170))
        d.rectangle([125, 40, 175, 140], fill=(60, 110, 170))
    img = png(vase)
    feats = analysis.analyse(img)
    assert feats["rotational_likely"] and feats["mirror_symmetry"] > 0.9
    spec, _, code = build(None, img)
    assert spec["category"] == "vase" and len(spec["profile"]) == 24
    radii = [r for r, _ in spec["profile"]]  # bottom to top: wide belly low, narrow neck high
    assert max(radii[:12]) > 1.5 * min(radii[16:20])
    assert "LatheGeometry" in code and gates.check(code).ok
    assert spec["palette"]["primary"].startswith("#") and abs(int(spec["palette"]["primary"][5:7], 16) - 170) < 40  # picks up the blue


def test_prompt_beats_picture_for_the_category_and_text_alone_works():
    img = png(lambda d: d.rectangle([60, 60, 240, 240], fill=(200, 60, 60)))
    spec, _, _ = build("a barrel", img)
    assert spec["category"] == "barrel"
    assert build("something unknown")[0]["category"] == "crate"  # a safe default


def test_route_suggestion_separates_boxy_from_blobby():
    box = png(lambda d: d.rectangle([50, 70, 250, 230], fill=(160, 110, 60)))

    def blob(d):
        import random
        rnd = random.Random(1)
        for _ in range(400):
            x, y = rnd.randint(60, 240), rnd.randint(60, 240)
            if (x - 150) ** 2 + (y - 150) ** 2 < 85 ** 2:
                d.ellipse([x - 10, y - 10, x + 10, y + 10], fill=(rnd.randint(30, 220), rnd.randint(30, 220), rnd.randint(30, 220)))
    organic = png(blob)
    assert analysis.suggest_route(box)["route"] == "code"
    assert analysis.suggest_route(organic)["route"] == "mesh"


def test_empty_picture_is_refused():
    blank = io.BytesIO()
    Image.new("RGB", (64, 64), (200, 200, 200)).save(blank, format="PNG")
    with pytest.raises(ValueError):
        analysis.analyse(blank.getvalue())
