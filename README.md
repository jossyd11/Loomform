# Loomform

Invite-only web studio that turns text or an image into a game-ready GLB, editable Three.js code, and a looping parallax video.

**Status: Phase 0 (skeleton).** Everything runs against a fake backend. No GPU and no model weights are involved yet.

- Rules for contributors and agents: `.kiro/steering/project.md`
- Spec for the current phase: `.kiro/specs/phase-0-skeleton/` (requirements, design, tasks). Later phases: `.kiro/specs/roadmap.md`
- Choices and open questions: `DECISIONS.md`
- Licences of every library and model: `licenses.yaml`, `THIRD_PARTY.md`
- Running and hosting: `DEPLOY.md`

## Check that it works
```
python3 -m venv .venv && . .venv/bin/activate
pip install -e "backend[dev]"
cd backend && python -m pytest -q          # API tests, no GPU
python ../scripts/smoke.py --spawn         # real HTTP end-to-end run
cd ../frontend && npm ci && npm test && npm run build
cd .. && python scripts/check_licenses.py
```
