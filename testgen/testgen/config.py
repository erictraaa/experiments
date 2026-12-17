"""Konfiguration: liest config.toml (falls vorhanden) und füllt Standardwerte auf."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Config:
    # Wo liegt das Archiv?
    start_url: str = "https://lefpadlog.com/school"  # nur Info; Daten kommen von der API
    # Ordner für Rohdaten, extrahierte Texte, Profile und Ergebnisse
    data_dir: Path = Path("data")
    profiles_dir: Path = Path("profiles")
    output_dir: Path = Path("output")

    # Wie werden Dokumente einem "Lehrer" (Stilgruppe) zugeordnet?
    #   "teacher"         = nach Lehrer-Feld aus dem Archiv (Standard)
    #   "teacher_subject" = Lehrer + Fach getrennt (genauer, braucht aber mehr Tests pro Gruppe)
    #   "folder"   = nach Ordner unter data/raw (group_folder_depth bestimmt die Tiefe)
    #   "detected" = nach im PDF-Kopf erkanntem Namen
    #   "manual"   = nach CSV-Datei (data/groups.csv: datei,gruppe)
    group_by: str = "teacher"
    group_folder_depth: int = 1

    # Namen, die aus allen Texten entfernt werden (Lehrer, Schule, ...)
    redact_names: list[str] = field(default_factory=list)
    # Was statt Lehrername/Titel oben drauf steht
    header_title: str = "TEST"

    # LLM-Backend: "anthropic" (Claude API), "ollama" (lokal) oder "mock" (Offline-Test ohne KI)
    backend: str = "anthropic"
    anthropic_model: str = "claude-opus-5-5"
    anthropic_effort: str = "high"
    # Modell für die Texterkennung (OCR) der Scans – viele Seiten, daher evtl. günstiger wählen
    ocr_model: str = "claude-opus-5-5"
    ollama_model: str = "qwen3:14b"
    ollama_url: str = "http://localhost:11434"

    # Wie viele alte Tests als Stilbeispiele in den Prompt gehen
    num_examples: int = 4
    # Crawler
    crawl_delay_s: float = 1.0
    cookie: str = ""  # falls das Archiv einen Login braucht: Cookie-Header aus dem Browser

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def extracted_dir(self) -> Path:
        return self.data_dir / "extracted"


def load_config(path: str | Path = "config.toml") -> Config:
    cfg = Config()
    p = Path(path)
    if not p.exists():
        return cfg
    with p.open("rb") as f:
        raw = tomllib.load(f)
    flat: dict = {}
    for key, value in raw.items():
        if isinstance(value, dict):  # Abschnitte wie [llm] werden flach gemacht
            flat.update(value)
        else:
            flat[key] = value
    for key, value in flat.items():
        if not hasattr(cfg, key):
            raise ValueError(f"Unbekannte Einstellung in {p}: {key}")
        default = getattr(cfg, key)
        if isinstance(default, Path):
            value = Path(value)
        setattr(cfg, key, value)
    return cfg
