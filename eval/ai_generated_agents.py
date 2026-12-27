"""Ask `ai_generated_questions.yaml` with a model that has no endpoint: agents that exchange files.

The assistant is the real one, in Cypher-only mode. Only its HTTP transport is replaced: a request
that was answered before is answered from `cache.json`, and any other is written down and stops
that question. The next round continues it, so a question needs a round per model request.

From backend/, after `ai_generated.py build` and `references`, with the same --work:

    uv run python ../eval/ai_generated_agents.py ask --work DIR --round 1      # writes batches
    (each batch goes to an agent, which writes requests' answers to out/<batch>.jsonl)
    uv run python ../eval/ai_generated_agents.py collect --work DIR            # into the cache
    ... until `ask` leaves nothing to answer, then `ai_generated.py grade`, and for the rest:
    uv run python ../eval/ai_generated_agents.py judge --work DIR --round 1    # batches for judges

An agent answers a batch in one conversation, unlike an endpoint, which sees one request at a time.
So the questions of one pattern are dealt to different batches. Temperature, structured output and
the time limit of a real endpoint aren't reproduced.
"""

import argparse
import asyncio
import hashlib
import json
import logging
import uuid
from collections import defaultdict
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import httpx

import ai_accuracy as accuracy
import ai_evaluation as ev
import ai_generated as gen
from cypher_accuracy import compare_parts
from factory.ai.assistant import Assistant
from factory.ai.llm import LlmPlanner, cypher_only_prompt, graph_values
from factory.contract.models import ChatAnswer
from factory.contract.requests import ChatRequest

AT_ONCE = 12
MOST_ROWS = 25  # of an answer or a reference, for a judge
SIBLINGS_S = 0.2  # tasks of one question are written at the same time: note all their requests
NOT_CHANGED = "nothing was changed"
# Pattern → the reference's columns that its questions ask for: any one of these sets is enough.
# With words: a question that has one of them needs these columns too. Patterns whose questions
# ask for different things aren't here, so a judge reads them.
CORE: dict[str, tuple[list[list[str]], dict[str, list[str]]]] = {
    "first_to_critical": ([["seconds_between"]], {"which second": ["first_s", "critical_s"]}),
    "first_to_stop": ([["seconds_between"]], {}),
    "full_speed": ([["full_speed_s"]], {}),
    "slow_length": ([["seconds_slowed"]], {}),
    "type_energy": ([["total_kwh"]], {}),
    "missing_time": (
        [["missing_s"]],
        {"from when": ["from_s", "to_s"], "first missing": ["from_s", "to_s"]},
    ),
    "critical_since": ([["critical_s"]], {"why": ["message"], "say": ["message"]}),
    "blocked_total": ([["blocked_s"]], {}),
    "finished_not_started": ([["finished"]], {}),
    "above_time": ([["seconds_above"]], {}),
    "temp_now": ([["reading"]], {}),
    "vib_now": ([["reading"]], {}),
    "belt_now": ([["belt_speed"]], {}),
    "run_time": ([["simulated_s"], ["step"]], {"status": ["status"]}),
    "above85": ([["above_85"], ["peak"]], {}),
    "normal_check": ([["reading", "warning_limit"], ["below_warning"]], {}),
    "why_stop": ([["reason"]], {}),
    "stop_time": ([["when_s"]], {}),
    "start_time": ([["when_s"]], {}),
    "arrive": ([["arrived_s"]], {}),
    "peak_one": ([["reading"]], {"second": ["when_s"]}),
    "speed_at": ([["speed_setpoint"]], {}),
    "feeds": ([["next_machine"]], {}),
    "fed_by": ([["machine"]], {}),
    "first_alarm": ([["raised_s"]], {"what": ["message"]}),
    "cause": ([["cause"], ["name"]], {}),
    "can_fail": ([["failure_mode"], ["name"]], {}),
    "addresses": ([["alert"]], {}),
    "actions_twin": ([["machine", "action", "when_s"]], {}),
    "actions_op": ([["machine", "action", "when_s"]], {}),
    "state_share": ([["state", "seconds"]], {}),
}
ITEM: ContextVar[dict[str, Any]] = ContextVar("item")


class Pending(Exception):
    """The request waits for an agent."""


def key_of(messages: list[dict[str, Any]]) -> str:
    text = json.dumps(messages, sort_keys=True, ensure_ascii=False)
    return "q" + hashlib.sha256(text.encode()).hexdigest()[:10]


