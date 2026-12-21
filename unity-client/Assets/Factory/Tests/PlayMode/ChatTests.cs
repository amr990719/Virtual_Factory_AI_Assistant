using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using Factory.App;
using Factory.Client;
using Factory.Contract;
using Newtonsoft.Json.Linq;
using NUnit.Framework;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using UnityEngine.UIElements;
using Button = UnityEngine.UIElements.Button;

namespace Factory.Tests
{
    /// <summary>The assistant's panel, with recorded and made-up answers.</summary>
    public class ChatTests
    {
        const string Generated =
            "MATCH (a:Alert {run_id: $run_id})\nRETURN a.alert_id AS id LIMIT 50";

        FakeBackend _backend;
        FactoryBootstrap _app;

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            _backend = new FakeBackend();
            FactoryBootstrap.Connect = (_, _) => _backend.AsBackend();
            yield return SceneManager.LoadSceneAsync("Factory");
            _app = UnityEngine.Object.FindAnyObjectByType<FactoryBootstrap>();
            yield return null;
        }

        [TearDown]
        public void TearDown() => FactoryBootstrap.Connect = Backend.At;

        VisualElement Root => _app.Dashboard.Root;
        ChatPresenter Chat => _app.Dashboard.Chat;
        Button AskButton => Root.Q<Button>("chatButton");

        static IEnumerator Until(Func<bool> condition, string what)
        {
            var end = Time.realtimeSinceStartup + 5;
            while (!condition())
            {
                if (Time.realtimeSinceStartup > end)
                    Assert.Fail("Waited in vain: " + what);
                yield return null;
            }
        }

        static LiveMessage Status(AiMode mode)
        {
            var message = JObject.Parse(Fixtures.Example("status-message"));
            message["status"]["ai_mode"] = mode.ToString().ToUpperInvariant();
            return ContractJson.ReadMessage(message.ToString());
        }

        IEnumerator Open(AiMode mode, string scenario = "cooling_failure")
        {
            _backend.Send(Fixtures.SnapshotAt(scenario, 361), Status(mode));
            yield return Until(() => _app.HasMoment, "the first step");
            Press(Root.Q<Button>("assistantTab"));
            yield return null;
            yield return null;
        }

        static void Press(VisualElement target)
        {
            Assert.That(target.enabledInHierarchy, Is.True, target.name);
            using var submit = NavigationSubmitEvent.GetPooled();
            submit.target = target;
            target.SendEvent(submit);
        }

        IEnumerator Ask(string question)
        {
            var count = Chat.Entries.Count;
            Root.Q<TextField>("chatField").value = question;
            Press(AskButton);
            yield return Until(() => Chat.Entries.Count > count && !Chat.Asking, question);
        }

        static IEnumerator Frames(int count)
        {
            for (var i = 0; i < count; i++)
                yield return null;
        }

        static List<string> Texts(VisualElement element) => element.Query<Label>().ToList()
            .Where(l => l.resolvedStyle.display != DisplayStyle.None).Select(l => l.text).ToList();

        static List<string> Suggestions(VisualElement element) =>
            element.Query<Button>(className: "chat-suggestion").ToList().Select(b => b.text).ToList();

        [UnityTest]
        public IEnumerator WhoAnswersIsAlwaysVisible()
        {
            yield return Open(AiMode.Demo);
            yield return Until(() => Chat.StatusText.Contains("not a language model"), "the mode");
            Assert.That(Root.Q<Label>("aiModeValue").text, Is.EqualTo("demo mode"));
            Assert.That(Suggestions(Root), Is.EqualTo(_backend.Assistant.SuggestedQuestions));
            Press(Root.Q<Button>("assetTab"));
            yield return null;
            Assert.That(Root.Q<Label>("aiModeValue").resolvedStyle.display,
                Is.EqualTo(DisplayStyle.Flex), "also with another tab open");
        }

        [UnityTest]
        public IEnumerator WithoutAnAssistantNothingCanBeAsked()
        {
            yield return Open(AiMode.Unavailable);
            Assert.That(Chat.StatusText, Does.Contain("no assistant"));
            Assert.That(AskButton.enabledSelf, Is.False);
            Chat.Ask("Why was CNC-01 stopped?");
            yield return null;
            Assert.That(_backend.Questions, Is.Empty);
            Assert.That(_backend.Count("assistant"), Is.Zero);
        }

