# Phase 0: Skeleton. Requirements

**Goal.** A signed-in user can submit an image or a sentence, watch a job run through a queue, view the resulting GLB in the browser, and download it together with a licence passport. No GPU and no real model is involved: a fake backend does the work.

**Done when** (from the build plan): a fake job runs end to end with no GPU.

## Users and roles
- **Owner/admin**: invites people, can stop all generation, sets per-user limits.
- **Invited user**: generates and downloads their own assets only.

## Requirements (EARS style)

### Sign-in
1. The system shall allow account creation only with a valid, unexpired, unused, unrevoked invite code.
2. Where an invite is locked to an email address, the system shall refuse it for any other address.
3. The system shall store passwords only as salted scrypt hashes and invite codes only as SHA-256 hashes.
4. When a login fails five times for the same email or address within 15 minutes, the system shall refuse further attempts for the rest of the window.
5. The system shall keep sessions in an HttpOnly, SameSite=Lax cookie (Secure in production) and shall let an admin end a user's access immediately.
6. Every state-changing API call shall require the `X-Requested-With: loomform` header (CSRF guard).

### Jobs and queue
7. When a user submits an image or a prompt, the system shall create a queued job and return at once.
8. A worker shall claim jobs atomically so two workers never run the same job.
9. Finished stages shall be recorded so an interrupted job resumes after its last finished stage.
10. A job whose worker stops responding shall be re-queued, and shall fail after three attempts.
11. A user shall be able to cancel their queued or running job.

### Limits and safety
12. The system shall limit each user by jobs per day, GPU seconds per day, jobs active at once, and stored bytes. Admins may override per user.
13. The system shall provide a global GPU stop switch (database flag, plus an environment flag that overrides it). While it is on, submissions are refused, workers claim nothing, and a running job returns to the queue without losing progress.
14. The system shall accept only PNG, JPEG and WebP up to 10 MB and 25 megapixels, at least 64 px per side, not animated. It shall decode the image, check it, and store a re-encoded PNG without metadata.
15. Prompts shall be 1 to 500 characters with control characters removed.
16. A user shall only ever read, cancel or delete their own jobs and assets. Other users' ids shall look the same as missing ones (404).
17. The system shall never execute generated code on the server.

### Backends and licences
18. Every model or service shall sit behind a `Backend` interface with `check()`, `estimate()`, `run()` and `provenance()`.
19. Before a backend runs, every component it reports shall exist in `licenses.yaml` with status `verified`, and be commercially usable, or the job fails with a clear message (licence gate).
20. Every finished job shall produce a licence passport (JSON) naming each component, its code and weight licence, region limits, source, the seed, settings, and the SHA-256 of the input and output.
21. A fake backend shall exercise all of the above without a GPU.

### Interface
22. The web app shall provide sign-in with invite code, a form for image or text, a job list with progress, a Three.js viewer for the GLB, download buttons for the GLB and passport, and an admin panel for invites, users and the stop switch.

### Deployment
23. The repo shall include container files, a compose file for one host, a CI workflow, and `DEPLOY.md` comparing hosting costs. Nothing shall be deployed or paid for without the owner's approval.

## Out of scope for Phase 0
Real models, remote GPU workers, Blender finishing, text-to-image concepts, the Three.js code route, video, rigging, MCP. These are Phases 1 to 6.
