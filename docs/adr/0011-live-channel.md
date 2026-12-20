# 0011: Every live message carries the whole state

**Status:** accepted, 2026-12-20

**Context.** Clients connect late, reconnect, fall behind and see runs being reset. Sending only differences would need acknowledgements or replay to stay correct.

**Decision.** One WebSocket, `/api/live`. Each committed step is one message with the complete state and the events of that step. A client that can't keep up loses its queue of 20 messages and gets a fresh snapshot.

- The message is built and encoded once for all clients.
- Controls go through REST, which has status codes and the admin token. The WebSocket accepts only the word `resync`, at most twice per second, because watching needs no token and a snapshot is expensive to encode.
- The contract models are separate from the domain classes, so the simulation can change without breaking clients.
- Published schemas allow unknown fields, so that a minor version can add some. Requests don't, so that a misspelled field is refused.

**Alternatives.** Differences would save bandwidth: a message has 11 to 17 KB, which is up to 170 KB/s at 10×. On one computer that doesn't matter.

**Consequences.** A client may skip steps after falling behind. It can get the events it missed from `/api/history/events`.
