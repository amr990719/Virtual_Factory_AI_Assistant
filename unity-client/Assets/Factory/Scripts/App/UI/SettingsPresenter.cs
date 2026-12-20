using System;
using UnityEngine.UIElements;

namespace Factory.App
{
    /// <summary>The backend's address and the admin token, which stays in memory.</summary>
    public sealed class SettingsPresenter
    {
        readonly Session _session;
        readonly VisualElement _dialog;
        readonly TextField _address;
        readonly TextField _token;
        readonly Label _problem;

        public SettingsPresenter(VisualElement root, Session session)
        {
            _session = session;
            _dialog = root.Need<VisualElement>("settings");
            _address = root.Need<TextField>("addressField");
            _token = root.Need<TextField>("tokenField");
            _problem = root.Need<Label>("settingsProblem");
            root.Need<Button>("settingsButton").clicked += Open;
            root.Need<Button>("settingsCancel").clicked += Close;
            root.Need<Button>("settingsApply").clicked += Apply;
            _dialog.RegisterCallback<NavigationCancelEvent>(_ => Close());
            _dialog.RegisterCallback<NavigationSubmitEvent>(e =>
            {
                if (e.target is not Button)
                    Apply();
            });
        }

        /// <summary>The address changed, so connect again.</summary>
        public event Action ReconnectRequested;

        public bool IsOpen => _dialog.IsShown();

        public void Open()
        {
            _address.value = _session.Address.GetLeftPart(UriPartial.Authority);
            _token.value = _session.Token ?? "";
            _problem.ShowIf(false);
            _dialog.ShowIf(true);
            _token.Focus();
        }

        public void Close()
        {
            _token.value = "";
            _dialog.ShowIf(false);
        }

        void Apply()
        {
            var before = _session.Address;
            if (!_session.TrySetAddress(_address.value, out var problem))
            {
                _problem.text = problem;
                _problem.ShowIf(true);
                return;
            }
            var moved = _session.Address != before;
            // The old server's token is nothing for another one, unless it was entered with it.
            var token = _token.value.Trim();
            _session.Token = token == "" || (moved && token == _session.Token) ? null : token;
            Close();
            if (moved)
                ReconnectRequested?.Invoke();
        }
    }
}
