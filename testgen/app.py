"""Web-Oberfläche:  streamlit run app.py
Stoff-PDF hochladen, Lehrer-Profil wählen, Test oder Fragen erzeugen, PDF herunterladen."""

import json
import tempfile
from datetime import datetime
from pathlib import Path

import streamlit as st

from testgen.config import load_config
from testgen.generate import generate_test
from testgen.llm import LLMError, get_backend
from testgen.profile import list_profiles
from testgen.render import render_all

cfg = load_config()
st.set_page_config(page_title="Testgenerator", page_icon="📝")
st.title("📝 Übungstest-Generator")

profiles = list_profiles(cfg)
if not profiles:
    st.warning("Noch keine Profile. Zuerst `python -m testgen scrape`, `extract --ocr` und `profile` ausführen.")
    st.stop()

labels = {f"{p['name']} ({p['stats']['num_docs']} Tests)": p for p in profiles}
prof = labels[st.selectbox("Stil von", list(labels))]
stoff = st.file_uploader("Teststoff (PDF oder TXT)", type=["pdf", "txt"])
mode = st.radio("Was soll erzeugt werden?", ["test", "fragen"],
                format_func=lambda m: "Kompletter Test (Layout wie beim Lehrer)" if m == "test" else "Nur Fragen")
n = st.slider("Anzahl Fragen", 3, 30, 10) if mode == "fragen" else 10
wunsch = st.text_input("Zusatzwunsch (optional)", placeholder="z. B. eher schwer, mehr Rechenaufgaben")
backend_name = st.selectbox("KI", ["anthropic", "ollama", "mock"],
                            index=["anthropic", "ollama", "mock"].index(cfg.backend))

if st.button("Erzeugen", type="primary", disabled=stoff is None):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / stoff.name
        path.write_bytes(stoff.getvalue())
        with st.spinner("KI schreibt den Test … (kann 1–3 Minuten dauern)"):
            try:
                test = generate_test(cfg, get_backend(cfg, backend_name), prof, path, mode, n, wunsch)
            except LLMError as e:
                st.error(str(e))
                st.stop()
    name = f"{prof['id']}_{datetime.now():%Y%m%d_%H%M%S}"
    files = render_all(test, prof, cfg.output_dir, name, cfg.header_title)
    (cfg.output_dir / f"{name}.json").write_text(json.dumps(test, ensure_ascii=False, indent=1), encoding="utf-8")
    st.success(f"{len(test['aufgaben'])} Aufgaben, {test['gesamtpunkte']:g} Punkte")
    c1, c2 = st.columns(2)
    c1.download_button("⬇ Test (PDF)", files[0].read_bytes(), files[0].name, "application/pdf")
    c2.download_button("⬇ Lösung (PDF)", files[1].read_bytes(), files[1].name, "application/pdf")
    for a in test["aufgaben"]:
        with st.expander(f"{a['nummer']}. {a.get('titel') or a['teilaufgaben'][0]['text'][:70] if a['teilaufgaben'] else ''}"):
            for t in a["teilaufgaben"]:
                st.write(f"{t['label']} {t['text']}  *({t['punkte']:g} P)*")
            st.caption(f"Lösung: {a['loesung']}")
