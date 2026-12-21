"""Live messages to a limited number of clients. The simulation never waits for any of them.

Every update carries the whole state. So a client that can't keep up loses its queue and gets a
fresh snapshot instead, and nothing needs to be repeated.
"""

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Callable

from factory.contract import models as m
from factory.contract.build import SnapshotBuilder, build_events
from factory.runtime.owner import CommittedStep

MAX_CLIENTS = 20
MAX_QUEUED = 20  # two seconds at 10×
RECENT_EVENTS = 100
HEARTBEAT_S = 2.0


class TooManyClients(Exception):
    pass


class Client:
    def __init__(self) -> None:
        self.queue: deque[str] = deque()
        self.needs_snapshot = True
        self.wake = asyncio.Event()
        self.wake.set()


class LiveHub:
    def __init__(self, builder: SnapshotBuilder, status: Callable[[], m.RuntimeStatus]) -> None:
        self._builder = builder
        self._status = status
        self._clients: set[Client] = set()
        self._latest: m.Snapshot | None = None
        self._recent: deque[m.Event] = deque(maxlen=RECENT_EVENTS)

    @property
    def clients(self) -> int:
        return len(self._clients)

    def publish(self, step: CommittedStep) -> None:
        snapshot = self._builder.snapshot(step.run, step.record, step.floor)
        new_run = self._latest is None or self._latest.run.run_id != snapshot.run.run_id
        if new_run:
            self._recent.clear()
        events = build_events(step.record)
        self._recent.extend(events)
        self._latest = snapshot
        if not self._clients:
            return
        if new_run:
            for client in self._clients:
                self._resync(client)
            return
        message = m.StateMessage(
            type="update", status=self._status(), snapshot=snapshot, events=events
        )
        self._send_all(message.model_dump_json())

    def publish_status(self) -> None:
        if self._clients:
            self._send_all(self._status_message())

    @property
    def latest(self) -> m.Snapshot | None:
        return self._latest

    def snapshot(self) -> m.StateMessage | None:
        """The whole current state, or None before the first committed step."""
        if self._latest is None:
            return None
        return m.StateMessage(
            type="snapshot",
            status=self._status(),
            snapshot=self._latest,
            events=list(self._recent),
        )

    def connect(self) -> Client:
        if len(self._clients) >= MAX_CLIENTS:
            raise TooManyClients
        client = Client()
        self._clients.add(client)
        return client

    def disconnect(self, client: Client) -> None:
        self._clients.discard(client)

    def resync(self, client: Client) -> None:
        self._resync(client)

    async def messages(self, client: Client) -> AsyncIterator[str]:
        """Starts with a snapshot, and is never silent for longer than the heartbeat."""
        while True:
            try:
                await asyncio.wait_for(client.wake.wait(), HEARTBEAT_S)
            except TimeoutError:
                yield self._status_message()
                continue
            if client.needs_snapshot:
                # Nothing can be published between these lines, so no step is lost or repeated.
                message = self.snapshot()
                client.queue.clear()
                client.needs_snapshot = message is None
                client.wake.clear()
                yield self._status_message() if message is None else message.model_dump_json()
            elif client.queue:
                yield client.queue.popleft()
            else:
                client.wake.clear()

    def _status_message(self) -> str:
        return m.StatusMessage(status=self._status()).model_dump_json()

    def _resync(self, client: Client) -> None:
        client.queue.clear()
        client.needs_snapshot = True
        client.wake.set()

    def _send_all(self, text: str) -> None:
        for client in self._clients:
            if client.needs_snapshot:
                client.wake.set()
            elif len(client.queue) >= MAX_QUEUED:
                self._resync(client)
            else:
                client.queue.append(text)
                client.wake.set()
