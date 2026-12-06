"""Download the model weights the TRELLIS.2 runner needs, only after you say yes.

  python -m gpu_worker.weights                 show what would be downloaded, with sizes and licences, then stop
  python -m gpu_worker.weights --i-approve     download, check SHA-256 against Hugging Face, write manifest.json

Needs `pip install huggingface_hub` and, for DINOv3, an access token (HF_TOKEN) of an account that has
been granted access on https://huggingface.co/facebook/dinov3-vitl16-pretrain-lvd1689m .
Revisions are pinned (see licenses.yaml). The download never runs by itself."""
import argparse
import hashlib
import json
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

TRELLIS_CKPTS = [
    "ss_flow_img_dit_1_3B_64_bf16", "shape_dec_next_dc_f16c32_fp16", "tex_dec_next_dc_f16c32_fp16",
    "slat_flow_img2shape_dit_1_3B_512_bf16", "slat_flow_img2shape_dit_1_3B_1024_bf16",
    "slat_flow_imgshape2tex_dit_1_3B_512_bf16", "slat_flow_imgshape2tex_dit_1_3B_1024_bf16",
]


@dataclass(frozen=True)
class Item:
    key: str
    repo: str
    revision: str | None  # None = not pinnable in advance (gated); the resolved sha is written to the manifest
    patterns: tuple[str, ...]
    target: str  # folder under the weights dir
    licence_id: str  # id in licenses.yaml
    licence_text: str


ITEMS = [
    Item("trellis2-4b", "microsoft/TRELLIS.2-4B", "af44b45f2e35a493886929c6d786e563ec68364d",
         ("pipeline.json",) + tuple(f"ckpts/{c}.{e}" for c in TRELLIS_CKPTS for e in ("json", "safetensors")),
         "trellis2-4b", "trellis2-4b-weights", "MIT"),
    Item("trellis-ss-decoder", "microsoft/TRELLIS-image-large", "25e0d31ffbebe4b5a97464dd851910efc3002d96",
         ("ckpts/ss_dec_conv3d_16l8_fp16.json", "ckpts/ss_dec_conv3d_16l8_fp16.safetensors"),
         "trellis-image-large", "trellis-image-large-ss-decoder", "MIT"),
    Item("birefnet", "ZhengPeng7/BiRefNet", "e2bf8e4460fc8fa32bba5ea4d94b3233d367b0e4",
         ("*.json", "*.py", "model.safetensors", "requirements.txt"), "birefnet", "birefnet", "MIT"),
    Item("dinov3", "facebook/dinov3-vitl16-pretrain-lvd1689m", None, ("*.json", "model.safetensors"),
         "dinov3-vitl16", "dinov3-vitl16",
         "DINOv3 License (Meta). Gated: your Hugging Face account must have been approved. Read https://github.com/facebookresearch/dinov3/blob/main/LICENSE.md"),
]
QWEN = [
    Item("qwen-image", "Qwen/Qwen-Image", "75e0b4be04f60ec59a75f475837eced720f823b6",
         ("model_index.json", "scheduler/*", "text_encoder/*", "tokenizer/*", "transformer/*", "vae/*"),
         "qwen-image", "qwen-image-weights", "Apache-2.0 (LICENSE file and model card, not gated)"),
]
DEPTH = [
    Item("depth", "depth-anything/Depth-Anything-V2-Small-hf", "5426e4f0f36572d16453bbda7a8389317b1bef99",
         ("*.json", "*.safetensors", "*.txt"), "depth-anything-v2-small", "depth-anything-v2-small",
         "Apache-2.0 (model card). Only the Small model: the larger ones are CC-BY-NC."),
]
GROUPS = {"trellis2": ITEMS, "qwen-image": QWEN, "depth": DEPTH}


def plan(items=None, token: str | None = None) -> list[dict]:
    from huggingface_hub import HfApi
    api = HfApi(token=token)
    rows = []
    for it in items or ITEMS:
        info = api.model_info(it.repo, revision=it.revision, files_metadata=True)
        files = [s for s in info.siblings if _matches(s.rfilename, it.patterns)]
        rows.append({"item": it, "sha": info.sha, "files": files, "bytes": sum(s.size or 0 for s in files)})
    return rows


def _matches(name: str, patterns) -> bool:
    from fnmatch import fnmatch
    return any(fnmatch(name, p) for p in patterns)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def patch_pipeline_json(root: Path) -> None:
    """Point every model at local folders, and swap BRIA RMBG-2.0 (not licensed for commercial use)
    for BiRefNet. With these local paths and HF_HUB_OFFLINE=1 nothing is fetched at run time."""
    src = root / "trellis2-4b" / "pipeline.json"
    cfg = json.loads(src.read_text())
    args = cfg["args"]
    ckpts = root / "trellis2-4b" / "ckpts"
    for f in (root / "trellis-image-large" / "ckpts").glob("ss_dec_conv3d_16l8_fp16.*"):
        shutil.copy2(f, ckpts / f.name)
    args["models"]["sparse_structure_decoder"] = "ckpts/ss_dec_conv3d_16l8_fp16"
    args["image_cond_model"]["args"]["model_name"] = str(root / "dinov3-vitl16")
    args["rembg_model"] = {"name": "BiRefNet", "args": {"model_name": str(root / "birefnet")}}
    src.write_text(json.dumps(cfg, indent=2))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.environ.get("GPU_WORKER_WEIGHTS", "/weights"))
    ap.add_argument("--group", choices=sorted(GROUPS), default="trellis2")
    ap.add_argument("--i-approve", action="store_true", help="I have read the sizes and licences and approve the download")
    a = ap.parse_args()
    token = os.environ.get("HF_TOKEN")
    rows = plan(GROUPS[a.group], token=token)
    total = sum(r["bytes"] for r in rows)
    print(f"Weights folder: {a.dir}\n")
    for r in rows:
        it = r["item"]
        print(f"- {it.repo} @ {it.revision or 'latest (gated, will be recorded)'}\n    {len(r['files'])} files, {r['bytes'] / 1e9:.2f} GB\n    licence: {it.licence_text}")
    print(f"\nTotal: {total / 1e9:.1f} GB")
    if not a.i_approve:
        print("\nNothing was downloaded. Re-run with --i-approve to download.")
        sys.exit(2)
    if a.group == "trellis2" and not token:
        sys.exit("HF_TOKEN is required (DINOv3 is gated).")
    from huggingface_hub import snapshot_download
    root = Path(a.dir)
    mpath = root / "manifest.json"
    manifest = json.loads(mpath.read_text()) if mpath.exists() else {"items": {}}
    for r in rows:
        it = r["item"]
        local = root / it.target
        snapshot_download(it.repo, revision=r["sha"], allow_patterns=list(it.patterns), local_dir=local, token=token)
        files = {}
        for s in r["files"]:
            p = local / s.rfilename
            digest = _sha256(p)
            expected = getattr(getattr(s, "lfs", None), "sha256", None)
            if expected and digest != expected:
                sys.exit(f"Checksum mismatch for {it.repo}/{s.rfilename}; delete {local} and retry.")
            files[s.rfilename] = digest
        manifest["items"][it.key] = {"repo": it.repo, "revision": r["sha"], "licence_id": it.licence_id, "files": files}
    if a.group == "trellis2":
        patch_pipeline_json(root)
    mpath.write_text(json.dumps(manifest, indent=2))
    print("Done. manifest.json written.")


if __name__ == "__main__":
    main()
