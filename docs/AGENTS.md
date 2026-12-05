# Using Loomform from the command line or an AI agent

Both use your personal token and the same API as the web app, so your daily limits, the GPU stop switch and the licence gate apply to them.

## Get a token
Sign in, open **Tokens**, name it, and copy it (it starts with `lf_` and is shown once). It lasts 90 days and you can revoke it. A token cannot create more tokens.

## Command line
```
export LOOMFORM_URL=https://your-loomform
export LOOMFORM_TOKEN=lf_...
python -m loomform.client whoami
python -m loomform.client generate --image crate.png --wait       # or --prompt "a lantern" for text (then approve a concept)
python -m loomform.client approve <job id> 2
python -m loomform.client finish <job id> --option lod0_faces=30000 --wait
python -m loomform.client props <job id> --option height_m=1.2 --option material=wood --wait
python -m loomform.client wind <props job id> 40
python -m loomform.client check <job id>                          # structure, size, passport, commercial clearance
python -m loomform.client download <job id> lod0 out/crate.glb
```

## MCP server (for Kiro and other agents)
Command: `python -m loomform.mcp_server` (stdio). Environment: `LOOMFORM_URL`, `LOOMFORM_TOKEN`, and optionally `LOOMFORM_MCP_DIR` (the only folder it will write to; default `./loomform-out`).

Example client entry:
```json
{"mcpServers": {"loomform": {"command": "python", "args": ["-m", "loomform.mcp_server"],
  "env": {"LOOMFORM_URL": "https://your-loomform", "LOOMFORM_TOKEN": "lf_..."}}}}
```

Tools: `loomform_whoami`, `loomform_suggest_route`, `loomform_generate_mesh`, `loomform_approve_concept`, `loomform_regenerate_concepts`,
`loomform_job_status`, `loomform_wait`, `loomform_finish_model`, `loomform_make_props`, `loomform_wind_test`, `loomform_generate_code`,
`loomform_make_parallax`, `loomform_download`, `loomform_check_asset`.

Things an agent should know:
- Jobs take seconds to minutes. Text jobs stop at `awaiting_approval` until a concept is chosen; download the concept files to look at them first.
- `loomform_check_asset` says whether a result is only a placeholder (`simulated`) and whether every component in its licence passport is cleared for commercial use. Do not call an asset licence-safe without reading that.
- Daily limits apply. Approving a concept spends GPU budget.
