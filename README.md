# Loomform

Invite-only web studio that turns text or an image into a game-ready GLB, editable Three.js code, and a looping parallax video.

**Status: all six phases are built and tested without a GPU.** Real model runners (TRELLIS.2, Qwen-Image, Depth Anything) are written but have never run, and no model weights have been downloaded. Finishing, breakable props, parallax video, the code route and the MCP server run for real on the CPU.

| Route | What you get |
| --- | --- |
| 3D model | Picture or text (text first makes four concept pictures to approve) to a textured GLB with a licence passport |
| Finishing | Clean mesh, three LODs, colliders, the source picture's pixels painted back on, a seen-versus-guessed confidence map, a "40k faces and 5 MB" check |
| Code | A small Three.js model you can edit, checked on the server, previewed in a sandboxed frame |
| Motion | A looping depth-parallax MP4 |
| Breakable props | Pieces with mass and break points, a wind test, an optional sway rig |
| Agents | Personal tokens, a command line and an MCP server |

- Rules for contributors and agents: `.kiro/steering/project.md`
- Specs: `.kiro/specs/phase-0-skeleton/`, `.kiro/specs/phase-1-image-to-mesh/`. Later phases: `.kiro/specs/roadmap.md`
- GPU worker: `gpu_worker/README.md`
- Using it from a command line or an AI agent: `docs/AGENTS.md`
- Run it all locally with fake backends: `cd frontend && npm ci && npm run build`, then `python scripts/serve_dev.py` and open http://127.0.0.1:8000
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
