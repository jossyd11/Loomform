# Phase 0: Skeleton. Tasks

- [x] 0.1 Save rules to `.kiro/steering/project.md`
- [x] 0.2 Write requirements, design, tasks; record choices in `DECISIONS.md`
- [x] 0.3 Licence register `licenses.yaml`, `THIRD_PARTY.md`, `scripts/check_licenses.py`, Kiro hook
- [x] 0.4 Backend skeleton: settings, database models, storage
- [x] 0.5 Invite-only sign-in, sessions, throttle, CSRF header, admin CLI
- [x] 0.6 Upload and prompt validation
- [x] 0.7 Backend interface, fake backend (textured GLB), licence gate, passport
- [x] 0.8 Job queue, worker, resume, cancel, stale requeue
- [x] 0.9 Per-user limits, global GPU stop switch
- [x] 0.10 API tests (51) and HTTP smoke test
- [x] 0.11 Web app: sign-in, studio, Three.js viewer, admin panel; unit tests; production build
- [x] 0.12 Dockerfiles, compose, nginx, CI workflow, `.env.example`
- [x] 0.13 `DEPLOY.md` with hosting cost comparison
- [ ] 0.14 Owner review and merge (needs the owner)

## Known gaps carried to later phases
- No database migrations yet (`create_all`). Add Alembic before the first real deployment with data worth keeping (Phase 1).
- Browser UI was built and unit-tested but not driven by an automated browser (Phase 1 adds Playwright).
- Container images and `S3Storage` were written but not built or run in the sandbox.
