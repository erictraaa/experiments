"""Stilprofile pro Lehrer (= Stilgruppe).

Ein Profil fasst alle alten Tests einer Gruppe zusammen:
  - Statistik (Aufgabenanzahl, Punkte, Nummerierung, Operatoren, Layout-Maße)
  - eine von der KI geschriebene Stilbeschreibung ("Wie formuliert dieser Lehrer?")
  - die Liste der zugehörigen Dokumente (für Few-Shot-Beispiele bei der Generierung)

Das ist das eigentliche "Modell" pro Lehrer: kein neu trainiertes Netz, sondern ein
Stilprofil + Beispiele, mit denen ein großes Sprachmodell den Stil nachahmt.
"""

from __future__ import annotations

import csv
import json
import re
import statistics
from collections import Counter
from pathlib import Path

from .config import Config
from .extract import load_extracted


def slug(s: str) -> str:
    s = s.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "unbekannt"


def group_key(doc: dict, cfg: Config, manual: dict[str, str]) -> str:
    if cfg.group_by == "manual":
        return manual.get(doc["file"], "unzugeordnet")
    if cfg.group_by == "teacher":
        return doc.get("teacher") or "unbekannt"
    if cfg.group_by == "teacher_subject":
        return f"{doc.get('teacher') or 'unbekannt'} {doc.get('subject') or ''}".strip()
    if cfg.group_by == "detected":
        return doc["detected_teachers"][0] if doc["detected_teachers"] else "unbekannt"
    folders = doc.get("folders") or []
    depth = max(1, cfg.group_folder_depth)
    return "/".join(folders[:depth]) if folders else "alle"


def load_manual_groups(cfg: Config) -> dict[str, str]:
    p = cfg.data_dir / "groups.csv"
    if not p.exists():
        return {}
    with p.open(encoding="utf-8") as f:
        return {row[0]: row[1] for row in csv.reader(f) if len(row) >= 2}


def _mode(values, default=""):
    values = [v for v in values if v not in ("", None, "unbekannt")]
    return Counter(values).most_common(1)[0][0] if values else default


def _median(values, default=0.0):
    values = [v for v in values if v is not None]
    return float(statistics.median(values)) if values else default


