using System;
using System.Threading;
using System.Threading.Tasks;
using Factory.Client;
using Factory.Contract;
using UnityEngine;

namespace Factory.App
{
    /// <summary>
    /// Sends what the user wants and reports what became of it. "Accepted" only means that a command
    /// waits for the next step, so this asks until the controller has decided. Nothing on the screen
    /// changes before the backend says so.
    /// </summary>
    public sealed class CommandDesk : IDisposable
    {
        static readonly TimeSpan PollPause = TimeSpan.FromSeconds(0.4);
        static readonly TimeSpan SlowPollPause = TimeSpan.FromSeconds(2);

        /// <summary>After this long, say that it waits, for example while the simulation is paused.</summary>
        internal static TimeSpan Patience { get; } = TimeSpan.FromSeconds(5);

        readonly FactoryConnection _connection;
        readonly Toasts _toasts;
        CancellationTokenSource _stop = new();

        public CommandDesk(FactoryConnection connection, Toasts toasts)
        {
            _connection = connection;
            _toasts = toasts;
        }

        /// <summary>Forget what is still under way, because another backend is used now.</summary>
        public void Restart()
        {
            _stop.Cancel();
            _stop = new CancellationTokenSource();
        }

        public void Dispose() => _stop.Cancel();

        /// <summary>A control that takes effect at once.</summary>
        public async void Do(string done, Func<IFactoryApi, CancellationToken, Task> request)
        {
            var cancel = _stop.Token;
            await Try(async () =>
            {
                await request(_connection.Api, cancel);
                if (done != null && !cancel.IsCancellationRequested)
                    _toasts.Show(IconShape.Good, done);
            }, cancel);
        }

        /// <summary>A command that the controller decides about at the next step.</summary>
        public async void Send(
            string what, Func<IFactoryApi, CancellationToken, Task<CommandAccepted>> request)
        {
            var cancel = _stop.Token;
            var api = _connection.Api;
            var run = _connection.Store.Latest?.RunId;
            await Try(async () =>
            {
                var accepted = await request(api, cancel);
                var since = DateTime.UtcNow;
                var told = false;
                while (true)
                {
                    await Task.Delay(told ? SlowPollPause : PollPause, cancel);
                    var ended = _connection.Store.Latest?.RunId != run;
                    try
                    {
                        var state = await api.GetCommandAsync(accepted.CommandId, cancel);
                        if (state.Status is CommandStatus.Applied or CommandStatus.Rejected)
                        {
                            Report(what, state);
                            return;
                        }
                    }
                    catch (ApiException error) when (error.Status is 0 or 404 or >= 500)
                    {
                        // Not stored before its step, or the backend can't answer just now.
                    }
                    if (ended)
                    {
                        _toasts.Show(IconShape.Warning, $"{what}: the run ended before it was decided");
                        return;
                    }
                    if (told || DateTime.UtcNow - since < Patience)
                        continue;
                    told = true;
                    _toasts.Show(IconShape.Waiting, $"{what}: waits for the next step");
                }
            }, cancel);
        }

        void Report(string what, CommandState state)
        {
            if (state.Status == CommandStatus.Applied)
                _toasts.Show(IconShape.Good, $"{what}: done");
            else
                _toasts.Show(IconShape.Warning, $"{what}: refused. {state.Reason}");
        }

        async Task Try(Func<Task> work, CancellationToken cancel)
        {
            try
            {
                await work();
            }
            catch (OperationCanceledException)
            {
                // Nobody waits for it any more.
            }
            catch (ApiException error)
            {
                if (!cancel.IsCancellationRequested)
                    _toasts.Show(IconShape.Critical, error.Message);
            }
            catch (Exception error)
            {
                Debug.LogException(error);
            }
        }
    }
}
