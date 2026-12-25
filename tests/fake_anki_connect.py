"""A small stand-in for the AnkiConnect add-on's v1 API, served over real HTTP.

Follows the v1 API documentation and, where that is silent, the add-on's
source. Everything is kept in memory.
"""

import base64
import fnmatch
import hashlib
import html
import json
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CLOZE = re.compile(r"\{\{c\d+::")

MAX_REQUEST_BYTES = 16 * 1024 * 1024

# the parameters each method accepts: the real API rejects any others
METHODS = {
    "collection.get": set(),
    "decks.create": {"name"},
    "noteTypes.get": {"noteType"},
    "media.store": {"filename", "source", "collision"},
    "media.list": {"pattern"},
    "media.delete": {"filename"},
    "notes.validate": {"note"},
    "notes.create": {
        "noteType",
        "deck",
        "fields",
        "tags",
        "duplicates",
        "rejectEmptyQuestions",
    },
}


class RpcError(Exception):
    def __init__(self, code, kind, message, **data):
        super().__init__(message)
        self.reply = {
            "code": code,
            "message": message,
            "data": {"type": kind, **data},
        }


class DropConnection(Exception):
    """Raise from a hook to close the connection without replying."""


@dataclass
class NoteType:
    id: str
    name: str
    fields: list[str]
    question: str  # the only field shown on the front of its cards
    cloze_field: str | None = None


