# Decisions

Format: what, why, and what would change it. Newest at the bottom of each phase.

## Phase 0

**D1. Name "Loomform".** A web search found no 3D product with this exact name. Near names exist: Loom (video, large company), LOOM3D (textile software), a Blender add-on called "Loom", and an ML paper called LoomFormer. This is not a trademark search. Do one before you spend money on branding.

**D2. Budget and users assumed, because there was no one to ask.** Small private beta: 5 to 20 invited users, mostly in one region, monthly budget under about $100 before GPU use, GPU spend capped per user. All of this lives in settings, so changing it needs no code. Please correct it if wrong.

**D3. Repo layout.** One repo, `backend/` (Python package `loomform`), `frontend/` (Vite + React + TS), `scripts/`, `deploy/`, specs in `.kiro/specs/`.

**D4. Auth is our own, small, and invite-only.** Server-side sessions in a database table with an HttpOnly cookie, scrypt from the Python standard library, no third-party identity service. Why: no external account needed for Phase 0, fewer dependencies, easy to test. Cost: no password reset or email verification yet. Change to a hosted identity provider if you want social login or email flows.

**D5. CSRF.** SameSite=Lax cookie plus a required `X-Requested-With: loomform` header on every unsafe request.

**D6. Queue is the database.** Atomic claim with one UPDATE. Works on SQLite and Postgres, needs no Redis, and is enough for tens of users. Change to Redis/Celery or a cloud queue when job volume or worker count demands it.

**D7. Job stages are recorded for resume.** `job.state` stores finished stages. The GPU stop switch and a worker crash both resume instead of restarting.

**D8. GPU budget accounting.** Reserve the backend's estimate at submission, charge actual seconds on finish, refund on early cancel. A "day" is a UTC day.

**D9. Stop switch has two layers.** Environment flag (cannot be undone from the web, for emergencies) and a database flag (admin button).

**D10. Uploads are re-encoded to PNG.** Strips metadata, defeats image-polyglot files, gives models one format. Cost: the original bytes are not kept.

**D11. Downloads go through the API.** No public object URLs. Slightly more server traffic, simpler access control. Revisit with signed URLs if bandwidth becomes the bottleneck.

**D12. Migrations deferred.** Phase 0 uses `create_all`. Alembic arrives with Phase 1, before any data worth keeping exists.

**D13. Licence register is machine-checked.** `scripts/check_licenses.py` fails CI if a direct dependency has no verified entry. A Kiro hook runs it on save. Transitive dependencies were scanned once by hand (no GPL/AGPL/unknown; `certifi` and `lightningcss` are MPL-2.0, used unmodified).

**D14. Own project licence not chosen.** No `LICENSE` file was added because you have not said whether this is open source, private or sold. Until then the code is "all rights reserved" by default.

**D15. Fake backend produces a textured cube.** It uses the input image (or a colour pattern from the prompt) as texture, so the pipeline, viewer, hashes and passport all show real data. Same seed gives the same file apart from the job id.

**D16. Hosting recommendation.** See `DEPLOY.md`. Short version: one small VPS or a small PaaS for web, API, worker and Postgres, S3-compatible storage with free egress, and pay-per-second GPU workers that only run when jobs are queued.

## Pixal3D licence check (for Phase 1, not yet approved)
Read on 2026-12-05 from the Hugging Face model card and LICENSE file:
- The LICENSE file is the plain MIT text, "Copyright (c) 2026 Tencent".
- The model card also carries `extra_gated_eu_disallowed: true`. Hugging Face uses this flag to block access for users in the EU. The MIT text does not mention it, so the real rule for weights is **unclear**.
- Its setup depends on TRELLIS.2 (MIT upstream, but see the texture-library caveat in your blueprint), `natten`, and a `utils3d` wheel hosted on a personal GitHub account. I have not checked those licences or the provenance of that wheel.
- AssetFurnace bundles a DINOv3 encoder with its own licence; I have not read it.

Per your rule, **Pixal3D is not in `licenses.yaml`** and Phase 1 will not start until you decide. See the PR description for the questions.

## Phase 1

**D17. TRELLIS.2 is the first mesh backend (your answer was (b)).** I read its licences on 2026-12-05. Findings:
- Code, the 4B weights and the older sparse-structure decoder are MIT and not gated.
- **The stock GLB exporter uses nvdiffrast and nvdiffrec, which NVIDIA licenses for research or evaluation only.** `licenses.yaml` lists both as `commercial_use: false`, so the licence gate blocks them by name.
- **The stock `pipeline.json` loads BRIA RMBG-2.0 for cut-out.** I did not read its licence this session and your brief says to avoid it. The downloader rewrites the config to use BiRefNet (MIT).
- DINOv3 (the image encoder) is a Meta custom licence. Commercial use is allowed. Conditions: trade-control compliance, no military or weapons use, you indemnify Meta, the licence ends if you sue Meta over it. Each Hugging Face account must be approved. No region block in the text. I record it as verified; **you should read it yourself before launch.**
- 24 GB or more GPU memory is required by upstream.

**D18. Own exporter instead of the stock one.** nvdiffrast was only used to find the 3D position under each texel. I wrote that as a NumPy rasteriser (`gpu_worker/uvbake.py`) and adapted the rest of `to_glb` (MIT, notice kept). Cost: the bake runs on the CPU. Timed on a synthetic regular grid of triangles: about 2.3 s for 200,000 faces on a 2048 atlas and 4.1 s on a 4096 atlas. Real unwraps have a different triangle mix, so expect some variation. Benefit: no non-commercial code on the worker.

**D19. The GPU worker is a separate service with a small HTTP protocol.** Any provider that can run a container and expose HTTPS can host it (a rented pod, a Modal web endpoint). Provider-specific serverless APIs (RunPod's queue API, for example) would need a small adapter later. Submit is idempotent on the Loomform job id, the remote id is remembered, and a stop or cancel cancels the remote job.

**D20. Never trust the worker.** The API checks the GLB structure and size, requires the worker's reported components to be a subset of the backend's declared list, and writes the components that actually ran into the passport. A fake worker is labelled `simulated` in the passport.

**D21. Migrations.** Alembic, baseline `0001` equals the Phase 0 schema. Dev and tests run the same migrations. Production refuses to start on an out-of-date database and the compose file runs `migrate` first. Phase 0 never had a deployed database, so there is nothing to convert.

**D22. Image only for the real backend.** Text input arrives in Phase 2. The UI hides the text box for non-fake backends.

**D23. Outputs have vertex-level PBR from a baked atlas, not yet finished.** Face counts are set by `LOOMFORM_MESH_TARGET_FACES` (default 200,000). The "under 40k faces and 5 MB" goal is Phase 3, which adds Blender retopology and LODs.

**D24. Not decided, needs you:** which GPU provider. DEPLOY.md lists options. The worker image is generic.
