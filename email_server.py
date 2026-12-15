"""Lightweight local mock email REST server for utils.py and email_tools.py."""

from copy import deepcopy
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
from urllib.parse import parse_qs, urlparse


DEFAULT_SENDER = "you@example.com"

SEED_EMAILS = [
    {
        "id": 1,
        "sender": "alice@example.com",
        "recipient": DEFAULT_SENDER,
        "subject": "Q4 Financial Report",
        "body": "Hi, please find the Q4 financial report ready for review before Friday.",
        "timestamp": "2026-12-10T09:30:00",
        "read": False,
    },
    {
        "id": 2,
        "sender": "bob@example.com",
        "recipient": DEFAULT_SENDER,
        "subject": "Lunch tomorrow?",
        "body": "Hey! Want to grab lunch around 12:30 PM tomorrow?",
        "timestamp": "2026-12-11T12:15:00",
        "read": True,
    },
    {
        "id": 3,
        "sender": "carol@example.com",
        "recipient": "test@example.com",
        "subject": "Project Status Report",
        "body": "Weekly status report: all integration tests are passing.",
        "timestamp": "2026-12-12T16:45:00",
        "read": False,
    },
    {
        "id": 4,
        "sender": "hr@example.com",
        "recipient": DEFAULT_SENDER,
        "subject": "Holiday Schedule Reminder",
        "body": "Please submit your upcoming time-off requests by the end of the week.",
        "timestamp": "2026-12-13T08:00:00",
        "read": True,
    },
    {
        "id": 5,
        "sender": "alerts@example.com",
        "recipient": DEFAULT_SENDER,
        "subject": "Action Required: Review Draft",
        "body": "Could you review the attached client proposal draft and share feedback?",
        "timestamp": "2026-12-14T14:20:00",
        "read": False,
    },
]


