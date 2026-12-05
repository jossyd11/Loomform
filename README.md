# Loomform

Invite-only web studio that turns text or an image into a game-ready GLB, editable Three.js code, and a looping parallax video.

**Status: Phase 1 built, not yet run on a real GPU.** Everything is tested against fake backends. The TRELLIS.2 worker is written but has not been run, and no model weights have been downloaded.

- Rules for contributors and agents: `.kiro/steering/project.md`
- Specs: `.kiro/specs/phase-0-skeleton/`, `.kiro/specs/phase-1-image-to-mesh/`. Later phases: `.kiro/specs/roadmap.md`
- GPU worker: `gpu_worker/README.md`
- Choices and open questions: `DECISIONS.md`
- Licences of every library and model: `licenses.yaml`, `THIRD_PARTY.md`
- Running and hosting: `DEPLOY.md`

## Check that it works
```
python3 -m venv .venv && . .venv/bin/activate
pip install -e "backend[dev]" -e gpu_worker
cd backend && python -m pytest -q          # API tests, no GPU
(cd ../gpu_worker && python -m pytest -q)  # rasteriser, exporter, worker
python ../scripts/acceptance_phase1.py --spawn-fake --make-images /tmp/imgs   # API + worker over HTTP
python ../scripts/smoke.py --spawn         # real HTTP end-to-end run
cd ../frontend && npm ci && npm test && npm run build
cd .. && python scripts/check_licenses.py
```
