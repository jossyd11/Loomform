# Deploying Loomform

Nothing in this repo deploys itself, and nothing here creates a paid resource. Every step below is for you to run when you decide to.

## 1. Run it on your own computer (free)
1. Install Python 3.11+ and Node 22+.
2. In a terminal, from the repo folder:
   ```
   python3 -m venv .venv && . .venv/bin/activate
   pip install -e "backend[dev]"
   cd backend
   LOOMFORM_ADMIN_PASSWORD='choose-a-long-password' python -m loomform.cli create-admin you@example.com
   LOOMFORM_EMBEDDED_WORKER=true uvicorn loomform.main:app_factory --factory --port 8000
   ```
3. In a second terminal: `cd frontend && npm ci && npm run dev`, then open http://localhost:5173.
4. Sign in as the admin, open **Admin**, create an invite, and send the code to a friend.

## 2. Run it on one server with Docker (about $5 to $25 a month)
1. Rent a small Linux server (see the table). Install Docker.
2. Copy this repo to it. Copy `.env.example` to `.env` and set `POSTGRES_PASSWORD` to a long random string.
3. `docker compose up -d --build`. A one-off `migrate` container creates or updates the database tables first; the API and worker wait for it.
4. Create your admin: `docker compose exec -e LOOMFORM_ADMIN_PASSWORD='long-password' api python -m loomform.cli create-admin you@example.com`.
5. Put HTTPS in front of the web container (it listens on 8080). Use Caddy, Cloudflare, or the host's load balancer. The API refuses to start in production without secure cookies, so sign-in cannot work over plain HTTP.
6. Run `python scripts/smoke.py --url https://your-domain --email you@example.com` with `LOOMFORM_SMOKE_PASSWORD` set, to check it works.

The compose file, Dockerfiles and S3 storage code were **not built or run** while writing this, because the sandbox had no working container runtime. Expect to fix small things on the first run.

## 3. Hosting cost comparison
Prices come from public pages and third-party summaries found on 2026-12-05. They change often, and reports on Hetzner describe large 2026 increases. Check the provider's own page on the day you buy. The text below is summarised from the linked sources.

