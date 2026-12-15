"""Webhook HTTP dla n8n / Make / Zapier: POST /triage z JSON maila, odpowiedź to wynik klasyfikacji."""
from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import llm
from triage import Email, demo_client, triage

HERE = Path(__file__).parent
MAX_BODY = 200_000


def make_handler(client, model: str | None, token: str | None):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            if self.path == "/health":
                return self._send(200, {"status": "ok"})
            self._send(404, {"error": "nie ma takiej ścieżki"})

        def do_POST(self):  # noqa: N802
            if self.path != "/triage":
                return self._send(404, {"error": "nie ma takiej ścieżki"})
            if token and self.headers.get("Authorization") != f"Bearer {token}":
                return self._send(401, {"error": "brak albo zły token"})
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                return self._send(415, {"error": "oczekuję Content-Type: application/json"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._send(400, {"error": "zły nagłówek Content-Length"})
            if length <= 0 or length > MAX_BODY:
                return self._send(413 if length > MAX_BODY else 400, {"error": "zły rozmiar treści"})
            try:
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError("JSON musi być obiektem")
                email = Email(
                    sender=str(data.get("from", "")),
                    subject=str(data.get("subject", "")),
                    body=str(data["body"]),
                    message_id=str(data.get("message_id", "")),
                    received=str(data.get("received", "")),
                )
            except (ValueError, KeyError):
                return self._send(400, {"error": "oczekuję JSON z polami from, subject, body"})
            try:
                return self._send(200, triage(client, email, model=model))
            except llm.RefusalError as exc:
                return self._send(422, {"error": str(exc)})
            except Exception as exc:  # błąd API nie może położyć serwera
                return self._send(502, {"error": f"błąd modelu: {exc}"})

        def log_message(self, fmt, *args):
            print(f"{self.address_string()} {fmt % args}")

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Webhook klasyfikacji zgłoszeń.")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--token", default=None, help="wymagany nagłówek Authorization: Bearer <token>")
    parser.add_argument("--model", default=None)
    parser.add_argument("--demo", action="store_true")
    args = parser.parse_args()
    llm.safe_console()
    client = demo_client(HERE / "samples" / "demo_responses.json") if args.demo else llm.make_client()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(client, args.model, args.token))
    print(f"Webhook działa: http://{args.host}:{args.port}/triage")
    server.serve_forever()


if __name__ == "__main__":
    main()
