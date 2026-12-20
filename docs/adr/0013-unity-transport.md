# 0013: The Unity client uses .NET's own HTTP and WebSocket classes

**Status:** accepted, 2026-12-20

**Context.** The client needs a WebSocket that works in the Editor and in a Windows build, and REST. Unity has no WebSocket class of its own. The spec forbids paid assets, and every extra package is something to pin and update.

**Decision.** `ClientWebSocket` for live updates, behind the small interface `ILiveSocket`, and `HttpClient` for REST. Both are part of .NET, so there is nothing to pin beyond the Editor version.

- Messages are received and decoded on background threads. The main thread takes finished objects from a queue and is the only one that touches Unity objects.
- The queue is bounded. If the application hangs, the client drops everything and asks for a snapshot, like the server does.
- Plain `http://` is accepted only for this computer. Everything else needs `https://`, because the admin token would cross the network in clear text.

**Alternatives.** `UnityWebRequest` has no WebSocket and only runs on the main thread. NativeWebSocket would add browsers, which the spec doesn't ask for.

**Consequences.** This doesn't work in a browser build. One would need another `ILiveSocket` and another REST client.
