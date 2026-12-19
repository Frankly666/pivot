"""Loopback-only owner connector used by isolated browser acceptance tests.

This stands in for the separately administered company ingress. It authenticates
one test owner, removes connector credentials, and forwards over the product's
protected UNIX socket so SO_PEERCRED still proves the dedicated ingress UID.
"""
import argparse
import base64
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import socket


HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailer", "transfer-encoding", "upgrade",
}
DROP = {"authorization", "proxy-authorization", "forwarded", "x-real-ip"}


class UnixConnection(http.client.HTTPConnection):
    def __init__(self, path, timeout=30):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def serve(args):
    password = Path(args.auth_file).read_bytes().strip()
    expected = b"Basic " + base64.b64encode(b"owner:" + password)
    origin = args.origin
    authority = origin.split("://", 1)[1]

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, _format, *_values):
            return

        def authenticate(self):
            supplied = self.headers.get_all("Authorization", [])
            if len(supplied) != 1 or not hmac.compare_digest(supplied[0].encode("ascii", "strict"), expected):
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="Pivot acceptance"')
                self.send_header("Content-Length", "0")
                self.send_header("Connection", "close")
                self.end_headers()
                return False
            return True

        def forward(self):
            if not self.authenticate():
                return
            if self.headers.get_all("Host", []) != [authority]:
                self.send_error(403)
                return
            if self.headers.get("Transfer-Encoding") is not None:
                self.send_error(411)
                return
            size = self.headers.get("Content-Length")
            if size is not None:
                if not size.isdigit() or int(size) > 1048576:
                    self.send_error(413)
                    return
                body = self.rfile.read(int(size))
            elif self.command in ("GET", "HEAD"):
                body = None
            else:
                self.send_error(411)
                return
            if len(self.headers.get_all("Cookie", [])) > 1:
                self.send_error(403)
                return
            headers = {}
            for name, value in self.headers.items():
                lowered = name.lower()
                if lowered in DROP or lowered in HOP or lowered.startswith("x-forwarded-"):
                    continue
                headers[name] = value
            connection = UnixConnection(args.socket)
            try:
                connection.request(self.command, self.path, body=body, headers=headers)
                response = connection.getresponse()
                payload = response.read(64 * 1024 * 1024 + 1)
                if len(payload) > 64 * 1024 * 1024:
                    self.send_error(502)
                    return
                self.send_response(response.status, response.reason)
                for name, value in response.getheaders():
                    lowered = name.lower()
                    if lowered in HOP or lowered == "content-length":
                        continue
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Connection", "close")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(payload)
            finally:
                connection.close()
                self.close_connection = True

        do_GET = forward
        do_HEAD = forward
        do_POST = forward

    server = ThreadingHTTPServer(("127.0.0.1", args.listen_port), Handler)
    server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--listen-port", type=int, required=True)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--socket", required=True)
    parser.add_argument("--auth-file", required=True)
    args = parser.parse_args()
    serve(args)


if __name__ == "__main__":
    main()
