# testgen: Übungstests im Stil eines Lehrers

Aus dem Archiv alter Tests (lefpadlog.com/school) lernt das Tool pro Lehrer den **Stil**: Aufbau,
Aufgabentypen, Formulierungen, Punkteverteilung und Kopfbereich. Mit neuem **Teststoff** (PDF/Text)
erzeugt es dann:

- **nur Fragen** (`--modus fragen`), oder
- einen **kompletten Test als PDF**, der wie vom Lehrer aussieht, mit **„TEST“** statt Lehrername im Kopf,
  dazu ein eigenes **Lösungs-PDF**.

## Kurz und ehrlich: Wie funktioniert das „Modell“?

Es wird **kein neues KI-Modell trainiert**. Pro Lehrer entsteht ein **Stilprofil**
(Statistik + eine von der KI geschriebene Stilbeschreibung) plus eine Sammlung seiner alten Tests.
Beim Erzeugen bekommt ein großes Sprachmodell (Claude) das Profil, 4 passende alte Tests als Beispiele
und deinen Stoff, und schreibt einen neuen Test im selben Stil.

Warum so und nicht mit Fine-Tuning? Pro Lehrer gibt es meist nur 5–50 Tests. Das ist zu wenig, um ein
eigenes Modell sinnvoll zu trainieren, aber genug als Beispiele für ein starkes Modell. Das Ergebnis ist
besser, billiger und sofort nutzbar. Fine-Tuning gibt es trotzdem als Option (siehe unten).

**Was man wissen muss:**
- Die Tests im Archiv sind **Fotos/Scans**. Sie müssen einmal per Texterkennung (OCR) gelesen werden;
  das macht Claude (`extract --ocr`). Handschrift und schlechte Fotos können Fehler verursachen.
- Das **Layout** wird nachgebaut (Kopf-Tabelle mit Name/Klasse/Datum, Nummerierung, Punkte rechts,
  Schreiblinien, Ankreuzkästchen, Notenschlüssel), aber nicht pixelgenau kopiert. Bei Fotos lassen sich
  Schriftart und Ränder nicht messen, dafür beschreibt die OCR das Layout in Worten.
- Die Musterlösungen kommen von der KI: **kurz drüberschauen**, bevor man damit lernt.
- Abbildungen und Diagramme aus dem Stoff kann das Tool nicht zeichnen. Es kann aber darauf verweisen.
- Die Tests sind Material der Lehrer: für eigenes Lernen okay, nicht öffentlich weiterverbreiten.

## Wo laufen lassen?

| Variante | Was du brauchst | Kosten | Qualität |
|---|---|---|---|
| **A. Eigener Laptop + Claude API** (empfohlen) | Python 3.11+, Claude-Konto | ca. 0,20–0,40 $ pro Test | sehr gut |
| B. Komplett lokal mit Ollama | Rechner mit 16+ GB RAM, besser GPU | gratis | spürbar schwächer, v. a. bei deutschen Formulierungen |
| C. Web-App für die Klasse | z. B. Streamlit Community Cloud oder Hugging Face Spaces | Server gratis, API-Kosten wie A | wie A |

Einmalige Kosten für den Aufbau (OCR aller Archivseiten): mit Claude Opus ca. **2 Cent pro Seite**,
also bei 1000 Seiten ~20 $. Mit `ocr_model = "claude-haiku-5-5"` in `config.toml` kostet es nur
einen Bruchteil davon, dafür gibt es etwas mehr Lesefehler. Am besten zuerst mit einem Lehrer testen.

## Einrichtung (Variante A)

```bash
cd testgen
```

```bash
python -m venv .venv && source .venv/bin/activate
```

```bash
pip install -r requirements.txt
```

```bash
cp config.example.toml config.toml
```

Claude-Zugang: Konto auf platform.claude.com anlegen, dann

```bash
ant auth login   # oder: export ANTHROPIC_API_KEY=...
```

## Benutzung

```bash
python -m testgen scrape                 # 1. alle Tests aus dem Archiv laden (Bilder + PDF je Test)
```

```bash
python -m testgen extract --ocr          # 2. Texterkennung + Struktur (Nummerierung, Punkte, Operatoren)
```

```bash
python -m testgen profile                # 3. Stilprofil pro Lehrer
```

```bash
python -m testgen profiles               # vorhandene Profile anzeigen
```

```bash
python -m testgen generate stoff.pdf --profil mag-muster                       # 4a. kompletter Test
```

```bash
python -m testgen generate stoff.pdf --profil mag-muster --modus fragen --anzahl 15   # 4b. nur Fragen
```

Weitere Optionen: `--wunsch "eher schwer, mehr Rechenaufgaben"` und `--pdf-direkt`
(schickt das Stoff-PDF als Ganzes an Claude, gut bei Formeln und Bildern). Die Ergebnisse landen in
`output/`: `….pdf` (Test), `…_loesung.pdf` und `….json` (zum Nachbearbeiten; danach
`python -m testgen render output/….json`).

**Web-Oberfläche:**

```bash
streamlit run app.py
```

**Gruppierung:** Standard ist ein Profil pro Lehrer. Mit `group_by = "teacher_subject"` gibt es ein
Profil pro Lehrer *und* Fach. Das ist genauer, wenn ein Lehrer mehrere Fächer hat und genug Tests da sind.

## Variante B: lokal mit Ollama

1. Ollama installieren (ollama.com) und ein Modell laden, z. B. `ollama pull qwen3:14b`.
2. In `config.toml` `backend = "ollama"` und `ollama_model` setzen.
3. Achtung: Die OCR der Scans braucht trotzdem einmal Claude, weil lokale Textmodelle keine Bilder lesen.
   Danach läuft alles lokal.

## Optional: Fine-Tuning eines eigenen Modells

Nur sinnvoll, wenn du komplett offline arbeiten willst und Variante B zu schwach ist.

```bash
python finetune/export_dataset.py
```

Das erzeugt `finetune/dataset.jsonl` (Chat-Format). Damit kann man z. B. in Google Colab (gratis GPU)
mit **Unsloth** ein LoRA auf ein 7–14B-Modell trainieren, es als GGUF exportieren und in Ollama laden.
Ehrlich gesagt: Bei der Datenmenge eines Schularchivs wird das kaum besser als Variante A.

## Test ohne Internet / ohne KI

```bash
python -m pytest -q tests
```

Das spielt das komplette Archiv lokal nach (Fake-API mit Bildern) und rendert Test-PDFs. Mit
`--backend mock` läuft die Pipeline auch ohne KI; dann bestehen die Fragen nur aus Platzhaltern.

## Aufbau

```
testgen/scrape.py    Archiv-API -> Bilder + PDF pro Test + manifest.jsonl (Lehrer, Fach, Stufe, Datum)
testgen/extract.py   Text/OCR, Layout, Aufgabenstruktur, Anonymisierung (Lehrernamen raus)
testgen/profile.py   Stilprofil pro Lehrer (Statistik + KI-Stilbeschreibung)
testgen/generate.py  Prompt aus Profil + Beispieltests + Stoff -> strukturiertes JSON
testgen/render.py    JSON -> PDF im Layout des Lehrers + Lösungs-PDF
testgen/llm.py       Claude / Ollama / Mock
app.py               Web-Oberfläche (Streamlit)
```
