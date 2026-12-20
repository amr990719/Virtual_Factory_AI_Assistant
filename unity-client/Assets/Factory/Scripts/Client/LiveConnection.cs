using System;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using Factory.Contract;

namespace Factory.Client
{
    public enum ConnectionState
    {
        /// <summary>Not started, or disposed.</summary>
        Closed,
        Connecting,

        /// <summary>Messages arrive.</summary>
        Live,

        /// <summary>Lost or refused. `Problem` says why. Tries again by itself.</summary>
        Waiting,

        /// <summary>The backend speaks another version of the contract. Looks again now and then.</summary>
        Incompatible,
    }

    /// <summary>Where live messages come from. Tests use recorded ones.</summary>
    public interface ILiveSource : IDisposable
    {
        ConnectionState State { get; }
        string Problem { get; }

        void Start();

        /// <summary>The next message, oldest first.</summary>
        bool TryDequeue(out LiveMessage message);

        /// <summary>Ask the backend for a whole snapshot.</summary>
        void RequestResync();
    }

    public sealed class LiveConnectionOptions
    {
        /// <summary>The backend sends something at least every 2 s.</summary>
        public TimeSpan Silence { get; init; } = TimeSpan.FromSeconds(5);
        public TimeSpan FirstRetry { get; init; } = TimeSpan.FromSeconds(0.5);
        public TimeSpan LastRetry { get; init; } = TimeSpan.FromSeconds(5);
        public TimeSpan IncompatibleRetry { get; init; } = TimeSpan.FromSeconds(15);
        public TimeSpan ResyncPause { get; init; } = TimeSpan.FromSeconds(1);
        public int MaxQueued { get; init; } = 64;
    }

    /// <summary>
    /// Keeps a WebSocket to the backend open. Receives and decodes on background threads, and hands
    /// immutable messages over in a bounded queue. Never touches Unity.
    /// </summary>
    public sealed class LiveConnection : ILiveSource
    {
        static readonly TimeSpan Patience = TimeSpan.FromSeconds(0.5);

        readonly Uri _address;
        readonly Func<ILiveSocket> _open;
        readonly LiveConnectionOptions _options;
        readonly CancellationTokenSource _stop = new();
        readonly object _lock = new();
        readonly Queue<LiveMessage> _queue = new();

        ConnectionState _state = ConnectionState.Closed;
        string _problem;
        ILiveSocket _socket; // only while it is connected
        bool _worked; // a message arrived through the current connection
        DateTime _lastResync = DateTime.MinValue;
        Task _running;

        public LiveConnection(
            Uri address, Func<ILiveSocket> open = null, LiveConnectionOptions options = null)
        {
            _address = address;
            _open = open ?? (() => new DesktopSocket());
            _options = options ?? new LiveConnectionOptions();
        }

        /// <summary>`ws://host/api/live` for `http://host`.</summary>
        public static Uri AddressFor(Uri backend) => new UriBuilder(backend)
        {
            Scheme = backend.Scheme == Uri.UriSchemeHttps ? "wss" : "ws",
            Path = "/api/live",
        }.Uri;

        public ConnectionState State
        {
            get { lock (_lock) return _state; }
        }

        public string Problem
        {
            get { lock (_lock) return _problem; }
        }

        /// <summary>Completes after `Dispose`, when the socket is closed.</summary>
        public Task Finished => _running ?? Task.CompletedTask;

        public void Start()
        {
            if (_running != null)
                throw new InvalidOperationException("Already started");
            _running = Task.Run(RunAsync);
        }

        public bool TryDequeue(out LiveMessage message)
        {
            lock (_lock)
                return _queue.TryDequeue(out message);
        }

        public void RequestResync()
        {
            ILiveSocket socket;
            lock (_lock)
            {
                var now = DateTime.UtcNow;
                if (_socket == null || now - _lastResync < _options.ResyncPause)
                    return; // a new connection starts with a snapshot anyway
                _lastResync = now;
                socket = _socket;
            }
            _ = SendResyncAsync(socket);
        }

        async Task SendResyncAsync(ILiveSocket socket)
        {
            try
            {
                await socket.SendAsync("resync", _stop.Token).ConfigureAwait(false);
            }
            catch (Exception)
            {
                // The connection is gone. The receiving side notices it and reconnects.
            }
        }

