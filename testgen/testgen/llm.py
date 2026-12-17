"""LLM-Backends.

- AnthropicBackend: Claude über die offizielle API (beste Qualität, kostet pro Aufruf ein paar Cent).
- OllamaBackend:    lokales Open-Source-Modell über Ollama (gratis, privat, braucht guten Rechner).
- MockBackend:      keine KI, liefert Platzhalter – nur zum Testen der Pipeline.

Alle Backends haben dieselbe Schnittstelle:
    complete_json(system, user_text, schema, documents=None) -> dict
    complete_text(system, user_text, documents=None) -> str
`documents` ist eine Liste von PDF-Bytes, die (nur bei Claude) direkt als PDF mitgeschickt werden –
praktisch für eingescannte PDFs ohne Textebene.
"""

from __future__ import annotations

import base64
import json
import re
from typing import Any

from .config import Config


class LLMError(RuntimeError):
    pass


class AnthropicBackend:
    def __init__(self, model: str = "claude-opus-5-5", effort: str = "high"):
        import anthropic  # erst hier importieren, damit Ollama/Mock ohne SDK laufen

        self._anthropic = anthropic
        # Zugangsdaten: `ant auth login` oder Umgebungsvariable ANTHROPIC_API_KEY
        self.client = anthropic.Anthropic()
        self.model = model
        self.effort = effort

    def _content(self, user_text: str, documents: list[bytes] | None) -> list[dict]:
        content: list[dict] = []
        for pdf in documents or []:
            content.append(
                {
                    "type": "document",
                    "source": {
                        "type": "base64",
                        "media_type": "application/pdf",
                        "data": base64.standard_b64encode(pdf).decode("ascii"),
                    },
                }
            )
        content.append({"type": "text", "text": user_text})
        return content

    def _run(self, system: str, user_text: str, documents, output_format: dict | None) -> str:
        output_config: dict[str, Any] = {"effort": self.effort}
        if output_format:
            output_config["format"] = output_format
        kwargs: dict[str, Any] = dict(
            model=self.model,
            max_tokens=64000,
            # Der System-Prompt (Stilprofil + Beispieltests) ist bei vielen Aufrufen gleich -> cachen
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": self._content(user_text, documents)}],
            output_config=output_config,
        )
        try:
            # Streaming, damit lange Antworten nicht in einen HTTP-Timeout laufen.
            # fallbacks="default": lehnt das Modell ab, springt serverseitig ein Ersatzmodell ein.
            with self.client.beta.messages.stream(
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                **kwargs,
            ) as stream:
                message = stream.get_final_message()
        except self._anthropic.AuthenticationError as e:
            raise LLMError(
                "Keine gültigen Claude-Zugangsdaten. `ant auth login` ausführen "
                "oder ANTHROPIC_API_KEY setzen."
            ) from e
        except self._anthropic.RateLimitError as e:
            raise LLMError("Rate-Limit erreicht – kurz warten und nochmal versuchen.") from e
        except self._anthropic.APIStatusError as e:
            raise LLMError(f"Claude-API-Fehler {e.status_code}: {e.message}") from e
        except self._anthropic.APIConnectionError as e:
            raise LLMError("Keine Verbindung zur Claude-API.") from e

        if message.stop_reason == "refusal":
            raise LLMError("Das Modell hat die Anfrage abgelehnt.")
        if message.stop_reason == "max_tokens":
            raise LLMError("Antwort wurde abgeschnitten (max_tokens erreicht).")
        text = "".join(b.text for b in message.content if b.type == "text")
        if not text.strip():
            raise LLMError("Leere Antwort vom Modell.")
        return text

    def complete_json(self, system, user_text, schema, documents=None) -> dict:
        text = self._run(
            system, user_text, documents, {"type": "json_schema", "schema": schema}
        )
        return json.loads(text)

    def complete_text(self, system, user_text, documents=None) -> str:
        return self._run(system, user_text, documents, None)


