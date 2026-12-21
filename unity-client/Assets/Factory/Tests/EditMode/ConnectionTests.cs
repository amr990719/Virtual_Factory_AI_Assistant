using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Factory.Client;
using Factory.Contract;
using NUnit.Framework;

namespace Factory.Tests
{
    /// <summary>A real HTTP and WebSocket server on this computer, with a scripted behaviour.</summary>
    sealed class TestServer : IDisposable
    {
        readonly HttpListener _listener = new();
        readonly CancellationTokenSource _stop = new();

        public TestServer(Func<HttpListenerContext, CancellationToken, Task> answer)
        {
            var probe = new TcpListener(IPAddress.Loopback, 0);
            probe.Start();
            var port = ((IPEndPoint)probe.LocalEndpoint).Port;
            probe.Stop();
            Address = new Uri($"http://127.0.0.1:{port}");
            _listener.Prefixes.Add($"http://127.0.0.1:{port}/");
            _listener.Start();
            _ = Task.Run(async () =>
            {
                while (!_stop.IsCancellationRequested)
                {
                    var context = await _listener.GetContextAsync();
                    _ = Task.Run(async () =>
                    {
                        try
                        {
                            await answer(context, _stop.Token);
                        }
                        catch (Exception)
                        {
                            context.Response.Abort();
                        }
                    });
                }
            });
        }

        public Uri Address { get; }

        public void Dispose()
        {
            _stop.Cancel();
            _listener.Close();
        }
    }

    /// <summary>
    /// A WebSocket server for one connection. Mono's HttpListener can't accept WebSockets, so this
    /// does the handshake itself.
    /// </summary>
    sealed class TestSocketServer : IDisposable
    {
        readonly TcpListener _listener = new(IPAddress.Loopback, 0);
        readonly CancellationTokenSource _stop = new();

