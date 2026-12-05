import io
import json

import httpx
import pytest
from PIL import Image, ImageDraw

from conftest import png_bytes, signup
from loomform.codegen.backends import LlmCodeBackend
from loomform.jobs.worker import run_once
from loomform.licensing import LicenceGateError


def submit(user, prompt=None, image=None, **form):
    files = {"file": ("a.png", image, "image/png")} if image else None
    return user.post("/api/code", files=files, data={**({"prompt": prompt} if prompt else {}), **form})


def get(user, jid):
    return user.get(f"/api/jobs/{jid}").json()


def asset(job, kind):
    return [a for a in job["assets"] if a["kind"] == kind]


@pytest.mark.parametrize("prompt", ["a wooden crate", "a floor lamp"])
def test_text_to_code_end_to_end(ctx, user, prompt):
    r = submit(user, prompt)
    assert r.status_code == 201 and r.json()["kind"] == "code"
    run_once(ctx)
    j = get(user, r.json()["id"])
    assert j["status"] == "succeeded", j
    assert {"code", "spec", "report", "passport"} <= {a["kind"] for a in j["assets"]}
    code = user.get(f"/api/assets/{asset(j, 'code')[0]['id']}").text
    assert code.startswith("// Loomform procedural model") and "export function build(THREE)" in code and "THREE.Mesh" in code
    rep = user.get(f"/api/assets/{asset(j, 'report')[0]['id']}").json()
    assert [g["pass"] for g in rep["gates"]] == ["materials", "blockout", "details", "final"] and all(g["ok"] for g in rep["gates"])
    p = user.get(f"/api/assets/{asset(j, 'passport')[0]['id']}").json()
    assert p["kind"] == "code" and p["backend"]["id"] == "template"
    assert user.get(f"/api/assets/{asset(j, 'code')[0]['id']}").headers["content-type"].startswith("text/javascript")


def test_picture_to_code_uses_the_pictures_colours(ctx, user):
    img = Image.new("RGB", (300, 300), (235, 235, 235))
    ImageDraw.Draw(img).rectangle([50, 80, 250, 240], fill=(180, 40, 40))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    j = submit(user, image=buf.getvalue()).json()
    run_once(ctx)
    j = get(user, j["id"])
    spec = user.get(f"/api/assets/{asset(j, 'spec')[0]['id']}").json()
    assert j["status"] == "succeeded" and spec["category"] == "crate" and spec["palette"]["primary"].startswith("#b")
    assert spec["size"]["height"] == pytest.approx(0.8, abs=0.1)  # aspect taken from the picture


def test_input_rules(user):
    assert user.post("/api/code").status_code == 422
    assert submit(user, "x" * 501).status_code == 422
    assert user.post("/api/code", files={"file": ("a.png", b"junk", "image/png")}).status_code == 422
    assert submit(user, "a crate", code_backend="nope").status_code == 422


def test_editing_saves_a_revision_only_if_it_passes_the_checker(ctx, user):
    j = submit(user, "a crate").json()
    run_once(ctx)
    j = get(user, j["id"])
    code = user.get(f"/api/assets/{asset(j, 'code')[0]['id']}").text
    ok = user.post(f"/api/jobs/{j['id']}/code", json={"code": code.replace("0xa0723c", "0x336699")})
    assert ok.status_code == 201 and ok.json()["revision"] == 2  # the generated code is revision 1
    evil = user.post(f"/api/jobs/{j['id']}/code", json={"code": code.replace("return root;", "fetch('//evil'); return root;")})
    assert evil.status_code == 422 and any("fetch" in e for e in evil.json()["detail"]["errors"])
    assert len(asset(get(user, j["id"]), "code")) == 2  # the original and the one good revision
    assert user.post(f"/api/jobs/{j['id']}/code", json={"code": "x"}).status_code == 422


def test_review_is_recorded_and_reset_by_an_edit(app, ctx, admin, user):
    j = submit(user, "a lamp").json()
    run_once(ctx)
    r = user.post(f"/api/jobs/{j['id']}/review", json={"approved": True, "notes": "matches the photo"})
    assert r.status_code == 200 and r.json()["params"]["review"]["approved"] is True
    code = user.get(f"/api/assets/{asset(get(user, j['id']), 'code')[0]['id']}").text
    user.post(f"/api/jobs/{j['id']}/code", json={"code": code})
    assert get(user, j["id"])["params"]["review"] is None
    other = signup(app, admin, "other@example.com")
    assert other.post(f"/api/jobs/{j['id']}/review", json={"approved": True}).status_code == 404
    assert other.post(f"/api/jobs/{j['id']}/code", json={"code": code}).status_code == 404


