"""Backends against a local fake server, checking request and reply formats."""

import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from rpgtl import translators as t
from rpgtl.translators import Translator


class Handler(BaseHTTPRequestHandler):
    log = []

    def log_message(self, *a):
        pass

    def _reply(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # Google
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)["q"][0]
        Handler.log.append(("google", q))
        lines = q.split("\n")
        segs = [[f"T({l})" + ("\n" if i < len(lines) - 1 else ""), l] for i, l in enumerate(lines)]
        self._reply([segs, None, "ja"])

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Handler.log.append((self.path, body))
        if self.path == "/api/chat":  # Ollama
            self._reply({"message": {"content": self._llm(body)}})
        elif self.path == "/v1/chat/completions":
            self._reply({"choices": [{"message": {"content": self._llm(body)}}]})
        elif self.path == "/v2/translate":
            self._reply({"translations": [{"text": f"T({x})"} for x in body["text"]]})
        else:  # Sugoi
            c = body["content"]
            self._reply([f"T({x})" for x in c] if isinstance(c, list) else f"T({c})")

    @staticmethod
    def _llm(body):
        user = body["messages"][-1]["content"]
        if "{" in user and "JSON" in user:
            obj = json.loads(user[user.index("{"):])
            return "```json\n" + json.dumps({k: f"T({v})" for k, v in obj.items()}) + "\n```"
        return "T(" + user.split("\n\n", 1)[1] + ")"


@pytest.fixture(scope="module")
def server():
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


ITEMS = [("こんにちは", "dialogue"), ("\\C[2]剣\\C[0]を手に入れた", "dialogue"), ("薬草", "name")]


def check(result):
    assert result["こんにちは"] == "T(こんにちは)"
    assert result["\\C[2]剣\\C[0]を手に入れた"] == "\\C[2]T(剣{0}を手に入れた)".replace("{0}", "\\C[0]")
    assert result["薬草"] == "T(薬草)"


def test_google(server, monkeypatch):
    monkeypatch.setattr(t.GoogleBackend, "URL", server + "/single")
    monkeypatch.setattr(t.time, "sleep", lambda s: None)
    Handler.log.clear()
    check(Translator(t.GoogleBackend({}), None).translate_many(ITEMS))
    assert len(Handler.log) == 2  # one batched request per kind


def test_ollama(server):
    cfg = {"ollama": {"url": server, "model": "m"}}
    check(Translator(t.OllamaBackend(cfg), None).translate_many(ITEMS))
    Handler.log.clear()
    Translator(t.OllamaBackend(cfg), None, glossary={"剣": "Blade"}).translate_many(ITEMS[1:2])
    sent = Handler.log[0][1]
    assert sent["model"] == "m" and "剣 = Blade" in sent["messages"][0]["content"]


def test_openai(server):
    check(Translator(t.OpenAIBackend({"openai": {"url": server + "/v1", "model": "x"}}), None)
          .translate_many(ITEMS))


def test_sugoi(server):
    check(Translator(t.SugoiBackend({"sugoi": {"url": server}}), None).translate_many(ITEMS))


def test_deepl(server, monkeypatch):
    monkeypatch.setenv("DEEPL_API_KEY", "k:fx")
    b = t.DeepLBackend({})
    b.url = server + "/v2/translate"
    check(Translator(b, None).translate_many(ITEMS))


def test_deepl_needs_key(monkeypatch):
    monkeypatch.delenv("DEEPL_API_KEY", raising=False)
    with pytest.raises(t.BackendError):
        t.DeepLBackend({})
