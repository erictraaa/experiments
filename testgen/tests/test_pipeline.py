"""End-to-end-Tests ohne Internet und ohne echte KI-Aufrufe.

- Fake-Archiv-API (wie api.lefpadlog.com) mit Testbildern -> scrape -> extract -> profile -> generate -> render
- Fake-Claude-Server (SSE-Stream) -> prüft, dass AnthropicBackend die Anfrage korrekt baut und parst
"""

import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from testgen import scrape
from testgen.config import Config
from testgen.extract import anonymize, analyze_structure, detect_teacher_names, run_extract
from testgen.generate import TEST_SCHEMA, generate_test
from testgen.llm import AnthropicBackend, MockBackend
from testgen.profile import load_profile, run_profile
from testgen.render import render_all


def _png(text: str) -> bytes:
    im = Image.new("RGB", (600, 800), "white")
    ImageDraw.Draw(im).text((40, 40), text, fill="black")
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


TESTS = [
    {"id": 1, "title": "SA 1", "teacher": "Mag. Muster", "subject": "Mathe", "grade": "2",
     "testDate": "2024-03-01", "credits": "x", "links": ["a/1.png", "a/2.png"]},
    {"id": 2, "title": "SA 2", "teacher": "Mag. Muster", "subject": "Mathe", "grade": "2",
     "testDate": "2024-05-01", "credits": "x", "links": ["b/1.png"]},
]


def _serve(handler_cls):
    srv = HTTPServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


class ArchiveHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/api/tests/filters"):
            body = json.dumps({"teachers": [{"name": "Mag. Muster", "active": True, "amount": 2}],
                               "subjects": [], "grades": []}).encode()
            ctype = "application/json"
        elif self.path.startswith("/api/tests"):
            body = json.dumps({"content": TESTS, "totalPages": 1, "last": True}).encode()
            ctype = "application/json"
        elif self.path.startswith("/img/"):
            body, ctype = _png(self.path), "image/png"
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("content-type", ctype)
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def cfg(tmp_path):
    return Config(data_dir=tmp_path / "data", profiles_dir=tmp_path / "profiles",
                  output_dir=tmp_path / "out", crawl_delay_s=0)


def test_scrape_from_fake_archive(cfg, monkeypatch):
    srv, base = _serve(ArchiveHandler)
    monkeypatch.setattr(scrape, "API", base + "/api")
    monkeypatch.setattr(scrape, "IMG_BASE", base + "/img/")
    assert scrape.run_scrape(cfg, log=lambda *_: None) == 2
    assert scrape.run_scrape(cfg, log=lambda *_: None) == 0  # zweiter Lauf: nichts Neues
    pdfs = sorted(cfg.raw_dir.rglob("*.pdf"))
    assert len(pdfs) == 2
    manifest = [json.loads(l) for l in (cfg.data_dir / "manifest.jsonl").read_text().splitlines()]
    assert manifest[0]["teacher"] == "Mag. Muster" and manifest[0]["num_images"] == 2
    srv.shutdown()

    # Scans -> ohne OCR-Backend als needs_ocr markiert
    run_extract(cfg, backend=None, log=lambda *_: None)
    docs = [json.loads(p.read_text()) for p in cfg.extracted_dir.glob("*.json")]
    assert all(d["needs_ocr"] and d["teacher"] == "Mag. Muster" for d in docs)

    # Mit (Fake-)OCR: Text + Layout-Notiz, Lehrername wird entfernt
    class FakeOCR:
        def complete_text(self, system, user, documents=None):
            assert documents and documents[0][:4] == b"%PDF"
            return ("LAYOUT: Kopf mit Tabelle (Name, Klasse), Punkte rechts.\n"
                    "Schularbeit Mag. Muster\n1. Berechne x. (4 P)\n2. Erkläre y. (3 P)\nGesamt: 7 Punkte")

    for p in cfg.extracted_dir.glob("*.json"):
        p.unlink()
    run_extract(cfg, backend=FakeOCR(), log=lambda *_: None)
    docs = [json.loads(p.read_text()) for p in cfg.extracted_dir.glob("*.json")]
    assert all("Muster" not in d["text"] for d in docs)
    assert docs[0]["layout_note"].startswith("Kopf mit Tabelle")
    assert docs[0]["structure"]["num_tasks"] == 2

    profs = run_profile(cfg, backend=MockBackend(), log=lambda *_: None)
    prof = profs["mag-muster"]
    assert prof["stats"]["layout"]["header_has_table"] is True
    assert prof["stats"]["points_format"] == "(N P)"

    stoff = cfg.data_dir / "stoff.txt"
    stoff.write_text("Die Ableitung beschreibt die Steigung einer Funktion in einem Punkt. " * 10)
    test = generate_test(cfg, MockBackend(), load_profile(cfg, "mag-muster"), stoff)
    out = render_all(test, prof, cfg.output_dir, "t")
    assert all(p.exists() and p.stat().st_size > 1000 for p in out)


def test_structure_and_anonymize():
    text = "Lehrer: Mag. Huber\nAufgabe 1 Nenne drei Organellen. (3 Punkte)\na) x\nb) y\nAufgabe 2 Berechne z. (5 Punkte)"
    s = analyze_structure(text)
    assert s["numbering_style"] == "Aufgabe N" and s["num_tasks"] == 2 and s["sub_style"] == "a)"
    names = detect_teacher_names(text)
    assert any("Huber" in n for n in names)
    assert "Huber" not in anonymize(text, names)
    assert anonymize("STAN: Verstand und Abstand", ["STAN"]) == ": Verstand und Abstand"


class FakeClaude(BaseHTTPRequestHandler):
    last_body = None

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers["content-length"])
        FakeClaude.last_body = json.loads(self.rfile.read(n))
        answer = json.dumps({"fach": "M", "thema": "T", "dauer_minuten": 50, "hinweise": [],
                             "aufgaben": [], "notenschluessel": []})
        events = [
            ("message_start", {"type": "message_start", "message": {
                "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
                "content": [], "stop_reason": None, "stop_sequence": None,
                "usage": {"input_tokens": 10, "output_tokens": 1}}}),
            ("content_block_start", {"type": "content_block_start", "index": 0,
                                     "content_block": {"type": "text", "text": ""}}),
            ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                     "delta": {"type": "text_delta", "text": answer}}),
            ("content_block_stop", {"type": "content_block_stop", "index": 0}),
            ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                               "usage": {"output_tokens": 20}}),
            ("message_stop", {"type": "message_stop"}),
        ]
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for name, data in events:
            self.wfile.write(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode())


def test_anthropic_backend_request_shape():
    import anthropic

    srv, base = _serve(FakeClaude)
    be = AnthropicBackend.__new__(AnthropicBackend)
    be._anthropic = anthropic
    be.client = anthropic.Anthropic(base_url=base, api_key="test")
    be.model, be.effort = "claude-opus-5-5", "high"
    out = be.complete_json("SYS", "USER", TEST_SCHEMA, documents=[b"%PDF-1.4 fake"])
    srv.shutdown()
    assert out["dauer_minuten"] == 50
    body = FakeClaude.last_body
    assert body["model"] == "claude-opus-5-5"
    assert body["fallbacks"] == "default"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["messages"][0]["content"][0]["type"] == "document"
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
