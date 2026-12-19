# SRE-Autopilot

**Autonomous, AI-assisted incident detection, root-cause analysis and remediation for a simulated logistics platform.**

A monitoring loop detects failures in five simulated services. A deterministic orchestrator hands each incident to a Triage Agent and a Mitigation Agent. The agents run on a gateway with an LLM and a rule-based fallback. Every proposed action then passes an independent safety layer before anything runs, and every recovery is verified.

**Live demo:** https://sre-autopilot-frontend-eight.vercel.app/
The demo runs in *cloud simulation mode*: simulated infrastructure, rule-based AI. The backend is on a free tier that sleeps when idle, so the first request can take about 50 seconds. Anyone can register, but new accounts are read-only viewers.


[Dashboard](docs/screenshots/dashboard.png)
[Incident details](docs/screenshots/incident-detail.png)
[AIAgents] (docs/screenshots/ai-agents.png)
[Monitoring] (docs/screenshots/monitoring.png)
[Approvals](docs/screenshots/approvals.png)


---

## Contents

1. [What it does](#what-it-does)
2. [Design principles](#design-principles)
3. [Architecture](#architecture)
4. [Tech stack](#tech-stack)
5. [Safety model](#safety-model)
6. [AI layer](#ai-layer)
7. [Evaluation](#evaluation)
8. [Run it locally (Windows)](#run-it-locally-windows)
9. [Configuration](#configuration)
10. [API overview](#api-overview)
11. [Project structure](#project-structure)
12. [Testing](#testing)
13. [Deployment](#deployment)
14. [Limitations](#limitations)

---

## What it does

1. **Monitors** five simulated logistics services (order, inventory, warehouse, database, shipment): health, CPU, memory, error rate and p95 latency, plus structured logs.
2. **Detects** problems with rule-based thresholds and log signatures. A service must breach on several consecutive samples, and only one incident is open per service.
3. **Investigates** with a Triage Agent that classifies the incident and writes hypotheses that cite evidence by id (`L3`, `M1`).
4. **Plans** with a Mitigation Agent that proposes recovery actions from a fixed catalog.
5. **Validates** every action independently of the model: allowlist, target checks, cooldowns, ordering and risk level.
6. **Asks a human** for disruptive actions, with expiry and a reason field.
7. **Executes** through a separate restricted Docker executor, then **verifies** health with consecutive healthy checks before closing the incident.
8. **Reports** with an RCA document (PDF and Markdown) that keeps *confirmed evidence* apart from *AI hypotheses*.
9. **Updates the UI live** over WebSockets: dashboard, incidents, agent activity, monitoring charts, approvals, reports and settings.

Eight failure scenarios can be injected: database connection timeout, container crash, high CPU, memory exhaustion, API timeout, failed shipment processing, inventory sync failure and repeated exceptions.

## Design principles

- **The model proposes, the backend decides.** Model output is never trusted. Actions take no parameters, so there is nothing to inject.
- **Fail closed.** If the executor is down, nothing runs and nothing is faked. The incident escalates to a human.
- **Degrade gracefully.** If the LLM is slow, invalid or ungrounded, the rule engine takes over. A circuit breaker stops repeated timeouts.
- **Say what is known and what is guessed.** Reports separate evidence from hypotheses and label which engine produced each.
- **No ground-truth leakage.** Agents never see the injected scenario, only logs and metrics.
- **Label the environment.** The UI shows *Simulated infrastructure*, *Fallback AI* and *Executor offline* badges from live endpoints.

## Architecture

```
 Browser (React) <-- REST + WebSocket --> FastAPI backend <--> PostgreSQL
                                             |
        +------------------------------------+---------------------------+
        | Monitor loop (collector + detector)| Orchestrator (state machine)|
        |  samples services, stores metrics, |  evidence -> Triage Agent   |
        |  opens incidents                   |  -> Mitigation Agent        |
        |                                    |  -> safety validation       |
        +----------------+-------------------+------------+--------------+
                         |                                |
              InfrastructureAdapter                 AI gateway
               |- DockerAdapter (local)              |- Ollama client (local LLM)
               |- CloudSimAdapter (in-process)       '- rule-based fallback
                         |
     simulated services (Docker) <-- Prometheus <-- Grafana   (optional profile)
                         ^
      restricted executor (separate process, only Docker access)
```

- **Local mode:** the five services run in Docker. Recovery actions go to the restricted executor, which restarts only containers that carry the `sre-autopilot.managed=true` label.
- **Cloud mode:** the same simulation core runs in-process, with no Docker and no LLM. It is used for the hosted demo.

## Tech stack

| Area | Technology |
|---|---|
| Backend | Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic |
| Database | PostgreSQL 16 (Neon in the cloud) |
| Agents | Microsoft AutoGen (0.7.x API) on top of a custom gateway chat client |
| LLM | Ollama with a quantized local model (`qwen2.5:1.5b-instruct`) |
| Frontend | React 18, Vite, Tailwind CSS 3, Recharts, React Router, Axios, Lucide |
| Real time | WebSocket with first-message authentication |
| Security | JWT, bcrypt, role-based access control, rate-limited login, audit log |
| Infrastructure | Docker, Docker Compose, Prometheus, Grafana (optional profile) |
| Reports | reportlab (PDF), Markdown |
| Hosting | Vercel (frontend), Render (backend), Neon (database) |

## Safety model

| Control | How it works |
|---|---|
| Action catalog | Six actions in code, not in the database. All parameterless. Each has a risk level, a timeout and a cooldown. |
| Independent validation | The backend re-checks every proposed step: known action, managed target, container name derived from the service name, incident not resolved, cooldown, step cap, de-duplication and safe ordering (read-only first). |
| Execution-time re-validation | Each step is validated again against live state just before it runs. |
| Human approval | Restart actions require approval. Approvals expire, can be rejected, and are locked so two people cannot both decide. |
| Restricted executor | A separate service with its own virtualenv. It is the only process that imports the Docker SDK. It re-checks its own allowlist and the container label on every call. Its only Docker operation is `restart`. |
| Verified recovery | After a state-changing action, health is polled. The incident resolves only after consecutive healthy samples. |
| Audit trail | Every state change (logins, role changes, approvals, plans, simulations, report downloads) is written to an audit log. |
| Auth | JWT with required claims and an explicit algorithm list, bcrypt hashing, generic login errors, failed-login limiter. Self-registration creates viewers only. |

## AI layer

- **Evidence bundles.** Every log line gets an id (`L1`, `L2`, ...), and the metrics are `M1`. Hypotheses must cite these ids. A validator drops citations to evidence that does not exist and rejects a report with no real support.
- **Prompt-injection stance.** Logs are untrusted text. The prompts tell the model never to follow instructions found in evidence.
- **Constrained output.** The Ollama client uses schema-constrained JSON, temperature 0, a bounded output length, a hard timeout, one repair retry and single-flight calls (one inference at a time, for an 8 GB machine).
- **Gateway and fallback.** The deterministic rule engine reuses the monitor's log signatures and a fixed playbook. It is used when the LLM is off, unreachable, slow, invalid or ungrounded.
- **Playbook floor.** If the model's plan has no path to the category's escalation step, one is appended and labelled `[playbook floor]`. It still goes through validation and approval.
- **AutoGen.** The Triage and Mitigation agents run as AutoGen `AssistantAgent`s whose model client routes through the gateway, so timeouts, validation and fallback still apply. AutoGen tool calling is deliberately not used, because small quantized models are unreliable at it. `AGENT_ENGINE=direct` bypasses AutoGen.

## Evaluation

The harness runs the real pipeline (monitor, orchestrator, agents, safety layer, runner) against injected faults on a simulated clock, in an isolated database. Ground truth is the injected scenario. Clean runs (no fault) measure false positives.

| Metric | Rule baseline | LLM `qwen2.5:1.5b` (no floor) | LLM + playbook floor |
|---|---|---|---|
| Fault trials | 16 | 8 | 8 |
| Detection rate | 100% | 100% | 100% |
| Root-cause accuracy | 100% | 100% | 87.5% |
| Recovery success | 100% | 50% | 87.5% |
| LLM output actually used | n/a | 100% | 100% |
| Mean MTTD (simulated) | 30 s | 30 s | 30 s |
| Mean MTTR (simulated) | 32 s | 36.5 s | 50 s |
| Mean AI latency (real, CPU) | about 0 ms | about 33 s | about 32 s |
| Mean MTTR incl. AI latency | 32 s | 66 s | 82 s |
| False positives (5 clean runs) | 0 | 0 | 0 |

**How to read this honestly**

- **Closed world.** The simulator and the rule signatures share an author, so 100% for the baseline shows the pipeline works in a controlled setting, not production accuracy.
- **Small samples.** The LLM columns are one trial per scenario (n=8). One miss moves a figure by 12.5 points, so the difference between 87.5% and 100% is within noise.
- **What the LLM runs show.** The 1.5B model triaged well, but its plans often had no recovery path, so recovery fell to 50%. The safety layer never took an unsafe action. It escalated. The playbook floor then raised recovery to 87.5%.
- **Cost.** The model adds about 32 s per incident on CPU, which roughly doubles MTTR.
- **Harness approval.** Disruptive steps were auto-approved by the harness. In the product a person approves them.
- MTTD and MTTR are simulated seconds. AI latency is real wall-clock time.

Reproduce:

```powershell
cd backend
docker exec sre-postgres psql -U sre -d postgres -c "CREATE DATABASE sre_autopilot_eval"
python scripts/run_evaluation.py --modes baseline --repeats 2
python scripts/run_evaluation.py --modes llm --repeats 1 --model qwen2.5:1.5b-instruct --timeout 180
```

Results are written to `backend/evaluation_results/` as JSON and Markdown.

## Run it locally (Windows)

**Requirements:** Python 3.11, Node 20 or newer, Docker Desktop, Git. Optional: Ollama.
The project was built for a machine with **8 GB RAM**. The core stack needs roughly 1 GB, Ollama with the 1.5B model about 1.2 GB more, and Grafana plus Prometheus about 500 MB.

```powershell
git clone https://github.com/Yashmihani/sre-autopilot.git
cd sre-autopilot
Copy-Item .env.example .env        # then change every "change-me" value
```

> Note: if you have a Windows PostgreSQL service on port 5432, the compose file maps the container to **5433**. `DATABASE_URL` in `.env.example` already uses 5433.

**1. Database and simulated services**

```powershell
cd infrastructure
docker compose --env-file ..\.env up -d
docker compose --env-file ..\.env ps        # wait until all show (healthy)
```

**2. Backend setup (first time only)**

```powershell
cd ..\backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
alembic upgrade head
```

**3. Executor (own window)**

```powershell
cd ..\executor
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cd ..
executor\.venv\Scripts\python -m uvicorn executor.main:app --host 127.0.0.1 --port 8100
```

**4. Backend API (own window, from the `backend` folder)**

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --port 8000
```

**5. Frontend (own window)**

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 and sign in with `ADMIN_EMAIL` and `ADMIN_PASSWORD` from your `.env`.

**Optional**

```powershell
# Prometheus + Grafana (Grafana on http://localhost:3000, user "admin")
cd infrastructure
docker compose --env-file ..\.env --profile observability up -d

# Local LLM: set LLM_PROVIDER=ollama in .env, then
ollama pull qwen2.5:1.5b-instruct
```

Start the backend only after the services are healthy. Otherwise the monitor may open spurious crash incidents.

**Try it:** on the dashboard, use *Quick simulation* to inject "Database connection timeouts". An incident appears in about 30 seconds and resolves on its own. Inject "Sustained high CPU" and it waits on the **Approvals** page for you.

## Configuration

All settings come from environment variables (root `.env`). Nothing secret is returned by the settings API.

| Variable | Purpose | Default |
|---|---|---|
| `APP_ENV` | `development`, `production`, `test` (production refuses placeholder secrets) | `development` |
| `DATABASE_URL` | PostgreSQL URL (Neon URLs are normalised for asyncpg) | local Postgres on 5433 |
| `JWT_SECRET`, `JWT_EXPIRE_MINUTES` | Token signing secret (32+ chars in production) and lifetime | 60 min |
| `ADMIN_EMAIL`, `ADMIN_USERNAME`, `ADMIN_PASSWORD` | First admin, created at startup | placeholders |
| `CORS_ORIGINS` | Comma-separated allowed origins (also used for the WebSocket origin check) | `http://localhost:5173` |
| `INFRA_MODE` | `docker` (local) or `cloud_sim` (in-process) | `docker` |
| `EXECUTOR_URL`, `EXECUTOR_SHARED_SECRET` | Restricted executor endpoint and shared secret | localhost:8100 |
| `SIM_CONTROL_TOKEN`, `SIM_HOST`, `SIM_BASE_PORT` | Control token and ports of the simulated services | 9101 and up |
| `LLM_PROVIDER` | `ollama` or `fallback` | `ollama` in `.env.example`, `fallback` in cloud |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | Local model endpoint and name | `qwen2.5:1.5b-instruct` |
| `LLM_TIMEOUT_SECONDS`, `LLM_NUM_CTX` | Model call budget and context window | 60 s, 4096 |
| `AGENT_ENGINE` | `autogen` or `direct` | `autogen` |
| `MONITOR_ENABLED`, `MONITOR_INTERVAL_SECONDS` | Monitoring loop | on, 10 s |
| `DETECTION_*` | CPU, memory, error-rate, p95 thresholds and consecutive samples | 85, 90, 0.2, 1500 ms, 3 |
| `INCIDENT_COOLDOWN_SECONDS` | Gap before an incident can reopen on the same service | 60 |
| `APPROVAL_TTL_MINUTES`, `ACTION_TIMEOUT_SECONDS` | Approval expiry, action timeout | 30 min, 30 s |
| `GRAFANA_ADMIN_PASSWORD` | Grafana admin password (optional profile) | placeholder |
| `VITE_API_URL`, `VITE_WS_URL` | Frontend API and WebSocket endpoints | localhost:8000 |

## API overview

Interactive docs are at `/docs` on the backend. Errors use one envelope: `{"error": {"code", "message", "details"}}`.

| Area | Endpoints |
|---|---|
| Auth | `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me` |
| Dashboard | `GET /api/dashboard/overview`, `GET /api/dashboard/metrics` |
| Incidents | `GET/POST /api/incidents`, `GET/PATCH /api/incidents/{id}`, `/logs`, `/timeline`, `/executions` |
| AI | `POST /api/ai/investigate/{id}`, `GET /api/ai/agents`, `/activity`, `/models/status` |
| Remediation | `POST /api/remediation/plan/{id}`, `GET /api/remediation/approvals`, `POST .../approve/{id}`, `.../reject/{id}`, `GET .../executions`, `.../plans/{id}` |
| Monitoring | `GET /api/services`, `/api/services/{id}/health`, `/api/services/{id}/metrics`, `/api/monitoring/metrics` |
| Simulation | `GET /api/simulation/scenarios`, `POST /api/simulation/trigger`, `POST /api/simulation/clear/{service}` |
| Reports | `GET /api/reports`, `/api/reports/{id}`, `/api/reports/{id}/download?format=pdf|md` |
| Admin | `GET /api/admin/users`, role and active changes, `GET /api/audit`, `GET /api/settings` |
| Live | `WS /ws`: send `{"type":"auth","token":"<jwt>"}` as the first message |

Roles: `viewer` (read-only), `operator` (simulate, investigate, approve), `admin` (everything, including users and settings).

## Project structure

```
SRE-Autopilot/
|- backend/          FastAPI app, agents, safety layer, RCA, evaluation, Alembic, tests
|  `- app/{api,agents,ai,core,database,infra,monitoring,rca,safety,schemas,simulation,evaluation}
|- executor/         restricted Docker executor (separate service and virtualenv)
|- simulated-services/  one Docker image, behaviour chosen by SERVICE_NAME
|- frontend/         React + Vite application
|- infrastructure/   docker-compose.yml, Prometheus and Grafana provisioning
|- render.yaml       Render blueprint (cloud simulation mode)
`- .env.example
```

## Testing

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
docker exec sre-postgres psql -U sre -d postgres -c "CREATE DATABASE sre_autopilot_test"   # once
pytest -q                          # about 280 tests, using an isolated test database

cd ..\executor
.\.venv\Scripts\Activate.ps1
pytest -q                          # restricted executor tests
```

The suite covers authentication and RBAC, the API, WebSocket auth, the simulator, the detector, the collector and its guards, agents and orchestrator, the safety validator and runner, approvals and expiry, the playbook floor, RCA and PDF generation, the evaluation framework, and an allowlist-consistency check between backend and executor.

## Deployment

| Part | Service | Notes |
|---|---|---|
| Frontend | Vercel | Root directory `frontend`. Set `VITE_API_URL` and `VITE_WS_URL` (`wss://...`). `vercel.json` rewrites deep links. |
| Backend | Render (free) | `render.yaml`: `INFRA_MODE=cloud_sim`, `LLM_PROVIDER=fallback`, `AGENT_ENGINE=direct`. Runs `alembic upgrade head` at start. |
| Database | Neon | Use the **direct** (non-pooler) connection string. |

Set `CORS_ORIGINS` on Render to the exact Vercel URL (no trailing slash). In production the backend refuses to start with placeholder secrets.

## Limitations

- **The demo is simulated.** The hosted version uses in-process simulation and the rule-based engine. It shows the workflow, not real infrastructure.
- **Free tier behaviour.** The backend sleeps when idle, and injected faults reset on every restart. Incidents and reports persist in the database.
- **Evaluation scope.** A closed simulation, small samples, and harness-approved disruptive steps (see [Evaluation](#evaluation)).
- **Local LLM cost.** A 1.5B model on CPU adds about 30 s per incident. Larger models did not fit the 8 GB target.
- **Rule-based detection.** Detection uses thresholds and known log signatures, so novel failure types are not detected by design.
- **Not production-ready.** There is a single backend instance, an in-memory login limiter and WebSocket hub, and no multi-tenancy. Settings other than the auto-investigate switch are not editable at runtime.
- **No metrics endpoint on the backend yet.** Prometheus scrapes only the simulated services.
