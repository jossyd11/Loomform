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
