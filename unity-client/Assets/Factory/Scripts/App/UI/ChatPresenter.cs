using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using Factory.Contract;
using Factory.Client;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine.UIElements;

namespace Factory.App
{
    /// <summary>
    /// Asks the backend's assistant, and shows its answers with their evidence. Who answers is
    /// always visible: a language model planned it, or the demo mode's rules did.
    /// </summary>
    public sealed class ChatPresenter : IDisposable
    {
        const int MaxEntries = 30;
        const float RetryS = 5;
        const int LayoutFrames = 4;

        readonly FactoryConnection _connection;
        readonly Func<string> _selected;
        readonly StatusIcon _icon;
        readonly Label _status;
        readonly ScrollView _messages;
        readonly VisualElement _questionsHeading;
        readonly VisualElement _questions;
        readonly TextField _field;
        readonly Button _button;
        readonly List<VisualElement> _entries = new();

        CancellationTokenSource _stop = new();
        AssistantInfo _info;
        AiMode? _mode;
        string _problem;
        string _sessionId;
        int _contexts; // counts forgotten contexts: an old answer must not bring one back
        bool _loading;
        bool _asking;
        float _nextLoad;
        VisualElement _scrollTo;
        int _scrollFrames;

        /// <param name="selected">The asset that "this machine" means, or null.</param>
        public ChatPresenter(VisualElement root, FactoryConnection connection, Func<string> selected)
        {
            _connection = connection;
            _selected = selected;
            _icon = root.Need<StatusIcon>("chatIcon");
            _status = root.Need<Label>("chatStatus");
            _messages = root.Need<ScrollView>("chatMessages");
            _questionsHeading = root.Need<Label>("chatQuestionsHeading");
            _questions = root.Need<VisualElement>("chatQuestions");
            _field = root.Need<TextField>("chatField");
            _button = root.Need<Button>("chatButton");
            _button.clicked += AskField;
            _field.RegisterCallback<NavigationSubmitEvent>(_ => AskField());
            _status.enableRichText = false;
            ShowStatus();
        }

        public string StatusText => _status.text;
        public bool Asking => _asking;
        public IReadOnlyList<VisualElement> Entries => _entries;

        public void Dispose() => _stop.Cancel();

        /// <summary>Another backend: nothing that was said belongs to it.</summary>
        public void Clear()
        {
            _stop.Cancel();
            _stop = new CancellationTokenSource();
            _info = null;
            _mode = null;
            _problem = null;
            _loading = _asking = false;
            _nextLoad = 0;
            _scrollFrames = 0;
            foreach (var entry in _entries)
                entry.RemoveFromHierarchy();
            _entries.Clear();
            _questions.Clear();
            ForgetContext();
            ShowStatus();
        }

        /// <summary>A new run: "it" must not mean a machine of the last one.</summary>
        public void ForgetContext()
        {
            _sessionId = null;
            _contexts++;
        }

        /// <param name="now">Wall-clock seconds.</param>
        /// <param name="mode">Null while it isn't known.</param>
        public void Render(float now, AiMode? mode)
        {
            FollowScroll();
            if (mode != _mode)
            {
                _mode = mode;
                _info = null;
                _problem = null;
                _nextLoad = 0;
                ShowStatus();
            }
            if (Usable && _info == null && !_loading && now >= _nextLoad)
            {
                _nextLoad = now + RetryS;
                LoadInfo();
            }
        }

        bool Usable => _mode is AiMode.Demo or AiMode.Llm;

        async void LoadInfo()
        {
            var cancel = _stop.Token;
            var mode = _mode;
            _loading = true;
            try
            {
                var info = await _connection.Api.GetAssistantInfoAsync(cancel);
                if (cancel.IsCancellationRequested || mode != _mode)
                    return; // the next Render asks again
                _info = info;
                _problem = info.Problem;
                _questions.Clear();
                foreach (var question in info.SuggestedQuestions ?? Array.Empty<string>())
                    _questions.Add(Suggestion(question));
            }
            catch (OperationCanceledException)
            {
            }
            catch (ApiException error)
            {
                if (mode == _mode)
                    _problem = error.Message;
            }
            finally
            {
                if (!cancel.IsCancellationRequested)
                {
                    _loading = false;
                    ShowStatus();
                }
            }
        }

