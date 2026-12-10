# Incident Atlas

Incident Atlas is a historical incident and runbook assistant for operations teams. Given a sandbox symptom such as an HTTP 504 at checkout, it retrieves comparable tickets, logs, postmortems and runbooks, then proposes cited, read-only investigation steps. Confirm or rule out a cause to update the hypothesis tree. The Markdown or JSON handoff records the evidence, operator observations and owning team.

![Incident Atlas showing checkout-api dependencies, incident details and ranked historical cases](docs/workspace.png)

## Run with Docker

```sh
docker run --rm -p 127.0.0.1:8010:8010 ghcr.io/angrycat67/incident-rag-assistant:latest
```

Open [Incident Atlas](http://127.0.0.1:8010). Choose a sandbox scenario and select **Run investigation**. The image includes the web interface, API, synthetic corpus and demo retrieval engine. Session history lasts for the running process. Export a report before stopping the container with Ctrl+C.

To build the same image from the repository, run `docker build -t incident-atlas:demo .` and use `incident-atlas:demo` as the image name. For live Qdrant retrieval and Qwen inference, follow **Run hybrid retrieval and Qwen** below.

## Quickstart

Use Python 3.12, uv, and Node.js 20.19+ or 22.12+ with npm. The demo runs locally with the bundled synthetic corpus. Live retrieval additionally uses Docker Compose and Ollama.

```sh
git clone https://github.com/angrycat67/incident-rag-assistant.git
cd incident-rag-assistant
uv venv backend/.venv --python 3.12
uv pip install --python backend/.venv -r backend/requirements-demo.txt
npm --prefix frontend ci
npm --prefix frontend run build
cd backend
```

Start the API from `backend` using the command for your shell.

```powershell
# Windows PowerShell
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

```sh
# macOS or Linux
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

Open [the investigation workspace](http://127.0.0.1:8010). The default **demo** uses the bundled corpus, local lexical matching and deterministic hypothesis generation. It opens a sample checkout investigation. The **live** engine uses Qdrant hybrid retrieval, FastEmbed models and local Qwen inference. The interface identifies the active engine.

For frontend development, run `npm run dev` in `frontend` while the API runs on 8010. Vite proxies `/api` to that port. Set `API_TARGET=http://127.0.0.1:8011` to develop against the live API. The API serves the compiled UI directly when `frontend/dist` exists at startup.

## Run hybrid retrieval and Qwen

Complete the quickstart build, start Docker and Ollama, then open another terminal at the repository root. Initial ingestion and the first live query download the embedding and reranking models. The default Qwen 2.5 1.5B model runs on CPU.

```sh
docker compose up -d
ollama pull qwen2.5:1.5b
cd backend
uv pip install --python .venv -r requirements.txt
```

```powershell
# Windows PowerShell
.\.venv\Scripts\python scripts/ingest.py
$env:RAG_MODE = "live"
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8011
```

```sh
# macOS or Linux
.venv/bin/python scripts/ingest.py
RAG_MODE=live .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8011
```

Open [the live workspace](http://127.0.0.1:8011) or [the Qdrant dashboard](http://localhost:6333/dashboard). The live API also accepts `POST /api/ingest` to rebuild the index from the configured corpus. `QDRANT_URL`, `QDRANT_COLLECTION`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `RECENCY_HALF_LIFE_DAYS` and `FALLBACK_THRESHOLD` override the defaults in `backend/app/config.py`.

## Demonstrate an incident in live mode

Open [Incident details in the live workspace](http://127.0.0.1:8011/#incident-details) and check that the header says **Live mode**. Pick **Load an incident scenario**, review the editable symptoms and logs, then select **Run investigation**. All three start at checkout, where the user sees the failure. Qdrant retrieves the evidence and Qwen generates hypotheses from that evidence. The incident inputs and follow-up measurements are synthetic.

| Scenario | What to show |
| --- | --- |
| Redis · 50 connections during a login test | Follow Redis rejections through auth to checkout. Under **Conflicting guidance**, open RB-2024-019 and PM-2026-041. Clearing the cache would leave the 50 slots occupied. The newer report records how clearing warm keys overwhelmed the backing store. |
| Kubernetes · checkout timeouts after an auth rollout | Open the orders database hypothesis, choose **Use simulated postgres-orders observation**, then **Rule out**. The probe wrote an order during the outage. Inspect the auth hypothesis, load its simulated observation and **Confirm** the out-of-memory restarts. Open **Escalation report** to show both decisions and measurements. |
| Postgres · one server runs out of connections | Open the sandbox case about new writes failing while existing connections still work. Inspect the 20 occupied slots and the checkout connections left open after requests finished. A similar production primary-failure ticket exists in the corpus. The environment filter keeps it out when sandbox precedent is sufficient. |

You can edit any input or paste your own diagnostic output. Each **Run investigation** starts a fresh investigation. **Confirm** and **Rule out** update its current session. After pulling these scenarios into an existing installation, rebuild the frontend and rerun ingestion using the commands above.

## Try three investigations in the retrieval workspace

| Reported service | Symptoms or action | What to inspect |
| --- | --- | --- |
| `checkout-api` | Use the sample HTTP 504 incident. Open a comparable case, then rule out a hypothesis with an operator note. | Side-by-side timelines, source excerpts, updated ranks and the ruled-out check in the report. |
| `redis-session` | Enter “Cold keyspace misses increased and concurrent refill fan-out saturated the backing store.” | The conflict between the superseded RB-2024-019 and the newer PM-2026-041. |
| `payment-worker` | Enter “ACK_DEADLINE errors and growing consumer lag delayed payment acknowledgements.” | Production-only history, its warning banner and the environment on each source. |

## Retrieval and investigation

1. NetworkX resolves the service's owning team, tier and direct dependencies. The first retrieval pass is restricted to sandbox documents from these services. Fewer than two qualifying sandbox candidates triggers a production fallback.
2. In live mode Qdrant fuses named dense BGE and sparse BM25 searches with reciprocal rank fusion. A MiniLM cross-encoder reranks candidates. Both engines apply recency decay, dependency distance, timeline alignment and feedback penalties.
3. Explicit supersession links retain obsolete runbooks as conflict evidence even when recency pushes them below the visible case list. The live Qwen critic also checks the top parents for conflicting or conditional guidance.
4. Each hypothesis carries source IDs that the server resolves against retrieved chunks. The server constructs diagnostic commands from a closed set of read-only sandbox checks. An operator runs any desired checks separately and can paste the output into the workspace.
5. The API keeps investigations in memory in a single worker. Refreshing the browser restores the session while the backend process is running. Restarting the API clears session history. Export the report to retain a handoff.

## Repository guide

| Area | Where to look |
| --- | --- |
| React and TypeScript incident workspace | [Frontend](frontend/src) |
| FastAPI endpoints and shared data contracts | [Routes](backend/app/api/routes.py) · [Schemas](backend/app/schemas.py) |
| Structural chunking, timeline parsing and Qdrant indexing | [Ingestion](backend/app/ingestion) |
| Hybrid search, ranking and conflicting-fix detection | [Retrieval](backend/app/retrieval) |
| Qwen hypotheses, citation validation and escalation reports | [Reasoning](backend/app/reasoning) |
| Synthetic documents, service ownership and benchmark queries | [Data](backend/data) |
| Dataset generation, ingestion and evaluation commands | [Scripts](backend/scripts) |

## Test and reproduce

The committed corpus contains 20 tickets, 10 postmortems, 12 runbooks and 10 log excerpts across six services. To regenerate data, run the generator before rebuilding the live index. The evaluation runner checks the selected API mode and compares results with 25 labeled queries.

```powershell
# From backend
uv pip install --python .venv/Scripts/python.exe -r requirements-dev.txt
.\.venv\Scripts\python scripts/generate_dataset.py
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python scripts/eval_retrieval.py --url http://127.0.0.1:8010/api --require-mode demo
.\.venv\Scripts\python scripts/eval_retrieval.py --url http://127.0.0.1:8011/api --require-mode live
```

The benchmark reports sandbox Recall@5 and MRR, environment leakage, fallback warnings, citation grounding, conflict recall and the result of ruling out the leading hypothesis. Scores depend on the model and elapsed time since the synthetic cases were updated. [Interactive API documentation](http://127.0.0.1:8010/docs)

For a long live benchmark, add `--checkpoint "$env:TEMP\incident-atlas-eval.json"`. A resumed run revalidates matching pending sessions against the original corpus and regenerates any missing or previously decided cases.

### Original 45-document benchmark

The local acceptance run covered 23 sandbox queries and two production-fallback queries. Live generation used Qwen 2.5 1.5B on CPU. After a workstation pause, the benchmark revalidated 20 completed live sessions and ran the remaining five.

| Measure | Live | Demo |
| --- | ---: | ---: |
| Sandbox Recall@5 | 1.000 | 1.000 |
| Sandbox MRR@5 | 0.550 | 0.509 |
| Unflagged production cases | 0 / 123 | 0 / 117 |
| Fallback warnings | 2 / 2 | 2 / 2 |
| Grounded citations | 210 / 210 | 148 / 148 |
| Planted conflicts detected | 2 / 2 | 2 / 2 |
| Expected promotion after ruling out the leading cause | 1 / 1 | 1 / 1 |
