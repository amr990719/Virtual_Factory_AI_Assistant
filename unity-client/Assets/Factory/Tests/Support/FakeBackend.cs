using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using Factory.App;
using Factory.Client;
using Factory.Contract;

namespace Factory.Tests
{
    /// <summary>
    /// Plays the backend with recorded messages. Records every request, and answers like the real one.
    /// </summary>
    public sealed class FakeBackend : ILiveSource, IFactoryApi
    {
        readonly Queue<LiveMessage> _messages = new();
        readonly Dictionary<string, TaskCompletionSource<bool>> _held = new();

        public ConnectionState State { get; set; } = ConnectionState.Live;
        public string Problem { get; set; }
        public int Resyncs { get; private set; }
        public bool Started { get; private set; }
        public bool Disposed { get; private set; }

        /// <summary>Every request, for example `pace 5`.</summary>
        public List<string> Requests { get; } = new();

        /// <summary>If set, every request fails with it.</summary>
        public ApiException Failure { get; set; }

        public Layout Layout { get; set; } = Fixtures.Layout;
        public CommandStatus Decision { get; set; } = CommandStatus.Applied;
        public CommandRequest LastCommand { get; private set; }
        public FaultRequest LastFault { get; private set; }
        public StartRunRequest LastRun { get; private set; }
        public int LastMaxPoints { get; private set; }

        public Backend AsBackend() => new(this, this);

        public void Send(params LiveMessage[] messages)
        {
            foreach (var message in messages)
                _messages.Enqueue(message);
        }

        void ILiveSource.Start() => Started = true;

        public bool TryDequeue(out LiveMessage message) => _messages.TryDequeue(out message);

        public void RequestResync() => Resyncs++;

        public void Dispose() => Disposed = true;

        // --- REST -----------------------------------------------------------------------------

        /// <summary>Answers to requests that start with this wait until it is released.</summary>
        public void Hold(string request) => _held[request] = new TaskCompletionSource<bool>();

        public void Release(string request) => _held[request].SetResult(true);

        async Task<T> Answer<T>(string request, T answer)
        {
            Requests.Add(request);
            if (_held.TryGetValue(request, out var held))
                await held.Task; // like an answer that was already on its way: cancelling is too late
            return await Now(answer);
        }

        Task<T> Now<T>(T answer)
        {
            return Failure != null ? Task.FromException<T>(Failure) : Task.FromResult(answer);
        }

        public Task<Layout> GetLayoutAsync(CancellationToken cancel) => Answer("layout", Layout);

        public Task<IReadOnlyList<ScenarioInfo>> GetScenariosAsync(CancellationToken cancel) =>
            Answer("scenarios", (IReadOnlyList<ScenarioInfo>)
                ContractJson.Read<List<ScenarioInfo>>(Fixtures.Example("scenarios")));

        public Task<ReadingHistory> GetReadingsAsync(
            string runId, string sensorId, double fromS, int maxPoints, CancellationToken cancel)
        {
            LastMaxPoints = maxPoints;
            return Answer($"readings {sensorId}", new ReadingHistory
            {
                RunId = runId,
                SensorId = sensorId,
                Points = Array.Empty<HistoryPoint>(),
            });
        }

        /// <summary>What happened before the client was connected.</summary>
        public IReadOnlyList<FactoryEvent> Earlier { get; set; } = Array.Empty<FactoryEvent>();

        public Task<EventHistory> GetEventsAsync(string runId, CancellationToken cancel) =>
            Answer("events", new EventHistory { RunId = runId, Events = Earlier });

        public Task<GraphNeighbourhood> GetNeighbourhoodAsync(
            string assetId, CancellationToken cancel) =>
            Answer($"graph {assetId}", ContractJson.Read<GraphNeighbourhood>(
                Fixtures.Example("graph-neighborhood").Replace("CNC-01", assetId)));

        public Task<CommandState> GetCommandAsync(string commandId, CancellationToken cancel) =>
            Answer($"command {commandId}", new CommandState
            {
                CommandId = commandId,
                Status = Decision,
                Reason = Decision == CommandStatus.Rejected ? "interlocks open" : null,
            });

        public AssistantInfo Assistant { get; set; } =
            ContractJson.Read<AssistantInfo>(Fixtures.Example("assistant-info"));

        public ChatAnswer NextAnswer { get; set; } =
            ContractJson.Read<ChatAnswer>(Fixtures.Example("chat-answer"));

        /// <summary>Every question with its context.</summary>
        public List<ChatRequest> Questions { get; } = new();

        public Task<AssistantInfo> GetAssistantInfoAsync(CancellationToken cancel) =>
            Answer("assistant", Assistant);

        public Task<ChatAnswer> AskAsync(ChatRequest request, CancellationToken cancel)
        {
            Questions.Add(request);
            return Answer("ask", NextAnswer);
        }

        public Task StartRunAsync(StartRunRequest request, CancellationToken cancel)
        {
            LastRun = request;
            return Answer("run", true);
        }

        public Task PauseAsync(CancellationToken cancel) => Answer("pause", true);
        public Task ResumeAsync(CancellationToken cancel) => Answer("resume", true);
        public Task StepAsync(CancellationToken cancel) => Answer("step", true);
        public Task SetPaceAsync(double pace, CancellationToken cancel) => Answer($"pace {pace}", true);

        public Task<CommandAccepted> SendCommandAsync(
            CommandRequest request, CancellationToken cancel)
        {
            LastCommand = request;
            return Answer("send", new CommandAccepted { CommandId = "C-1" });
        }

        public Task<CommandAccepted> InjectFaultAsync(FaultRequest request, CancellationToken cancel)
        {
            LastFault = request;
            return Answer("fault", new CommandAccepted { CommandId = "F-1" });
        }

        public int Count(string request) => Requests.Count(r => r == request);
    }
}
