"""The Blender runner's own behaviour, tested with a stand-in program (no Blender needed)."""
import sys
import time

import pytest

from loomform import blender
from loomform.pipelines.io import Stop


@pytest.fixture
def fake(tmp_path, settings):
    script = tmp_path / "fake_blender.py"
    script.write_text("import sys, time\nmode = sys.argv[-1]\n"
                      "if mode == 'sleep': time.sleep(60)\n"
                      "elif mode == 'ok': print('LOOMFORM_RESULT {\"fine\": true}')\n"
                      "elif mode == 'nothing': print('hello')\n")
    settings.blender_cmd = f"{sys.executable} {script}"
    return settings


def test_a_result_line_is_returned_and_noise_is_ignored(fake):
    assert blender.run_script(fake, "finish_geometry.py", ["ok"]) == {"fine": True}
    with pytest.raises(blender.BlenderFailed, match="no result"):
        blender.run_script(fake, "finish_geometry.py", ["nothing"])


def test_the_watcher_is_called_and_can_stop_blender_at_once(fake):
    calls = []

    def watch():
        calls.append(1)
        if len(calls) == 2:
            raise Stop("cancel")

    t = time.monotonic()
    with pytest.raises(Stop):
        blender.run_script(fake, "finish_geometry.py", ["sleep"], watch=watch, poll=0.2)
    assert time.monotonic() - t < 5 and len(calls) == 2  # Blender was killed, not waited for


def test_a_run_that_takes_too_long_is_killed(fake):
    t = time.monotonic()
    with pytest.raises(blender.BlenderFailed, match="too long"):
        blender.run_script(fake, "finish_geometry.py", ["sleep"], timeout=1, poll=0.2)
    assert time.monotonic() - t < 6