        void ShowStatus()
        {
            _icon.Shape = !Usable ? IconShape.Unknown : _problem != null ? IconShape.Warning : IconShape.Good;
            _status.text = _mode switch
            {
                AiMode.Demo => _info?.Label ?? "Demo mode: not a language model",
                AiMode.Llm => _info?.Label ?? "A language model plans the queries",
                AiMode.Unavailable =>
                    "The backend has no assistant, so questions can't be answered. The simulation, " +
                    "the twin and the graph work without it.",
                _ => "Not known until the backend is connected.",
            } + (Usable && _problem != null ? $"\n{_problem}" : "");
            _questionsHeading.ShowIf(Usable && _questions.childCount > 0);
            _button.SetEnabled(Usable && !_asking);
            _button.text = _asking ? "Asking" : "Ask";
            _messages.Query<Button>(className: "chat-suggestion")
                .ForEach(b => b.SetEnabled(Usable && !_asking));
        }

        // --- Asking ---------------------------------------------------------------------------

        void AskField()
        {
            var question = _field.value.Trim();
            if (question == "" || !Usable || _asking)
                return;
            _field.value = "";
            Ask(question);
        }

        public async void Ask(string question)
        {
            if (!Usable || _asking)
                return;
            var cancel = _stop.Token;
            var entry = Elements.Box("chat-entry", Plain("chat-asked", question));
            _entries.Add(entry);
            _messages.Add(entry);
            if (_entries.Count > MaxEntries)
            {
                _entries[0].RemoveFromHierarchy();
                _entries.RemoveAt(0);
            }
            var context = _contexts;
            _asking = true;
            ShowStatus();
            ScrollTo(entry);
            try
            {
                var answer = await _connection.Api.AskAsync(new ChatRequest
                {
                    Question = question,
                    SessionId = _sessionId,
                    SelectedAssetId = _selected(),
                }, cancel);
                if (cancel.IsCancellationRequested)
                    return;
                if (context == _contexts) // else a new run began meanwhile
                    _sessionId = answer.SessionId;
                ShowAnswer(entry, answer);
            }
            catch (OperationCanceledException)
            {
            }
            catch (ApiException error)
            {
                if (!cancel.IsCancellationRequested)
                    entry.Add(Plain("problem", "No answer: " + error.Message));
            }
            finally
            {
                if (!cancel.IsCancellationRequested)
                {
                    _asking = false;
                    ShowStatus();
                    ScrollTo(entry);
                }
            }
        }

        /// <summary>
        /// Shows a new answer from its question on. Wrapped text takes a few pictures until the
        /// layout is final. After that the page stays, also when evidence is opened.
        /// </summary>
        void ScrollTo(VisualElement entry)
        {
            _scrollTo = entry;
            _scrollFrames = LayoutFrames;
        }

        void FollowScroll()
        {
            if (_scrollFrames <= 0)
                return;
            _scrollFrames--;
            _messages.scrollOffset = new UnityEngine.Vector2(0, _scrollTo.layout.y);
        }

        // --- The answer -----------------------------------------------------------------------

        void ShowAnswer(VisualElement entry, ChatAnswer answer)
        {
            entry.Add(Plain("chat-text", answer.Answer));
            var icon = new StatusIcon
            {
                Shape = answer.Outcome switch
                {
                    ChatOutcome.Answered => IconShape.Good,
                    ChatOutcome.Refused or ChatOutcome.Unavailable => IconShape.Warning,
                    _ => IconShape.Unknown,
                },
            };
            icon.AddToClassList("icon");
            var by = Plain("note", $"{Outcome(answer.Outcome)}. {answer.Label}");
            by.AddToClassList("grow");
            entry.Add(Elements.Box("chat-by", icon, by));
            Part(entry, "Measured", answer.Observed);
            Part(entry, "Inferred by the twin", answer.Inferred);
            Part(entry, "Known only to the simulator", answer.SimulatorOnly);
            Part(entry, "Please note", answer.Notes);
            foreach (var evidence in answer.Evidence ?? Array.Empty<Evidence>())
                entry.Add(Fold(evidence));
            foreach (var suggestion in answer.Suggestions ?? Array.Empty<string>())
                entry.Add(Suggestion(suggestion));
        }

