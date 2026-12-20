using System;
using System.Threading;
using System.Threading.Tasks;
using Factory.Client;
using Factory.Contract;
using UnityEngine;

namespace Factory.App
{
    /// <summary>How to reach a backend. Tests replace it with recorded messages.</summary>
    public sealed class Backend : IDisposable
    {
        const int GoodbyeMs = 300;

        public Backend(ILiveSource live, IFactoryApi api)
        {
            Live = live;
            Api = api;
        }

        public ILiveSource Live { get; }
        public IFactoryApi Api { get; }

        public static Backend At(Uri address, Func<string> token) =>
            new(new LiveConnection(LiveConnection.AddressFor(address)), new FactoryApi(address, token));

        public void Dispose()
        {
            Live.Dispose();
            if (Live is LiveConnection connection)
                connection.Finished.Wait(GoodbyeMs); // otherwise a closing app just drops it
            Api.Dispose();
        }
    }

    /// <summary>
    /// Takes what the background threads have received, keeps the presentation clock and loads the
    /// layout. Everything here runs on the main thread.
    /// </summary>
    public sealed class FactoryConnection
    {
        static readonly TimeSpan LayoutRetry = TimeSpan.FromSeconds(2);

        readonly PresentationClock _clock = new();
        Backend _backend;
        CancellationTokenSource _stop;
        bool _loadingLayout;
        bool _synchronised;
        string _runAnnounced;

        /// <summary>The floor has to be built anew.</summary>
        public event Action<Layout> LayoutLoaded;

        /// <summary>Another run starts. Comes before its first moment.</summary>
        public event Action<RunInfo> RunStarted;

        /// <summary>A committed step arrived. It is shown a moment later.</summary>
        public event Action<Frame> StepArrived;

        /// <summary>Steps may be missing before this one, for example after a reconnect.</summary>
        public event Action<Frame> SnapshotArrived;

        public SnapshotStore Store { get; } = new();
        public Layout Layout { get; private set; }
        public IFactoryApi Api => _backend.Api;
        public ConnectionState State => _backend?.Live.State ?? ConnectionState.Closed;

        /// <summary>Why nothing new arrives, or null.</summary>
        public string Problem => _backend?.Live.Problem ?? LayoutProblem;

        public string LayoutProblem { get; private set; }
        public bool Live => State == ConnectionState.Live;

        /// <summary>
        /// The latest step came through the present connection. After a restart, the backend may only
        /// report its status at first, while the picture is still the old run's.
        /// </summary>
        public bool UpToDate => Live && _synchronised;

        /// <summary>Simulated seconds on the screen.</summary>
        public double Time => _clock.Time;

        /// <summary>Use this backend from now on, and forget the previous one.</summary>
        public void Use(Backend backend)
        {
            Close();
            _backend = backend;
            _stop = new CancellationTokenSource();
            Layout = null;
            LayoutProblem = null;
            _loadingLayout = false;
            _synchronised = false;
            _runAnnounced = null;
            Store.Clear();
            backend.Live.Start();
        }

        public void Close()
        {
            _stop?.Cancel();
            _stop = null;
            _backend?.Dispose();
            _backend = null;
        }

        /// <summary>Takes in what has arrived and moves the clock.</summary>
        /// <returns>False if there is nothing to show yet.</returns>
        public bool Advance(double wallDelta, out Moment moment)
        {
            moment = default;
            if (_backend == null)
                return false;
            if (!Live)
                _synchronised = false;
            while (_backend.Live.TryDequeue(out var message))
            {
                switch (Store.Apply(message))
                {
                    case Applied.Replaced:
                        _synchronised = true;
                        _clock.Reset(Store.Latest.Time);
                        SnapshotArrived?.Invoke(Store.Latest);
                        _ = LoadEventsAsync(_backend.Api, Store.Latest.RunId, _stop.Token);
                        break;
                    case Applied.Added:
                        StepArrived?.Invoke(Store.Latest);
                        break;
                    case Applied.Gap:
                        _backend.Live.RequestResync();
                        break;
                }
            }
            var latest = Store.Latest;
            if (latest == null)
                return false;
            if (Layout?.ConfigVersion != latest.Snapshot.Run.ConfigVersion)
            {
                if (!_loadingLayout)
                    _ = LoadLayoutAsync(_backend.Api, _stop.Token);
                return false;
            }
            if (_runAnnounced != latest.RunId)
            {
                _runAnnounced = latest.RunId;
                RunStarted?.Invoke(latest.Snapshot.Run);
            }
            _clock.Advance(wallDelta, latest.Time, Store.Status.Pace,
                Store.Status.State == RuntimeState.Running, UpToDate, Layout.StepS);
            moment = Store.At(_clock.Time, _clock.Delta, UpToDate);
            return true;
        }

        /// <summary>A snapshot only has the latest events. The timeline also needs the earlier ones.</summary>
        async Task LoadEventsAsync(IFactoryApi api, string runId, CancellationToken cancel)
        {
            try
            {
                var history = await api.GetEventsAsync(runId, cancel);
                if (!cancel.IsCancellationRequested)
                    Store.AddEarlier(runId, history.Events);
            }
            catch (OperationCanceledException)
            {
                // Another backend is used now.
            }
            catch (ApiException error)
            {
                if (!cancel.IsCancellationRequested)
                    Debug.LogWarning("The timeline may lack earlier events: " + error.Message);
            }
        }

        async Task LoadLayoutAsync(IFactoryApi api, CancellationToken cancel)
        {
            _loadingLayout = true;
            try
            {
                var layout = await api.GetLayoutAsync(cancel);
                if (cancel.IsCancellationRequested)
                    return;
                LayoutProblem = null;
                Layout = layout;
                LayoutLoaded?.Invoke(layout);
                // It may belong to a newer configuration than the last message. Then wait for that.
                if (Store.Latest?.Snapshot.Run.ConfigVersion != layout.ConfigVersion)
                    await Task.Delay(LayoutRetry, cancel);
            }
            catch (OperationCanceledException)
            {
                return; // another backend is used now
            }
            catch (Exception error)
            {
                // Anything else than a failed request is a layout that the floor can't be built from.
                if (error is not ApiException)
                    Debug.LogException(error);
                if (!cancel.IsCancellationRequested)
                {
                    Layout = null;
                    LayoutProblem = error.Message;
                }
                await Task.Delay(LayoutRetry, CancellationToken.None);
            }
            finally
            {
                if (!cancel.IsCancellationRequested)
                    _loadingLayout = false;
            }
        }
    }
}
