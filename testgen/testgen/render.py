"""Rendert einen generierten Test als PDF im Layout des Lehrerprofils.

Übernommen werden (soweit erkannt): Seitengröße, Ränder, Schriftfamilie, Schriftgrößen,
Kopfbereich mit Tabelle (Name/Klasse/Datum), Nummerierungsstil, Punkteformat rechts,
Schreiblinien und Notenschlüssel. Statt Lehrername steht "TEST" im Kopf.

Erzeugt zwei Dateien: <name>.pdf (Test) und <name>_loesung.pdf (Musterlösung).
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Flowable, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

# ------------------------------------------------------------------ Schriften

FONT_DIRS = [
    "/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.fonts"),
    os.path.expanduser("~/Library/Fonts"), "/Library/Fonts", "/System/Library/Fonts",
    r"C:\Windows\Fonts",
]
# Schrift im Original -> Kandidaten (Original zuerst, dann metrisch kompatible freie Schriften)
FONT_FAMILIES = {
    "arial": ["Arial", "LiberationSans", "Arimo", "DejaVuSans"],
    "helvetica": ["Helvetica", "LiberationSans", "Arimo", "DejaVuSans"],
    "calibri": ["Calibri", "Carlito", "LiberationSans", "DejaVuSans"],
    "cambria": ["Cambria", "Caladea", "LiberationSerif", "DejaVuSerif"],
    "times": ["TimesNewRoman", "Times New Roman", "LiberationSerif", "Tinos", "DejaVuSerif"],
    "georgia": ["Georgia", "LiberationSerif", "DejaVuSerif"],
    "verdana": ["Verdana", "DejaVuSans"],
    "comic": ["ComicSansMS", "Comic Sans MS", "ComicNeue", "DejaVuSans"],
    "segoe": ["SegoeUI", "Segoe UI", "OpenSans", "DejaVuSans"],
    "courier": ["CourierNew", "LiberationMono", "DejaVuSansMono"],
}
_font_index: dict[str, str] | None = None


def _index_fonts() -> dict[str, str]:
    global _font_index
    if _font_index is None:
        _font_index = {}
        for d in FONT_DIRS:
            if not os.path.isdir(d):
                continue
            for root, _, files in os.walk(d):
                for f in files:
                    if f.lower().endswith(".ttf"):
                        key = re.sub(r"[\s_-]", "", f[:-4]).lower()
                        _font_index.setdefault(key, os.path.join(root, f))
    return _font_index


def _find_ttf(name: str, bold: bool) -> str | None:
    idx = _index_fonts()
    base = re.sub(r"[\s_-]", "", name).lower()
    cands = [base + "bold", base + "bd", base + "-bold", base + "b"] if bold else [base + "regular", base, base + "book"]
    if name.lower() in ("arial", "timesnewroman", "times new roman", "verdana", "georgia", "calibri", "cambria"):
        cands += [base[:5] + ("bd" if bold else ""), base[:6] + ("bd" if bold else "")]
    for c in cands:
        c = re.sub(r"[\s_-]", "", c)
        if c in idx:
            return idx[c]
    return None


def register_font(original: str) -> tuple[str, str, bool]:
    """Gibt (regular, bold, unicode_ok) zurück. Fällt auf Helvetica/Times zurück."""
    o = (original or "").lower()
    family = next((fam for key, fam in FONT_FAMILIES.items() if key in o), None)
    if family is None:
        family = FONT_FAMILIES["times"] if ("serif" in o and "sans" not in o) else FONT_FAMILIES["arial"]
    for cand in family:
        reg, bold = _find_ttf(cand, False), _find_ttf(cand, True)
        if reg:
            rn, bn = f"TG-{cand}", f"TG-{cand}-Bold"
            if rn not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(rn, reg))
                pdfmetrics.registerFont(TTFont(bn, bold or reg))
            return rn, bn, True
    serif = family is FONT_FAMILIES["times"] or family is FONT_FAMILIES["cambria"]
    return ("Times-Roman", "Times-Bold", False) if serif else ("Helvetica", "Helvetica-Bold", False)


# ------------------------------------------------------------------ Bausteine


class AnswerLines(Flowable):
    def __init__(self, n: int, width: float, gap: float = 8 * mm):
        super().__init__()
        self.n, self.w, self.gap = n, width, gap

    def wrap(self, aw, ah):
        return self.w, self.n * self.gap + 2

    def draw(self):
        c = self.canv
        c.setStrokeColor(colors.Color(0.55, 0.55, 0.55))
        c.setLineWidth(0.5)
        for i in range(self.n):
            y = self.n * self.gap - (i + 1) * self.gap + 2
            c.line(0, y, self.w, y)


def fmt_number(nummer: str, style: str, idx: int) -> str:
    n = re.sub(r"[^\dIVXivx]", "", nummer) or str(idx)
    return {
        "Aufgabe N": f"Aufgabe {n}",
        "Beispiel N": f"Beispiel {n}",
        "Frage N": f"Frage {n}",
        "N)": f"{n})",
        "Roman": f"{_roman(idx)}.",
    }.get(style, f"{n}.")


def _roman(n: int) -> str:
    vals = [(10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
    out = ""
    for v, s in vals:
        while n >= v:
            out += s
            n -= v
    return out


def fmt_points(p: float, fmt: str) -> str:
    n = f"{p:g}".replace(".", ",")
    if not fmt:
        return f"/{n} P"
    return fmt.replace("N", n, 1)


def fmt_label(label: str, sub_style: str, i: int) -> str:
    if label.strip():
        return label.strip()
    letter = "abcdefghijklmnop"[i % 16]
    return {"(a)": f"({letter})", "a.": f"{letter}."}.get(sub_style, f"{letter})")


# ------------------------------------------------------------------ Rendering


def _styles(reg: str, bold: str, body: float, heading: float):
    return {
        "title": ParagraphStyle("title", fontName=bold, fontSize=heading + 4, leading=(heading + 4) * 1.2, alignment=TA_CENTER),
        "sub": ParagraphStyle("sub", fontName=reg, fontSize=body + 1, leading=(body + 1) * 1.3, alignment=TA_CENTER),
        "h": ParagraphStyle("h", fontName=bold, fontSize=body + 1, leading=(body + 1) * 1.3, spaceBefore=4),
        "body": ParagraphStyle("body", fontName=reg, fontSize=body, leading=body * 1.35),
        "small": ParagraphStyle("small", fontName=reg, fontSize=body - 1, leading=(body - 1) * 1.3),
        "pts": ParagraphStyle("pts", fontName=reg, fontSize=body, leading=body * 1.35, alignment=2),
    }


def _p(text: str, style) -> Paragraph:
    return Paragraph(escape(text or "").replace("\n", "<br/>"), style)


def _header(test: dict, title: str, lay: dict, st: dict, width: float, with_fields: bool) -> list:
    out = []
    fach = test.get("fach", "")
    thema = test.get("thema", "")
    meta = " – ".join(x for x in (fach, thema) if x)
    if lay.get("header_has_table") and with_fields:
        right = []
        if test.get("dauer_minuten"):
            right.append(f"Zeit: {test['dauer_minuten']} min")
        if test.get("gesamtpunkte"):
            right.append(f"Punkte: ____ / {test['gesamtpunkte']:g}")
        data = [
            [_p(title, st["title"]), _p(meta, st["sub"])],
            [_p("Name: ______________________________", st["body"]), _p("Klasse: ________   Datum: __________", st["body"])],
            [_p("  ".join(right), st["body"]), _p("Note: ________", st["body"])],
        ]
        t = Table(data, colWidths=[width * 0.55, width * 0.45])
        t.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.8, colors.black),
            ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.black),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        out.append(t)
    else:
        out.append(_p(title, st["title"]))
        if meta:
            out.append(_p(meta, st["sub"]))
        if with_fields:
            out.append(Spacer(1, 4 * mm))
            line = "Name: ______________________   Klasse: ______   Datum: __________"
            if test.get("gesamtpunkte"):
                line += f"   Punkte: ____/{test['gesamtpunkte']:g}"
            out.append(_p(line, st["body"]))
    out.append(Spacer(1, 5 * mm))
    return out


def _page_deco(font: str, label: str):
    def deco(canvas, doc):
        canvas.saveState()
        canvas.setFont(font, 8)
        canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 10 * mm, f"{label} – Seite {doc.page}")
        canvas.restoreState()
    return deco


def render_pdf(test: dict, profile: dict, out_path: str | Path, title: str = "TEST",
               solution: bool = False) -> Path:
    stats = profile.get("stats", {})
    lay = stats.get("layout", {})
    reg, bold, uni = register_font(lay.get("font_main", ""))
    body = float(min(max(lay.get("font_size_body", 11), 9), 14))
    heading = float(min(max(lay.get("font_size_heading", body + 3), body + 1), 22))
    st = _styles(reg, bold, body, heading)
    pw, ph = float(lay.get("page_width", 595.3)), float(lay.get("page_height", 841.9))
    ml = float(min(max(lay.get("margin_left", 56), 28), 90))
    mr = float(min(max(lay.get("margin_right", 56), 28), 90))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(out_path), pagesize=(pw, ph), leftMargin=ml, rightMargin=mr,
                            topMargin=18 * mm, bottomMargin=18 * mm, title=title, author="")
    width = pw - ml - mr
    numbering = stats.get("numbering_style", "N.")
    sub_style = stats.get("sub_style", "a)")
    pfmt = stats.get("points_format", "(N P)")
    box = "☐" if uni else "[  ]"
    mode = test.get("_meta", {}).get("modus", "test")

    story = _header(test, f"{title} – Lösung" if solution else title, lay, st, width,
                    with_fields=(mode == "test" and not solution))
    if not solution and test.get("hinweise"):
        for h in test["hinweise"]:
            story.append(_p(f"• {h}", st["small"]))
        story.append(Spacer(1, 4 * mm))

    for i, a in enumerate(test.get("aufgaben", []), 1):
        block = []
        head = fmt_number(a.get("nummer", ""), numbering, i)
        if a.get("titel"):
            head += f"  {a['titel']}"
        pts = fmt_points(float(a.get("punkte") or 0), pfmt) if a.get("punkte") else ""
        row = Table([[_p(head, st["h"]), _p(pts, st["pts"])]], colWidths=[width * 0.8, width * 0.2])
        row.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                 ("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
        block.append(row)
        if a.get("einleitung"):
            block.append(_p(a["einleitung"], st["body"]))
            block.append(Spacer(1, 2 * mm))
        if solution:
            block.append(_p(a.get("loesung", ""), st["body"]))
            story.append(KeepTogether(block))
            story.append(Spacer(1, 5 * mm))
            continue
        subs = a.get("teilaufgaben") or []
        single = len(subs) == 1
        for j, t in enumerate(subs):
            label = "" if single else fmt_label(t.get("label", ""), sub_style, j) + " "
            sub_pts = "" if single or not t.get("punkte") else fmt_points(float(t["punkte"]), pfmt)
            r = Table([[_p(f"{label}{t.get('text', '')}", st["body"]), _p(sub_pts, st["small"])]],
                      colWidths=[width * 0.85, width * 0.15])
            r.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0 if single else 10),
                                   ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            block.append(r)
            for opt in t.get("optionen") or []:
                block.append(_p(f"{box}  {opt}", ParagraphStyle("opt", parent=st["body"], leftIndent=22)))
            n_lines = int(t.get("antwortzeilen") or 0)
            if n_lines and mode == "test":
                block.append(Spacer(1, 1 * mm))
                block.append(AnswerLines(min(n_lines, 20), width - 10))
            block.append(Spacer(1, 2 * mm))
        story.append(KeepTogether(block))
        story.append(Spacer(1, 4 * mm))

    if not solution and mode == "test" and test.get("notenschluessel"):
        story.append(Spacer(1, 4 * mm))
        story.append(_p("Notenschlüssel", st["h"]))
        nk = test["notenschluessel"]
        data = [[_p(n["note"], st["small"]) for n in nk],
                [_p(f"ab {float(n['ab_punkte']):g} P", st["small"]) for n in nk]]
        t = Table(data)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
        story.append(t)

    deco = _page_deco(reg, title)
    doc.build(story, onFirstPage=deco, onLaterPages=deco)
    return out_path


def render_all(test: dict, profile: dict, out_dir: str | Path, name: str, title: str = "TEST") -> list[Path]:
    out_dir = Path(out_dir)
    return [
        render_pdf(test, profile, out_dir / f"{name}.pdf", title=title),
        render_pdf(test, profile, out_dir / f"{name}_loesung.pdf", title=title, solution=True),
    ]
