# Phases 2 to 6. Requirements

"Done when" targets come from the build plan. Status says what has actually been shown.

| Phase | Done when | Status |
| --- | --- | --- |
| 2 Text to 3D | A sentence becomes an approved image, then a GLB | Shown with the CPU fake backends end to end (API and browser). The real concept model (Qwen-Image) and TRELLIS.2 have never run. |
| 3 Finishing | A prop is under 40k faces and 5 MB | Shown with real Blender on a CPU-made test model. Not shown on real TRELLIS.2 output. |
| 4 Code route | A crate and a lamp pass side-by-side review | Both pass the server checker and build in the browser sandbox code path (tests, and the crate in a real browser frame). The side-by-side review is a human checklist in the UI; nobody has done one on a real photo. |
| 5 Motion | A seamless loop exports to MP4 | Shown: valid H.264 MP4, loop seam ratio about 1.0. Depth from a real photo has not been judged by eye. |
| 6 Game extras | A prop breaks apart in a wind test; an agent can request an asset | Shown: real Blender fracture, wind test, rig; MCP server answered by an in-memory client. Not shown in a game engine or with a real agent. |

## Requirements

### Text to 3D
1. Text for an image-only model shall first make four concept pictures and then wait for the user's choice before any 3D step is paid for.
2. The user may ask for four new pictures up to twice, may cancel at no further cost, and a job nobody approves within 72 hours shall be cancelled and its pictures deleted.
3. At most five jobs per user may wait for approval. Approval shall check the remaining GPU budget and be refused if it does not fit.
4. The passport shall name the picture that was approved and list the components of both steps.

### Finishing
5. The system shall clean the mesh, make LOD0, LOD1 and LOD2, and report whether LOD0 is under 40,000 faces and under the size limit (5 MB by default), shrinking the texture to try to fit.
6. The system shall find the camera of the source picture by matching silhouettes (and colours, to tell front from back), paint the picture's pixels onto the surfaces that camera could see, and leave the rest as the model guessed it.
7. The system shall produce a confidence map (seen versus guessed) and a seen fraction, and say when a back view is needed.
8. The system shall produce collision shapes (hull, box or several hulls) as JSON and as a GLB with Unreal-style names.
9. Unmatchable cameras shall never be faked: projection is skipped and the report says why.

### Code route
10. From a picture, a sentence or both, the system shall write a single `build(THREE)` function in passes, check the code after every pass, and keep the passes in the report.
11. The server shall only read generated code. It shall refuse anything outside a small allow-list, including network, global names, string-built property access, unbounded loops and over-deep nesting.
12. The browser shall run the code only inside a sandboxed frame with no origin and no network, and stop it if it takes too long.
13. Users may edit the code, see it again, and save it as a revision only if the checker accepts it. An edit resets the review.
14. A picture's route (mesh or code) shall be suggested from simple image statistics, never forced.

### Motion
15. The system shall make a looping depth-parallax MP4 from a picture, or from the picture behind a finished 3D job, with a closed camera path and no visible jump at the loop point.
16. Depth shall come from the 3D model when there is one, else from a depth model, else a silhouette dome.

### Breakable props, rig, agents
17. The system shall split a closed solid into pieces, give each a mass from its volume, material and real height, and list the break points (cut area and strength), ground joints for rooted or bolted props, and a convex collider per piece.
18. A wind test shall tell the speed at which the prop first breaks, which pieces go first and when, and where they land.
19. A rig option shall add a bending chain with a looping sway animation and say that it needs review.
20. A personal access token shall let the command line and an MCP server do everything the web app does, under the same limits, and shall not be able to make more tokens.
21. The MCP server shall let an agent generate, approve, finish, split, wind-test, make code and video, download inside one folder, and check an asset (structure, size, passport, commercial clearance, simulated or not).

## Out of scope
Gaussian splats and multi-object scenes. Auto-rigging of characters. Moderation of prompts and images.