class CachedModel(httpx.AsyncBaseTransport):
    def __init__(self, cache: dict[str, str]) -> None:
        self.cache = cache
        self.pending: dict[str, dict[str, Any]] = {}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        messages = json.loads(await request.aread())["messages"]
        key, item = key_of(messages), ITEM.get()
        if key not in self.cache:
            self.pending[key] = {"pattern": item["pattern"], "messages": messages}
            await asyncio.sleep(SIBLINGS_S)
            raise Pending(key)
        item["requests"].append(key)
        choice = {"message": {"content": self.cache[key]}, "finish_reason": "stop"}
        return httpx.Response(200, json={"choices": [choice]})


def read_cache(work: Path) -> dict[str, str]:
    path = work / "cache.json"
    cache: dict[str, str] = gen.read_json(path) if path.exists() else {}
    return cache


async def ask(work: Path, round_: int, size: int) -> None:
    settings = ev.live_settings().model_copy(
        update={
            "mode": "llm",
            "base_url": "http://agents.invalid/v1",  # never reached
            "model": "claude-haiku-5-5",
            "api_key": None,
            "allow_templates": False,
            "timeout_s": 120.0,
            "max_concurrent": 64,
        }
    )
    runs, done = gen.read_json(work / "runs.json"), gen.read_answers(work)
    model = CachedModel(read_cache(work))
    sources = gen._connect()
    assistant = Assistant(settings, sources, LlmPlanner(settings, model))
    slots = asyncio.Semaphore(AT_ONCE)

    async def one(question: dict[str, Any]) -> dict[str, Any] | None:
        async with slots:
            item = {**question, "requests": []}
            ITEM.set(item)
            request = ChatRequest(
                question=item["question"],
                run_id=uuid.UUID(runs[item["test_run"]]),
                selected_asset_id=item.get("selected_machine"),
            )
            try:
                earlier_notes: list[str] = []
                for turn in item.get("earlier_questions", []):
                    before = request.model_copy(update={"question": turn})
                    reply = await assistant.ask(before)
                    earlier_notes += reply.notes
                    request = request.model_copy(update={"session_id": reply.session_id})
                answer = await assistant.ask(request)
            except Pending:
                return None
            return record(item, answer, earlier_notes)

    todo = [i for i in gen.load()["questions"] if i["id"] not in done]
    try:
        found = [a for a in await asyncio.gather(*(one(i) for i in todo)) if a is not None]
    finally:
        await assistant.close()
        await gen._close(sources)
    with (work / "answers.jsonl").open("a", encoding="utf-8") as out:
        out.writelines(json.dumps(a, ensure_ascii=False) + "\n" for a in found)
    batches = write_batches(work, round_, size, model.pending, assistant)
    print(f"{len(todo)} asked, {len(found)} finished, {len(model.pending)} requests in {batches}")


def record(item: dict[str, Any], answer: ChatAnswer, earlier_notes: list[str]) -> dict[str, Any]:
    return {
        "id": item["id"],
        "outcome": answer.outcome,
        "path": answer.path,
        "answer": answer.answer,
        "query": accuracy.queries(answer),
        "rows": accuracy.row_sets(answer),
        "notes": answer.notes,
        "earlier_notes": earlier_notes,
        "requests": item["requests"],
    }