        static void Part(VisualElement entry, string title, IReadOnlyList<string> lines)
        {
            if (lines == null || lines.Count == 0)
                return;
            entry.Add(Plain("chat-part", title));
            foreach (var line in lines)
                entry.Add(Plain("note", line));
        }

        static string Outcome(ChatOutcome outcome) => outcome switch
        {
            ChatOutcome.Answered => "Answered",
            ChatOutcome.Clarify => "Needs a detail",
            ChatOutcome.Refused => "Refused",
            ChatOutcome.Unsupported => "Can't answer this",
            ChatOutcome.Unavailable => "Not available",
            _ => "Unknown outcome",
        };

        /// <summary>The contents are only built when somebody opens it.</summary>
        static Foldout Fold(Evidence evidence)
        {
            var rows = evidence.RowCount == 1 ? "1 row" : $"{evidence.RowCount} rows";
            var kind = evidence.Kind == EvidenceKind.GeneratedCypher
                ? "Generated query (validated, read-only)"
                : $"Evidence: {evidence.Title}";
            var fold = new Foldout { text = $"{kind}, {rows}", value = false };
            fold.AddToClassList("chat-evidence");
            fold.RegisterValueChangedCallback(e =>
            {
                if (e.target == fold && e.newValue && fold.childCount == 0)
                    Fill(fold, evidence);
            });
            return fold;
        }

        static void Fill(VisualElement fold, Evidence evidence)
        {
            var source = evidence.Source switch
            {
                "postgresql" => "PostgreSQL",
                "neo4j" => "Neo4j",
                "live_state" => "The live state",
                "configuration" => "The factory's configuration",
                var other => other,
            };
            var asOf = evidence.AsOfSequence is { } step
                ? $", complete to step {step}" +
                  (evidence.AsOfTimeS is { } time ? $" ({Texts.Clock(time)})" : "")
                : "";
            var kind = evidence.Kind switch
            {
                EvidenceKind.Template => "a query of the server",
                EvidenceKind.GeneratedCypher => "a query that a language model wrote",
                _ => "a function of the server",
            };
            fold.Add(Plain("note", $"{source}, {kind}{asOf}"));
            if (!string.IsNullOrEmpty(evidence.Query))
                fold.Add(Plain("chat-query", evidence.Query));
            if (evidence.Parameters is { Count: > 0 } parameters)
                fold.Add(Plain("note", "Parameters: " + Line(parameters)));
            var rows = evidence.Rows ?? Array.Empty<JObject>();
            foreach (var row in rows)
                fold.Add(Plain("chat-row", Line(row)));
            if (rows.Count < evidence.RowCount)
                fold.Add(Plain("note", $"Only the first {rows.Count} of {evidence.RowCount} rows are shown."));
        }

        static string Line(JObject values) => string.Join(", ", values.Properties().Select(p =>
            $"{p.Name}: {(p.Value.Type == JTokenType.String ? (string)p.Value : p.Value.ToString(Formatting.None))}"));

        Button Suggestion(string question)
        {
            var button = new Button(() => Ask(question)) { text = question, enableRichText = false };
            button.RemoveFromClassList(Button.ussClassName);
            button.AddToClassList("chat-suggestion");
            button.SetEnabled(Usable && !_asking);
            return button;
        }

        /// <summary>Text from outside is shown as it is, never as markup.</summary>
        static Label Plain(string style, string text)
        {
            var label = Elements.Text(style, text ?? "");
            label.enableRichText = false;
            return label;
        }
    }
}
