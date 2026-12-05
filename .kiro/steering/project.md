---
inclusion: always
---
# Loomform rules
- New product with its own architecture and UI. Not a fork or a merge of other repos.
- Reference code may be reused only from Apache-2.0 or MIT sources. Keep notices and list each reuse in THIRD_PARTY.md.
- Never copy code or weights from Hunyuan3D-1 (non-commercial) or DepthFlow (AGPL-3.0). Do not open their source.
- Before adding any model or library, record its code and weight licence, including region limits, in licenses.yaml. Unknown licence = leave it out and tell the user.
- Every model sits behind a Backend interface: check(), estimate(), run(), provenance(). Keep all models swappable. Prefer Pixal3D as the first mesh backend after checking its licence.
- Never download model weights without asking the user, showing size and licence.
- Do not create paid resources or deploy without the user's approval.
- This is a hosted web app. Invite-only sign-in until the user says otherwise.
- Limit jobs and GPU spend per user, with a global stop switch.
- Validate upload type and size. Users see only their own assets.
- Keep secrets server-side, never in the repo or browser.
- Never run generated Three.js code on the server; preview it in a sandboxed iframe.
- Tests must run without a GPU using a fake backend.
- One task at a time. Run tests before marking it done. Report what was not tested.
- Every pull request states: what works, what is only simulated, what was not tested, and what the user must do (accounts, keys, costs, approvals) in plain step-by-step language.
- Record non-obvious choices in DECISIONS.md.
