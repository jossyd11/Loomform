# Phase 1: Image to mesh. Requirements

**Done when** (from the build plan): 5 test images give GLBs that open in Blender and in your engine.
**Status of that test:** needs a GPU. `scripts/acceptance_phase1.py` runs it. It has only been run against the CPU fake worker.

1. The system shall store schema changes as Alembic migrations. Development and tests shall use them. Production shall refuse to start on an out-of-date database.
2. The system shall offer a `trellis2` backend that sends an uploaded image to a GPU worker and returns a textured GLB, a cut-out PNG and a licence passport.
3. The backend shall use only components listed in `licenses.yaml` as verified and commercially usable. It shall never use nvdiffrast, nvdiffrec or BRIA RMBG-2.0.
4. The worker shall report which components it used. The API shall reject a result that names a component the backend did not declare. The passport shall list the components that actually ran, the worker's GPU name and model revisions, and mark simulated runs.
5. Submitting the same job twice to a worker shall not start two runs. A resumed job shall reconnect to its remote run, or start a fresh one after a cancel.
6. Cancel, the global GPU stop switch and a timeout shall each cancel the remote run and release the job.
7. The API shall treat everything from the worker as untrusted: size caps, GLB structure checks, face cap, PNG check.
8. Model weights shall be downloaded only by an explicit command that first prints every file, size and licence, and requires `--i-approve`. Pinned revisions and SHA-256 checks shall apply. At run time the worker shall not fetch from the network.
9. The worker shall be testable without a GPU through a fake runner that speaks the same protocol.
10. The web app shall let the user choose the backend, hide text input for image-only backends, and offer the cut-out for download.
11. The worker shall authenticate every call with a shared secret and shall not start without one.

## Out of scope
Text input (Phase 2). Retopology, LODs, colliders, pixel projection (Phase 3).