        [UnityTest]
        public IEnumerator AnAnswerIsShownWithItsEvidence()
        {
            yield return Open(AiMode.Demo);
            Press(Root.Q<Button>("asset-CNC-01"));
            Press(Root.Q<Button>("assistantTab"));
            yield return Ask("Why was this machine stopped?");
            var asked = _backend.Questions.Single();
            Assert.That(asked.Question, Is.EqualTo("Why was this machine stopped?"));
            Assert.That(asked.SelectedAssetId, Is.EqualTo("CNC-01"));
            Assert.That(asked.SessionId, Is.Null);

            var answer = _backend.NextAnswer;
            var entry = Chat.Entries.Single();
            var texts = Texts(entry);
            Assert.That(texts, Does.Contain("Why was this machine stopped?"));
            Assert.That(texts, Does.Contain(answer.Answer));
            Assert.That(texts, Has.Some.Contains(answer.Label));
            Assert.That(texts, Is.SupersetOf(answer.Observed.Concat(answer.Inferred)));
            Assert.That(texts[texts.IndexOf(answer.Observed[0]) - 1], Is.EqualTo("Measured"));
            Assert.That(texts[texts.IndexOf(answer.Inferred[0]) - 1], Is.EqualTo("Inferred by the twin"));

            var folds = entry.Query<Foldout>().ToList();
            Assert.That(folds, Has.Count.EqualTo(answer.Evidence.Count));
            for (var i = 0; i < folds.Count; i++)
            {
                var evidence = answer.Evidence[i];
                Assert.That(folds[i].value, Is.False, "closed at first");
                Assert.That(folds[i].text, Does.Contain(evidence.Title));
                folds[i].value = true;
                yield return null;
                var inside = Texts(folds[i].contentContainer);
                Assert.That(inside, Does.Contain(evidence.Query));
                Assert.That(inside, Has.Some.StartsWith("Parameters: ")
                    .And.Some.Contains(answer.RunId));
                Assert.That(folds[i].contentContainer.Query(className: "chat-row").ToList(),
                    Has.Count.EqualTo(evidence.Rows.Count));
                Assert.That(inside[0], Does.Contain("step 361"));
            }
        }

        [UnityTest]
        public IEnumerator AGeneratedQueryIsLabelledAndShown()
        {
            _backend.Assistant = new AssistantInfo
            {
                Mode = AiMode.Llm, Label = "LLM mode: scripted", Model = "scripted",
                SuggestedQuestions = new[] { "Why?" },
            };
            _backend.NextAnswer = new ChatAnswer
            {
                SessionId = "S", Mode = AiMode.Llm, Outcome = ChatOutcome.Answered,
                Label = "Generated query (validated, read-only)",
                Answer = "2 rows <b>as they are</b>",
                Notes = new[] { "A model wrote this query." },
                SimulatorOnly = new[] { "An operator injected a fault." },
                Evidence = new[]
                {
                    new Evidence
                    {
                        Source = "neo4j", Kind = EvidenceKind.GeneratedCypher, Title = "Generated",
                        Query = Generated, RowCount = 60, AsOfSequence = 361,
                        Parameters = new JObject { ["run_id"] = "R" },
                        Rows = new[]
                        {
                            new JObject { ["id"] = "AL-0001", ["value"] = 1.5 },
                            new JObject { ["id"] = "AL-0002", ["value"] = null },
                        },
                    },
                },
            };
            yield return Open(AiMode.Llm);
            yield return Until(() => Chat.StatusText == "LLM mode: scripted", "the mode");
            Assert.That(Root.Q<Label>("aiModeValue").text, Is.EqualTo("language model"));
            yield return Ask("Which alerts are there?");
            var fold = Chat.Entries.Single().Q<Foldout>();
            Assert.That(fold.text, Is.EqualTo("Generated query (validated, read-only), 60 rows"));
            fold.value = true;
            yield return null;
            var texts = Texts(Chat.Entries.Single());
            Assert.That(texts, Does.Contain(Generated));
            Assert.That(texts, Does.Contain("Parameters: run_id: R"));
            Assert.That(texts, Does.Contain("id: AL-0001, value: 1.5"));
            Assert.That(texts, Does.Contain("id: AL-0002, value: null"));
            Assert.That(texts, Does.Contain("Only the first 2 of 60 rows are shown."));
            Assert.That(texts, Does.Contain("Known only to the simulator"));
            var text = Chat.Entries.Single().Query<Label>().Where(l => l.text.StartsWith("2 rows")).First();
            Assert.That(text.enableRichText, Is.False, "text from outside is no markup");
        }

        [UnityTest]
        public IEnumerator FollowUpsKeepTheSessionUntilANewRunStarts()
        {
            yield return Open(AiMode.Demo);
            var first = _backend.NextAnswer.SessionId;
            yield return Ask("Why was CNC-01 stopped?");
            yield return Ask("Who is responsible for it?");
            Assert.That(_backend.Questions.Select(q => q.SessionId), Is.EqualTo(new[] { null, first }));
            _backend.Send(Fixtures.SnapshotAt("conveyor_jam", 5), Status(AiMode.Demo));
            yield return Until(() => _app.Moment.From.RunId.EndsWith("conveyor_jam"), "the new run");
            yield return Ask("Who is responsible for it?");
            Assert.That(_backend.Questions.Last().SessionId, Is.Null);
            Assert.That(Chat.Entries, Has.Count.EqualTo(3), "earlier answers stay readable");
        }

        [UnityTest]
        public IEnumerator AnAnswerThatArrivesInTheNextRunDoesntCarryItsContextOver()
        {
            yield return Open(AiMode.Demo);
            _backend.Hold("ask");
            Chat.Ask("Why was CNC-01 stopped?");
            yield return null;
            _backend.Send(Fixtures.SnapshotAt("conveyor_jam", 5), Status(AiMode.Demo));
            yield return Until(() => _app.Moment.From.RunId.EndsWith("conveyor_jam"), "the new run");
            _backend.Release("ask");
            yield return Until(() => !Chat.Asking, "the answer");
            yield return Ask("Who is responsible for it?");
            Assert.That(_backend.Questions.Last().SessionId, Is.Null);
        }

