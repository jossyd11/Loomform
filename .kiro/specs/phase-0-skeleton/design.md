# Phase 0: Skeleton. Design

## Shape of the system
```
Browser (React + Three.js) --HTTPS--> nginx --> FastAPI --> Database (SQLite dev / Postgres prod)
                                                  |  \--> Object storage (local dir / S3-compatible)
                                                  v
                                           job table (queue)
                                                  ^
                              Worker process(es) -+--> Backend interface --> fake | (Phase 1+) real models
```
Web, CLI and (Phase 6) MCP all call the same authenticated HTTP API.

## Components
| Part | Where | Notes |
| --- | --- | --- |
| API | `backend/loomform/api/` | Routers: auth, jobs/assets, admin. Explicit `db.commit()` per endpoint. |
| Models | `backend/loomform/models.py` | users, invites, sessions, jobs, assets, system_state. |
| Queue | `jobs/queue.py` | One atomic `UPDATE ... WHERE status='queued'` claim. Stale-lock requeue. |
| Pipeline | `jobs/pipeline.py` | Stages `licence_gate`, `generate`, `passport`. Each stage writes its result into `job.state`. |
| Worker | `jobs/worker.py` | `python -m loomform.jobs.worker`. Optional in-process thread for dev. |
| Backends | `backends/` | `Backend` ABC, `FakeBackend`, registry that only builds enabled backends. |
| Licences | `licensing.py`, `licenses.yaml` | Register, gate, passport builder. |
| Limits | `limits.py`, `state.py` | Per-user quotas, global stop switch. |
| Uploads | `uploads.py` | Magic bytes, Pillow decode, pixel cap, PNG re-encode. |
| Storage | `storage.py` | `LocalStorage` (tested), `S3Storage` (not tested without a bucket). Keys are server-made. |
| Web | `frontend/src/` | Auth form, studio, viewer (lazy loaded), admin panel. |

## Key flows
**Submit.** Validate input, check limits against the backend's `estimate()`, reserve GPU seconds on the job row, store the cleaned image, return the queued job.
**Run.** Worker claims a job. Licence gate. Backend `run()` gets a `RunContext` whose `checkpoint()` raises when the user cancelled or the stop switch is on. GLB stored, passport written with the GLB hash. Status `succeeded`.
**Stop switch mid-job.** `checkpoint()` raises; the job goes back to `queued`, attempt not counted, finished stages kept.
**Download.** Assets stream through the API after an ownership check. No public bucket URLs.

## Backend interface
```python
class Backend(ABC):
    id: str; version: str; components: list[str]   # ids in licenses.yaml
    def check(self) -> BackendStatus      # cheap, no GPU
    def estimate(self, req) -> Estimate   # GPU seconds, USD
    def run(self, req, ctx) -> RunResult  # call ctx.checkpoint() between steps
    def provenance(self) -> Provenance    # components + settings
```
Remote GPU workers (Phase 1) will be a `RemoteBackend` that submits to a GPU provider and polls, or a worker process on the GPU host that claims jobs over an authenticated worker endpoint. The queue already supports either.

## Security notes
- Threats considered: credential stuffing (throttle, scrypt), CSRF (SameSite plus custom header), upload attacks (magic bytes, decode, pixel cap, re-encode, server-made keys), cross-user access (owner checks, 404), runaway spend (limits, reservation, stop switch), secrets (environment only, `.env` ignored), generated code (never executed server-side; the later code route uses a sandboxed iframe).
- Invite codes and session tokens are random 24 to 32 bytes, stored as hashes.
- The login throttle is in process memory. With several API replicas it is per replica. Move it to the database or Redis before scaling out.

## Testing
`backend/tests` (pytest, fake backend, temp SQLite). `frontend/src/*.test.ts` (vitest). `scripts/smoke.py --spawn` runs the real server over HTTP. CI runs all of them plus `scripts/check_licenses.py`.