class EmailStore:
    """Thread-safe in-memory store for simulated emails."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._emails: list[dict] = []
        self._next_id = 1
        self.reset()

    def reset(self) -> dict:
        """Reset the database to the initial seed emails."""
        with self._lock:
            self._emails = deepcopy(SEED_EMAILS)
            self._next_id = max((e["id"] for e in self._emails), default=0) + 1
        return {"message": "Database reset"}

    @staticmethod
    def _sort_newest(emails: list[dict]) -> list[dict]:
        return sorted(emails, key=lambda e: (e["timestamp"], e["id"]), reverse=True)

    def list_all(self) -> list[dict]:
        """Return all emails ordered from newest to oldest."""
        with self._lock:
            return self._sort_newest(deepcopy(self._emails))

    def list_unread(self) -> list[dict]:
        """Return unread emails ordered from newest to oldest."""
        with self._lock:
            unread = [e for e in self._emails if not e["read"]]
            return self._sort_newest(deepcopy(unread))

    def search(self, query: str) -> list[dict]:
        """Search emails containing query in subject, body, or sender."""
        q = query.lower()
        with self._lock:
            matches = [
                e
                for e in self._emails
                if q in e["subject"].lower()
                or q in e["body"].lower()
                or q in e["sender"].lower()
            ]
            return self._sort_newest(deepcopy(matches))

    def filter_emails(
        self,
        recipient: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> list[dict]:
        """Filter emails by recipient and/or inclusive YYYY-MM-DD date bounds."""
        with self._lock:
            results = []
            for email in self._emails:
                if recipient and email["recipient"].lower() != recipient.lower():
                    continue
                email_date = email["timestamp"][:10]
                if date_from and email_date < date_from:
                    continue
                if date_to and email_date > date_to:
                    continue
                results.append(email)
            return self._sort_newest(deepcopy(results))

    def get(self, email_id: int) -> dict | None:
        """Return a single email by ID, or None if not found."""
        with self._lock:
            for email in self._emails:
                if email["id"] == email_id:
                    return deepcopy(email)
        return None

    def send(self, recipient: str, subject: str, body: str) -> dict:
        """Create and store a new email record."""
        with self._lock:
            email = {
                "id": self._next_id,
                "sender": DEFAULT_SENDER,
                "recipient": recipient,
                "subject": subject,
                "body": body,
                "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
                "read": False,
            }
            self._next_id += 1
            self._emails.append(email)
            return deepcopy(email)

    def set_read(self, email_id: int, read: bool) -> dict | None:
        """Update the read flag on an email and return it, or None if missing."""
        with self._lock:
            for email in self._emails:
                if email["id"] == email_id:
                    email["read"] = read
                    return deepcopy(email)
        return None

    def delete(self, email_id: int) -> bool:
        """Delete an email by ID; return True if deleted."""
        with self._lock:
            for idx, email in enumerate(self._emails):
                if email["id"] == email_id:
                    self._emails.pop(idx)
                    return True
        return False


STORE = EmailStore()


class EmailRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler implementing the mock email API."""

    def _send_json(self, status_code: int, payload: object) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict | None:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return None
        try:
            raw = self.rfile.read(length).decode("utf-8")
            data = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    @staticmethod
    def _parse_email_id(segment: str) -> int | None:
        try:
            return int(segment)
        except ValueError:
            return None

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)

        if path == "/reset_database":
            self._send_json(200, STORE.reset())
            return

        if path == "/emails":
            self._send_json(200, STORE.list_all())
            return

        if path == "/emails/unread":
            self._send_json(200, STORE.list_unread())
            return

        if path == "/emails/search":
            q = query.get("q", [""])[0]
            self._send_json(200, STORE.search(q))
            return

        if path == "/emails/filter":
            recipient = query.get("recipient", [None])[0]
            date_from = query.get("date_from", [None])[0]
            date_to = query.get("date_to", [None])[0]
            self._send_json(200, STORE.filter_emails(recipient, date_from, date_to))
            return

        parts = [p for p in path.split("/") if p]
        if len(parts) == 2 and parts[0] == "emails":
            email_id = self._parse_email_id(parts[1])
            if email_id is None:
                self._send_json(404, {"detail": "Email not found"})
                return
            email = STORE.get(email_id)
            if email is None:
                self._send_json(404, {"detail": "Email not found"})
                return
            self._send_json(200, email)
            return

        self._send_json(404, {"detail": "Not found"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path.rstrip("/") or "/"
        if path != "/send":
            self._send_json(404, {"detail": "Not found"})
            return

        data = self._read_json_body()
        if not data:
            self._send_json(400, {"detail": "Invalid JSON body"})
            return

        missing = [k for k in ("recipient", "subject", "body") if not isinstance(data.get(k), str)]
        if missing:
            self._send_json(400, {"detail": f"Missing or invalid fields: {', '.join(missing)}"})
            return

        created = STORE.send(data["recipient"], data["subject"], data["body"])
        self._send_json(200, created)

    def do_PATCH(self) -> None:
        path = urlparse(self.path).path.rstrip("/") or "/"
        parts = [p for p in path.split("/") if p]
        if len(parts) != 3 or parts[0] != "emails" or parts[2] not in ("read", "unread"):
            self._send_json(404, {"detail": "Not found"})
            return

        email_id = self._parse_email_id(parts[1])
        if email_id is None:
            self._send_json(404, {"detail": "Email not found"})
            return

        updated = STORE.set_read(email_id, read=(parts[2] == "read"))
        if updated is None:
            self._send_json(404, {"detail": "Email not found"})
            return

        self._send_json(200, updated)

    def do_DELETE(self) -> None:
        path = urlparse(self.path).path.rstrip("/") or "/"
        parts = [p for p in path.split("/") if p]
        if len(parts) != 2 or parts[0] != "emails":
            self._send_json(404, {"detail": "Not found"})
            return

        email_id = self._parse_email_id(parts[1])
        if email_id is None or not STORE.delete(email_id):
            self._send_json(404, {"detail": "Email not found"})
            return

        self._send_json(200, {"message": "Email deleted"})


def main() -> None:
    host = os.getenv("EMAIL_SERVER_HOST", "127.0.0.1")
    port = int(os.getenv("EMAIL_SERVER_PORT", "5000"))
    server = ThreadingHTTPServer((host, port), EmailRequestHandler)
    print(f"Mock email server listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down mock email server.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
