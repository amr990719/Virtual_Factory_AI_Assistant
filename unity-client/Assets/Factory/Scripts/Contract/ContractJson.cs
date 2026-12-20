using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using Newtonsoft.Json.Serialization;

namespace Factory.Contract
{
    /// <summary>The message can't be used: it is malformed, or of another major version.</summary>
    public sealed class ContractException : Exception
    {
        public ContractException(string message, bool incompatible = false, Exception inner = null)
            : base(message, inner) => Incompatible = incompatible;

        /// <summary>The backend speaks another major version. Reconnecting won't help.</summary>
        public bool Incompatible { get; }
    }

    /// <summary>Reads and writes the contract's JSON. Safe to use from any thread.</summary>
    public static class ContractJson
    {
        public const int SupportedMajor = 1;

        public static JsonSerializerSettings Settings { get; } = new()
        {
            ContractResolver = new DefaultContractResolver
            {
                NamingStrategy = new SnakeCaseNamingStrategy(),
            },
            Converters = { new TolerantEnumConverter() },
            DateParseHandling = DateParseHandling.None,
            NullValueHandling = NullValueHandling.Ignore,
            MissingMemberHandling = MissingMemberHandling.Ignore, // a minor version may add fields
            MaxDepth = 32,
        };

        public static string Write(object value) => JsonConvert.SerializeObject(value, Settings);

        public static T Read<T>(string json) where T : class
        {
            try
            {
                return JsonConvert.DeserializeObject<T>(json, Settings)
                       ?? throw new ContractException("The answer is empty");
            }
            catch (JsonException error)
            {
                throw new ContractException(
                    $"Not a valid {typeof(T).Name}: {error.Message}", inner: error);
            }
        }

        public static Layout ReadLayout(string json)
        {
            var layout = Read<Layout>(json);
            CheckVersion(layout.SchemaVersion);
            Require(layout.Areas, "areas");
            Require(layout.Machines, "machines");
            Require(layout.Conveyors, "conveyors");
            Require(layout.Buffers, "buffers");
            Require(layout.Sensors, "sensors");
            Require(layout.Engineers, "engineers");
            return layout;
        }

        public static LiveMessage ReadMessage(string json)
        {
            try
            {
                // The version comes first: another major version may look completely different.
                using var text = new JsonTextReader(new StringReader(json))
                {
                    DateParseHandling = DateParseHandling.None,
                    MaxDepth = Settings.MaxDepth,
                };
                var root = JObject.Load(text);
                CheckVersion((string)root["schema_version"]);
                var message = root.ToObject<LiveMessage>(JsonSerializer.Create(Settings));
                Validate(message);
                return message;
            }
            catch (Exception error) when (error is JsonException or InvalidCastException
                                              or ArgumentException or FormatException)
            {
                throw new ContractException(
                    $"Not a valid live message: {error.Message}", inner: error);
            }
        }

        static void Validate(LiveMessage message)
        {
            Require(message.Status, "status");
            if (message.Type == MessageType.Unknown)
                throw new ContractException("Unknown type of live message");
            if (message.Type == MessageType.Status)
                return;
            var snapshot = message.Snapshot;
            Require(message.Events, "events");
            Require(snapshot, "snapshot");
            Require(snapshot.Run?.RunId, "run_id");
            Require(snapshot.Machines, "machines");
            Require(snapshot.Sensors, "sensors");
            Require(snapshot.Alerts, "alerts");
            Require(snapshot.WorkOrders, "work_orders");
            Require(snapshot.Engineers, "engineers");
            Require(snapshot.Workpieces, "workpieces");
            Require(snapshot.Buffers, "buffers");
            Require(snapshot.Production, "production");
        }

        static void Require(object value, string name)
        {
            if (value == null)
                throw new ContractException($"The message has no `{name}`");
        }

        static void CheckVersion(string version)
        {
            if (string.IsNullOrEmpty(version))
                throw new ContractException("The message has no `schema_version`");
            if (version.Split('.')[0] != SupportedMajor.ToString())
                throw new ContractException(
                    $"The backend speaks contract {version}, this client {SupportedMajor}.x",
                    incompatible: true);
        }
    }

    /// <summary>Reads `WALKING_TO_ASSET` as `WalkingToAsset`, and new values as `Unknown`.</summary>
    public sealed class TolerantEnumConverter : JsonConverter
    {
        static readonly ConcurrentDictionary<Type, Dictionary<string, object>> Known = new();

        public override bool CanWrite => false;

        public override bool CanConvert(Type type) =>
            (Nullable.GetUnderlyingType(type) ?? type).IsEnum;

        public override object ReadJson(
            JsonReader reader, Type type, object existing, JsonSerializer serializer)
        {
            type = Nullable.GetUnderlyingType(type) ?? type;
            var text = reader.TokenType == JsonToken.String ? (string)reader.Value : "";
            return Known.GetOrAdd(type, Names).TryGetValue(text.Replace("_", ""), out var value)
                ? value
                : Enum.ToObject(type, 0);
        }

        public override void WriteJson(JsonWriter writer, object value, JsonSerializer serializer) =>
            throw new NotSupportedException("Requests have no enums");

        static Dictionary<string, object> Names(Type type)
        {
            var names = new Dictionary<string, object>(StringComparer.OrdinalIgnoreCase);
            foreach (var value in Enum.GetValues(type))
                names[value.ToString()] = value;
            return names;
        }
    }
}
