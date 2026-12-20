# Virtual factory

Simulation-backed digital twin prototype. `Spec.md` is the specification and `docs/plan.md` the status. Stop after each milestone and wait for `continue`.

## Commands (from `backend/`)

```
uv sync                                  # install, Python 3.12
docker compose -f ../deployment/compose.test.yaml up -d --wait   # databases for the tests
uv run pytest -n auto                    # all tests; -m "not integration" without Docker
uv run ruff check --config pyproject.toml . ../eval
uv run ruff format --check --config pyproject.toml . ../eval
uv run mypy
uv run lint-imports                      # boundary contracts
uv run factory-sim list
uv run factory-sim run cooling_failure --out runs/demo
uv run python ../eval/twin_evaluation.py   # rewrites eval/reports/twin.md, takes minutes
uv run factory-contract                  # after changing factory/contract/: rewrites the schemas
uv run python -m factory.persistence.migrate "what changed"   # after changing tables.py
```

If another virtual environment is active, unset `VIRTUAL_ENV` first.

## Layout

- `backend/config/`: layout, physics, failure modes, scenarios, twin policy. Change numbers here, not in code.
- `backend/src/factory/domain/`: enums, config models, commands, observations, pure equations.
- `backend/src/factory/plant/`: the simulated factory and its latent state.
- `backend/src/factory/twin/`: rules, expected-behaviour model, maintenance planner, controller.
- `eval/`: evaluations against the truth log, with reports in `eval/reports/`. Rerun after changing the plant, the twin or `config/`.
- `backend/src/factory/runtime/`: the simulation owner and wall-clock pacing.
- `backend/src/factory/persistence/`: PostgreSQL tables, migrations, history, outbox.
- `backend/src/factory/graph/`: the Neo4j projection and its queries.
- `backend/src/factory/contract/`: what clients see. Documented in `docs/contract/`.
- `backend/src/factory/api/`: FastAPI, the live WebSocket and the process that hosts it all.
- `deployment/`: Compose files. `docs/operations.md` explains settings and failures.
- `Virtual_factory/`: an old Unity template, ignored by Git. Don't use or edit it.

## Boundaries (non-negotiable)

1. One simulation owner. Only `SimulationSession` steps the plant, and everyone else queues commands.
2. `twin` never imports `plant`. The only interface is `ObservationFrame` in and `Command` out.
3. Latent truth (cooling efficiency, wear, faults) never appears in an observation. It goes to the truth log, which only the evaluation reads.
4. Python decides what happens. Unity only shows committed state and submits commands.
5. PostgreSQL is the source of truth. Neo4j is a projection that can be rebuilt.
6. The simulation never waits for an LLM, HTTP, a database or rendering, and has no message broker.

## Conventions

- Simulated seconds everywhere. Units are in the names: `_s`, `_m`, `_c`, `_w`, `_kwh`.
- Floor coordinates are metres, with x east and y north.
- Randomness comes only from `plant.rng.generator(seed, stream, owner)`. Draw even when the value isn't used, so streams stay aligned.
- Faults change model parameters, never a temperature, reading or status.
- Every part is in exactly one container. Move it through `PartLedger`.
- Commands take effect at the start of the next step, and the frame after it has the acknowledgement.
- A step is published only after its transaction has been committed.
- Graph writes must be idempotent and ignore older outbox entries. Queries about a run filter on `run_id`.
- Every API route that changes something belongs to the `controls` router, which checks the admin token.
- Record notable decisions in `docs/adr/`.
- Never report a check as passed without running it. A skipped test is not a pass.
