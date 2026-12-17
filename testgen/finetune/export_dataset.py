"""Optional: Trainingsdaten für ein eigenes, lokal laufendes Modell (LoRA-Fine-Tuning) exportieren.

Für jeden alten Test wird ein Paar (Eingabe -> Ausgabe) erzeugt:
  Eingabe:  "Schreibe einen Test im Stil von <Profil> zu: <Stoff-Zusammenfassung>"
  Ausgabe:  der (anonymisierte) Originaltest
Die Stoff-Zusammenfassung lässt man von Claude aus dem Test selbst "rückwärts" erzeugen,
weil es zu den alten Tests keinen Stoff gibt.

  python finetune/export_dataset.py            # mit Claude (kostet ein paar Cent pro Test)
  python finetune/export_dataset.py --mock     # ohne KI, Platzhalter-Zusammenfassungen

Ergebnis: finetune/dataset.jsonl im Chat-Format (messages), direkt nutzbar mit Unsloth/TRL.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from testgen.config import load_config  # noqa: E402
from testgen.extract import load_extracted  # noqa: E402
from testgen.llm import MockBackend, get_backend  # noqa: E402
from testgen.profile import list_profiles  # noqa: E402

SUMMARY_SYSTEM = ("Du fasst zusammen, welcher Unterrichtsstoff für einen Test gelernt werden musste – "
                  "als sachlichen Lernzettel (Fließtext und Stichpunkte), ohne die Aufgaben zu verraten.")

ap = argparse.ArgumentParser()
ap.add_argument("--mock", action="store_true")
ap.add_argument("--out", default="finetune/dataset.jsonl")
args = ap.parse_args()

cfg = load_config()
backend = MockBackend() if args.mock else get_backend(cfg)
docs = {d["id"]: d for d in load_extracted(cfg)}
n = 0
with open(args.out, "w", encoding="utf-8") as f:
    for prof in list_profiles(cfg):
        for did in prof["doc_ids"]:
            d = docs.get(did)
            if not d or len(d["text"]) < 200:
                continue
            summary = backend.complete_text(SUMMARY_SYSTEM, d["text"][:20000])
            row = {"messages": [
                {"role": "system", "content": f"Du schreibst Tests im Stil der Lehrkraft '{prof['id']}'."},
                {"role": "user", "content": f"Schreibe einen Test zu diesem Stoff:\n\n{summary}"},
                {"role": "assistant", "content": d["text"]},
            ]}
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
print(f"{n} Trainingsbeispiele -> {args.out}")