class OllamaBackend:
    """Lokales Modell über Ollama (https://ollama.com). Vorher: `ollama pull <modell>`."""

    def __init__(self, model: str, url: str = "http://localhost:11434"):
        self.model = model
        self.url = url.rstrip("/")

    def _chat(self, system: str, user_text: str, fmt: Any = None) -> str:
        import requests

        body: dict[str, Any] = {
            "model": self.model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_text},
            ],
            # Großes Kontextfenster, weil Beispieltests + Stoff lang sind
            "options": {"num_ctx": 32768, "temperature": 0.7},
        }
        if fmt is not None:
            body["format"] = fmt
        try:
            r = requests.post(f"{self.url}/api/chat", json=body, timeout=1800)
        except requests.ConnectionError as e:
            raise LLMError(
                f"Ollama läuft nicht unter {self.url}. Starte es mit `ollama serve`."
            ) from e
        if r.status_code != 200:
            raise LLMError(f"Ollama-Fehler {r.status_code}: {r.text[:300]}")
        return r.json()["message"]["content"]

    def complete_json(self, system, user_text, schema, documents=None) -> dict:
        if documents:
            raise LLMError(
                "Lokale Modelle können keine PDFs direkt lesen – Text zuerst extrahieren "
                "(gescannte PDFs brauchen OCR)."
            )
        text = self._chat(system, user_text, fmt=schema)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            m = re.search(r"\{.*\}", text, re.S)
            if not m:
                raise LLMError("Lokales Modell hat kein gültiges JSON geliefert.")
            return json.loads(m.group(0))

    def complete_text(self, system, user_text, documents=None) -> str:
        if documents:
            raise LLMError("Lokale Modelle können keine PDFs direkt lesen.")
        return self._chat(system, user_text)


class MockBackend:
    """Ohne KI: baut aus dem Stoff simple Platzhalter-Fragen. Nur zum Testen von Layout & Pipeline."""

    def complete_text(self, system, user_text, documents=None) -> str:
        return (
            "(Mock) Stilbeschreibung: kurze, nummerierte Aufgaben mit Punkteangabe rechts, "
            "Operatoren wie 'Nenne', 'Erkläre', 'Berechne'."
        )

    def complete_json(self, system, user_text, schema, documents=None) -> dict:
        stoff = user_text.split("=== STOFF ===", 1)[-1]
        sentences = [
            s.strip()
            for s in re.split(r"(?<=[.!?])\s+|\n+", stoff)
            if 25 < len(s.strip()) < 220 and "===" not in s
        ]
        if not sentences:
            sentences = ["Dies ist ein Platzhaltersatz aus dem Stoff."]
        mode_questions_only = "MODUS: fragen" in user_text
        ops = ["Nenne", "Erkläre", "Beschreibe", "Begründe", "Vergleiche"]
        tasks = []
        for i, s in enumerate(sentences[:6]):
            short = s[:90].rstrip(" ,.;:")
            tasks.append(
                {
                    "nummer": str(i + 1),
                    "titel": "",
                    "einleitung": "",
                    "typ": "offen",
                    "punkte": 2 + (i % 3),
                    "teilaufgaben": [
                        {
                            "label": "",
                            "text": f"{ops[i % len(ops)]}: {short}.",
                            "punkte": 2 + (i % 3),
                            "optionen": [],
                            "antwortzeilen": 3,
                        }
                    ],
                    "loesung": f"Erwartet: {s}",
                }
            )
        return {
            "fach": "Mock-Fach",
            "thema": "Mock-Thema",
            "dauer_minuten": 0 if mode_questions_only else 45,
            "hinweise": [] if mode_questions_only else ["Schreibe sauber und leserlich."],
            "aufgaben": tasks,
            "notenschluessel": [],
        }


def get_backend(cfg: Config, name: str | None = None):
    name = name or cfg.backend
    if name == "anthropic":
        return AnthropicBackend(cfg.anthropic_model, cfg.anthropic_effort)
    if name == "ollama":
        return OllamaBackend(cfg.ollama_model, cfg.ollama_url)
    if name == "mock":
        return MockBackend()
    raise ValueError(f"Unbekanntes Backend: {name}")
