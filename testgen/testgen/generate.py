"""Erzeugt einen neuen Test aus Teststoff im Stil eines Lehrerprofils.

Ablauf:
 1. Stoff einlesen (PDF oder Text).
 2. Die alten Tests des Profils auswählen, die inhaltlich am nächsten am Stoff sind (TF-IDF),
    plus ggf. weitere, bis num_examples erreicht ist.
 3. Prompt = Stilprofil + Beispieltests + Stoff -> LLM liefert strukturiertes JSON.
 4. JSON prüfen, Punkte nachrechnen.
"""

from __future__ import annotations

from pathlib import Path

from .config import Config
from .extract import load_extracted

# Ausgabeschema – wird bei Claude per Structured Outputs erzwungen.
TEST_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "required": ["fach", "thema", "dauer_minuten", "hinweise", "aufgaben", "notenschluessel"],
    "properties": {
        "fach": {"type": "string"},
        "thema": {"type": "string"},
        "dauer_minuten": {"type": "integer", "description": "0, wenn unbekannt"},
        "hinweise": {"type": "array", "items": {"type": "string"}},
        "aufgaben": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["nummer", "titel", "einleitung", "typ", "punkte", "teilaufgaben", "loesung"],
                "properties": {
                    "nummer": {"type": "string"},
                    "titel": {"type": "string", "description": "leer, wenn der Lehrer keine Titel nutzt"},
                    "einleitung": {"type": "string", "description": "Text/Material vor den Teilaufgaben, sonst leer"},
                    "typ": {
                        "type": "string",
                        "enum": [
                            "offen", "multiple_choice", "lueckentext", "zuordnung",
                            "wahr_falsch", "rechnung", "zeichnung", "tabelle",
                        ],
                    },
                    "punkte": {"type": "number"},
                    "teilaufgaben": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["label", "text", "punkte", "optionen", "antwortzeilen"],
                            "properties": {
                                "label": {"type": "string", "description": "z. B. 'a)' oder leer"},
                                "text": {"type": "string"},
                                "punkte": {"type": "number"},
                                "optionen": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "Antwortmöglichkeiten bei MC/Zuordnung, sonst leer",
                                },
                                "antwortzeilen": {
                                    "type": "integer",
                                    "description": "Anzahl Schreiblinien darunter (0 = keine)",
                                },
                            },
                        },
                    },
                    "loesung": {"type": "string", "description": "Erwartungshorizont / Musterlösung"},
                },
            },
        },
        "notenschluessel": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["note", "ab_punkte"],
                "properties": {"note": {"type": "string"}, "ab_punkte": {"type": "number"}},
            },
        },
    },
}


SYSTEM_TEMPLATE = """Du bist eine erfahrene Lehrkraft und schreibst Übungstests für Schüler:innen.
Deine Aufgabe: einen NEUEN Test schreiben, der so aussieht und sich so liest, als hätte ihn
genau die Lehrkraft geschrieben, deren alte Tests unten stehen.

Regeln:
- Frage NUR Inhalte ab, die im mitgelieferten STOFF vorkommen. Erfinde keine Fakten.
- Kopiere keine Aufgaben aus den Beispieltests wörtlich; übernimm Stil, Aufbau, Formulierungen,
  Aufgabentypen, Punkteverteilung und Schwierigkeitsmischung.
- Keine Namen von Lehrkräften, Schulen oder Schüler:innen.
- Jede Aufgabe bekommt eine korrekte, vollständige Musterlösung im Feld "loesung".
- Punkte der Teilaufgaben müssen sich zur Aufgabenpunktzahl summieren.
- Gib als "nummer" die Nummer im Stil der Lehrkraft an (z. B. "1", "Aufgabe 1" -> nur "1").

=== STILPROFIL: STATISTIK ===
{stats}

=== STILPROFIL: BESCHREIBUNG ===
{style}

=== BEISPIELTESTS DIESER LEHRKRAFT ===
{examples}
"""

USER_TEMPLATE = """MODUS: {mode}
{mode_hint}
{extra}

=== STOFF ===
{stoff}"""

MODE_HINTS = {
    "test": (
        "Erstelle einen vollständigen Test im Umfang typischer Tests dieser Lehrkraft "
        "(ca. {tasks} Aufgaben, ca. {points} Punkte), inkl. Hinweisen und – falls die Lehrkraft "
        "das macht – Notenschlüssel."
    ),
    "fragen": (
        "Erstelle nur eine Liste von {n_questions} Prüfungsfragen im Stil dieser Lehrkraft "
        "(jede Frage = eine Aufgabe, ohne Hinweise und Notenschlüssel)."
    ),
}


def read_stoff(path: str | Path) -> tuple[str, bytes | None]:
    """Liefert (Text, PDF-Bytes oder None)."""
    p = Path(path)
    if p.suffix.lower() == ".pdf":
        import pdfplumber

        with pdfplumber.open(p) as pdf:
            text = "\n\n".join((pg.extract_text() or "") for pg in pdf.pages)
        return text, p.read_bytes()
    return p.read_text(encoding="utf-8"), None


