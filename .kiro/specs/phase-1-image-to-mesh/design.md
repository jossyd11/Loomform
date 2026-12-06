# Phase 1: Image to mesh. Design

```
API worker (CPU) --HTTPS + bearer token--> GPU worker (FastAPI, one job at a time)
   RemoteMeshBackend                          Runner: fake (CPU) | trellis2 (GPU)
   submit -> poll -> fetch glb/cutout/meta        cut-out (BiRefNet) -> TRELLIS.2 -> own exporter (uvbake) -> GLB
```
- **Protocol**: `backend/loomform/gpu_protocol.py`. POST job, GET status, GET files, cancel, delete, health.
- **RemoteMeshBackend**: `backend/loomform/backends/remote.py`. Remembers `remote_id` through `RunContext.remember`. Checks the licence subset and the GLB. Runtime facts go into the passport.
- **Exporter**: `gpu_worker/export.py` and `uvbake.py`. `bake_attributes` rasterises UV triangles with NumPy, asks a sampler for attributes at each texel's 3D position, then writes PNG textures and a GLB. Convention: atlas row 0 is v = 0, written as the top image row, which glTF samples at v = 0, so V is not flipped. A test reads the texture back the glTF way to prove it.
- **Weights**: `gpu_worker/weights.py` prints a plan, needs `--i-approve`, pins revisions, verifies SHA-256, patches `pipeline.json` to local paths and BiRefNet.
- **Migrations**: `backend/loomform/migrations`. `0001` is the Phase 0 schema. A test fails if the models and migrations disagree.

## Risks
- TRELLIS.2 and its CUDA extensions have never been run by us. Version pins (torch 2.6, CUDA 12.4, flash-attn 2.7.3) come from upstream's setup script.
- `extract_glb_cuda` follows upstream's call sequence from reading the source. It has not run.
- Cancel cannot interrupt a model call already running.
- The environment created by upstream's `setup.sh --basic` has packages we have not audited (for example `imageio-ffmpeg` bundles an ffmpeg binary). Run a licence scan on the built image before launch.