        public TestSocketServer(Func<WebSocket, CancellationToken, Task> script)
        {
            _listener.Start();
            Address = new Uri($"http://127.0.0.1:{((IPEndPoint)_listener.LocalEndpoint).Port}");
            _ = Task.Run(async () =>
            {
                using var client = await _listener.AcceptTcpClientAsync();
                var stream = client.GetStream();
                var key = await ReadKeyAsync(stream);
                using var sha = System.Security.Cryptography.SHA1.Create();
                var accept = Convert.ToBase64String(sha.ComputeHash(
                    Encoding.ASCII.GetBytes(key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11")));
                var answer = Encoding.ASCII.GetBytes(
                    "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n" +
                    $"Connection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n");
                await stream.WriteAsync(answer, 0, answer.Length);
                using var socket = WebSocket.CreateFromStream(
                    stream, true, null, TimeSpan.FromSeconds(30));
                await script(socket, _stop.Token);
            });
        }

        public Uri Address { get; }

        static async Task<string> ReadKeyAsync(NetworkStream stream)
        {
            var request = new StringBuilder();
            var one = new byte[1];
            while (!request.ToString().EndsWith("\r\n\r\n"))
                if (await stream.ReadAsync(one, 0, 1) == 1)
                    request.Append((char)one[0]);
            foreach (var line in request.ToString().Split("\r\n"))
                if (line.StartsWith("Sec-WebSocket-Key:", StringComparison.OrdinalIgnoreCase))
                    return line.Split(':')[1].Trim();
            throw new InvalidDataException("No WebSocket request");
        }

        public void Dispose()
        {
            _stop.Cancel();
            _listener.Stop();
        }
    }

    /// <summary>A scripted connection. `Say` lets the backend send something.</summary>
    sealed class FakeSocket : ILiveSocket
    {
        readonly BlockingCollection<Func<string>> _incoming = new();

        public readonly ConcurrentQueue<string> Sent = new();
        public volatile bool Disposed;
        public bool NeverCloses;
        public Exception RefuseWith;

        public void Say(string text) => _incoming.Add(() => text);
        public void Break(Exception error) => _incoming.Add(() => throw error);

        public Task ConnectAsync(Uri address, CancellationToken cancel) =>
            RefuseWith == null ? Task.CompletedTask : Task.FromException(RefuseWith);

        public Task<string> ReceiveAsync(CancellationToken cancel) =>
            Task.Run(() => _incoming.Take(cancel)(), cancel);

        public Task SendAsync(string text, CancellationToken cancel)
        {
            Sent.Enqueue(text);
            return Task.CompletedTask;
        }

        public Task CloseAsync()
        {
            if (!NeverCloses)
                _incoming.Add(() => null);
            return Task.CompletedTask;
        }

        public void Dispose() => Disposed = true;
    }

    public class LiveConnectionTests
    {
        [TestCase("No connection could be made because the target machine actively refused it.\r\n\r\n\0")]
        [TestCase("  No connection could be made\r\nbecause the target machine actively refused it.")]
        public void WindowsMessagesBecomeOneLine(string message)
        {
            Assert.That(LiveConnection.Clean(message), Is.EqualTo(
                "No connection could be made because the target machine actively refused it."));
        }

        static readonly Uri Address = new("ws://127.0.0.1:1/api/live");

        static readonly LiveConnectionOptions Fast = new()
        {
            Silence = TimeSpan.FromMilliseconds(400),
            FirstRetry = TimeSpan.FromMilliseconds(10),
            LastRetry = TimeSpan.FromMilliseconds(40),
            IncompatibleRetry = TimeSpan.FromMilliseconds(40),
            ResyncPause = TimeSpan.FromMilliseconds(200),
            MaxQueued = 8,
        };

        readonly List<FakeSocket> _sockets = new();
        LiveConnection _connection;

        LiveConnection Connect(Action<FakeSocket, int> prepare = null)
        {
            _sockets.Clear();
            _connection = new LiveConnection(Address, () =>
            {
                var socket = new FakeSocket();
                prepare?.Invoke(socket, _sockets.Count);
                lock (_sockets)
                    _sockets.Add(socket);
                return socket;
            }, Fast);
            _connection.Start();
            return _connection;
        }

        [TearDown]
        public void StopConnection()
        {
            _connection?.Dispose();
            Assert.That(_connection?.Finished.Wait(2000), Is.Not.False, "it ends when disposed");
            _connection = null;
        }

        static void Until(Func<bool> condition, string what)
        {
            var end = DateTime.UtcNow.AddSeconds(5);
            while (!condition())
            {
                Assert.That(DateTime.UtcNow, Is.LessThan(end), "waited too long for: " + what);
                Thread.Sleep(2);
            }
        }

        static LiveMessage Next(LiveConnection connection)
        {
            LiveMessage message = null;
            Until(() => connection.TryDequeue(out message), "a message");
            return message;
        }

        [Test]
        public void MessagesArriveInOrder()
        {
            var connection = Connect();
            Until(() => _sockets.Count == 1, "a connection");
            Assert.That(connection.State, Is.EqualTo(ConnectionState.Connecting),
                "connected isn't enough, a message has to arrive");
            foreach (var line in new[] { 0, 1, 2 })
                _sockets[0].Say(Fixtures.Recording("cooling_failure")[line]);
            Assert.That(Next(connection).Snapshot.Sequence, Is.EqualTo(1));
            Assert.That(Next(connection).Snapshot.Sequence, Is.EqualTo(2));
            Assert.That(Next(connection).Snapshot.Sequence, Is.EqualTo(3));
            Assert.That(connection.State, Is.EqualTo(ConnectionState.Live));
            Assert.That(connection.Problem, Is.Null);
        }

        [Test]
        public void SilenceIsALostConnection()
        {
            var connection = Connect((socket, _) =>
                socket.Say(Fixtures.Recording("cooling_failure")[0]));
            Until(() => connection.Problem == "The backend went silent", "the complaint");
            Until(() => _sockets.Count >= 2, "a new connection");
            Assert.That(_sockets[0].Disposed, Is.True);
            Until(() => connection.State == ConnectionState.Live, "the new connection");
        }

        [Test]
        public void ItReconnectsAfterEveryKindOfEnd()
        {
            var connection = Connect((socket, number) =>
            {
                if (number == 0)
                    socket.RefuseWith = new WebSocketException("refused");
                else if (number == 1)
                    socket.Say(null); // closed by the backend
                else if (number == 2)
                    socket.Break(new IOException("cable pulled"));
                else if (number == 3)
                    socket.Say("not JSON");
                else
                    socket.Say(Fixtures.Recording("cooling_failure")[0]);
            });
            Until(() => connection.State == ConnectionState.Live, "the fifth connection");
            Assert.That(_sockets.Count, Is.EqualTo(5));
            Assert.That(_sockets.GetRange(0, 4), Has.All.Matches<FakeSocket>(s => s.Disposed));
        }

        [Test]
        public void AnotherContractVersionIsSaidSo()
        {
            var connection = Connect((socket, _) => socket.Say("{\"schema_version\":\"2.0\"}"));
            Until(() => connection.State == ConnectionState.Incompatible, "the verdict");
            Assert.That(connection.Problem, Does.Contain("2.0"));
            Assert.That(connection.TryDequeue(out _), Is.False);
        }

        [Test]
        public void TheQueueIsBoundedAndTheGapIsNoticed()
        {
            var connection = Connect();
            Until(() => _sockets.Count == 1, "a connection");
            for (var i = 0; i < 30; i++)
                _sockets[0].Say(Fixtures.Recording("cooling_failure")[i]);
            var store = new SnapshotStore();
            store.Apply(Next(connection));
            Thread.Sleep(150); // nobody collects the rest
            var results = new List<Applied>();
            while (connection.TryDequeue(out var message))
                results.Add(store.Apply(message));
            Assert.That(results.Count, Is.LessThanOrEqualTo(Fast.MaxQueued));
            Assert.That(results, Has.Some.EqualTo(Applied.Gap));
        }

        [Test]
        public void ResyncIsAskedForOncePerPause()
        {
            var connection = Connect((socket, _) =>
                socket.Say(Fixtures.Recording("cooling_failure")[0]));
            Until(() => connection.State == ConnectionState.Live, "a connection");
            for (var i = 0; i < 20; i++)
                connection.RequestResync();
            Until(() => !_sockets[0].Sent.IsEmpty, "the request");
            Assert.That(_sockets[0].Sent, Is.EqualTo(new[] { "resync" }));
            Thread.Sleep(220);
            connection.RequestResync();
            Until(() => _sockets[0].Sent.Count == 2, "the second request");
        }

        [Test]
        public void DisposingClosesTheSocket()
        {
            var connection = Connect((socket, _) =>
                socket.Say(Fixtures.Recording("cooling_failure")[0]));
            Until(() => connection.State == ConnectionState.Live, "a connection");
            connection.Dispose();
            Assert.That(connection.Finished.Wait(1000), Is.True);
            Assert.That(_sockets, Has.Count.EqualTo(1));
            Assert.That(_sockets[0].Disposed, Is.True);
            Assert.That(connection.State, Is.EqualTo(ConnectionState.Closed));
        }

        [Test]
        public void DisposingDoesntWaitForAHangingBackend()
        {
            var connection = Connect((socket, _) =>
            {
                socket.NeverCloses = true;
                socket.Say(Fixtures.Recording("cooling_failure")[0]);
            });
            Until(() => connection.State == ConnectionState.Live, "a connection");
            connection.Dispose();
            Assert.That(connection.Finished.Wait(1000), Is.True);
            Assert.That(_sockets[0].Disposed, Is.True);
        }

        [TestCase("http://127.0.0.1:8000", "ws://127.0.0.1:8000/api/live")]
        [TestCase("https://factory.example/", "wss://factory.example/api/live")]
        public void TheAddressFollowsFromTheBackends(string backend, string live) =>
            Assert.That(LiveConnection.AddressFor(new Uri(backend)), Is.EqualTo(new Uri(live)));
    }

    /// <summary>The real transport against a real server on this computer.</summary>
    public class DesktopSocketTests
    {
        static Task Send(WebSocket socket, byte[] data, bool end, CancellationToken cancel) =>
            socket.SendAsync(new ArraySegment<byte>(data), WebSocketMessageType.Text, end, cancel);

        [Test]
        public void FragmentsAreJoinedAlsoWithinACharacter()
        {
            const string text = "62 °C → 95 °C";
            using var server = new TestSocketServer(async (socket, cancel) =>
            {
                foreach (var b in Encoding.UTF8.GetBytes(text))
                    await Send(socket, new[] { b }, false, cancel);
                await Send(socket, Array.Empty<byte>(), true, cancel);
                await Send(socket, Encoding.UTF8.GetBytes(new string('x', 200_000)), true, cancel);
                await socket.CloseAsync(WebSocketCloseStatus.NormalClosure, "", cancel);
            });
            Task.Run(async () =>
            {
                using var socket = new DesktopSocket();
                await socket.ConnectAsync(
                    LiveConnection.AddressFor(server.Address), CancellationToken.None);
                Assert.That(await socket.ReceiveAsync(CancellationToken.None), Is.EqualTo(text));
                Assert.That((await socket.ReceiveAsync(CancellationToken.None)).Length,
                    Is.EqualTo(200_000));
                Assert.That(await socket.ReceiveAsync(CancellationToken.None), Is.Null);
                await socket.CloseAsync();
            }).GetAwaiter().GetResult();
        }

        [Test]
        public void TheWholeConnectionWorksOverARealSocket()
        {
            var heard = new ConcurrentQueue<string>();
            using var server = new TestSocketServer(async (socket, cancel) =>
            {
                var lines = Fixtures.Recording("cooling_failure");
                await Send(socket, Encoding.UTF8.GetBytes(lines[0]), true, cancel);
                await Send(socket, Encoding.UTF8.GetBytes(lines[1]), true, cancel);
                var buffer = new byte[64];
                var request = await socket.ReceiveAsync(new ArraySegment<byte>(buffer), cancel);
                heard.Enqueue(Encoding.UTF8.GetString(buffer, 0, request.Count));
                var close = await socket.ReceiveAsync(new ArraySegment<byte>(buffer), cancel);
                heard.Enqueue(close.MessageType.ToString());
            });
            using var connection = new LiveConnection(LiveConnection.AddressFor(server.Address));
            connection.Start();
            var store = new SnapshotStore();
            var end = DateTime.UtcNow.AddSeconds(10);
            while (store.Latest?.Sequence != 2)
            {
                Assert.That(DateTime.UtcNow, Is.LessThan(end), connection.Problem);
                if (connection.TryDequeue(out var message))
                    store.Apply(message);
                Thread.Sleep(2);
            }
            connection.RequestResync();
            while (heard.Count < 1 && DateTime.UtcNow < end)
                Thread.Sleep(2);
            connection.Dispose();
            while (heard.Count < 2 && DateTime.UtcNow < end)
                Thread.Sleep(2);
            Assert.That(heard, Is.EqualTo(new[] { "resync", "Close" }).AsCollection, "it says goodbye");
        }
    }

    public class FactoryApiTests
    {
        static T Wait<T>(Func<Task<T>> call) => Task.Run(call).GetAwaiter().GetResult();

        static void Wait(Func<Task> call) => Task.Run(call).GetAwaiter().GetResult();

        static async Task Answer(HttpListenerContext context, int status, string body)
        {
            var data = Encoding.UTF8.GetBytes(body);
            context.Response.StatusCode = status;
            await context.Response.OutputStream.WriteAsync(data, 0, data.Length);
            context.Response.Close();
        }

        [Test]
        public void OnlyControlsCarryTheToken()
        {
            var seen = new ConcurrentQueue<string>();
            using var server = new TestServer(async (context, _) =>
            {
                var request = context.Request;
                using var reader = new StreamReader(request.InputStream);
                seen.Enqueue($"{request.HttpMethod} {request.RawUrl} " +
                             $"[{request.Headers["X-Admin-Token"]}] {await reader.ReadToEndAsync()}");
                await Answer(context, 200, Fixtures.Example(request.RawUrl switch
                {
                    "/api/layout" => "layout",
                    "/api/chat" => "chat-answer",
                    _ => "command-accepted",
                }));
            });
            using var api = new FactoryApi(server.Address, () => "secret-token");

            Assert.That(Wait(() => api.GetLayoutAsync(default)).Machines, Has.Count.EqualTo(10));
            Wait(() => api.SetPaceAsync(5, default));
            Wait(() => api.SendCommandAsync(
                new CommandRequest { Action = "StopAsset", AssetId = "CNC-02" }, default));
            Wait(() => api.AskAsync(new ChatRequest { Question = "Why?" }, default));

            Assert.That(seen, Is.EqualTo(new[]
            {
                "GET /api/layout [] ",
                "PUT /api/simulation/pace [secret-token] {\"pace\":5.0}",
                "POST /api/commands [secret-token] " +
                "{\"action\":\"StopAsset\",\"asset_id\":\"CNC-02\"}",
                "POST /api/chat [] {\"question\":\"Why?\"}",
            }));
        }

        [Test]
        public void WithoutATokenNothingIsSent()
        {
            var requests = 0;
            using var server = new TestServer(async (context, _) =>
            {
                Interlocked.Increment(ref requests);
                await Answer(context, 200, "{}");
            });
            using var api = new FactoryApi(server.Address, () => null);
            var error = Assert.Throws<ApiException>(() => Wait(() => api.PauseAsync(default)));
            Assert.That(error.Message, Does.Contain("admin token"));
            Assert.That(requests, Is.Zero);
        }

        [TestCase(409, "{\"detail\":\"a run is being started\"}", "a run is being started")]
        [TestCase(422, "{\"detail\":[{\"msg\":\"Input should be 1, 5 or 10\"}]}",
            "Input should be 1, 5 or 10")]
        [TestCase(401, "{\"detail\":\"wrong token\"}", "refused the admin token")]
        [TestCase(403, "{\"detail\":\"controls are disabled\"}", "controls are disabled")]
        [TestCase(500, "<html>oops</html>", "(500)")]
        [TestCase(503, "[]", "(503)")]
        public void ErrorsAreExplained(int status, string body, string expected)
        {
            using var server = new TestServer((context, _) => Answer(context, status, body));
            using var api = new FactoryApi(server.Address, () => "secret-token");
            var error = Assert.Throws<ApiException>(() => Wait(() => api.PauseAsync(default)));
            Assert.That(error.Status, Is.EqualTo(status));
            Assert.That(error.Message, Does.Contain(expected));
            Assert.That(error.ToString(), Does.Not.Contain("secret-token"));
        }

        [Test]
        public void ARedirectIsNotFollowed()
        {
            var requests = new ConcurrentQueue<string>();
            using var server = new TestServer(async (context, _) =>
            {
                requests.Enqueue(context.Request.RawUrl);
                context.Response.RedirectLocation = "/elsewhere";
                await Answer(context, 307, "");
            });
            using var api = new FactoryApi(server.Address, () => "secret-token");
            Assert.Throws<ApiException>(() => Wait(() => api.PauseAsync(default)));
            Assert.That(requests, Is.EqualTo(new[] { "/api/simulation/pause" }));
        }

        [Test]
        public void AnUnreachableBackendIsExplained()
        {
            using var api = new FactoryApi(new Uri("http://127.0.0.1:1"), () => "secret-token");
            var error = Assert.Throws<ApiException>(() => Wait(() => api.GetLayoutAsync(default)));
            Assert.That(error.Message, Does.StartWith("Can't reach the backend"));
        }

        [Test]
        public void AWrongAnswerIsExplained()
        {
            using var server = new TestServer((context, _) => Answer(context, 200, "{\"a\":1}"));
            using var api = new FactoryApi(server.Address, () => null);
            Assert.Throws<ApiException>(() => Wait(() => api.GetLayoutAsync(default)));
        }
    }
}
