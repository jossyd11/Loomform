# Third-party material

## Code copied from other projects
None. Phase 0 contains no code copied from img2threejs, image-to-3dlab (AssetFurnace), stable-dreamfusion, or any other repository. Those were treated as sources of ideas only, and Loomform's code was written from scratch.

Ideas taken (no code), with their licences for reference:
| Source | Licence | Idea used |
| --- | --- | --- |
| img2threejs | Apache-2.0 | Spec first, staged passes, quality gates (planned for Phase 4) |
| image-to-3dlab / AssetFurnace | Apache-2.0 | Swappable backends, provenance record, MCP (planned) |
| stable-dreamfusion | Apache-2.0 | Text and image guidance concept only |

Not used and not opened: DepthFlow (AGPL-3.0) and Hunyuan3D-1 (non-commercial). The parallax and multi-view stages will be designed from first principles.

I did not open those repositories in any session; the table above rests on the licence names in the project brief. Confirm each licence before reusing any code, and add a row below when you do. Phases 2 to 6 copied no code from any project. The "staged passes with a gate" design in the code route follows the idea named in the brief for img2threejs, written from scratch.

## Reuse log
| Date | Source | File(s) | Licence | Notice kept |
| --- | --- | --- | --- | --- |
| 2026-12-05 | microsoft/TRELLIS.2 @ 75fbf0183001ed9876c8dbb35de6b68552ee08bd, `o-voxel/o_voxel/postprocess.py` (`to_glb`) | `gpu_worker/gpu_worker/export.py` (function `extract_glb_cuda`: call sequence for hole filling, remeshing, simplifying, UV unwrapping and attribute sampling). The nvdiffrast rasterisation was replaced by original code in `gpu_worker/gpu_worker/uvbake.py`. | MIT | Yes, below |
| 2026-12-05 | microsoft/TRELLIS.2, README usage example | `gpu_worker/gpu_worker/runners/trellis2.py` (how to load and call the pipeline). Usage pattern only. | MIT | Yes, below |

### Notice for the TRELLIS.2 material
MIT License. Copyright (c) Microsoft Corporation.
Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions: The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

### Not copied, used at run time on the GPU worker
Model code and weights (TRELLIS.2, BiRefNet, DINOv3) are downloaded by the operator on the GPU machine and are not stored in this repository. Their licences are in `licenses.yaml`. DINOv3 has its own licence text that must be shipped with any redistribution; Loomform does not redistribute it.

## Libraries
Every direct dependency, its licence and source is in `licenses.yaml`. Notices for MIT, BSD and Apache-2.0 libraries ship with their packages. Before a public release, generate a combined notices file from the production lock files.
