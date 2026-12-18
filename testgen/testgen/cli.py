"""Kommandozeile: python -m testgen <befehl> …"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

from .config import load_config


def main(argv=None):
    ap = argparse.ArgumentParser(prog="testgen", description="Übungstests im Stil eines Lehrers erzeugen")
    ap.add_argument("--config", default="config.toml")
    ap.add_argument("--backend", choices=["anthropic", "ollama", "mock"], help="überschreibt config.toml")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scrape", help="alle Tests aus dem Online-Archiv laden")
    s.add_argument("--limit", type=int, help="nur so viele neue Tests laden (zum Ausprobieren)")

    s = sub.add_parser("extract", help="Text + Layout aus den PDFs ziehen")
    s.add_argument("--ocr", action="store_true", help="Scans mit Claude transkribieren (kostet Tokens)")

    s = sub.add_parser("profile", help="Stilprofile pro Lehrer bauen")
    s.add_argument("--no-llm", action="store_true", help="nur Statistik, keine KI-Stilbeschreibung")
    s.add_argument("--only", help="nur dieses Profil")

    sub.add_parser("profiles", help="vorhandene Profile auflisten")

    s = sub.add_parser("generate", help="neuen Test aus Stoff erzeugen")
    s.add_argument("stoff", help="PDF oder .txt mit dem Teststoff")
    s.add_argument("--profil", required=True)
    s.add_argument("--modus", choices=["test", "fragen"], default="test")
    s.add_argument("--anzahl", type=int, default=10, help="Anzahl Fragen im Modus 'fragen'")
    s.add_argument("--wunsch", default="", help="Zusatzwunsch, z. B. 'eher schwer, mehr Rechnungen'")
    s.add_argument("--pdf-direkt", action="store_true", help="Stoff-PDF direkt an Claude schicken (Bilder/Formeln)")
    s.add_argument("--name", help="Dateiname der Ausgabe")

    s = sub.add_parser("render", help="gespeichertes Test-JSON erneut als PDF rendern")
    s.add_argument("json")

    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    if args.backend:
        cfg.backend = args.backend

    def backend():
        from .llm import get_backend
        return get_backend(cfg)

    if args.cmd == "scrape":
        from .scrape import run_scrape
        run_scrape(cfg, args.limit)
    elif args.cmd == "extract":
        from .extract import run_extract
        ocr = None
        if args.ocr:
            from .llm import AnthropicBackend
            ocr = AnthropicBackend(cfg.ocr_model, "low")
        run_extract(cfg, ocr)
    elif args.cmd == "profile":
        from .profile import run_profile
        run_profile(cfg, None if args.no_llm else backend(), args.only)
    elif args.cmd == "profiles":
        from .profile import list_profiles
        for p in list_profiles(cfg):
            st = p["stats"]
            print(f"{p['id']:30s} {st['num_docs']:3d} Tests  ~{st['tasks_median']:.0f} Aufgaben  "
                  f"Stilbeschreibung: {'ja' if p['style_description'] else 'nein'}")
    elif args.cmd == "generate":
        from .generate import generate_test
        from .profile import load_profile
        from .render import render_all
        prof = load_profile(cfg, args.profil)
        test = generate_test(cfg, backend(), prof, args.stoff, args.modus, args.anzahl, args.wunsch, args.pdf_direkt)
        name = args.name or f"{prof['id']}_{re.sub(r'\W+', '_', Path(args.stoff).stem)}_{datetime.now():%Y%m%d_%H%M}"
        cfg.output_dir.mkdir(parents=True, exist_ok=True)
        jpath = cfg.output_dir / f"{name}.json"
        jpath.write_text(json.dumps(test, ensure_ascii=False, indent=1), encoding="utf-8")
        for p in render_all(test, prof, cfg.output_dir, name, cfg.header_title):
            print(f"✓ {p}")
        print(f"✓ {jpath}  ({len(test['aufgaben'])} Aufgaben, {test['gesamtpunkte']:g} Punkte)")
    elif args.cmd == "render":
        from .profile import load_profile
        from .render import render_all
        test = json.loads(Path(args.json).read_text(encoding="utf-8"))
        prof = load_profile(cfg, test["_meta"]["profil"])
        for p in render_all(test, prof, Path(args.json).parent, Path(args.json).stem, cfg.header_title):
            print(f"✓ {p}")


if __name__ == "__main__":
    main()
