"""Erzeugt fiktive Beispiel-Tests (zwei erfundene Lehrkräfte) + einen Stoff, um die Pipeline
ohne echtes Archiv zu testen:  python scripts/make_sample_data.py [zielordner]"""

import sys
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

root = Path(sys.argv[1] if len(sys.argv) > 1 else "data")
raw = root / "raw"

TESTS = {
    "Beispiel-Bio": [
        ("Mag. Muster", "Biologie – Zelle", [
            ("Nenne drei Zellorganellen und ihre Funktion.", 6),
            ("Erkläre den Unterschied zwischen Pflanzen- und Tierzelle.", 4),
            ("Beschreibe den Ablauf der Mitose.", 5),
            ("Kreuze an: Welche Organelle betreibt Fotosynthese? [ ] Mitochondrium [ ] Chloroplast", 1),
        ]),
        ("Mag. Muster", "Biologie – Genetik", [
            ("Nenne die vier Basen der DNA.", 2),
            ("Erkläre den Begriff Gen.", 3),
            ("Beschreibe die Replikation der DNA.", 5),
            ("Begründe, warum Mutationen nicht immer schädlich sind.", 4),
        ]),
    ],
    "Beispiel-Geo": [
        ("Herr Beispiel", "Geographie – Klima", [
            ("Berechne die Temperaturabnahme bei 1500 m Höhenunterschied.", 3),
            ("Vergleiche maritimes und kontinentales Klima.", 4),
            ("Erläutere die Entstehung des Föhns.", 5),
        ]),
    ],
}


def write_test(path: Path, teacher: str, title: str, tasks):
    c = canvas.Canvas(str(path), pagesize=A4)
    w, h = A4
    c.setFont("Helvetica-Bold", 16)
    c.drawString(60, h - 60, f"Test: {title}")
    c.setFont("Helvetica", 11)
    c.drawString(60, h - 82, f"Lehrer: {teacher}")
    c.rect(55, h - 125, w - 110, 30)
    c.line(300, h - 125, 300, h - 95)
    c.line(55, h - 140, w - 55, h - 140)
    c.drawString(60, h - 115, "Name: __________________")
    c.drawString(305, h - 115, "Klasse: _____  Datum: ______")
    y = h - 170
    total = 0
    for i, (q, p) in enumerate(tasks, 1):
        c.drawString(60, y, f"{i}. {q}")
        c.drawRightString(w - 60, y, f"({p} P)")
        total += p
        y -= 18
        for _ in range(3):
            c.line(70, y, w - 60, y)
            y -= 20
        y -= 10
    c.drawString(60, y - 10, f"Gesamt: {total} Punkte")
    c.save()


for folder, tests in TESTS.items():
    (raw / folder).mkdir(parents=True, exist_ok=True)
    for i, (teacher, title, tasks) in enumerate(tests, 1):
        write_test(raw / folder / f"test{i}.pdf", teacher, title, tasks)

stoff = root / "stoff_beispiel.txt"
stoff.write_text(
    "Die Zelle ist die kleinste Einheit des Lebens. Der Zellkern enthält die Erbinformation in Form von DNA.\n"
    "Mitochondrien sind die Kraftwerke der Zelle und stellen durch Zellatmung Energie in Form von ATP bereit.\n"
    "Chloroplasten kommen nur in Pflanzenzellen vor und betreiben Fotosynthese.\n"
    "Die Zellmembran grenzt die Zelle nach außen ab und regelt den Stofftransport.\n"
    "Pflanzenzellen besitzen zusätzlich eine Zellwand aus Cellulose und eine große Vakuole.\n"
    "Bei der Mitose wird das genetische Material gleichmäßig auf zwei Tochterzellen verteilt.\n",
    encoding="utf-8",
)
print(f"Beispieldaten in {raw} und {stoff}")
