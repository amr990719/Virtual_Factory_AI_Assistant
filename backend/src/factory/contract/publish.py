"""`factory-contract`: writes the JSON Schemas to docs/contract/schemas/."""

import argparse
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import TypeAdapter

from . import models as m
from . import requests as r

DEFAULT_OUT = Path(__file__).resolve().parents[4] / "docs" / "contract" / "schemas"

RESPONSES: dict[str, Any] = {
    "state-message": m.StateMessage,
    "status-message": m.StatusMessage,
    "layout": m.Layout,
    "scenarios": list[m.ScenarioInfo],
    "run-summaries": list[m.RunSummary],
    "run-info": m.RunInfoModel,
    "reading-history": m.ReadingHistory,
    "event-history": m.EventHistory,
    "work-orders": list[m.WorkOrder],
    "command-accepted": m.CommandAccepted,
    "command-state": m.CommandState,
    "runtime-status": m.RuntimeStatus,
    "health": m.HealthReport,
    "graph-neighborhood": m.GraphNeighbourhood,
    "graph-rows": m.GraphRows,
    "chat-answer": m.ChatAnswer,
    "assistant-info": m.AssistantInfo,
}
REQUESTS: dict[str, Any] = {
    "command-request": r.CommandRequest,
    "fault-request": r.FaultRequest,
    "start-run-request": r.StartRunRequest,
    "pace-request": r.PaceRequest,
    "chat-request": r.ChatRequest,
}


def _open(schema: Any) -> Any:
    """A minor version may add fields, so clients must not reject unknown ones."""
    if isinstance(schema, dict):
        return {k: _open(v) for k, v in schema.items() if (k, v) != ("additionalProperties", False)}
    return [_open(v) for v in schema] if isinstance(schema, list) else schema


def schemas() -> dict[str, dict[str, Any]]:
    def schema(kind: Any, mode: Literal["validation", "serialization"]) -> dict[str, Any]:
        head = {"$schema": "https://json-schema.org/draft/2020-12/schema"}
        return head | TypeAdapter(kind).json_schema(mode=mode)

    answers = {name: _open(schema(kind, "serialization")) for name, kind in RESPONSES.items()}
    return answers | {name: schema(kind, "validation") for name, kind in REQUESTS.items()}


def as_text(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(prog="factory-contract", description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    out: Path = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    for name, schema in schemas().items():
        (out / f"{name}.schema.json").write_text(as_text(schema), encoding="utf-8", newline="\n")
    print(f"wrote {len(RESPONSES) + len(REQUESTS)} schemas to {out}")
