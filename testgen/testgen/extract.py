"""PDF -> Text + Layout-Merkmale.

Pro Dokument wird data/extracted/<id>.json geschrieben mit:
  - text (anonymisiert), text pro Seite
  - Layout: Seitengröße, Ränder, häufigste Schriftart/-größe, Kopfzeilen, Kopf-Tabelle ja/nein
  - Aufgabenstruktur (heuristisch): Nummerierungsstil, Punkteformat, Anzahl Aufgaben, Punkte
  - Operatoren (Nenne, Erkläre, Berechne …)
  - needs_ocr: True, wenn das PDF keine Textebene hat (Scan)
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from .config import Config

# ---------------------------------------------------------------- Anonymisierung

TEACHER_PATTERNS = [
    # "Lehrer: Max Muster", "Lehrerin: Frau Huber", "Prüfer: …"
    r"(?:Lehrer(?:in)?|Lehrkraft|Prüfer(?:in)?|Fachlehrer(?:in)?|Lehrperson)\s*[:\-]\s*([^\n,|]{2,40})",
    # "Mag. Huber", "Dr. Maier", "Prof. Klein", "MMag. …", "Mag.a …"
    r"\b((?:MMag\.|Mag\.(?:a)?|Dr\.|Prof\.|OStR\.?|StR\.?|Dipl\.-Ing\.)\s*(?:[A-ZÄÖÜ][\wäöüß\-]+\s?){1,3})",
    # "Hr. Huber", "Herr Huber", "Frau Huber", "Fr. Huber"
    r"\b((?:Herr|Hr\.|Frau|Fr\.)\s+[A-ZÄÖÜ][\wäöüß\-]+)",
]
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def detect_teacher_names(text: str) -> list[str]:
    head = text[:1500]  # Namen stehen fast immer im Kopf
    found = []
    for pat in TEACHER_PATTERNS:
        for m in re.finditer(pat, head):
            name = m.group(1).strip(" .:-")
            if 2 < len(name) < 45 and not re.search(r"\d", name):
                found.append(name)
    return list(dict.fromkeys(found))


def anonymize(text: str, names: list[str], title: str = "TEST") -> str:
    out = EMAIL_RE.sub("", text)
    for name in sorted(set(n for n in names if n), key=len, reverse=True):
        # Wortgrenzen + Groß/Kleinschreibung beachten, damit z. B. das Kürzel "STAN"
        # nicht aus "Verstand" gelöscht wird
        out = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", "", out)
        # Nachnamen auch einzeln entfernen (z. B. "Huber" aus "Mag. Huber")
        last = name.split()[-1].strip(".")
        if len(last) > 3 and last[0].isupper():
            out = re.sub(rf"\b{re.escape(last)}\b", "", out)
    # Leere Felder wie "Lehrer:   " bereinigen
    out = re.sub(r"(Lehrer(?:in)?|Lehrkraft|Prüfer(?:in)?)\s*[:\-]\s*(?=\n|$)", "", out)
    out = re.sub(r"[ \t]{3,}", "  ", out)
    return out


# ---------------------------------------------------------------- Strukturerkennung

NUMBERING_STYLES = {
    "Aufgabe N": r"^\s*Aufgabe\s+(\d+)",
    "Beispiel N": r"^\s*(?:Beispiel|Bsp\.?)\s*(\d+)",
    "Frage N": r"^\s*Frage\s+(\d+)",
    "N.": r"^\s*(\d{1,2})\.\s+\S",
    "N)": r"^\s*(\d{1,2})\)\s+\S",
    "Roman": r"^\s*(I{1,3}|IV|V|VI{0,3}|IX|X)\.\s+\S",
}
SUB_STYLES = {"a)": r"^\s*[a-h]\)\s+\S", "(a)": r"^\s*\([a-h]\)\s+\S", "a.": r"^\s*[a-h]\.\s+\S"}
POINTS_RE = re.compile(
    r"(?P<pre>[\(\[/]?)\s*(?P<n>\d{1,2}(?:[.,]5)?)\s*(?P<unit>Punkte|Punkt|Pkt\.?|P\.?|BE|Pts?\.?)\s*(?P<post>[\)\]]?)",
)
OPERATORS = [
    "nenne", "zähle auf", "beschreibe", "erkläre", "erläutere", "begründe", "berechne",
    "bestimme", "vergleiche", "beurteile", "bewerte", "definiere", "skizziere", "zeichne",
    "ergänze", "ordne zu", "kreuze an", "markiere", "interpretiere", "analysiere", "fasse zusammen",
    "übersetze", "löse", "beweise", "zeige", "gib an", "stelle dar", "untersuche", "diskutiere",
    "überprüfe", "formuliere", "unterstreiche", "verbinde",
]


def analyze_structure(text: str) -> dict:
    lines = text.splitlines()
    num_counts = Counter()
    task_numbers = []
    for style, pat in NUMBERING_STYLES.items():
        hits = [m.group(1) for ln in lines if (m := re.match(pat, ln))]
        num_counts[style] = len(hits)
        if style != "Roman":
            task_numbers.append((len(hits), style, hits))
    numbering = num_counts.most_common(1)[0][0] if any(num_counts.values()) else "unbekannt"
    sub_counts = Counter({s: sum(bool(re.match(p, ln)) for ln in lines) for s, p in SUB_STYLES.items()})
    sub = sub_counts.most_common(1)[0][0] if any(sub_counts.values()) else ""

    pts_formats = Counter()
    pts_values = []
    for m in POINTS_RE.finditer(text):
        unit = m.group("unit").rstrip(".")
        fmt = f"{m.group('pre')}N {unit}{m.group('post')}".strip()
        pts_formats[fmt] += 1
        pts_values.append(float(m.group("n").replace(",", ".")))
    low = text.lower()
    ops = Counter({op: len(re.findall(rf"\b{op}\b", low)) for op in OPERATORS})
    ops = Counter({k: v for k, v in ops.items() if v})

    total_points = None
    m = re.search(r"(?:Gesamt|Summe|Gesamtpunkte|insgesamt|max\.?)\D{0,20}(\d{1,3})\s*(?:Punkte|P|BE)", text, re.I)
    if m:
        total_points = int(m.group(1))

    n_tasks = max(len(set(h)) for _, _, h in task_numbers) if task_numbers else 0
    return {
        "numbering_style": numbering,
        "sub_style": sub,
        "num_tasks": n_tasks,
        "points_format": pts_formats.most_common(1)[0][0] if pts_formats else "",
        "points_values": pts_values[:60],
        "total_points": total_points,
        "operators": dict(ops.most_common(15)),
        "has_multiple_choice": bool(re.search(r"[☐□○◯]|\[\s\]|kreuze", text, re.I)),
        "has_gap_text": bool(re.search(r"_{5,}|\.{8,}", text)) and "lücke" in low,
        "answer_lines": len(re.findall(r"^[\s_.]{20,}$", text, re.M)),
        "grade_key": bool(re.search(r"Notenschl|Beurteilung|Sehr gut|Genügend|Note\s*1", text, re.I)),
    }


def analyze_layout(pdf) -> dict:
    """Schriften, Größen, Ränder, Kopfbereich der ersten Seite."""
    fonts, sizes = Counter(), Counter()
    x0s, x1s = [], []
    header_lines: list[str] = []
    header_has_table = False
    for i, page in enumerate(pdf.pages[:4]):
        words = page.extract_words(extra_attrs=["fontname", "size"])
        for w in words:
            fonts[re.sub(r"^[A-Z]{6}\+", "", w["fontname"])] += 1
            sizes[round(w["size"] * 2) / 2] += 1
            x0s.append(w["x0"])
            x1s.append(w["x1"])
        if i == 0:
            top = page.height * 0.22
            header_text = page.within_bbox((0, 0, page.width, top)).extract_text() or ""
            header_lines = [ln.strip() for ln in header_text.splitlines() if ln.strip()][:8]
            rects = [r for r in page.rects if r["top"] < top]
            hlines = [ln for ln in page.lines if ln["top"] < top]
            header_has_table = len(rects) >= 2 or len(hlines) >= 3
    first = pdf.pages[0]
    body_size = sizes.most_common(1)[0][0] if sizes else 11
    big = [s for s in sizes if s >= body_size + 2]
    return {
        "page_width": float(first.width),
        "page_height": float(first.height),
        "font_main": fonts.most_common(1)[0][0] if fonts else "",
        "fonts": dict(fonts.most_common(5)),
        "font_size_body": body_size,
        "font_size_heading": max(big) if big else body_size + 3,
        "margin_left": round(min(x0s), 1) if x0s else 56.0,
        "margin_right": round(float(first.width) - max(x1s), 1) if x1s else 56.0,
        "header_lines": header_lines,
        "header_has_table": header_has_table,
    }


OCR_SYSTEM = (
    "Du transkribierst fotografierte/eingescannte Schul-Prüfungen originalgetreu als Text. "
    "Behalte Nummerierung, Punkteangaben, Antwortmöglichkeiten und Zeilenumbrüche bei. "
    "Handschriftliche Schülerantworten und Korrekturen der Lehrkraft lässt du weg; "
    "Formeln schreibst du in einfacher Textform (z. B. x^2, sqrt(x))."
)
OCR_PROMPT = (
    "Erste Zeile: 'LAYOUT: ' + ein Satz zum Aussehen (Kopfbereich mit Tabelle/Feldern? Wo stehen die "
    "Punkte? Schreiblinien, Kästchen, Tabellen, Abbildungen? Hand- oder computergeschrieben?). "
    "Danach den vollständigen Text des Tests."
)


def extract_pdf(path: Path) -> dict:
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        pages = [(p.extract_text() or "") for p in pdf.pages]
        layout = analyze_layout(pdf) if pdf.pages else {}
        n_pages = len(pdf.pages)
    text = "\n\n".join(pages)
    return {
        "pages_text": pages,
        "text": text,
        "num_pages": n_pages,
        "layout": layout,
        "needs_ocr": len(text.strip()) < 80 * max(n_pages, 1),
    }


def doc_id(rel_path: str) -> str:
    return hashlib.sha1(rel_path.encode()).hexdigest()[:12]


def run_extract(cfg: Config, backend=None, log=print) -> int:
    """Extrahiert alle PDFs in data/raw. Scans werden mit Claude transkribiert, falls backend gegeben."""
    manifest = {}
    mpath = cfg.data_dir / "manifest.jsonl"
    if mpath.exists():
        for line in mpath.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                manifest[rec["file"]] = rec
    cfg.extracted_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    for path in sorted(cfg.raw_dir.rglob("*")):
        if path.suffix.lower() != ".pdf":
            if path.is_file() and path.suffix.lower() in (".docx", ".doc", ".odt"):
                log(f"  – übersprungen (kein PDF, bitte als PDF exportieren): {path}")
            continue
        rel = str(path.relative_to(cfg.raw_dir))
        out = cfg.extracted_dir / f"{doc_id(rel)}.json"
        if out.exists():
            continue
        try:
            data = extract_pdf(path)
        except Exception as e:
            log(f"  ! {rel}: {e}")
            continue
        if data["needs_ocr"]:
            data["layout"] = {}  # Fotos/Scans: Seitenmaße & Schriften sind nicht messbar
        if data["needs_ocr"] and backend is not None:
            log(f"  Scan erkannt, Texterkennung mit Claude: {rel}")
            raw = backend.complete_text(OCR_SYSTEM, OCR_PROMPT, documents=[path.read_bytes()])
            note, _, body = raw.partition("\n")
            if note.upper().startswith("LAYOUT:"):
                data["layout_note"] = note[7:].strip()
                data["text"] = body.strip()
            else:
                data["text"] = raw
            data["pages_text"] = [data["text"]]
            data["needs_ocr"] = False
            data["ocr"] = "claude"
        meta = manifest.get(rel, {})
        names = detect_teacher_names(data["text"]) + list(cfg.redact_names)
        if meta.get("teacher"):
            names.append(meta["teacher"])
        rec = {
            "id": doc_id(rel),
            "file": rel,
            "folders": meta.get("folders") or list(Path(rel).parts[:-1]),
                        "teacher": meta.get("teacher", ""),
            "subject": meta.get("subject", ""),
            "grade": meta.get("grade", ""),
            "title": meta.get("title", ""),
            "detected_teachers": detect_teacher_names(data["text"]),
            "num_pages": data["num_pages"],
            "needs_ocr": data["needs_ocr"],
            "layout": data["layout"],
            "layout_note": data.get("layout_note", ""),
            "structure": analyze_structure(data["text"]),
            "text": anonymize(data["text"], names, cfg.header_title),
        }
        rec["layout"]["header_lines"] = [
            ln for ln in (anonymize(h, names).strip() for h in rec["layout"].get("header_lines", [])) if ln
        ]
        out.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        count += 1
        flag = " (SCAN – kein Text!)" if rec["needs_ocr"] else ""
        log(f"  ✓ {rel}: {rec['num_pages']} S., {rec['structure']['num_tasks']} Aufgaben{flag}")
    log(f"{count} Dokumente extrahiert nach {cfg.extracted_dir}")
    return count


def load_extracted(cfg: Config) -> list[dict]:
    return [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted(cfg.extracted_dir.glob("*.json"))
    ]