        [UnityTest]
        public IEnumerator ALateDescriptionOfTheOldModeIsIgnored()
        {
            _backend.Hold("assistant");
            yield return Open(AiMode.Demo);
            yield return Until(() => _backend.Count("assistant") == 1, "the first request");
            _backend.Send(Status(AiMode.Llm));
            yield return Until(() => Chat.StatusText.Contains("language model plans"), "the new mode");
            var old = _backend.Assistant;
            _backend.Release("assistant");
            _backend.Assistant = new AssistantInfo
            {
                Mode = AiMode.Llm, Label = "LLM mode: test", SuggestedQuestions = old.SuggestedQuestions,
            };
            yield return Until(() => Chat.StatusText == "LLM mode: test", "the new description");
            Assert.That(_backend.Count("assistant"), Is.EqualTo(2));
        }

        [UnityTest]
        public IEnumerator OneQuestionAtATimeAndSuggestionsCanBePressed()
        {
            _backend.NextAnswer = new ChatAnswer
            {
                SessionId = "S", Mode = AiMode.Demo, Outcome = ChatOutcome.Clarify,
                Label = "Demo mode", Answer = "Which one?", Suggestions = new[] { "Where is CNC-02?" },
            };
            yield return Open(AiMode.Demo);
            yield return Until(() => Suggestions(Root).Count > 0, "the suggestions");
            _backend.Hold("ask");
            Press(Root.Q("chatQuestions").Q<Button>());
            yield return null;
            Assert.That(Chat.Asking && !AskButton.enabledSelf, Is.True);
            Chat.Ask("Another?");
            _backend.Release("ask");
            yield return Until(() => !Chat.Asking, "the answer");
            Assert.That(_backend.Questions.Single().Question,
                Is.EqualTo(_backend.Assistant.SuggestedQuestions[0]));
            Assert.That(Texts(Chat.Entries.Single()), Has.Some.StartsWith("Needs a detail"));
            Press(Chat.Entries.Single().Q<Button>(className: "chat-suggestion"));
            yield return Until(() => Chat.Entries.Count == 2 && !Chat.Asking, "the second answer");
            Assert.That(_backend.Questions.Last().Question, Is.EqualTo("Where is CNC-02?"));
        }

        [UnityTest]
        public IEnumerator ALongAnswerIsReadFromItsQuestionOnAndTheModeStaysReadable()
        {
            _backend.NextAnswer = new ChatAnswer
            {
                SessionId = "S", Mode = AiMode.Demo, Outcome = ChatOutcome.Answered, Label = "Demo",
                Answer = "Long.", Evidence = _backend.NextAnswer.Evidence,
                Notes = Enumerable.Range(0, 60).Select(i => $"note {i}").ToArray(),
            };
            yield return Open(AiMode.Demo);
            yield return Until(() => Suggestions(Root).Count > 0, "the suggestions");
            var list = Root.Q<ScrollView>("chatMessages");
            var status = Root.Q(className: "chat-status").layout.height;
            for (var i = 0; i < 2; i++)
            {
                yield return Ask("Why?");
                yield return Frames(8);
                var top = Chat.Entries.Last().worldBound.y - list.contentViewport.worldBound.y;
                Assert.That(top, Is.InRange(-1f, 12f), "the question is at the top");
            }
            Assert.That(Root.Q(className: "chat-status").layout.height, Is.EqualTo(status).Within(1));
            var before = list.scrollOffset.y / 2; // the reader scrolls back
            list.scrollOffset = new Vector2(0, before);
            Chat.Entries.Last().Query<Foldout>().First().value = true;
            yield return Frames(8);
            Assert.That(list.scrollOffset.y, Is.EqualTo(before).Within(1), "opening evidence");
        }

        [UnityTest]
        public IEnumerator AFailureIsSaidAndTheNextQuestionWorks()
        {
            yield return Open(AiMode.Demo);
            _backend.Failure = new ApiException("too many questions, wait a minute", 429);
            yield return Ask("Why?");
            Assert.That(Texts(Chat.Entries[0]), Does.Contain("No answer: too many questions, wait a minute"));
            _backend.Failure = null;
            yield return Ask("Why?");
            Assert.That(Texts(Chat.Entries[1]), Does.Contain(_backend.NextAnswer.Answer));
        }

        [UnityTest]
        public IEnumerator AnAnswerFromAnotherBackendIsDropped()
        {
            yield return Open(AiMode.Demo);
            _backend.Hold("ask");
            Chat.Ask("Why?");
            yield return null;
            Chat.Clear();
            _backend.Release("ask");
            yield return null;
            yield return null;
            Assert.That(Chat.Entries, Is.Empty);
            Assert.That(Chat.Asking, Is.False);
            yield return Ask("Why?");
            Assert.That(_backend.Questions.Last().SessionId, Is.Null);
        }
    }
}