### Web, API, worker and database
| Option | What you get | Approx. monthly cost | Trade-off |
| --- | --- | --- | --- |
| One small VPS (for example [Hetzner](https://costgoat.com/pricing/hetzner)) running `docker-compose.yml` | Everything on one box | Entry plans about €5 to €7. A mid plan was reported at about €19.49 to €20 ([source](https://www.bitdoze.com/hetzner-cloud-cost-optimized-plans/)). | Cheapest. You handle updates, backups and restarts. |
| Render-style PaaS | Git deploys, fixed price per instance | About $7 for a small instance and about $25 for 1 CPU / 2 GB ([source](https://dev.to/pavel-hostim/render-vs-railway-vs-flyio-pricing-compared-2026-2e5p)). You need an API, a worker and a database, so about 3 services. Database price not checked. | Less upkeep. Several fixed bills add up. |
| [Fly.io](https://fly.io/docs/about/pricing) | Pay for what runs, apps near users | Smallest always-on app about $2.19 per 30 days. Two versions of its page give about $9 and about $44 for "small app plus managed Postgres", so confirm. | Flexible. Pricing is by parts and harder to predict. |

**Recommendation for a private beta:** one small VPS. Move to a PaaS when you no longer want to maintain a server.

### Object storage (GLB files, images, passports)
[Cloudflare R2](https://developer.cloudflare.com/r2/pricing) charges about $0.015 per GB per month, nothing for downloads, $4.50 per million writes and $0.36 per million reads ([summary](https://www.bucketmate.app/fr/blogs/cloudflare-r2-pricing-2026)). 50 GB is under $1 a month. It works through the S3 code already in this repo. AWS S3 charges about $0.09 per GB for downloads ([source](https://upstash.com/kb/cloudflare-r2-pricing-in-2026-storage-operations-and-real-monthly-bills)), which matters once users download many GLBs.

### GPU workers (used from Phase 1)
TRELLIS.2 asks for 24 GB or more of GPU memory, and Pixal3D builds on it (it also has a low-memory mode). Plan for a 24 GB card.

| Option | Reported price | Notes |
| --- | --- | --- |
| [RunPod serverless](https://docs.runpod.io/serverless/endpoints/endpoint-configurations), 24 GB class (L4, A5000, 3090) | $0.00019 per second, about $0.68 an hour | Scales to zero. Bills the cold start and the idle window after each job ([source](https://www.runpod.io/blog/failed-requests-real-charges-how-runpod-serverless-billing-works-when-workers-fail)). |
| [RunPod pods](https://www.hackceleration.com/labs/runpod-pricing), RTX 4090 | $0.34 an hour (community) or $0.89 (secure) | Running 24/7 would be about $250 to $650 a month. Start one by hand only when needed. |
| [Modal](https://modal.com/pricing) | Per second. About $0.59 an hour (T4), $2.50 (A100 80 GB), $3.95 (H100) as of mid-2026 ([source](https://gpuhosted.com/fr/modal-pricing-guide/)). The Starter plan includes $30 of credit a month ([source](https://www.cloudspress.com/how-much-does-modal-cost-for-gpu-inference-and-training/)). | Python-first, easy to script. |

**Recommendation:** per-second serverless GPU, with the global stop switch as a backstop. Never leave a pod running.

### What a month could cost (arithmetic, not a quote)
The default per-user cap is 600 GPU seconds a day. At the RunPod 24 GB serverless rate that is at most 600 × $0.00019 = $0.114 a day, about $3.40 a month for a user who hits the cap every day. Ten such users cost about $34. Add a VPS ($5 to $20) and storage (under $1), and the ceiling for 10 users is roughly **$40 to $55 a month**, under the $100 assumed in `DECISIONS.md`. Real use will be lower. GPU time per job is unknown until Phase 1 measures it.

## Netlify for the web app (the plan)
**Netlify can host the web app. It cannot run the rest.** Loomform's API, job queue, database, workers, Blender and FFmpeg need a server that stays on; Netlify hosts static files and short functions. So the setup is two parts, and you need both for the whole experience:

| Part | Where | Cost |
| --- | --- | --- |
| Web app (`frontend/`) | Netlify | Free tier is enough to start (check Netlify's current limits) |
| API, worker, database, files | One small server (section 2 above), or a Render/Fly app | About $5 to $25 a month, see the table above |
| GPU workers | Later, per section 3 | Pay per second |

How the two connect: Netlify forwards everything under `/api` to your API (a proxy rewrite). The browser only ever talks to your Netlify address, so sign-in cookies stay first-party and no CORS setup is needed. `netlify.toml` and `scripts/netlify_redirects.mjs` already do this and also set the page and code-preview security headers.

Steps (nothing here has been done for you: no Netlify account was touched and nothing was deployed):
1. **Put the API somewhere first.** Follow section 2 on a small server with HTTPS (say `https://api.example.com`). In its `.env` also set `LOOMFORM_COOKIE_SECURE=true` and, so the login throttle sees real visitors and not Netlify's address, `LOOMFORM_CLIENT_IP_HEADER=x-nf-client-connection-ip` (I believe that is the header name Netlify adds; check Netlify's docs, and only set it if people cannot reach the API except through Netlify). Run `docker compose up -d` without the `web` service if you do not want nginx (`docker compose up -d db migrate api worker`).
2. Make your admin: `docker compose exec -e LOOMFORM_ADMIN_PASSWORD='long-password' api python -m loomform.cli create-admin you@example.com`.
3. In Netlify choose **Add new site > Import from Git**, pick this repository and the branch you merged. It reads `netlify.toml`, so leave build settings alone.
4. In **Site configuration > Environment variables** add `LOOMFORM_API_ORIGIN` = `https://api.example.com` (https, no path). The build stops with a clear message if it is missing or not https.
5. Deploy. Open the Netlify address, sign in, and make a model.

Things to know:
- Netlify gives proxied requests 26 seconds to answer ([docs](https://docs.netlify.com/manage/routing/redirects/rewrites-proxies/)). Every Loomform call is short (jobs run in the background and the page polls), so this should not bite. I did not find a documented size limit for uploads and downloads through the proxy, and have not tested it: try a 10 MB picture and a large GLB after the first deploy.
- The API is still reachable directly at its own address. That is fine (it has its own sign-in and limits), but do not treat the Netlify address as a firewall.
- The 3D viewer, the code-preview frame and the live parallax preview need WebGL in the visitor's browser. They have never been seen drawing in my tests (the test browser had none): check them first.
- The first real check of this setup is yours. I could not run Netlify here.

### Turning on finishing, breakable props and video (CPU only)
These steps run on the API server's CPU, not on a GPU.
1. Build the backend image with the tools: set `WITH_TOOLS=1` in `.env`, then `docker compose build`. That adds FFmpeg and Blender (as the `bpy` Python module, 4.2 LTS, about 300 MB). Both are GPL programs; see `licenses.yaml` before you give that image to anyone.
2. Set `LOOMFORM_BLENDER_CMD=python` in `.env`, then `docker compose up -d`.
3. A finishing or props job takes seconds to a minute and uses one CPU core. Give the server at least 2 cores and 4 GB of memory, and expect video to need about 1 core for a minute per clip.
4. The Dockerfile has not been built here. Expect to fix small things.

### Adding the GPU worker (Phase 1)
Follow `gpu_worker/README.md`. In short: rent a 24 GB GPU machine, run the worker image there, download the weights (it shows size and licences and waits for your approval, about 16.6 GB), then set `LOOMFORM_GPU_WORKER_URL`, `LOOMFORM_GPU_WORKER_TOKEN` and `LOOMFORM_ENABLED_BACKENDS=fake,trellis2` in `.env` and run `docker compose up -d`. Then run `scripts/acceptance_phase1.py` with five real pictures. The worker image has never been built, and the real runner has never run.

### Adding the concept model (text to 3D) and the depth model
- Concept pictures use Qwen-Image (Apache-2.0, 57.7 GB). Its transformer alone is about 41 GB in bf16, so plan for a **48 GB GPU** or accept slow CPU offload. I have not measured it and did not price 48 GB cards: check your provider. Run it as a second worker (`GPU_WORKER_RUNNER=qwen-image`) and set `LOOMFORM_CONCEPT_WORKER_URL`, `LOOMFORM_CONCEPT_WORKER_TOKEN` and `LOOMFORM_ENABLED_CONCEPT_BACKENDS=fake,qwen-image`, `LOOMFORM_DEFAULT_CONCEPT_BACKEND=qwen-image`. `python -m gpu_worker.weights --group qwen-image` shows the plan first.
- The depth model (Depth Anything V2 Small, about 99 MB) runs on a small GPU or even on CPU: `GPU_WORKER_RUNNER=depth-anything-v2-small`, group `depth`. Only needed for parallax videos made from a picture with no 3D model.
- A worker can serve several tasks (`GPU_WORKER_RUNNER=trellis2,depth-anything-v2-small`), but one GPU rarely holds the 3D and concept models together.

### Using it from the command line or an AI agent
1. In the web app open **Tokens**, create one, and copy it (it is shown once).
2. `export LOOMFORM_URL=https://your-site LOOMFORM_TOKEN=lf_...`
3. `python -m loomform.client generate --image photo.png --wait` and `python -m loomform.client check <job id>`.
4. For an agent that speaks MCP, run `python -m loomform.mcp_server` as its command (stdio). Files it saves go only into `LOOMFORM_MCP_DIR` (default `./loomform-out`). See `docs/AGENTS.md`.

### Checking the web app in a real browser
`python scripts/e2e_browser.py --firefox PATH --geckodriver PATH --blender CMD --ffmpeg PATH` starts a throwaway server with fake backends and drives the app through sign-in, models, concepts, code, finishing, props, video and tokens. It needs `pip install selenium`.

## 4. Things you must do (accounts, keys, approvals)
| When | Step |
| --- | --- |
| Before going live | Choose a host, a domain name and an HTTPS method. Approve the monthly cost. |
| Before going live | Choose a project licence and add a `LICENSE` file. |
| For object storage | Create a Cloudflare R2 (or S3) bucket and an API token limited to that bucket. Put the keys in `.env`, never in git. |
| For GPUs | Request access to the DINOv3 model on Hugging Face and create a read token. Create a GPU provider account, add a small prepaid balance, set the provider's spend limit, and approve each model download (size and licence are shown first). |
| Before opening sign-up | Add prompt and image moderation (not built), and read the DINOv3, Qwen-Image and Blender licence pages yourself. |
| Regularly | Back up Postgres. Change the database password if it leaks. |
