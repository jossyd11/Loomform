# Phases 2 to 6. Design

```
browser (React + three.js) --> API (FastAPI) --> queue (database) --> pipelines/<kind>.py
                                                                  |-- mesh, text3d: backends (fake | GPU worker over HTTP)
                                                                  |-- finish, props: Blender (separate process) + numpy/scipy
                                                                  |-- code: template or language-model backend, esprima checker
                                                                  `-- parallax: own renderer + FFmpeg (+ depth model or 3D model)
MCP server / command line --> the same API with a personal token
```

## Modules
| Area | Files |
| --- | --- |
| Job wrapper and kinds | `jobs/pipeline.py`, `pipelines/{io,mesh,text3d,finish,code,parallax,props}.py` |
| Concepts and depth backends | `backends/{base,fake_art,fake_extra,remote}.py`, GPU worker tasks `concepts` and `depth` |
| Camera, projection, confidence | `projection.py`, `raster.py` (shared z-buffer and UV rasteriser) |
| LODs, size gate | `finishing.py`, `blender_scripts/finish_geometry.py` |
| Colliders | `colliders.py` |
| Code route | `codegen/{analysis,templates,gates,backends}.py`, `api/code.py`, `frontend/src/sandbox/*`, `public/sandbox/frame.html` |
| Parallax | `parallax.py`, `pipelines/parallax.py`, `frontend/src/ParallaxPreview.tsx` |
| Props | `blender_scripts/{fracture,rig}.py`, `windsim.py`, `pipelines/props.py`, `api/props.py` |
| Agents | `client.py`, `mcp_server.py`, `api/tokens.py` |

## Decisions worth knowing
- Concept step and 3D step budget separately; the 3D budget is reserved at approval.
- Every remote run is idempotent (client reference per stage) and its id is remembered per stage (`remote_id:<task>`).
- GPU time is charged when a run fails, times out or is cancelled, not only when it succeeds.
- Camera fit is orthographic. It costs a few seconds for 2,500 faces; dense meshes use vertex splatting.
- The wind test uses a spanning-tree cut check with a lever term, so tall rooted props fall before short ones.
- Blender work is watched every 3 seconds: a cancel or the stop switch kills Blender, and the same call keeps the job's lock fresh.
- Tolerances in the Blender scripts are relative to the model's size, so units do not matter.

## Risks
- Real TRELLIS.2, Qwen-Image and Depth Anything runners are written but unrun. The finishing steps have only seen simple CPU-made models.
- Orthographic camera fitting will be wrong for strongly perspective photos. The report shows the overlap and the app skips projection below 0.70.
- Decimation can tear textures at seams; a bake step would fix that.
- Fracture needs closed solids. Open meshes are refused with a clear message.