def aggregate(docs: list[dict]) -> dict:
    st = [d["structure"] for d in docs]
    lay = [d["layout"] for d in docs if "font_main" in (d.get("layout") or {})]
    ops = Counter()
    for s in st:
        ops.update(s["operators"])
    header_lines = Counter(ln for l in lay for ln in l.get("header_lines", []))
    all_points = [p for s in st for p in s["points_values"]]
    notes = [d.get("layout_note", "") for d in docs if d.get("layout_note")]
    return {
        "num_docs": len(docs),
        "layout_notes": notes[:8],
        "pages_median": _median([d["num_pages"] for d in docs], 1),
        "tasks_median": _median([s["num_tasks"] for s in st if s["num_tasks"]], 5),
        "total_points_median": _median([s["total_points"] for s in st], 0) or None,
        "points_per_item_median": _median(all_points, 0) or None,
        "numbering_style": _mode([s["numbering_style"] for s in st], "N."),
        "sub_style": _mode([s["sub_style"] for s in st], "a)"),
        "points_format": _mode([s["points_format"] for s in st], "(N P)"),
        "top_operators": [op for op, _ in ops.most_common(10)],
        "uses_multiple_choice": sum(s["has_multiple_choice"] for s in st) >= max(1, len(st) // 3),
        "uses_answer_lines": sum(s["answer_lines"] > 0 for s in st) >= max(1, len(st) // 3),
        "uses_grade_key": sum(s["grade_key"] for s in st) >= max(1, len(st) // 3),
        "layout": {
            "font_main": _mode([l["font_main"] for l in lay], "Helvetica"),
            "font_size_body": _median([l["font_size_body"] for l in lay], 11),
            "font_size_heading": _median([l["font_size_heading"] for l in lay], 14),
            "margin_left": _median([l["margin_left"] for l in lay], 56),
            "margin_right": _median([l["margin_right"] for l in lay], 56),
            "page_width": _median([l["page_width"] for l in lay], 595.3),
            "page_height": _median([l["page_height"] for l in lay], 841.9),
            "header_has_table": (sum(l["header_has_table"] for l in lay) >= max(1, len(lay) / 2)) if lay
            else sum(("tabelle" in n.lower() or "feld" in n.lower()) for n in notes) >= max(1, len(notes) / 2),
            # Kopfzeilen, die in mehreren Tests gleich vorkommen (z. B. "Name: ____ Klasse: __")
            "typical_header_lines": [
                ln for ln, c in header_lines.most_common(8) if c >= max(2, len(lay) // 2) or len(lay) == 1
            ],
        },
    }


STYLE_SYSTEM = """Du bist Experte für Schulprüfungen im deutschsprachigen Raum.
Du analysierst alte Tests EINER Lehrkraft und beschreibst ihren Stil so präzise, dass
jemand anderes neue Tests schreiben kann, die nicht von ihren zu unterscheiden sind.
Nenne keine Personennamen."""

STYLE_PROMPT = """Hier sind {n} alte Tests derselben Lehrkraft (anonymisiert).

{examples}

Beschreibe den Stil dieser Lehrkraft als Markdown-Liste unter diesen Überschriften:
## Aufbau (Kopf, Hinweise, Reihenfolge, Länge, Anzahl Aufgaben, Punkteverteilung)
## Aufgabentypen (welche, wie häufig, typische Kombinationen)
## Formulierungen (Operatoren, Satzbau, Du/Sie, typische Wendungen – mit wörtlichen Beispielen)
## Schwierigkeit (Wissen vs. Verständnis vs. Transfer, Anteil schwerer Aufgaben)
## Eigenheiten (alles, was diese Tests wiedererkennbar macht)
Sei konkret, keine allgemeinen Floskeln."""


def describe_style(docs: list[dict], backend, max_chars: int = 60000) -> str:
    parts, used = [], 0
    for i, d in enumerate(sorted(docs, key=lambda d: -len(d["text"]))):
        t = d["text"].strip()
        if not t:
            continue
        t = t[:15000]
        if used + len(t) > max_chars:
            break
        parts.append(f"=== TEST {i + 1} ===\n{t}")
        used += len(t)
    if not parts:
        return ""
    return backend.complete_text(
        STYLE_SYSTEM, STYLE_PROMPT.format(n=len(parts), examples="\n\n".join(parts))
    )


def run_profile(cfg: Config, backend=None, only: str | None = None, log=print) -> dict[str, dict]:
    docs = [d for d in load_extracted(cfg) if d["text"].strip()]
    if not docs:
        raise SystemExit("Keine extrahierten Dokumente gefunden – zuerst `testgen extract` ausführen.")
    manual = load_manual_groups(cfg)
    groups: dict[str, list[dict]] = {}
    for d in docs:
        groups.setdefault(group_key(d, cfg, manual), []).append(d)
    cfg.profiles_dir.mkdir(parents=True, exist_ok=True)
    result = {}
    for name, gdocs in sorted(groups.items()):
        if only and slug(name) != slug(only):
            continue
        prof = {
            "id": slug(name),
            "name": name,
            "doc_ids": [d["id"] for d in gdocs],
            "stats": aggregate(gdocs),
            "style_description": "",
        }
        if backend is not None:
            log(f"  Stilanalyse für '{name}' ({len(gdocs)} Tests) …")
            prof["style_description"] = describe_style(gdocs, backend)
        path = cfg.profiles_dir / f"{prof['id']}.json"
        path.write_text(json.dumps(prof, ensure_ascii=False, indent=1), encoding="utf-8")
        result[prof["id"]] = prof
        log(f"  ✓ Profil {prof['id']}: {len(gdocs)} Tests -> {path}")
    return result


def load_profile(cfg: Config, profile_id: str) -> dict:
    p = cfg.profiles_dir / f"{slug(profile_id)}.json"
    if not p.exists():
        avail = ", ".join(x.stem for x in cfg.profiles_dir.glob("*.json")) or "keine"
        raise SystemExit(f"Profil '{profile_id}' nicht gefunden. Vorhanden: {avail}")
    return json.loads(p.read_text(encoding="utf-8"))


def list_profiles(cfg: Config) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(cfg.profiles_dir.glob("*.json"))]
