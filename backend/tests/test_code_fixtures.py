import subprocess
import sys
from pathlib import Path

from loomform.codegen import gates

ROOT = Path(__file__).resolve().parents[2]


def test_browser_fixtures_match_what_the_generator_makes_now():
    r = subprocess.run([sys.executable, str(ROOT / "scripts/make_code_fixtures.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + "\nRun: python scripts/make_code_fixtures.py"


def test_every_fixture_passes_the_server_gate():
    for f in (ROOT / "frontend/src/sandbox/fixtures").glob("*.js"):
        assert gates.check(f.read_text()).ok, f.name