def pick_examples(stoff: str, docs: list[dict], k: int) -> list[dict]:
    docs = [d for d in docs if d["text"].strip()]
    if len(docs) <= k:
        return docs
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity

        vec = TfidfVectorizer(max_features=20000, ngram_range=(1, 2), sublinear_tf=True)
        m = vec.fit_transform([stoff] + [d["text"] for d in docs])
        sims = cosine_similarity(m[0], m[1:]).ravel()
        order = sims.argsort()[::-1]
    except Exception:
        order = range(len(docs))
    # Hälfte nach Themennähe, Rest nach Länge (repräsentative "volle" Tests)
    near = [docs[i] for i in list(order)[: max(1, k // 2 + k % 2)]]
    rest = sorted((d for d in docs if d not in near), key=lambda d: -len(d["text"]))
    return near + rest[: k - len(near)]


def _format_stats(stats: dict) -> str:
    lay = stats.get("layout", {})
    lines = [
        f"- Anzahl ausgewerteter Tests: {stats['num_docs']}",
        f"- Typische Seitenzahl: {stats['pages_median']:.0f}",
        f"- Typische Anzahl Aufgaben: {stats['tasks_median']:.0f}",
        f"- Typische Gesamtpunkte: {stats['total_points_median'] or 'unbekannt'}",
        f"- Nummerierung: {stats['numbering_style']}, Teilaufgaben: {stats['sub_style'] or 'keine'}",
        f"- Punkteformat: {stats['points_format'] or 'unbekannt'}",
        f"- Häufigste Operatoren: {', '.join(stats['top_operators']) or 'unbekannt'}",
        f"- Multiple Choice: {'ja' if stats['uses_multiple_choice'] else 'selten/nie'}",
        f"- Notenschlüssel auf dem Test: {'ja' if stats['uses_grade_key'] else 'nein'}",
        f"- Typische Kopfzeilen: {' | '.join(lay.get('typical_header_lines', [])) or '–'}",
    ]
    for n in stats.get("layout_notes", [])[:4]:
        lines.append(f"- Layout-Beobachtung: {n}")
    return "\n".join(lines)


def build_prompts(profile: dict, docs: list[dict], stoff: str, mode: str, cfg: Config,
                  n_questions: int = 10, extra: str = "") -> tuple[str, str]:
    by_id = {d["id"]: d for d in docs}
    pdocs = [by_id[i] for i in profile["doc_ids"] if i in by_id]
    examples = pick_examples(stoff, pdocs, cfg.num_examples)
    ex_text = "\n\n".join(
        f"--- Beispieltest {i + 1} ---\n{d['text'][:20000]}" for i, d in enumerate(examples)
    ) or "(keine Beispiele vorhanden)"
    stats = profile["stats"]
    system = SYSTEM_TEMPLATE.format(
        stats=_format_stats(stats),
        style=profile.get("style_description") or "(keine Beschreibung – orientiere dich an den Beispielen)",
        examples=ex_text,
    )
    hint = MODE_HINTS[mode].format(
        tasks=round(stats["tasks_median"]) or 5,
        points=stats["total_points_median"] or "übliche",
        n_questions=n_questions,
    )
    user = USER_TEMPLATE.format(
        mode=mode,
        mode_hint=hint,
        extra=f"Zusätzliche Wünsche: {extra}" if extra else "",
        stoff=stoff[:150000],
    )
    return system, user


def normalize(test: dict) -> dict:
    """Punkte konsistent machen und Gesamtpunkte berechnen."""
    total = 0.0
    for i, a in enumerate(test.get("aufgaben", []), 1):
        a["nummer"] = (a.get("nummer") or str(i)).strip()
        subs = a.get("teilaufgaben") or []
        sub_sum = sum(float(t.get("punkte") or 0) for t in subs)
        if sub_sum > 0:
            a["punkte"] = sub_sum
        total += float(a.get("punkte") or 0)
    test["gesamtpunkte"] = total
    return test


def generate_test(cfg: Config, backend, profile: dict, stoff_path: str | Path, mode: str = "test",
                  n_questions: int = 10, extra: str = "", send_pdf: bool = False) -> dict:
    if mode not in MODE_HINTS:
        raise ValueError("mode muss 'test' oder 'fragen' sein")
    stoff, pdf_bytes = read_stoff(stoff_path)
    documents = None
    if len(stoff.strip()) < 200:
        if pdf_bytes is None:
            raise SystemExit("Der Stoff ist (fast) leer.")
        # Gescannter Stoff: als PDF direkt an Claude schicken
        send_pdf = True
    if send_pdf and pdf_bytes is not None:
        documents = [pdf_bytes]
        stoff = stoff or "(Siehe angehängtes PDF.)"
    docs = load_extracted(cfg)
    system, user = build_prompts(profile, docs, stoff, mode, cfg, n_questions, extra)
    test = backend.complete_json(system, user, TEST_SCHEMA, documents=documents)
    test = normalize(test)
    test["_meta"] = {"profil": profile["id"], "modus": mode, "stoff": Path(stoff_path).name}
    return test
