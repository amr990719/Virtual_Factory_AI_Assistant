# Running the backend

This is a prototype for one computer. It is not hardened for production.

## Start

You need Docker with Compose. In `deployment/`:

```bash
# Bash
cp .env.example .env
docker compose up --build
```

```powershell
# Windows PowerShell
Copy-Item .env.example .env
docker compose up --build
```

This starts PostgreSQL, Neo4j and the backend. The backend creates its tables, fills the graph with the factory's topology and starts a run of `nominal_baseline` at 1×. When `http://127.0.0.1:8000/api/health` says `ok`, everything works. Compose doesn't start a graphical application.

Stop it with Ctrl+C or `docker compose down`. The data stays in two named volumes. `docker compose down --volumes` deletes it.

### Try it

```bash
# Bash
TOKEN=change-me-admin-token
API=http://127.0.0.1:8000/api
curl -X POST $API/runs -H "X-Admin-Token: $TOKEN" -H "Content-Type: application/json" -d '{"scenario_id": "cooling_failure"}'
curl -X PUT $API/simulation/pace -H "X-Admin-Token: $TOKEN" -H "Content-Type: application/json" -d '{"pace": 10}'
# 40 seconds later, when the machine has been stopped
curl "$API/history/events?asset_id=CNC-01&limit=20"
curl "$API/graph/why?asset_id=CNC-01&action=StopAsset"
```

```powershell
# Windows PowerShell
$api = "http://127.0.0.1:8000/api"
$admin = @{ "X-Admin-Token" = "change-me-admin-token" }
Invoke-RestMethod "$api/runs" -Method Post -Headers $admin -ContentType "application/json" -Body '{"scenario_id": "cooling_failure"}'
Invoke-RestMethod "$api/simulation/pace" -Method Put -Headers $admin -ContentType "application/json" -Body '{"pace": 10}'
# 40 seconds later, when the machine has been stopped
(Invoke-RestMethod "$api/history/events?asset_id=CNC-01&limit=20").events | Format-Table simulated_time_s, summary
(Invoke-RestMethod "$api/graph/why?asset_id=CNC-01&action=StopAsset").rows
```

The whole interface is described in the [contract](contract/README.md) and at `http://127.0.0.1:8000/docs`.

## Settings

Compose reads `deployment/.env`. Without Compose, the backend reads the variables below, and `uv run factory-api` in `backend/` starts it.

| Variable | Default | Meaning |
|---|---|---|
| `FACTORY_POSTGRES_PASSWORD` | required | Also `_HOST` (`127.0.0.1`), `_PORT` (`5433`), `_DB` and `_USER` (`factory`) |
| `FACTORY_NEO4J_PASSWORD` | required | Also `FACTORY_NEO4J_URI` (`bolt://127.0.0.1:7687`) and `_USER` (`neo4j`) |
| `FACTORY_ADMIN_TOKEN` | none | At least 16 characters. Without it, all controls are refused |
| `FACTORY_SCENARIO` | `nominal_baseline` | What runs after a start |
| `FACTORY_HOST`, `FACTORY_PORT` | `127.0.0.1`, `8000` | |
| `FACTORY_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Accepted `Host` headers |
| `FACTORY_CORS_ORIGINS` | none | Browser origins that may use the API |
| `FACTORY_TELEMETRY_KEEP_RUNS`, `_STEPS` | `5`, `14400` | See [retention](#retention) |
| `AI_MODE` and the other `AI_*` | `demo` | The assistant, see [assistant.md](assistant.md#using-a-model) |

## Security

- All ports are published on `127.0.0.1` only.
- Reading needs no token. Everything that changes something needs `X-Admin-Token`.
- The values in `.env.example` are public. Change them if other people use the computer. The databases keep the password they were created with.
- Foreign `Host` headers and foreign browser origins are refused, so a web page can't reach the API through the browser. CORS is not a protection against native programs: the token is.
- The key for a language model (`AI_API_KEY`) stays in the backend. With a hosted model, the questions, the selected asset and the list of asset names leave this computer. Stored readings, events and answers don't.

## What happens when something fails

| Failure | Effect | Recovery |
|---|---|---|
| PostgreSQL can't be reached | The simulation stands still with one uncommitted step, which nobody has seen. State `WAITING_FOR_STORAGE`, health 503. If PostgreSQL hangs instead of refusing, the state changes after about 10 s | Automatic. The same step is stored and then published |
| The connection breaks during a commit | It is unknown whether the step was stored | Automatic. The step is sent again, and only stored if its predecessor is the last one |
| Neo4j can't be reached | The simulation continues. Graph requests answer 503, the lag grows, and health is `degraded` within a few seconds, even if nothing changes in the factory. If Neo4j hangs instead of refusing, that takes about 12 s | Automatic. Everything that was missed is applied |
| A rebuild of the graph is interrupted | Graph requests answer 503 and health is `degraded` | Automatic. The projector notices within seconds and starts the rebuild again |
| The backend is stopped | The run is marked `ENDED` | The next start begins a new run |
| The backend crashes | The run stays in the history up to the last committed step | The next start marks it `INTERRUPTED` and begins a new run |
| A second backend starts on the same database | It takes over with a new run. The first one notices at its next commit and halts | Stop the first one |
| The language model fails or is slow | The demo router answers that question, and the answer says so. The simulation notices nothing | Automatic, with the next question |
| The simulation itself fails | The run is marked `FAILED`, state `HALTED`, health 503 | Read the log, then restart |

**A run is never resumed after a restart.** The state of a SimPy simulation can't be stored. The same scenario and seed give the same run again, as long as nobody had intervened.

## Retention

| Data | Kept |
|---|---|
| Readings, asset states, snapshots | The last 14 400 steps (4 simulated hours) of the 5 newest runs, checked every minute |
| Run summaries, events, commands, work orders, graph outbox | Forever |

A step takes about 7 KB in PostgreSQL, so its retained raw data stays around 500 MB. Neo4j mirrors the retained readings and machine history, with run/sequence and time indexes. With the current configuration the default retention covers up to 1.44 million reading records and 720,000 machine-history records. Their graph storage and rebuild time depend on the retained volume. Final run summaries, the durable causal outbox and recorded events remain available after raw telemetry is removed.

## Logs

`docker compose logs backend` shows one JSON object per line. `request_id` is the `X-Request-ID` of the request, which a client can choose. `command_id` and `run_id` connect a log line with the history.

## Development

```
docker compose -f deployment/compose.test.yaml up -d --wait     # throwaway test databases
cd backend
uv run pytest -n auto                                           # everything
uv run pytest -n auto -m "not integration"                      # without Docker
docker compose -f ../deployment/compose.test.yaml down
```

The integration tests **fail** when the databases are missing. They are never skipped.

To change the database schema, edit `persistence/tables.py` and run `uv run python -m factory.persistence.migrate "what changed"`. Migrations run at every start of the backend.

To change the contract, edit the models in `factory/contract/`, think about `SCHEMA_VERSION`, and run `uv run factory-contract`. `uv run python tests/capture_examples.py` records the examples again.
