using System;
using Factory.Client;
using Factory.Contract;
using UnityEngine;
using UnityEngine.UIElements;

namespace Factory.App
{
    /// <summary>
    /// Puts the application together and drives it: first the connection, then the floor, then the
    /// dashboard, all with the same moment. So the picture and the numbers always agree.
    /// </summary>
    public sealed class FactoryBootstrap : MonoBehaviour
    {
        public const string DefaultAddress = "http://127.0.0.1:8000";

        [SerializeField] FactoryFloor floor;
        [SerializeField] CameraRig rig;
        [SerializeField] SelectionController selection;
        [SerializeField] UIDocument document;

        /// <summary>Tests connect to recorded messages instead.</summary>
        internal static Func<Uri, Func<string>, Backend> Connect { get; set; } = Backend.At;

        public FactoryConnection Connection { get; } = new();
        public Session Session { get; } = new();
        public FactoryFloor Floor => floor;
        public CameraRig Rig => rig;
        public SelectionController Selection => selection;
        public DashboardPresenter Dashboard { get; private set; }

        /// <summary>What was shown last. Only valid if `HasMoment`.</summary>
        public Moment Moment { get; private set; }

        public bool HasMoment { get; private set; }

        internal void Wire(FactoryFloor factoryFloor, CameraRig cameraRig,
            SelectionController selectionController, UIDocument uiDocument)
        {
            floor = factoryFloor;
            rig = cameraRig;
            selection = selectionController;
            document = uiDocument;
        }

        void Start()
        {
            Application.runInBackground = true;
            selection.Initialise(rig, floor);
            Dashboard = new DashboardPresenter(
                document.rootVisualElement, Connection, Session, floor, selection, rig);
            Dashboard.ReconnectRequested += ConnectToBackend;
            Connection.LayoutLoaded += OnLayoutLoaded;
            Connection.RunStarted += OnRunStarted;
            ConnectToBackend();
        }

        void ConnectToBackend()
        {
            HasMoment = false;
            selection.Select(null);
            floor.Demolish();
            Connection.Use(Connect(Session.Address, () => Session.Token));
            Dashboard.OnBackendChanged();
        }

        void OnLayoutLoaded(Layout layout)
        {
            var selected = selection.Selected;
            floor.Build(layout);
            rig.Bounds = floor.Bounds;
            Dashboard.OnLayout(layout);
            selection.Select(null); // everything about it may have changed, for example its limits
            selection.Select(selected);
        }

        void OnRunStarted(RunInfo run)
        {
            floor.ClearRun();
            Dashboard.OnRunStarted(run);
        }

        void Update()
        {
            HasMoment = Connection.Advance(Time.unscaledDeltaTime, out var moment);
            Moment = moment;
            if (HasMoment)
                floor.Render(moment);
            Dashboard.Render(HasMoment ? moment : null);
        }

        void OnDestroy()
        {
            Dashboard?.Dispose();
            Connection.Close();
        }
    }

    /// <summary>What the user entered. Kept in memory only: nothing here is ever saved.</summary>
    public sealed class Session
    {
        public Uri Address { get; private set; } = new(FactoryBootstrap.DefaultAddress);

        /// <summary>The admin token, or null.</summary>
        public string Token { get; set; }

        public Session()
        {
            var arguments = Environment.GetCommandLineArgs();
            var index = Array.IndexOf(arguments, "-factory-url");
            if (index >= 0 && index + 1 < arguments.Length
                           && !TrySetAddress(arguments[index + 1], out var problem))
                Debug.LogWarning($"-factory-url is ignored: {problem}");
        }

        public bool TrySetAddress(string text, out string problem)
        {
            problem = null;
            if (!Uri.TryCreate(text?.Trim(), UriKind.Absolute, out var address)
                || (address.Scheme != Uri.UriSchemeHttp && address.Scheme != Uri.UriSchemeHttps))
                problem = "Enter an address such as " + FactoryBootstrap.DefaultAddress;
            else if (address.Scheme == Uri.UriSchemeHttp && !address.IsLoopback)
                // The token would cross the network in clear text.
                problem = "Another computer needs https://";
            else if (address.UserInfo != "" || address.Query != "" || address.Fragment != "")
                problem = "Enter only the server's address";
            else
                Address = new Uri(address.GetLeftPart(UriPartial.Authority));
            return problem == null;
        }
    }
}
