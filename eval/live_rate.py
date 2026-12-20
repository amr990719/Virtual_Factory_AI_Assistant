"""Measures the running backend from a client's side: update rate, delay, size and graph lag.

Start the Compose stack and let nothing else run. Then, from backend/:
FACTORY_ADMIN_TOKEN=... uv run python ../eval/live_rate.py [--clients 3] [--seconds 20]

It starts a new run for every pace.
"""

import argparse
import asyncio
import json
import os
import statistics
import time
from itertools import pairwise
from typing import Any

import httpx
from websockets.asyncio.client import connect


async def watch(url: str, seconds: float) -> list[tuple[float, int, dict[str, Any]]]:
    """Arrival time, size and content of each state message."""
    seen = []
    async with connect(url) as socket:
        end = time.perf_counter() + seconds
        while (left := end - time.perf_counter()) > 0:
            try:
                text = await asyncio.wait_for(socket.recv(), left)
            except TimeoutError:
                break
            arrived = time.perf_counter()
            message = json.loads(text)
            if message["type"] == "update":
                seen.append((arrived, len(text), message))
    return seen


async def measure(api: str, token: str, pace: float, clients: int, seconds: float) -> None:
    headers = {"X-Admin-Token": token}
    async with httpx.AsyncClient(base_url=api, headers=headers, timeout=20) as http:
        (await http.put("/api/simulation/pace", json={"pace": pace})).raise_for_status()
        run = {"scenario_id": "cooling_failure"}
        (await http.post("/api/runs", json=run)).raise_for_status()
    url = api.replace("http", "ws", 1) + "/api/live"
    results = await asyncio.gather(*(watch(url, seconds) for _ in range(clients)))
    for seen in results:
        numbers = [m["snapshot"]["sequence"] for _, _, m in seen]
        assert numbers == list(range(numbers[0], numbers[0] + len(numbers))), "steps are missing"
    seen = results[0]
    gaps = [1000 * (b[0] - a[0]) for a, b in pairwise(seen)]
    rate = (len(seen) - 1) / (seen[-1][0] - seen[0][0])
    status = seen[-1][2]["status"]
    lags = [m["status"]["projection"]["lag_steps"] for _, _, m in seen]
    known = [lag for lag in lags if lag is not None]
    print(
        f"| {pace:g}× | {clients} | {len(seen)} | {rate:.2f}/s | {statistics.median(gaps):.0f} ms"
        f" | {max(gaps):.0f} ms | {status['dropped_wall_s']:.2f} s"
        f" | {statistics.mean(size for _, size, _ in seen) / 1000:.1f} KB | {max(known)} |"
    )


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--clients", type=int, default=3)
    parser.add_argument("--seconds", type=float, default=20)
    args = parser.parse_args()
    token = os.environ["FACTORY_ADMIN_TOKEN"]
    print("| Pace | Clients | Updates | Rate | Median gap | Longest gap | Dropped | Size | Lag |")
    print("|---|---|---|---|---|---|---|---|---|")
    for pace in (1.0, 5.0, 10.0):
        await measure(args.api, token, pace, args.clients, args.seconds)


if __name__ == "__main__":
    asyncio.run(main())
