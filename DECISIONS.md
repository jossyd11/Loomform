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

## Phases 2 to 6 (built in one go at the owner's request)

**D25. Job kinds.** One queue and one pipeline wrapper (cancel, stop switch, resume, passport) with one module per kind in `backend/loomform/pipelines/`: `mesh`, `text3d`, `finish`, `code`, `parallax`, `props`. Derived kinds (`finish`, `props`, `parallax` from a model) point at a parent job.

**D26. Text-to-3D (Phase 2).** Text first makes four concept pictures; the job then waits (`awaiting_approval`). Only the concept step is charged until you approve; the 3D budget is checked and reserved at approval. At most 2 re-rolls, at most 5 waiting jobs per user, and waiting jobs are cancelled after 72 hours. Concept model: **Qwen-Image** (Apache-2.0 in the LICENSE file and model card, not gated, 57.7 GB, 20B parameters). The model card does not state a memory need; the transformer alone is about 41 GB in bf16, so I expect a 48 GB GPU or CPU offload and have **not measured it**. FLUX.1-schnell was not used: its repository is gated and I could not read its licence text without signing in.

**D27. Finishing (Phase 3).** Blender (4.2 LTS) runs as a separate process for cleaning, merging seams, and decimating LODs. Decimation keeps UVs but is not a re-bake; very low LODs can show texture seams. Source pixels are painted back with my own code: the camera is found by matching silhouettes (orthographic) and colours settle front versus back; the confidence map comes from the same visibility test. Colliders (hull, box, clustered hulls) are made in Python with SciPy. "Under 40k faces and 5 MB" is checked and reported, and the texture is shrunk step by step to try to fit.

**D28. Code route (Phase 4).** A rule-based generator (6 object templates, plus spun shapes from a picture's outline) writes Three.js in three passes with a checker after each pass. The checker (esprima) only reads the code: one `build(THREE)` function, allow-listed classes, bounded loops, no network or global names. The code runs only in the browser, inside an iframe with `sandbox="allow-scripts"` (no origin) under a CSP that allows no network. A language-model backend exists but is **off and licence-gated** (no provider is in `licenses.yaml`); it has only been tested against a mock server. The "route picker" is a simple image-statistics hint, shown but never forced.

**D29. Parallax (Phase 5).** My own renderer: slide depth forward with a z-buffer, fill disocclusions with the farthest neighbour, then look colours up backward. The camera path is a closed loop, so the video loops. Depth comes from the 3D model made from the same picture when there is one (best), else Depth Anything V2 **Small** (Apache-2.0, about 99 MB; the larger sizes are CC-BY-NC and must not be used), else a silhouette dome. MP4 by FFmpeg (a GPL build with x264 is typical; see the licence entry and the H.264 patent note). The live in-browser preview is a shader that approximates the same effect.

**D30. Breakable props (Phase 6).** Voronoi fracture in Blender (closed solids only). Mass from volume and a material table; joint strength = cut area x material strength x a fragility factor (so a "sturdy" prop breaks in stronger wind than a "fragile" one). The wind test is a simplified model (drag per piece, tree-cut check with an overturning lever, loose pieces fall). It is a sanity check; **the real physics belongs in your engine**, and the numbers need calibrating there. The rig is a bending chain along the tallest axis with a looping sway animation. It is not a character rig and needs review.

**D31. MCP and command line.** Personal access tokens (hashed, 90 days by default, revocable, cannot create more tokens). `python -m loomform.client` and `python -m loomform.mcp_server` use the same HTTP API as the web app, so limits and the licence gate apply. The MCP server can only write inside one folder.

**D32. The API can serve the web app** (`LOOMFORM_STATIC_DIR`) with the page and code-preview policies set in code, so a single container is enough for small deployments. The nginx config does the same for the compose setup.

**D33. Blender scripts are GPL-3.0-or-later** and say so in their headers. Blender's licence page says scripts that use its Python API must be shared under a GPL-compatible licence if published. This does not change how the rest of Loomform is licensed, but if you choose a closed licence for Loomform, keep these four files separate and open.

**D34. Browser testing.** `scripts/e2e_browser.py` drives Firefox through Selenium against a local server. It passed 13 checks here, but this sandbox has no WebGL, so **the 3D viewer, the live parallax preview and the preview inside the code frame have never been seen rendering**. The app says so clearly when WebGL is missing.

**D35. Content safety is not built.** Anyone with an account can type any prompt into the concept model. Invite-only access is the only control. Add prompt and image moderation before opening sign-up.

**D36. Known limits.** Cancelling stops Blender and FFmpeg work within seconds, but not a model call already running on a GPU worker. The login throttle is per process. Downloads load the whole file in memory (fine up to the 150 MB cap).
