using Factory.Contract;
using UnityEngine.UIElements;

namespace Factory.App
{
    /// <summary>
    /// The place of the assistant. This version of the backend has none, and the panel says so
    /// instead of showing a chat that can't answer.
    /// </summary>
    public sealed class ChatPresenter
    {
        static readonly string[] Questions =
        {
            "Why is CNC-01 in an abnormal state?",
            "Which sensors are abnormal right now, and who is responsible?",
            "What happens downstream if CONV-01 stops?",
            "What did the controller do, and why?",
        };

        readonly StatusIcon _icon;
        readonly Label _status;

        public ChatPresenter(VisualElement root)
        {
            _icon = root.Need<StatusIcon>("chatIcon");
            _status = root.Need<Label>("chatStatus");
            var questions = root.Need<VisualElement>("chatQuestions");
            foreach (var question in Questions)
                questions.Add(Elements.Text("chat-question", question));
            Show(null);
        }

        public string StatusText => _status.text;

        public void Show(AiMode? mode)
        {
            _icon.Shape = IconShape.Unknown;
            _status.text = mode switch
            {
                AiMode.Demo or AiMode.Llm =>
                    "The backend has an assistant, but this version of the app can't talk to it yet.",
                AiMode.Unavailable =>
                    "The backend has no assistant, so questions can't be answered. The simulation, " +
                    "the twin and the graph work without it.",
                _ => "Not known until the backend is connected.",
            };
        }
    }
}
