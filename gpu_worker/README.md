# Loomform GPU worker

Speaks the worker protocol in `backend/loomform/gpu_protocol.py`. Two runners:

| Runner | Needs | Use |
| --- | --- | --- |
| `fake` | Nothing (CPU) | Tests and local demos. Returns a placeholder sphere, labelled `simulated`. |
| `qwen-image` | About 48 GB GPU (not measured), 57.7 GB of weights | Concept pictures for text-to-3D. **Not yet run.** |
| `depth-anything-v2-small` | Small GPU or CPU, 99 MB | Depth for parallax videos. **Not yet run.** |
| `trellis2` | 24 GB NVIDIA GPU, CUDA 12.4, the TRELLIS.2 environment, about 16.6 GB of weights | Real image-to-3D. **Not yet run by the developer.** |

## Try the fake worker (free)
```
pip install -e backend -e gpu_worker
GPU_WORKER_TOKEN=$(python -c "import secrets;print(secrets.token_hex(16))") GPU_WORKER_RUNNER=fake \
  uvicorn gpu_worker.app:create_app --factory --port 8100
```

## Real worker, step by step (you do these)
1. Rent one 24 GB (or bigger) NVIDIA GPU machine. Do not leave it running when idle.
2. On Hugging Face, open https://huggingface.co/facebook/dinov3-vitl16-pretrain-lvd1689m, read the DINOv3 licence, and request access. Create a read token.
3. Build or pull the image (`Dockerfile.cuda`). Start it with a volume on `/weights`.
4. Inside it, run `python -m gpu_worker.weights`. It lists every file, size (about 16.6 GB) and licence, then stops.
5. If you accept, run `HF_TOKEN=... python -m gpu_worker.weights --i-approve`. It downloads pinned revisions, checks their SHA-256, and writes `manifest.json`.
6. Start the worker with `GPU_WORKER_TOKEN` set to a long random secret. Put HTTPS in front of it.
7. Give the Loomform API `LOOMFORM_GPU_WORKER_URL`, `LOOMFORM_GPU_WORKER_TOKEN`, and `LOOMFORM_ENABLED_BACKENDS=fake,trellis2`.
8. Run `scripts/acceptance_phase1.py` with five real images.

## Several models
`GPU_WORKER_RUNNER` takes a comma list, for example `trellis2,depth-anything-v2-small`. `python -m gpu_worker.weights --group qwen-image` (or `depth`) shows and downloads each model's files the same way, after `--i-approve`.

## Rules this worker follows
- No nvdiffrast, no nvdiffrec, no BRIA RMBG-2.0 (licence reasons, see `licenses.yaml`). The stock `pipeline.json` is rewritten at download time to use BiRefNet and local paths.
- `HF_HUB_OFFLINE=1` at run time, so a missing file fails loudly instead of fetching something unreviewed.
- BiRefNet is loaded with `trust_remote_code`, which runs the Python files in its pinned local snapshot. Review those files once when you pin the revision.
- One job at a time. The same `client_ref` never starts two runs.
- Cancel takes effect between stages. It cannot interrupt a model call that is already running.
