using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Threading;
using Factory.Client;
using Factory.Contract;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.UIElements;

namespace Factory.App
{
    /// <summary>
    /// What the knowledge graph says about the selected asset. The graph follows the simulation with
    /// a delay, so the panel says how old the picture is.
    /// </summary>
    public sealed class GraphPanelPresenter : IDisposable
    {
        const float RefreshS = 2.5f;

        static readonly (string Style, string Name, string[] Labels)[] Groups =
        {
            ("graph-group-machine", "Machines and parts of them", new[] { "Machine", "Component" }),
            ("graph-group-place", "Places and people", new[] { "Area", "Factory", "Engineer" }),
            ("graph-group-sensor", "Sensors", new[] { "Sensor" }),
            ("graph-group-failure", "Failure modes", new[] { "FailureMode" }),
            ("graph-group-current", "This run", new[]
                { "MachineState", "Alert", "WorkOrder", "ControlAction", "SimulationRun" }),
        };

        readonly FactoryConnection _connection;
        readonly VisualElement _page;
        readonly Label _title;
        readonly Label _asOf;
        readonly Label _empty;
        readonly GraphDiagram _diagram = new();
        readonly VisualElement _canvas;
        readonly VisualElement _legend;
        readonly VisualElement _details;
        readonly Label _nodeTitle;
        readonly Label _nodeText;

        CancellationTokenSource _stop = new();
        GraphNeighbourhood _shown;
        string _asset;
        string _chosen;
        float _nextLoad;
        bool _loading;

        public GraphPanelPresenter(VisualElement root, FactoryConnection connection)
        {
            _connection = connection;
            _page = root.Need<VisualElement>("graphPage");
            _title = root.Need<Label>("graphTitle");
            _asOf = root.Need<Label>("graphAsOf");
            _empty = root.Need<Label>("graphEmpty");
            _canvas = root.Need<VisualElement>("graphCanvas");
            _legend = root.Need<VisualElement>("graphLegend");
            _details = root.Need<VisualElement>("graphDetails");
            _nodeTitle = root.Need<Label>("graphNodeTitle");
            _nodeText = root.Need<Label>("graphNodeText");
            _canvas.Add(_diagram);
            _diagram.NodeClicked += Choose;
            foreach (var (style, name, _) in Groups)
            {
                var dot = Elements.Box("graph-legend-dot");
                dot.AddToClassList(style);
                _legend.Add(Elements.Box("graph-legend-entry", dot, new Label(name)));
            }
        }

        /// <summary>Another machine was clicked in the diagram.</summary>
        public event Action<string> AssetChosen;

        public GraphNeighbourhood Shown => _shown;
        public string AsOfText => _asOf.text;
        public string DetailText => _nodeText.text;
        internal GraphDiagram Diagram => _diagram;

        public void Dispose() => _stop.Cancel();

        internal static string StyleOf(string label)
        {
            foreach (var (style, _, labels) in Groups)
                if (labels.Contains(label))
                    return style;
            return "graph-group-place";
        }

        public void Select(string assetId)
        {
            _stop.Cancel();
            _stop = new CancellationTokenSource();
            _asset = assetId;
            _shown = null;
            _chosen = null;
            _loading = false;
            _nextLoad = 0;
            _title.text = assetId == null ? "Knowledge graph" : $"{assetId} in the graph";
            _asOf.text = "";
            _empty.text = assetId == null
                ? "Select a machine to see what the graph knows about it."
                : "Loading";
            ShowPicture(false);
        }

        void ShowPicture(bool visible)
        {
            _empty.ShowIf(!visible);
            _canvas.ShowIf(visible);
            _legend.ShowIf(visible);
            _details.ShowIf(visible && _chosen != null);
        }

        /// <param name="now">Wall-clock seconds.</param>
        public void Render(float now)
        {
            if (_shown != null && !_connection.UpToDate)
                _asOf.text = "Not connected, this is an old picture";
            if (_asset == null || _loading || now < _nextLoad || !_connection.Live
                || !_page.IsShown() || _connection.Layout == null)
                return;
            _nextLoad = now + RefreshS;
            Load();
        }

        async void Load()
        {
            var cancel = _stop.Token;
            _loading = true;
            try
            {
                var answer = await _connection.Api.GetNeighbourhoodAsync(_asset, cancel);
                if (cancel.IsCancellationRequested)
                    return;
                _shown = answer;
                Show();
            }
            catch (OperationCanceledException)
            {
            }
            catch (ApiException error)
            {
                if (!cancel.IsCancellationRequested)
                    ShowProblem(error.Message);
            }
            finally
            {
                if (!cancel.IsCancellationRequested)
                    _loading = false;
            }
        }

        void ShowProblem(string problem)
        {
            if (_shown != null)
            {
                _asOf.text = $"Can't refresh, this is an old picture: {problem}";
                return;
            }
            _empty.text = "The graph can't be shown: " + problem;
            ShowPicture(false);
        }

        void Show()
        {
            var projection = _shown.Projection;
            _asOf.text = projection.ProjectedSequence is { } step
                ? $"As of {Texts.Clock(step * _connection.Layout.StepS)} (step {step}), " +
                  Texts.GraphLag(projection)
                : Texts.GraphLag(projection);
            if (_chosen != null && _shown.Nodes.All(n => n.NodeId != _chosen))
                _chosen = null;
            ShowPicture(true);
            _diagram.Show(_shown, "Machine:" + _asset, _chosen);
            ShowDetails();
        }

