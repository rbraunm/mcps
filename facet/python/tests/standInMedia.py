"""A media app's web API, stood in for on this machine's loopback: routes answered by handlers, every request recorded."""
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class StandInMedia:
  def __init__(self, routes):
    """routes maps (method, path) to handler(request) returning (status, body); a dict or list body is sent as JSON."""
    self.routes = routes
    self.requests = []
    self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.handler())
    self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
    threading.Thread(target=self.server.serve_forever, daemon=True).start()

  def close(self):
    self.server.shutdown()
    self.server.server_close()

  def paths(self, method=None):
    return [request["path"] for request in self.requests if method is None or request["method"] == method]

  def handler(self):
    standIn = self

    class Handler(BaseHTTPRequestHandler):
      def answer(self, method):
        parts = urllib.parse.urlsplit(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        content = self.rfile.read(length) if length else b""
        binary = self.headers.get("Content-Type") == "application/octet-stream"
        raw = "" if binary else content.decode()
        if binary:
          body = content
        elif self.headers.get("Content-Type", "").startswith("application/json"):
          body = json.loads(raw)
        else:
          body = {key: values[0] for key, values in urllib.parse.parse_qs(raw, keep_blank_values=True).items()}
        request = {"method": method, "path": parts.path,
          "query": {key: values[0] for key, values in urllib.parse.parse_qs(parts.query, keep_blank_values=True).items()},
          "body": body, "headers": dict(self.headers)}
        standIn.requests.append(request)
        route = standIn.routes.get((method, parts.path))
        status, reply = route(request) if route else (404, {"message": f"no route {method} {parts.path}"})
        content = json.dumps(reply).encode() if isinstance(reply, (dict, list)) else str(reply).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

      def do_GET(self):
        self.answer("GET")

      def do_POST(self):
        self.answer("POST")

      def do_PUT(self):
        self.answer("PUT")

      def do_DELETE(self):
        self.answer("DELETE")

      def log_message(self, format, *arguments):
        pass

    return Handler
