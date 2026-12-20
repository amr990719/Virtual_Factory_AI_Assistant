using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Text;
using Factory.Contract;
using UnityEngine;

namespace Factory.Tests
{
    /// <summary>The contract's examples, and whole runs from tests/capture_recordings.py.</summary>
    public static class Fixtures
    {
        static readonly Dictionary<string, IReadOnlyList<string>> Cache = new();

        static string Project => Path.GetDirectoryName(Application.dataPath);

        public static string Example(string name) => File.ReadAllText(
            Path.Combine(Project, "..", "docs", "contract", "examples", name + ".json"));

        public static Layout Layout => ContractJson.ReadLayout(Example("layout"));

        /// <summary>One live message per simulated second, from the first one on.</summary>
        public static IReadOnlyList<string> Recording(string scenario)
        {
            if (Cache.TryGetValue(scenario, out var known))
                return known;
            var lines = new List<string>();
            using var file = File.OpenRead(Path.Combine(Project, "TestData", scenario + ".jsonl.gz"));
            using var unzipped = new GZipStream(file, CompressionMode.Decompress);
            using var reader = new StreamReader(unzipped, Encoding.UTF8);
            while (reader.ReadLine() is { } line)
                lines.Add(line);
            return Cache[scenario] = lines;
        }

        /// <summary>The message of a step, counted from 1 as in the contract.</summary>
        public static LiveMessage Step(string scenario, int sequence) =>
            ContractJson.ReadMessage(Recording(scenario)[sequence - 1]);

        /// <summary>The same step as a whole snapshot, as after a reconnect.</summary>
        public static LiveMessage SnapshotAt(string scenario, int sequence, string runId = null)
        {
            var json = Recording(scenario)[sequence - 1]
                .Replace("\"type\":\"update\"", "\"type\":\"snapshot\"");
            return ContractJson.ReadMessage(runId == null
                ? json
                : json.Replace($"recorded-{scenario}", runId));
        }

        public static LiveMessage Status(RuntimeState state, double pace = 1)
        {
            var name = state == RuntimeState.WaitingForStorage
                ? "WAITING_FOR_STORAGE"
                : state.ToString().ToUpperInvariant();
            var paused = state == RuntimeState.Paused ? "true" : "false";
            return ContractJson.ReadMessage(
                "{\"schema_version\":\"1.0\",\"type\":\"status\",\"status\":{\"state\":\"" + name +
                "\",\"paused\":" + paused + ",\"pace\":" +
                pace.ToString(System.Globalization.CultureInfo.InvariantCulture) +
                ",\"problem\":null,\"dropped_wall_s\":0,\"projection\":{\"available\":true," +
                "\"run_id\":null,\"projected_sequence\":1,\"lag_steps\":0,\"lag_wall_s\":0," +
                "\"pending_changes\":0,\"updated_at_utc\":null,\"error\":null}," +
                "\"ai_mode\":\"UNAVAILABLE\"}}");
        }
    }
}
