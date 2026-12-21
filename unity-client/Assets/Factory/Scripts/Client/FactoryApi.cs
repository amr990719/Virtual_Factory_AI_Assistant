using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Net.Http;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Factory.Contract;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace Factory.Client
{
    /// <summary>A request failed. The message can be shown to the user.</summary>
    public sealed class ApiException : Exception
    {
        public ApiException(string message, int status = 0, Exception inner = null)
            : base(message, inner) => Status = status;

        /// <summary>The HTTP status, or 0 if there was no answer.</summary>
        public int Status { get; }
    }

    /// <summary>The REST side of the backend.</summary>
    public interface IFactoryApi : IDisposable
    {
        Task<Layout> GetLayoutAsync(CancellationToken cancel);
        Task<IReadOnlyList<ScenarioInfo>> GetScenariosAsync(CancellationToken cancel);

        /// <summary>Samples later than `fromS`, averaged if there are more than `maxPoints`.</summary>
        Task<ReadingHistory> GetReadingsAsync(
            string runId, string sensorId, double fromS, int maxPoints, CancellationToken cancel);

        /// <summary>The run's newest events, without the evaluations of rules.</summary>
        Task<EventHistory> GetEventsAsync(string runId, CancellationToken cancel);

        Task<GraphNeighbourhood> GetNeighbourhoodAsync(string assetId, CancellationToken cancel);
        Task<CommandState> GetCommandAsync(string commandId, CancellationToken cancel);
        Task<AssistantInfo> GetAssistantInfoAsync(CancellationToken cancel);

        /// <summary>The assistant only reads, so it needs no token.</summary>
        Task<ChatAnswer> AskAsync(ChatRequest request, CancellationToken cancel);

        // These change something and need the admin token.
        Task StartRunAsync(StartRunRequest request, CancellationToken cancel);
        Task PauseAsync(CancellationToken cancel);
        Task ResumeAsync(CancellationToken cancel);
        Task StepAsync(CancellationToken cancel);
        Task SetPaceAsync(double pace, CancellationToken cancel);
        Task<CommandAccepted> SendCommandAsync(CommandRequest request, CancellationToken cancel);
        Task<CommandAccepted> InjectFaultAsync(FaultRequest request, CancellationToken cancel);
    }

    public sealed class FactoryApi : IFactoryApi
    {
        const string TokenHeader = "X-Admin-Token";

        /// <summary>All but `RuleEvaluated`, which would crowd out the others.</summary>
        static readonly string[] EventTypes =
        {
            "AlertRaised",
            "AlertCleared",
            "HealthChanged",
            "EpisodeOpened",
            "EpisodeClosed",
            "ControlDecision",
            "CommandRejected",
            "WorkOrderChanged",
            "MaintenanceProgress",
            "RestartEvaluated",
        };

        const int MaxAnswerBytes = 8 * 1024 * 1024;

        static readonly TimeSpan Patience = TimeSpan.FromSeconds(15);

        /// <summary>Longer than the backend may wait for a model, so that its own answer arrives.</summary>
        static readonly TimeSpan ChatPatience = TimeSpan.FromSeconds(130);

        readonly HttpClient _http;
        readonly Func<string> _token;

        /// <param name="backend">For example http://127.0.0.1:8000.</param>
        /// <param name="token">Asked for every control, so that nothing keeps a copy.</param>
        public FactoryApi(Uri backend, Func<string> token)
        {
            _token = token;
            // No redirects: they could carry the token to another server.
            var handler = new HttpClientHandler { AllowAutoRedirect = false, UseProxy = false };
            _http = new HttpClient(handler)
            {
                BaseAddress = backend,
                Timeout = Timeout.InfiniteTimeSpan, // every request has its own
                MaxResponseContentBufferSize = MaxAnswerBytes,
            };
        }

        public async Task<Layout> GetLayoutAsync(CancellationToken cancel) =>
            Decode(await SendAsync(HttpMethod.Get, "api/layout", null, false, cancel)
                .ConfigureAwait(false), ContractJson.ReadLayout);

        public async Task<IReadOnlyList<ScenarioInfo>> GetScenariosAsync(CancellationToken cancel) =>
            await GetAsync<List<ScenarioInfo>>("api/scenarios", cancel).ConfigureAwait(false);

        public Task<ReadingHistory> GetReadingsAsync(
            string runId, string sensorId, double fromS, int maxPoints,
            CancellationToken cancel) =>
            GetAsync<ReadingHistory>(
                $"api/history/readings?run_id={Uri.EscapeDataString(runId)}" +
                $"&sensor_id={Uri.EscapeDataString(sensorId)}&max_points={maxPoints}" +
                $"&from_s={fromS.ToString("R", CultureInfo.InvariantCulture)}", cancel);

        public Task<EventHistory> GetEventsAsync(string runId, CancellationToken cancel) =>
            GetAsync<EventHistory>(
                $"api/history/events?run_id={Uri.EscapeDataString(runId)}" +
                $"&limit={SnapshotStore.MaxEvents}" +
                string.Concat(EventTypes.Select(type => "&event_type=" + type)), cancel);

        public Task<GraphNeighbourhood> GetNeighbourhoodAsync(
            string assetId, CancellationToken cancel) =>
            GetAsync<GraphNeighbourhood>(
                $"api/graph/neighborhood?asset_id={Uri.EscapeDataString(assetId)}", cancel);

        public Task<CommandState> GetCommandAsync(string commandId, CancellationToken cancel) =>
            GetAsync<CommandState>($"api/commands/{Uri.EscapeDataString(commandId)}", cancel);

        public Task<AssistantInfo> GetAssistantInfoAsync(CancellationToken cancel) =>
            GetAsync<AssistantInfo>("api/chat/info", cancel);

        public async Task<ChatAnswer> AskAsync(ChatRequest request, CancellationToken cancel) =>
            Decode(await SendAsync(HttpMethod.Post, "api/chat", request, false, cancel, ChatPatience)
                .ConfigureAwait(false), ContractJson.Read<ChatAnswer>);

        public Task StartRunAsync(StartRunRequest request, CancellationToken cancel) =>
            ControlAsync(HttpMethod.Post, "api/runs", request, cancel);

        public Task PauseAsync(CancellationToken cancel) =>
            ControlAsync(HttpMethod.Post, "api/simulation/pause", null, cancel);

        public Task ResumeAsync(CancellationToken cancel) =>
            ControlAsync(HttpMethod.Post, "api/simulation/resume", null, cancel);

        public Task StepAsync(CancellationToken cancel) =>
            ControlAsync(HttpMethod.Post, "api/simulation/step", null, cancel);

        public Task SetPaceAsync(double pace, CancellationToken cancel) =>
            ControlAsync(HttpMethod.Put, "api/simulation/pace", new PaceRequest { Pace = pace },
                cancel);

        public async Task<CommandAccepted> SendCommandAsync(
            CommandRequest request, CancellationToken cancel) =>
            Decode(await ControlAsync(HttpMethod.Post, "api/commands", request, cancel)
                .ConfigureAwait(false), ContractJson.Read<CommandAccepted>);

        public async Task<CommandAccepted> InjectFaultAsync(
            FaultRequest request, CancellationToken cancel) =>
            Decode(await ControlAsync(HttpMethod.Post, "api/faults", request, cancel)
                .ConfigureAwait(false), ContractJson.Read<CommandAccepted>);

        async Task<T> GetAsync<T>(string path, CancellationToken cancel) where T : class =>
            Decode(await SendAsync(HttpMethod.Get, path, null, false, cancel)
                .ConfigureAwait(false), ContractJson.Read<T>);

        Task<string> ControlAsync(
            HttpMethod method, string path, object body, CancellationToken cancel) =>
            SendAsync(method, path, body, true, cancel);

        async Task<string> SendAsync(
            HttpMethod method, string path, object body, bool control, CancellationToken cancel,
            TimeSpan? patience = null)
        {
            using var request = new HttpRequestMessage(method, path);
            if (body != null)
                request.Content = new StringContent(
                    ContractJson.Write(body), Encoding.UTF8, "application/json");
            if (control)
            {
                var token = _token();
                if (string.IsNullOrEmpty(token))
                    throw new ApiException("Enter the admin token in the settings first", 401);
                if (!request.Headers.TryAddWithoutValidation(TokenHeader, token))
                    throw new ApiException("The admin token has characters that can't be sent", 401);
            }
            using var limit = CancellationTokenSource.CreateLinkedTokenSource(cancel);
            limit.CancelAfter(patience ?? Patience);
            try
            {
                using var answer = await _http.SendAsync(request, limit.Token).ConfigureAwait(false);
                var text = await answer.Content.ReadAsStringAsync().ConfigureAwait(false);
                if (!answer.IsSuccessStatusCode)
                    throw new ApiException(
                        Explain((int)answer.StatusCode, text), (int)answer.StatusCode);
                return text;
            }
            catch (OperationCanceledException error) when (!cancel.IsCancellationRequested)
            {
                throw new ApiException("The backend didn't answer in time", inner: error);
            }
            catch (HttpRequestException error)
            {
                throw new ApiException(
                    "Can't reach the backend: " + LiveConnection.Clean((error.InnerException ?? error).Message),
                    inner: error);
            }
        }

        static T Decode<T>(string json, Func<string, T> read)
        {
            try
            {
                return read(json);
            }
            catch (ContractException error)
            {
                throw new ApiException(error.Message, inner: error);
            }
        }

        /// <summary>FastAPI puts a text or a list of validation errors into `detail`.</summary>
        static string Explain(int status, string body)
        {
            if (status == 401)
                return "The backend refused the admin token";
            try
            {
                var detail = JObject.Parse(body)["detail"];
                if (detail is JValue { Type: JTokenType.String } text)
                    return (string)text;
                if (detail is JArray { Count: > 0 } errors && errors[0] is JObject first)
                    return (string)first["msg"] ?? $"The backend refused the request ({status})";
            }
            catch (Exception error) when (error is JsonException or ArgumentException)
            {
                // Not JSON, for example from a proxy.
            }
            return $"The backend answered with an error ({status})";
        }

        public void Dispose() => _http.Dispose();
    }
}