        async Task RunAsync()
        {
            var retry = _options.FirstRetry;
            while (!_stop.IsCancellationRequested)
            {
                Become(ConnectionState.Connecting, Problem);
                var incompatible = false;
                _worked = false;
                try
                {
                    await ConnectAndReceiveAsync().ConfigureAwait(false);
                    if (!_stop.IsCancellationRequested)
                        Become(ConnectionState.Waiting, "The backend closed the connection");
                }
                catch (OperationCanceledException) when (_stop.IsCancellationRequested)
                {
                    break;
                }
                catch (ContractException error)
                {
                    incompatible = error.Incompatible;
                    Become(incompatible ? ConnectionState.Incompatible : ConnectionState.Waiting,
                        error.Message);
                }
                catch (Exception error)
                {
                    Become(ConnectionState.Waiting, Reason(error));
                }
                if (_worked)
                    retry = _options.FirstRetry;
                try
                {
                    await Task.Delay(
                        incompatible ? _options.IncompatibleRetry : retry, _stop.Token).ConfigureAwait(false);
                }
                catch (OperationCanceledException)
                {
                    break;
                }
                retry = Min(retry + retry, _options.LastRetry);
            }
            Become(ConnectionState.Closed, null);
        }

        async Task ConnectAndReceiveAsync()
        {
            using var socket = _open();
            try
            {
                await WithinAsync(
                    cancel => socket.ConnectAsync(_address, cancel),
                    "The backend doesn't answer", TimeSpan.Zero).ConfigureAwait(false);
                // A pending receive can only be cancelled by tearing the connection down. So say
                // goodbye first, which makes the backend close it, and cancel if it doesn't.
                using var goodbye = _stop.Token.Register(() => _ = socket.CloseAsync());
                lock (_lock)
                {
                    _socket = socket;
                    _lastResync = DateTime.MinValue;
                }
                while (true)
                {
                    string text = null;
                    await WithinAsync(
                        async cancel => text = await socket.ReceiveAsync(cancel)
                            .ConfigureAwait(false),
                        "The backend went silent", Patience).ConfigureAwait(false);
                    if (text == null)
                        return; // closed by the backend, or both after `Dispose`
                    var message = ContractJson.ReadMessage(text);
                    _worked = true;
                    Enqueue(message);
                }
            }
            finally
            {
                lock (_lock)
                    _socket = null;
                await socket.CloseAsync().ConfigureAwait(false);
            }
        }

        /// <param name="patience">How long it may still take after `Dispose`.</param>
        async Task WithinAsync(
            Func<CancellationToken, Task> action, string complaint, TimeSpan patience)
        {
            using var limit = new CancellationTokenSource(_options.Silence);
            using var stopping = _stop.Token.Register(() => limit.CancelAfter(patience));
            try
            {
                await action(limit.Token).ConfigureAwait(false);
            }
            catch (Exception) when (limit.IsCancellationRequested && !_stop.IsCancellationRequested)
            {
                throw new TimeoutException(complaint); // sockets report it in different ways
            }
            catch (Exception) when (_stop.IsCancellationRequested)
            {
                throw new OperationCanceledException(_stop.Token);
            }
        }

        void Enqueue(LiveMessage message)
        {
            lock (_lock)
            {
                // Nobody collected them, for example while the app was suspended. The next update
                // then doesn't fit, so the client asks for a snapshot.
                if (_queue.Count >= _options.MaxQueued)
                    _queue.Clear();
                _queue.Enqueue(message);
                _state = ConnectionState.Live;
                _problem = null;
            }
        }

        void Become(ConnectionState state, string problem)
        {
            lock (_lock)
            {
                _state = state;
                _problem = problem;
            }
        }

        static string Reason(Exception error)
        {
            while (error.InnerException != null)
                error = error.InnerException;
            return Clean(error.Message);
        }

        /// <summary>
        /// One line. Windows ends its messages with line breaks, and sometimes with a NUL, which
        /// `Trim` leaves.
        /// </summary>
        public static string Clean(string message) =>
            Regex.Replace(message ?? "", @"[\s\p{C}]+", " ").Trim();

        static TimeSpan Min(TimeSpan a, TimeSpan b) => a < b ? a : b;

        public void Dispose()
        {
            _stop.Cancel(); // the loop ends and closes the socket
        }
    }
}
