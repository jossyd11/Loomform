# Roadmap (specs are written one phase at a time, after the previous phase is merged)

| Phase | Delivers | Done when | Licence checks needed before building |
| --- | --- | --- | --- |
| 1 Image to mesh | Cut-out (BiRefNet), Pixal3D adapter, GLB export, remote GPU worker, Alembic | 5 test images give GLBs that open in Blender and an engine | Pixal3D code + weights + NOTICE, EU/region gating, DINOv3 encoder, BiRefNet |
| 2 Text to 3D | Prompt, four concept images, approval step | A sentence becomes an approved image, then a GLB | Text-to-image model terms |
| 3 Finishing | Blender retopology, LODs, colliders, pixel projection, confidence map | A prop is under 40k faces and 5 MB | Blender (GPL, run as separate process), any texture libs |
| 4 Code route | Spec, staged Three.js passes, review gates, sandboxed iframe preview | A crate and a lamp pass side-by-side review | LLM provider terms |
| 5 Motion | Own depth-parallax renderer, MP4 loop | A seamless loop exports to MP4 | Depth model, ffmpeg build licence |
| 6 Game extras | Parts, break points, rig, MCP server | A prop breaks apart in a wind test; Kiro can request an asset | Part-splitting and auto-rig weights |