def test_editing_a_job_that_is_not_a_finished_code_job_is_refused(user):
    m = user.post("/api/jobs", data={"prompt": "a crate"}).json()
    assert user.post(f"/api/jobs/{m['id']}/code", json={"code": "x" * 20}).status_code == 409
    assert user.post(f"/api/jobs/{m['id']}/review", json={"approved": True}).status_code == 409


def test_route_suggestion_endpoint(user):
    img = Image.new("RGB", (300, 300), (235, 235, 235))
    ImageDraw.Draw(img).rectangle([50, 80, 250, 240], fill=(180, 40, 40))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    r = user.post("/api/suggest-route", files={"file": ("a.png", buf.getvalue(), "image/png")})
    assert r.status_code == 200 and r.json()["route"] == "code" and "reason" in r.json()
    assert user.post("/api/suggest-route", files={"file": ("a.png", b"junk", "image/png")}).status_code == 422


# ---------- language-model backend: off by default, gated by the licence register ----------

def llm(handler):
    return LlmCodeBackend("https://llm.example/v1/chat", "key", "m", client=httpx.Client(transport=httpx.MockTransport(handler)))


GOOD_LINES = {"materials": "const primary = new THREE.MeshStandardMaterial({ color: 0x336699 });\nconst secondary = primary;\nconst accent = primary;",
              "blockout": "root.add(new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), primary));", "details": "const x = 1;"}


def chat_handler(bad_first=False):
    calls = {"n": 0}

    def h(request: httpx.Request):
        body = json.loads(request.content)
        user_msg = json.loads(body["messages"][1]["content"])
        if "pass" not in user_msg:
            text = json.dumps({"name": "box", "size": {"width": 1, "height": 1, "depth": 1}, "palette": {"primary": "#336699", "secondary": "#336699", "accent": "#336699"}})
        else:
            calls["n"] += 1
            text = "fetch('//evil');" if bad_first and calls["n"] == 1 else GOOD_LINES[user_msg["pass"]]
        return httpx.Response(200, json={"choices": [{"message": {"content": "```js\n" + text + "\n```" if "pass" in user_msg else text}}]})
    return h


def test_llm_backend_is_blocked_until_its_licence_is_recorded(ctx, user):
    ctx.code_backends["llm"] = llm(chat_handler())
    j = submit(user, "a box", code_backend="llm").json()
    run_once(ctx)
    j = get(user, j["id"])
    assert j["status"] == "failed" and "licence gate" in j["error"] and "llm-code-provider" in j["error"]


def test_llm_backend_works_when_allowed_and_is_asked_to_fix_bad_code(ctx, user):
    ctx.register.components["llm-code-provider"] = {"id": "llm-code-provider", "status": "verified", "commercial_use": True, "name": "test provider"}
    ctx.code_backends["llm"] = llm(chat_handler(bad_first=True))
    j = submit(user, "a box", code_backend="llm").json()
    run_once(ctx)
    j = get(user, j["id"])
    assert j["status"] == "succeeded", j
    rep = user.get(f"/api/assets/{asset(j, 'report')[0]['id']}").json()
    first = [g for g in rep["gates"] if g["pass"] == "materials"]
    assert len(first) == 2 and first[0]["ok"] is False and first[1]["ok"] is True  # rejected once, then fixed


def test_llm_backend_that_keeps_producing_bad_code_fails_safely(ctx, user):
    ctx.register.components["llm-code-provider"] = {"id": "llm-code-provider", "status": "verified", "commercial_use": True, "name": "t"}

    def always_bad(request):
        user_msg = json.loads(json.loads(request.content)["messages"][1]["content"])
        text = '{"name": "x"}' if "pass" not in user_msg else "window.location = 'x';"
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})

    ctx.code_backends["llm"] = llm(always_bad)
    j = submit(user, "a box", code_backend="llm").json()
    run_once(ctx)
    j = get(user, j["id"])
    assert j["status"] == "failed" and "safety check" in j["error"] and not asset(j, "code")


def test_llm_backend_needs_configuration():
    with pytest.raises(RuntimeError):
        LlmCodeBackend("", "", "")