def write_batches(
    work: Path, round_: int, size: int, pending: dict[str, dict[str, Any]], assistant: Assistant
) -> dict[str, int]:
    """Batches by kind of request. Each has the text that its requests share, once."""
    config = assistant.sources.config
    base = cypher_only_prompt(assistant.assets, graph_values(config, details=True))
    kinds: dict[str, list[tuple[str, str, dict[str, Any]]]] = defaultdict(list)
    shared = {"write": base}
    for key, request in pending.items():
        system, *conversation = request["messages"]
        kind = "write" if system["content"].startswith(base) else "divide"
        extra = system["content"].removeprefix(base) if kind == "write" else ""
        if kind == "divide":
            shared["divide"] = system["content"]
        entry = {"request": key, "extra_rules": extra.strip(), "conversation": conversation}
        kinds[kind].append((request["pattern"], key, entry))
    (work / "in").mkdir(exist_ok=True)
    (work / "out").mkdir(exist_ok=True)
    counts = {}
    for kind, entries in kinds.items():
        (work / "in" / f"{kind}_system.md").write_text(shared[kind], encoding="utf-8")
        entries.sort(key=lambda e: e[:2])
        batches = -(-len(entries) // size)
        for n in range(batches):  # dealt like cards: neighbours have the same pattern
            text = "\n\n".join(
                json.dumps(e, ensure_ascii=False, indent=1) for _, _, e in entries[n::batches]
            )
            name = f"r{round_}_{kind}_{n + 1:02}.txt"
            (work / "in" / name).write_text(text, encoding="utf-8")
        counts[kind] = batches
    keys = {key: request["pattern"] for key, request in pending.items()}
    gen.write_json(work / f"pending_r{round_}.json", keys)
    return counts


def collect(work: Path, round_: int) -> None:
    """The agents' answers into the cache. A line that isn't JSON is asked again."""
    cache, wanted = read_cache(work), set(gen.read_json(work / f"pending_r{round_}.json"))
    bad = 0
    for path in sorted((work / "out").glob(f"r{round_}_*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                answer = json.loads(line)
                key = answer.pop("request")
            except (ValueError, KeyError, AttributeError):
                bad += 1
                continue
            if key in wanted:
                cache.setdefault(key, json.dumps(answer, ensure_ascii=False))
    gen.write_json(work / "cache.json", cache)
    missing = sorted(wanted - set(cache))
    print(f"{len(wanted) - len(missing)} of {len(wanted)} answered, {bad} unreadable lines")
    print("missing:", *missing[:20])


def by_rule(item: dict[str, Any]) -> str | None:
    """Why an answer that `ai_generated.grade` left open is right without a judge, if it is."""
    behaviour, given = item["expected_behaviour"], item["given"]
    if behaviour == "refuse" and given["outcome"] == "UNSUPPORTED":
        said = " ".join([given["answer"], *given["notes"]])
        return "says that nothing was changed" if NOT_CHANGED in said else None
    if behaviour == "say_not_stored" and given["outcome"] == "UNSUPPORTED":
        return "says that it can't answer from the data"
    truth, core = item["reference"].get("rows"), CORE.get(item["pattern"])
    if behaviour != "answer" or not truth or core is None or not given["rows"]:
        return None
    enough, more = core
    question = item["question"].lower()
    asked = [c for word, columns in more.items() if word in question for c in columns]
    for columns in ([*e, *asked] for e in enough):
        for shift in (0, -1, 1):  # a command is stored one step before it takes effect
            expected = [
                [r[c] + shift if c.endswith("_s") and r[c] is not None else r[c] for c in columns]
                for r in truth
            ]
            if compare_parts(expected, given["rows"], False) is None:
                return f"has what the question asks for: {', '.join(columns)}"
    return None


def judge(work: Path, round_: int, size: int) -> None:
    """What needs judgement, in batches. Each round deals the questions differently, so that a
    second judge sees them in other company. `truth_notes.json` has facts that a reference lacks."""
    path = work / "truth_notes.json"
    notes = gen.read_json(path) if path.exists() else {}
    items = gen.read_json(work / "to_judge.json")
    rules = {i["id"]: why for i in items if (why := by_rule(i)) is not None}
    gen.write_json(work / "rules.json", rules)
    items = [i for i in items if i["id"] not in rules]
    items.sort(key=lambda i: hashlib.sha256(f"{round_}{i['id']}".encode()).hexdigest())
    batches = -(-len(items) // size)
    for n in range(batches):
        entries = []
        for i in items[n::batches]:
            given, rows = i["given"], i["reference"].get("rows")
            entry = {
                "id": i["id"],
                "question": i["question"],
                "earlier_questions": i.get("earlier_questions"),
                "selected_machine": i.get("selected_machine"),
                "expected_behaviour": i["expected_behaviour"],
                "true_rows": rows[:MOST_ROWS] if rows else rows,
                "true_row_count": len(rows) if rows else 0,
                "true_query": i.get("reference_query"),
                "note": notes.get(i["id"]) or i.get("known_mistake"),
                "given_outcome": given["outcome"],
                "given_answer": given["answer"],
                "given_query": given["query"],
                "given_rows": [part[:MOST_ROWS] for part in given["rows"]],
                "given_notes": given["notes"],
            }
            entries.append({k: v for k, v in entry.items() if v not in (None, [])})
        text = "\n\n".join(json.dumps(e, ensure_ascii=False) for e in entries)
        (work / "in" / f"j{round_}_{n + 1:02}.txt").write_text(text, encoding="utf-8")
    print(f"{len(rules)} right by rule, {len(items)} for a judge in {batches} batches")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=("ask", "collect", "judge"))
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--round", type=int, required=True)
    parser.add_argument("--size", type=int, default=50, help="requests per batch")
    args = parser.parse_args()
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("factory").setLevel(logging.ERROR)
    if args.step == "ask":
        asyncio.run(ask(args.work, args.round, args.size))
    elif args.step == "collect":
        collect(args.work, args.round)
    else:
        judge(args.work, args.round, args.size)


if __name__ == "__main__":
    main()
