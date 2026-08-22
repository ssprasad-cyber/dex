"""
A minimal TLS-terminating TCP proxy — the same basic pattern tools like
`stunnel` use. It knows nothing about HTTP or WebSockets; it just relays raw
bytes in both directions after completing a TLS handshake with the client.
That's enough to transparently encrypt everything the Flask/SocketIO server
sends and receives, including WebSocket traffic, without changing a single
line of the server itself.

Why a separate proxy instead of handing cert/key straight to Flask's dev
server: that combination (Werkzeug's built-in server + ssl_context) performs
the TLS handshake *inside* its main accept loop, so one slow or malformed
handshake can freeze the entire server — which is exactly what caused the
Windows hang (and the "Ctrl+C doesn't even work" symptom) in earlier
testing. Here, the plain-TCP accept loop and each connection's TLS handshake
run on separate threads, so a stuck handshake only ever affects that one
connection. The main server thread keeps running the same plain-HTTP
Werkzeug server that's already proven reliable — just listening on
localhost instead of the network — so Ctrl+C behaves exactly as it always
has.
"""

import socket
import ssl
import threading


def _relay(src: socket.socket, dst: socket.socket):
    """Copy bytes from src to dst until either side closes, then close both."""
    try:
        while True:
            data = src.recv(4096)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                s.close()
            except OSError:
                pass


def _handle_client(client_sock: socket.socket, context: ssl.SSLContext,
                    backend_host: str, backend_port: int):
    try:
        tls_conn = context.wrap_socket(client_sock, server_side=True)
    except (ssl.SSLError, OSError):
        client_sock.close()
        return

    try:
        backend = socket.create_connection((backend_host, backend_port), timeout=5)
    except OSError:
        tls_conn.close()
        return

    # One thread relays backend->client while this one relays client->backend;
    # when either direction closes, _relay closes both sockets, which then
    # unblocks the other thread's recv() too.
    threading.Thread(target=_relay, args=(backend, tls_conn), daemon=True).start()
    _relay(tls_conn, backend)


def run_tls_proxy(listen_port: int, backend_port: int, certfile: str, keyfile: str,
                   backend_host: str = "127.0.0.1"):
    """Listen on 0.0.0.0:listen_port for TLS connections, and forward the
    decrypted traffic to a plain-HTTP server at backend_host:backend_port.
    Intended to run in its own daemon thread — blocks forever accepting
    connections."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certfile, keyfile)

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("0.0.0.0", listen_port))
    listener.listen(50)

    while True:
        client_sock, _addr = listener.accept()
        threading.Thread(
            target=_handle_client,
            args=(client_sock, context, backend_host, backend_port),
            daemon=True,
        ).start()
