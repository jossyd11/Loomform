"""Drive the real web app in a real browser (Firefox through Selenium), against a throwaway local server
with fake backends. It signs in, makes a 3D model, a text job with concept approval, a code model (and checks the
sandboxed frame really ran it), finishing, breakable props with a wind test, a parallax video, and a token.

  python scripts/e2e_browser.py --firefox PATH --geckodriver PATH [--blender CMD] [--ffmpeg PATH] [--shots DIR]

Needs `selenium` (pip install selenium), a built web app (cd frontend && npm run build), and a Firefox.
It does not need a GPU or WebGL; where WebGL is missing the app says so and the script accepts that."""
import argparse
import io
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.firefox.service import Service
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "dev-password-123"


def picture(path: Path) -> Path:
    img = Image.new("RGB", (320, 320), (235, 235, 235))
    d = ImageDraw.Draw(img)
    d.ellipse([40, 40, 280, 280], fill=(200, 70, 50))
    d.ellipse([120, 100, 190, 170], fill=(30, 90, 220))
    img.save(path)
    return path


class Browser:
    def __init__(self, args, shots: Path):
        os.environ.update({"HOME": os.environ.get("HOME_FOR_FIREFOX", str(ROOT.parent / ".tools" / "home")), "MOZ_HEADLESS": "1"})
        o = Options()
        o.add_argument("-headless")
        o.binary_location = args.firefox
        self.d = webdriver.Firefox(options=o, service=Service(args.geckodriver))
        self.d.set_window_size(1400, 1000)
        self.w = WebDriverWait(self.d, 90)
        self.shots, self.n = shots, 0
        shots.mkdir(parents=True, exist_ok=True)

    def shot(self, name: str) -> None:
        self.n += 1
        self.d.save_screenshot(str(self.shots / f"{self.n:02d}-{name}.png"))

    def click(self, text: str, tag: str = "button"):
        el = self.w.until(EC.element_to_be_clickable((By.XPATH, f"//{tag}[contains(normalize-space(.), {text!r})]")))
        el.click()
        return el

    def text_present(self, text: str, timeout: int | None = None):
        w = WebDriverWait(self.d, timeout or 90)
        return w.until(EC.presence_of_element_located((By.XPATH, f"//*[contains(normalize-space(.), {text!r})]")))

    def job_row(self, kind_label: str, status: str):
        """A row in the job list whose title has the label and whose badge has the status."""
        xp = f"//ul[contains(@class,'jobs')]//li[.//span[contains(@class,'kind')][contains(., {kind_label!r})] and .//span[contains(@class,'badge')][contains(., {status!r})]]//button[contains(@class,'row')]"
        return self.w.until(EC.element_to_be_clickable((By.XPATH, xp)))

    def upload(self, path: Path) -> None:
        self.d.find_element(By.CSS_SELECTOR, "input[type=file]").send_keys(str(path))

    def type_into(self, css: str, text: str) -> None:
        el = self.d.find_element(By.CSS_SELECTOR, css)
        el.clear()
        el.send_keys(text)

    def tab(self, name: str) -> None:
        self.click(name)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--firefox", required=True)
    ap.add_argument("--geckodriver", required=True)
    ap.add_argument("--blender", default="")
    ap.add_argument("--ffmpeg", default="ffmpeg")
    ap.add_argument("--shots", default=str(ROOT.parent / "e2e-shots"))
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--server-python", default=sys.executable, help="a Python that has Loomform installed")
    args = ap.parse_args()
    if not (ROOT / "frontend" / "dist" / "index.html").exists():
        sys.exit("Build the web app first: cd frontend && npm run build")

    tmp = Path(tempfile.mkdtemp(prefix="lf-e2e-"))
    pic = picture(tmp / "picture.png")
    env = {**os.environ, "LOOMFORM_ENABLED_BACKENDS": "fake,fake-img"}
    server = subprocess.Popen([args.server_python, str(ROOT / "scripts" / "serve_dev.py"), "--port", str(args.port), "--blender", args.blender,
                               "--ffmpeg", args.ffmpeg], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    b = None
    try:
        for _ in range(100):
            line = server.stdout.readline()
            if "Open http" in line:
                break
        else:
            sys.exit("the server did not start")
        base = f"http://127.0.0.1:{args.port}"
        b = Browser(args, Path(args.shots))
        d = b.d
        checks: list[str] = []

        def ok(msg: str) -> None:
            checks.append(msg)
            print("PASS", msg, flush=True)

        d.get(base)
        b.text_present("Invite-only studio")
        b.type_into("input[type=email]", "admin@example.com")
        b.type_into("input[type=password]", PASSWORD)
        b.click("Sign in")
        b.text_present("New asset")
        ok("signs in with the admin account")
        b.shot("studio")

        # --- 3D model from a picture (fake backend), then every next step ---
        b.upload(pic)
        b.click("Generate")
        b.job_row("3D model", "succeeded").click()
        b.text_present("Next")
        b.w.until(EC.presence_of_element_located((By.XPATH, "//a[contains(., 'GLB')]")))
        ok("a picture becomes a downloadable GLB")
        b.shot("mesh")
        gl = d.execute_script("var c=document.createElement('canvas');return !!(c.getContext('webgl2')||c.getContext('webgl'))")
        note = d.find_elements(By.CSS_SELECTOR, ".viewer-note")
        ok(f"the viewer {'is ready' if gl and not note else 'says clearly that WebGL is off' if note and 'WebGL' in note[0].text else 'shows a message'}")
        b.click("Show licence passport")
        b.text_present("placeholder")
        ok("the passport badge says the result is a placeholder")

        if args.blender:
            b.click("Finish for games")
            b.job_row("Finishing", "succeeded").click()
            b.text_present("game-ready budget", 120)
            ok("finishing shows LODs and the budget check")
            b.shot("finish")
            b.job_row("3D model", "succeeded").click()
            b.click("Make breakable")
            b.click("Split into pieces")
            b.job_row("Breakable props", "succeeded").click()
            b.text_present("break points", 120)
            b.click("Blow")
            b.text_present("pieces came loose", 60)
            ok("breakable props show mass, break points and a wind test result")
            b.shot("props")
        if args.ffmpeg and Path(args.ffmpeg).exists():
            b.tab("Studio")
            b.job_row("3D model", "succeeded").click()
            b.click("Looping parallax video")
            b.job_row("Parallax video", "succeeded").click()
            b.w.until(EC.presence_of_element_located((By.CSS_SELECTOR, "video.video")))
            b.text_present("Loops without a visible jump", 60)
            ok("a parallax video is made, shown, and reported as seamless")
            b.shot("parallax")

        # --- text with concept approval (image-only backend) ---
        b.type_into("textarea", "a lantern")
        sel = d.find_element(By.XPATH, "//label[contains(., 'Model')]//select")
        sel.send_keys("fake-img")
        b.click("Generate")
        b.job_row("3D from text", "needs you").click()
        b.text_present("Pick a concept")
        b.w.until(lambda dr: len(dr.find_elements(By.CSS_SELECTOR, ".concepts img")) == 4)
        ok("text first makes four concept pictures and waits for you")
        b.shot("concepts")
        d.find_elements(By.XPATH, "//button[contains(., 'Use this one')]")[1].click()
        b.job_row("3D from text", "succeeded").click()
        b.w.until(EC.presence_of_element_located((By.XPATH, "//a[contains(., 'GLB')]")))
        ok("approving a concept finishes the 3D model")

        # --- code route with the sandboxed frame ---
        b.tab("Code")
        b.type_into("textarea", "a wooden crate")
        b.click("Generate")
        b.job_row("Code model", "succeeded").click()
        b.w.until(EC.presence_of_element_located((By.CSS_SELECTOR, "iframe[title='Code preview']")))
        frame = d.find_element(By.CSS_SELECTOR, "iframe[title='Code preview']")
        assert frame.get_attribute("sandbox") == "allow-scripts", "the preview frame must be sandboxed"
        status = b.w.until(lambda dr: next((e for e in dr.find_elements(By.CSS_SELECTOR, ".sandbox p[role=status]") if "meshes" in e.text or "problem" in e.text.lower() or "too long" in e.text), None))
        assert "meshes" in status.text, f"the sandboxed frame did not report a built model: {status.text!r}"
        ok(f"the code ran in the sandboxed frame and reported: {status.text}")
        b.shot("code")
        area = d.find_element(By.CSS_SELECTOR, "textarea[aria-label='Three.js code']")
        src = area.get_attribute("value")
        area.clear()
        area.send_keys(src.replace("return root;", "fetch('//example.com'); return root;"))
        b.click("Save as a new revision")
        b.text_present("did not pass the checker")
        ok("an edit with fetch() in it is refused by the server's checker")
        area.clear()
        area.send_keys(src.replace("0xa0723c", "0x336699"))
        b.click("Save as a new revision")
        b.w.until(lambda dr: "revision 2" in dr.find_element(By.CSS_SELECTOR, ".code-edit").text)
        ok("a good edit is saved as revision 2")

        # --- tokens ---
        b.tab("Tokens")
        b.type_into("input[placeholder*='Kiro']", "e2e")
        b.click("Create token")
        tok = b.w.until(EC.presence_of_element_located((By.XPATH, "//div[contains(@class,'notice')]//code")))
        assert tok.text.startswith("lf_")
        ok("a personal access token is created and shown once")
        b.shot("tokens")
        print(f"\nALL {len(checks)} BROWSER CHECKS PASSED. Screenshots in {args.shots}")
        return 0
    except Exception as e:
        if b:
            b.shot("FAILURE")
            print("PAGE TEXT AT FAILURE:\n", b.d.find_element(By.TAG_NAME, "body").text[:1500])
        print("FAILED:", type(e).__name__, str(e)[:500])
        return 1
    finally:
        if b:
            b.d.quit()
        server.terminate()
        server.wait(10)


if __name__ == "__main__":
    sys.exit(main())
