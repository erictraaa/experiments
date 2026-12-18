"""Lädt alle Tests aus dem HTL-Archiv (lefpadlog.com/school) herunter.

Die Website ist eine Angular-App; die Daten kommen von einer JSON-API:
  GET https://api.lefpadlog.com/api/v1/school/tests/filters   -> {teachers, subjects, grades}
  GET https://api.lefpadlog.com/api/v1/school/tests?page=N&size=M[&teachers=..&subjects=..&grades=..]
      -> {content: [{id, title, teacher, subject, grade, testDate, credits, links: [...]}, ...],
          totalPages, last, ...}
Jeder Test besteht aus Bildern (Fotos/Scans), `links` zeigt auf
  https://data.lefpadlog.com/school/test/<link>

Pro Test wird gespeichert:
  data/raw/<Lehrer>/<Fach>/<id>/01.jpg, 02.jpg, …   (Originalbilder)
  data/raw/<Lehrer>/<Fach>/<id>.pdf                  (alle Seiten als ein PDF, für die Pipeline)
  data/manifest.jsonl                                (Metadaten: Lehrer, Fach, Stufe, Datum …)
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import time
from pathlib import Path

from .config import Config

API = "https://api.lefpadlog.com/api/v1/school"
IMG_BASE = "https://data.lefpadlog.com/school/test/"
USER_AGENT = "testgen-archive-downloader/0.1"


def _safe(s: str) -> str:
    s = re.sub(r"[^\w\-. äöüÄÖÜß]+", "_", (s or "").strip())
    return s[:80] or "unbekannt"


def image_url(link: str) -> str:
    link = link.strip()
    return link if re.match(r"^https?://", link, re.I) else IMG_BASE + link.lstrip("/")


def images_to_pdf(images: list[bytes], out: Path) -> None:
    from PIL import Image

    pages = []
    for b in images:
        im = Image.open(io.BytesIO(b))
        im = im.convert("RGB")
        pages.append(im)
    if pages:
        pages[0].save(out, "PDF", resolution=150.0, save_all=True, append_images=pages[1:])


class ArchiveClient:
    def __init__(self, cfg: Config, log=print):
        import requests

        self.cfg, self.log = cfg, log
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        if cfg.cookie:
            self.s.headers["Cookie"] = cfg.cookie

    def _get(self, url, **kw):
        import requests

        for attempt in range(4):
            time.sleep(self.cfg.crawl_delay_s * (1 + 3 * attempt))
            try:
                r = self.s.get(url, timeout=60, **kw)
                if r.status_code in (429, 502, 503, 504) and attempt < 3:
                    continue
                r.raise_for_status()
                return r
            except (requests.ConnectionError, requests.Timeout):
                if attempt == 3:
                    raise
        raise RuntimeError(f"Abruf fehlgeschlagen: {url}")

    def filters(self) -> dict:
        return self._get(f"{API}/tests/filters").json()

    def iter_tests(self, size: int = 50):
        page = 0
        while True:
            data = self._get(f"{API}/tests", params={"page": page, "size": size}).json()
            content = data.get("content", [])
            yield from content
            total = data.get("totalPages", 0)
            self.log(f"  Seite {page + 1}/{total or '?'} – {len(content)} Tests")
            if data.get("last", True) or not content or page + 1 >= total:
                break
            page += 1


def run_scrape(cfg: Config, limit: int | None = None, log=print) -> int:
    cfg.raw_dir.mkdir(parents=True, exist_ok=True)
    mpath = cfg.data_dir / "manifest.jsonl"
    known = set()
    if mpath.exists():
        known = {json.loads(l)["id"] for l in mpath.read_text(encoding="utf-8").splitlines() if l.strip()}
    client = ArchiveClient(cfg, log)
    try:
        f = client.filters()
        log(f"Archiv: {len(f.get('teachers', []))} Lehrer, {len(f.get('subjects', []))} Fächer, "
            f"{len(f.get('grades', []))} Stufen")
        (cfg.data_dir / "filters.json").write_text(json.dumps(f, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as e:
        log(f"  (Filter nicht abrufbar: {e})")

    new = 0
    with mpath.open("a", encoding="utf-8") as mf:
        for t in client.iter_tests():
            tid = str(t.get("id"))
            if limit is not None and new >= limit:
                break
            if tid in known or not t.get("links"):
                continue
            folder = cfg.raw_dir / _safe(t.get("teacher")) / _safe(t.get("subject"))
            img_dir = folder / tid
            img_dir.mkdir(parents=True, exist_ok=True)
            images = []
            for i, link in enumerate(t["links"], 1):
                try:
                    b = client._get(image_url(link)).content
                except Exception as e:
                    log(f"  ! Bild fehlt ({tid}/{i}): {e}")
                    continue
                ext = Path(link.split("?")[0]).suffix.lower() or ".jpg"
                (img_dir / f"{i:02d}{ext}").write_bytes(b)
                images.append(b)
            if not images:
                continue
            pdf = folder / f"{tid}.pdf"
            try:
                images_to_pdf(images, pdf)
            except Exception as e:
                log(f"  ! PDF-Erstellung fehlgeschlagen ({tid}): {e}")
                continue
            rec = {
                "id": tid,
                "file": str(pdf.relative_to(cfg.raw_dir)),
                "folders": [_safe(t.get("teacher")), _safe(t.get("subject"))],
                "teacher": t.get("teacher", ""),
                "subject": t.get("subject", ""),
                "grade": t.get("grade", ""),
                "title": t.get("title") or f"{t.get('subject', '')} {t.get('testDate', '')}".strip(),
                "test_date": t.get("testDate", ""),
                "num_images": len(images),
                "sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
            }
            mf.write(json.dumps(rec, ensure_ascii=False) + "\n")
            mf.flush()
            known.add(tid)
            new += 1
            log(f"  ↓ {rec['teacher']} / {rec['subject']} / {rec['title'] or tid} ({len(images)} Bilder)")
    log(f"Fertig: {new} neue Tests in {cfg.raw_dir}")
    return new
