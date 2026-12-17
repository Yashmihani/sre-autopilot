# SRE-Autopilot

**Autonomous AI-powered incident detection, root cause analysis and remediation platform.**

SRE-Autopilot monitors a simulated logistics system, detects failures, investigates them with cooperating AI agents, proposes recovery actions, checks every action with an independent safety layer, asks a human to approve risky steps, executes them, verifies recovery and writes a root cause analysis (RCA) report.

- **Live demo:** https://sre-autopilot-frontend-eight.vercel.app
- **API:** https://sre-autopilot.onrender.com/docs
- The backend runs on a free tier and sleeps when idle, so the first request can take about a minute.

<!-- TODO: add 2-3 screenshots or a short GIF here, e.g. docs/screenshots/dashboard.png -->

## What it does

1. **Detects** problems from service metrics and logs using deterministic rules (CPU, memory, error rate, latency, consecutive failed health checks).
2. **Investigates** each incident with a Triage Agent that reads logs, health and metrics and cites its evidence.
3. **Plans** recovery with a Mitigation Agent that can only choose from a fixed catalogue of actions.
4. **Validates** every proposed action in a safety layer that does not trust model output.
5. **Asks for approval** on disruptive actions. Approvals expire and can be approved or rejected in the UI.
6. **Executes and verifies** the action, then confirms the service is healthy again.
7. **Reports**: each incident gets an RCA report that separates confirmed evidence from AI hypotheses.

## Architecture

```mermaid
flowchart LR
    UI[React app<br/>Vercel] -- REST + WebSocket --> API[FastAPI backend<br/>Render]
    API --> DB[(PostgreSQL)]
    API --> MON[Monitor and detector]
    MON --> ORC[Orchestrator]
    ORC --> TRI[Triage Agent]
    ORC --> MIT[Mitigation Agent]
    TRI & MIT --> LLM[Ollama model<br/>or rule-based fallback]
    ORC --> SAF[Safety layer<br/>allowlist, approvals, audit]
    SAF --> INFRA{Infrastructure adapter}
    INFRA -- docker mode --> EXE[Executor] --> SIM[Simulated services]
    INFRA -- cloud_sim mode --> CSIM[In-process simulator]
```

**Two modes**

| | Local (`INFRA_MODE=docker`) | Cloud (`INFRA_MODE=cloud_sim`) |
| --- | --- | --- |
| Services | Simulated service containers | In-process simulator |
| Actions | Restricted executor on labelled containers | Simulated |
| AI | Ollama model, with fallback | Rule-based fallback |

The cloud demo does not run a live language model. Model inference is demonstrated locally.

## Safety design

- The model never writes commands. It picks an action key from a fixed catalogue, and the backend validates the parameters.
- Docker access is limited to containers carrying the label `sre-autopilot.managed=true`, and only through a separate executor service with its own secret.
- Disruptive actions need human approval. Approvals expire (`APPROVAL_TTL_MINUTES`).
- Every action has a timeout, and recovery is verified by code, not by the model.
- Actions and decisions are written to an audit log.
- The AI engine can be unavailable without breaking the platform. A circuit breaker switches to rule-based analysis, and the UI labels which engine produced each result.

## Tech stack

| Area | Technology |
| --- | --- |
| Frontend | React, Vite, Tailwind CSS, Recharts, React Router, Axios, WebSockets |
| Backend | Python 3.11, FastAPI, Pydantic, SQLAlchemy (async), Alembic |
| AI | Microsoft AutoGen, Ollama with a small quantized model, structured JSON output |
| Data | PostgreSQL |
| Security | JWT, Argon2 password hashing, role-based access, audit log |
| Ops | Docker, Docker Compose, Vercel, Render |

## Getting started (local)

Requirements: Python 3.11, Node.js 22+, PostgreSQL (or Docker), and optionally [Ollama](https://ollama.com).

```powershell
# 1. Configure
Copy-Item .env.example .env        # then edit the secrets

# 2. Backend
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000

# 3. Frontend (new terminal)
cd frontend
npm install
npm run dev                         # http://localhost:5173
```

The API documentation is at http://localhost:8000/docs.

**Optional local AI:** install Ollama, run `ollama pull <model>`, then set `LLM_PROVIDER=ollama` and `OLLAMA_MODEL=<model>` in `.env`. With `LLM_PROVIDER=fallback` the platform uses rule-based analysis only.

<!-- TODO: confirm and add the exact Docker Compose command for the simulated services and executor. -->

## Configuration

Settings are read from environment variables (see `.env.example`). The main ones:

| Variable | Purpose |
| --- | --- |
| `APP_ENV` | `development`, `production` or `test`. Production refuses placeholder secrets. |
| `DATABASE_URL` | PostgreSQL connection string. |
| `JWT_SECRET` | Token signing key, at least 32 random characters in production. |
| `ADMIN_EMAIL`, `ADMIN_USERNAME`, `ADMIN_PASSWORD` | First admin account created at startup. |
| `CORS_ORIGINS` | Comma-separated frontend origins, without trailing slashes. |
| `INFRA_MODE` | `docker` or `cloud_sim`. |
| `LLM_PROVIDER`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | AI engine settings. |
| `AGENT_ENGINE` | `autogen` or `direct`. |
| `MONITOR_ENABLED`, `MONITOR_INTERVAL_SECONDS` | Monitoring loop. |
| `EXECUTOR_URL`, `EXECUTOR_SHARED_SECRET` | Executor access (docker mode). |
| `APPROVAL_TTL_MINUTES` | How long an approval request stays valid. |

Frontend variables (set in Vercel, public by design, never put secrets here):

| Variable | Example |
| --- | --- |
| `VITE_API_URL` | `https://your-backend.onrender.com` |
| `VITE_WS_URL` | `wss://your-backend.onrender.com/ws` |

## Deployment

- **Frontend:** Vercel, root directory `frontend`, build command `npm run build`, output `dist`. Set `VITE_API_URL` and `VITE_WS_URL`, then redeploy, because Vite reads them at build time.
- **Backend:** Render web service with the environment variables above and `INFRA_MODE=cloud_sim`. Set `CORS_ORIGINS` to the stable Vercel domain.
- **Database:** a hosted PostgreSQL such as Neon. Free tiers differ, so check the current limits.

## Testing and evaluation

```powershell
cd backend
pytest
```

<!-- TODO: add results ONLY from real runs of the evaluation framework. Do not estimate. -->

| Metric | Result | Notes |
| --- | --- | --- |
| Detection accuracy | _run evaluation_ | simulated scenarios |
| False positive rate | _run evaluation_ | includes healthy periods |
| Root cause accuracy | _run evaluation_ | rule-based vs model |
| Recovery success rate | _run evaluation_ | |
| MTTD / MTTR | _run evaluation_ | |

Results come from simulated incidents, so they show how the system behaves on these scenarios, not on production traffic.

## Limitations

- Incidents are generated by a simulator. No real infrastructure is monitored.
- A small local model can make mistakes. That is why the safety layer validates everything and a human approves risky actions.
- The cloud demo uses rule-based analysis and sleeps when idle.

## Project structure

```
backend/app/     api, agents, ai, infra, monitoring, safety, rca, database
frontend/src/    components, pages, hooks, services, context
infrastructure/  Docker Compose, Prometheus, Grafana
tests/
```

<!-- TODO: adjust to match the repository. -->

## License

<!-- TODO: choose a license (for example MIT) and add a LICENSE file. -->