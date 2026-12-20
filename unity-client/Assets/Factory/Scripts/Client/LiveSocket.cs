using System;
using System.IO;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace Factory.Client
{
    /// <summary>One WebSocket connection. Another platform needs another implementation.</summary>
    public interface ILiveSocket : IDisposable
    {
        Task ConnectAsync(Uri address, CancellationToken cancel);

        /// <summary>The next whole message, or null when the backend has closed the connection.</summary>
        Task<string> ReceiveAsync(CancellationToken cancel);

        Task SendAsync(string text, CancellationToken cancel);

        /// <summary>Say goodbye. Never throws, and never takes longer than a second.</summary>
        Task CloseAsync();
    }

    /// <summary>
    /// The WebSocket of the .NET class library that comes with the Editor, so its version is pinned
    /// with the Editor's. It works in the Editor and in Windows builds, but not in browsers.
    /// </summary>
    public sealed class DesktopSocket : ILiveSocket
    {
        public const int MaxMessageBytes = 8 * 1024 * 1024;

        readonly ClientWebSocket _socket = new();
        readonly SemaphoreSlim _sending = new(1, 1);
        readonly byte[] _chunk = new byte[32 * 1024];

        public Task ConnectAsync(Uri address, CancellationToken cancel) =>
            _socket.ConnectAsync(address, cancel);

        public async Task<string> ReceiveAsync(CancellationToken cancel)
        {
            using var message = new MemoryStream();
            while (true)
            {
                var part = await _socket
                    .ReceiveAsync(new ArraySegment<byte>(_chunk), cancel).ConfigureAwait(false);
                if (part.MessageType == WebSocketMessageType.Close)
                    return null;
                if (message.Length + part.Count > MaxMessageBytes)
                    throw new InvalidDataException("The backend sent a message that is too long");
                message.Write(_chunk, 0, part.Count);
                if (part.EndOfMessage)
                    return Encoding.UTF8.GetString(message.GetBuffer(), 0, (int)message.Length);
            }
        }

        public async Task SendAsync(string text, CancellationToken cancel)
        {
            await _sending.WaitAsync(cancel).ConfigureAwait(false); // one send at a time
            try
            {
                await _socket.SendAsync(
                    new ArraySegment<byte>(Encoding.UTF8.GetBytes(text)),
                    WebSocketMessageType.Text, true, cancel).ConfigureAwait(false);
            }
            finally
            {
                _sending.Release();
            }
        }

        public async Task CloseAsync()
        {
            try
            {
                using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(1));
                await _sending.WaitAsync(limit.Token).ConfigureAwait(false);
                try
                {
                    if (_socket.State is WebSocketState.Open or WebSocketState.CloseReceived)
                        await _socket.CloseOutputAsync(WebSocketCloseStatus.NormalClosure, "",
                            limit.Token).ConfigureAwait(false);
                }
                finally
                {
                    _sending.Release();
                }
            }
            catch (Exception)
            {
                // The connection is broken already. Dispose does the rest.
            }
        }

        public void Dispose()
        {
            _socket.Dispose();
            _sending.Dispose();
        }
    }
}
