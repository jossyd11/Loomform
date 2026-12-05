import pytest

from loomform.storage import LocalStorage, check_key


@pytest.mark.parametrize("key", ["../etc/passwd", "/abs/path", "a/../../b", "a//b", "", "UPPER/x", "a b"])
def test_bad_keys_rejected(key):
    with pytest.raises(ValueError):
        check_key(key)


def test_roundtrip(tmp_path):
    s = LocalStorage(tmp_path)
    s.put("u1/j1/a.glb", b"abc", "model/gltf-binary")
    assert s.get("u1/j1/a.glb") == b"abc"
    s.delete("u1/j1/a.glb")
    with pytest.raises(FileNotFoundError):
        s.get("u1/j1/a.glb")