        void Choose(string nodeId)
        {
            var node = _shown?.Nodes.FirstOrDefault(n => n.NodeId == nodeId);
            if (node == null)
                return;
            if (node.Label == "Machine" && node.Caption != _asset)
            {
                AssetChosen?.Invoke(node.Caption);
                return;
            }
            _chosen = nodeId == _chosen ? null : nodeId;
            Show();
        }

        void ShowDetails()
        {
            var node = _shown.Nodes.FirstOrDefault(n => n.NodeId == _chosen);
            if (node == null)
                return;
            _nodeTitle.text = $"{Texts.Words(node.Label)}: {node.Caption}";
            var text = new StringBuilder();
            foreach (var edge in _shown.Edges)
            {
                if (edge.Source == _chosen)
                    text.AppendLine($"{Texts.Plain(edge.Type)} > {Caption(edge.Target)}");
                else if (edge.Target == _chosen)
                    text.AppendLine($"{Caption(edge.Source)} > {Texts.Plain(edge.Type)} > this");
            }
            foreach (var property in node.Properties.Properties())
                if (property.Value.Type != JTokenType.Null && property.Name is not ("id" or "name"))
                    text.AppendLine($"{Texts.Plain(property.Name)}: {Value(property.Value)}");
            _nodeText.text = text.ToString().TrimEnd();
        }

        string Caption(string nodeId) =>
            _shown.Nodes.FirstOrDefault(n => n.NodeId == nodeId)?.Caption ?? nodeId;

        static string Value(JToken value) => value switch
        {
            JArray list => string.Join(", ", list.Select(Value)),
            JValue { Type: JTokenType.Float } number => ((double)number).ToString(
                "0.##", System.Globalization.CultureInfo.InvariantCulture),
            _ => value.ToString(),
        };
    }

    /// <summary>The nodes are buttons, the links are drawn behind them.</summary>
    sealed class GraphDiagram : VisualElement
    {
        static readonly Color Link = new Color32(0x56, 0x61, 0x6f, 255);
        static readonly Color ChosenLink = new Color32(0xef, 0xef, 0xef, 255);
        const float MarginX = 62;
        const float MarginY = 34;

        readonly Dictionary<string, Button> _nodes = new();
        Dictionary<string, (double X, double Y)> _places = new();
        IReadOnlyList<GraphEdge> _edges = Array.Empty<GraphEdge>();
        string _chosen;

        public GraphDiagram()
        {
            AddToClassList("layer");
            generateVisualContent += Draw;
            RegisterCallback<GeometryChangedEvent>(_ => PlaceNodes());
        }

        public event Action<string> NodeClicked;

        public int NodeCount => _nodes.Count;

        public void Click(string nodeId) => NodeClicked?.Invoke(nodeId);

        public void Show(GraphNeighbourhood graph, string centreId, string chosen)
        {
            _places = RadialLayout.Place(graph.Nodes, graph.Edges, centreId);
            _edges = graph.Edges;
            _chosen = chosen;
            var present = new HashSet<string>();
            foreach (var node in graph.Nodes)
            {
                present.Add(node.NodeId);
                if (!_nodes.TryGetValue(node.NodeId, out var button))
                {
                    _nodes[node.NodeId] = button = Make(node);
                    Add(button);
                }
                button.Q<Label>(className: "graph-caption").text = node.Caption;
                button.EnableInClassList("graph-node--centre", node.NodeId == centreId);
                button.EnableInClassList("graph-node--chosen", node.NodeId == chosen);
            }
            foreach (var gone in _nodes.Keys.Where(id => !present.Contains(id)).ToList())
            {
                _nodes[gone].RemoveFromHierarchy();
                _nodes.Remove(gone);
            }
            PlaceNodes();
        }

        Button Make(GraphNode node)
        {
            var button = new Button { tooltip = node.NodeId };
            button.RemoveFromClassList(Button.ussClassName);
            button.AddToClassList("graph-node");
            var dot = Elements.Box("graph-dot");
            dot.AddToClassList(GraphPanelPresenter.StyleOf(node.Label));
            button.Add(dot);
            button.Add(Elements.Text("graph-caption", node.Caption));
            var id = node.NodeId;
            button.clicked += () => NodeClicked?.Invoke(id);
            return button;
        }

        Vector2 PointOf(string nodeId)
        {
            var (x, y) = _places[nodeId];
            var size = contentRect.size;
            return size / 2 + new Vector2(
                (float)x * Mathf.Max(0, size.x / 2 - MarginX),
                (float)y * Mathf.Max(0, size.y / 2 - MarginY));
        }

        void PlaceNodes()
        {
            if (contentRect.width < 1 || contentRect.height < 1)
                return;
            foreach (var (id, button) in _nodes)
            {
                var point = PointOf(id);
                button.style.left = point.x;
                button.style.top = point.y;
            }
            MarkDirtyRepaint();
        }

        void Draw(MeshGenerationContext context)
        {
            if (contentRect.width < 1 || contentRect.height < 1)
                return;
            var painter = context.painter2D;
            foreach (var highlighted in new[] { false, true })
                foreach (var edge in _edges)
                {
                    if ((edge.Source == _chosen || edge.Target == _chosen) != highlighted
                        || !_places.ContainsKey(edge.Source) || !_places.ContainsKey(edge.Target))
                        continue;
                    painter.strokeColor = highlighted ? ChosenLink : Link;
                    painter.lineWidth = highlighted ? 1.8f : 1;
                    painter.BeginPath();
                    painter.MoveTo(PointOf(edge.Source));
                    painter.LineTo(PointOf(edge.Target));
                    painter.Stroke();
                }
        }
    }
}