@dataclass
class FakeAnkiConnect:
    api_key: str | None = None
    # behave like a release of the add-on from before the v1 API
    is_legacy: bool = False
    # None when no profile is open
    session: str | None = "session-1"
    profile: str = "Test Profile"
    note_types: list[NoteType] = field(
        default_factory=lambda: [
            NoteType("101", "Basic", ["Front", "Back"], question="Front"),
            NoteType(
                "102", "Cloze", ["Text", "Back Extra"], "Text", cloze_field="Text"
            ),
            NoteType("103", "Backwards", ["Front", "Back"], question="Back"),
        ]
    )
    decks: dict[str, str] = field(default_factory=lambda: {"Default": "1"})
    notes: list[dict] = field(default_factory=list)
    media: dict[str, bytes] = field(default_factory=dict)
    # errors to give instead of doing what is asked, by method. For media.store
    # it is the operation which fails, after the request is accepted.
    errors: dict[str, RpcError] = field(default_factory=dict)
    # called when a method is about to be, or has just been, carried out
    before: dict[str, Callable[[], None]] = field(default_factory=dict)
    after: dict[str, Callable[[], None]] = field(default_factory=dict)
    # how many times an operation is reported as running before it finishes
    polls_until_done: int = 1
    operations: dict[str, dict] = field(default_factory=dict)
    # every (method, params) received
    calls: list[tuple[str, dict]] = field(default_factory=list)

    def __enter__(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                try:
                    status, reply = fake.respond(
                        self.path, self.headers.get("Authorization"), body
                    )
                except DropConnection:
                    return
                payload = b"" if reply is None else json.dumps(reply).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        self._thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.01}
        )
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._thread.join()
        self._server.server_close()

    def respond(self, path, authorization, body):
        if self.is_legacy:
            return 200, {"result": None, "error": "'action' is a required property"}
        assert path == "/api/v1", "only the v1 API may be used"
        if self.api_key and authorization != f"Bearer {self.api_key}":
            return 401, None

        if len(body) > MAX_REQUEST_BYTES:
            return 413, None

        request = json.loads(body)
        reply = {"jsonrpc": "2.0", "id": request["id"]}
        try:
            method = request["method"]
            self.before.get(method, lambda: None)()
            reply["result"] = self.call(method, request.get("params", {}))
            self.after.get(method, lambda: None)()
        except RpcError as e:
            reply["error"] = e.reply
        return 200, reply

    def call(self, method, params):
        self.calls.append((method, params))
        if method == "operations.get":
            return self.poll(**params)
        if method not in METHODS:
            raise RpcError(-32601, "methodNotFound", "Unknown method.")
        params = dict(params)
        session = params.pop("session", None)
        if not params.keys() <= METHODS[method]:
            raise RpcError(-32602, "invalidParams", "Unknown parameter.")
        if self.session is None:
            raise RpcError(1004, "collectionUnavailable", "Collection unavailable.")
        if session is not None and session != self.session:
            raise RpcError(1005, "staleSession", "Collection session changed.")
        if method in self.errors and method != "media.store":
            raise self.errors[method]
        return getattr(self, "do_" + method.replace(".", "_"))(**params)

    def do_collection_get(self):
        return {"profile": self.profile, "session": self.session, "scheduler": "fsrs"}

    def do_media_store(self, filename, source, collision="rename"):
        assert collision == "rename"
        id = f"operation-{len(self.operations) + 1}"
        operation = {"operationId": id, "polls": self.polls_until_done}
        if "media.store" in self.errors:
            operation["error"] = self.errors["media.store"].reply
        else:
            data = base64.b64decode(source["data"], validate=True)
            # as anki does: identical content keeps its name, other content
            # under a taken name is given a new one
            if self.media.get(filename, data) != data:
                stem, ext = filename.rsplit(".", 1)
                filename = f"{stem}-{hashlib.sha1(data).hexdigest()}.{ext}"
            self.media[filename] = data
            operation["result"] = {
                "filename": filename,
                "status": "stored",
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        self.operations[id] = operation
        return {"operationId": id, "method": "media.store", "session": self.session}

    def poll(self, operationId):
        if operationId not in self.operations:
            raise RpcError(1001, "notFound", "Operation not found.")
        operation = self.operations[operationId]
        base = {"operationId": operationId, "method": "media.store"}
        if operation["polls"] > 0:
            operation["polls"] -= 1
            return {**base, "state": "running"}
        if "error" in operation:
            return {**base, "state": "failed", "error": operation["error"]}
        return {**base, "state": "succeeded", "result": operation["result"]}

    def do_media_list(self, pattern="*"):
        return sorted(n for n in self.media if fnmatch.fnmatchcase(n, pattern))

    def do_media_delete(self, filename):
        if filename not in self.media:
            raise RpcError(1001, "notFound", "Media file not found.")
        del self.media[filename]
        return {"changed": True}

    def do_decks_create(self, name):
        id = self.decks.setdefault(name, str(len(self.decks) + 1))
        return {"id": id, "name": name, "kind": "normal", "presetId": "1"}

    def do_noteTypes_get(self, noteType):
        found = self.find_note_type(noteType)
        return {
            "id": found.id,
            "name": found.name,
            "kind": "cloze" if found.cloze_field else "normal",
            "fields": [{"name": name} for name in found.fields],
        }

    def find_note_type(self, ref):
        for t in self.note_types:
            if ref in ({"id": t.id}, {"name": t.name}):
                return t
        raise RpcError(1001, "notFound", "Notetype not found.")

    def find_deck(self, ref):
        for name, id in self.decks.items():
            if ref in ({"id": id}, {"name": name}):
                return name
        raise RpcError(1001, "notFound", "Deck not found.")

    def do_notes_validate(self, note):
        note_type = self.find_note_type(note["noteType"])
        self.find_deck(note["deck"])
        fields = dict.fromkeys(note_type.fields, "")
        for name, value in note["fields"].items():
            if not isinstance(value, str):
                raise RpcError(-32602, "invalidParams", "Fields must be strings.")
            if name not in fields:
                raise RpcError(1002, "validationFailed", f"Unknown field: {name}")
            fields[name] = value

        issues = []
        mistake = self.find_mistake(note_type, fields)
        if mistake:
            issues.append(mistake)

        duplicates = []
        policy = note.get("duplicates", {})
        if not policy.get("allow", False):
            assert policy.get("scope", "collection") == "collection"
            first = note_type.fields[0]
            duplicates = [
                str(i)
                for i, other in enumerate(self.notes, start=1)
                if other["fields"][next(iter(other["fields"]))] == fields[first]
                and (
                    policy.get("acrossNoteTypes", False)
                    or other["noteType"] == note_type.name
                )
            ]
            if duplicates:
                issues.append("duplicate")

        if note.get("rejectEmptyQuestions", True) and not issues:
            if is_blank(fields[note_type.question]):
                issues.append("emptyQuestions")

        return {
            "valid": not issues,
            "issues": [{"type": i, "message": "Do not match on this."} for i in issues],
            "duplicateNoteIds": duplicates,
        }

    def find_mistake(self, note_type, fields):
        if is_blank(fields[note_type.fields[0]]):
            return "emptyFirstField"
        clozes = {name for name, value in fields.items() if CLOZE.search(value)}
        if note_type.cloze_field is None:
            return "notClozeNoteType" if clozes else None
        if clozes - {note_type.cloze_field}:
            return "notClozeField"
        return None if clozes else "missingCloze"

    def do_notes_create(self, **note):
        validation = self.do_notes_validate(note)
        if not validation["valid"]:
            raise RpcError(
                1002, "validationFailed", "Note cannot be created.", **validation
            )
        self.notes.append(
            {
                "noteType": self.find_note_type(note["noteType"]).name,
                "deck": self.find_deck(note["deck"]),
                "fields": note["fields"],
            }
        )
        return {"noteId": str(len(self.notes)), "cardIds": [str(len(self.notes))]}


def is_blank(value):
    return not html.unescape(re.sub(r"<(?!img)[^>]*>", "", value)).strip()
