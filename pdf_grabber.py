#!/usr/bin/env python3
"""
PDF GRABBER v.1.10
--------------------
Download open-access PDFs for papers listed in a CSV produced by bib_urls.py.

It tries, in order:
  1) Direct: arxiv_pdf, guessed_pdf_url
  2) Unpaywall (from DOI) -> best_oa_location.url_for_pdf
  3) Semantic Scholar (from DOI or title) -> openAccessPdf.url  [OPTIONAL]
  4) Scrape landing_url / doi_url pages for:
        - <meta name="citation_pdf_url" ...>
        - obvious <a> links to .pdf or "pdf"
        - venue-specific patterns (PMLR, ACL Anthology, OpenReview, OJS/AAAI, NeurIPS)

Notes
-----
* This script does NOT bypass paywalls. It searches for legal OA copies
  (preprints, author uploads, repositories, venue PDFs) using public APIs and scraping.
* Unpaywall requires only a contact email (no key). Set UNPAYWALL_EMAIL env var.
* Semantic Scholar is optional; it can find some PDFs that Unpaywall may miss,
* Semantic Scholar Graph API typically requires an API key. Set S2_API_KEY.
  This can be disabled S2 with --no-s2.
* Default output folder is ./PDFGrab

Install
-------
    pip install requests beautifulsoup4 tqdm

Usage
-----
    export UNPAYWALL_EMAIL="you@example.com"   # recommended for better OA matches
    # optional: export S2_API_KEY="<your key>"

    python3 pdf_grabber.py url-output.csv
    # options:
    #   --out PATH           # override output folder (default: PDFGrab)
    #   --email you@ex.com   # override UNPAYWALL_EMAIL
    #   --delay 0.5          # polite delay between network requests (seconds)
    #   --max 0              # process at most N rows (0 = all)
    #   --no-s2              # skip Semantic Scholar even if key is present

"""

from __future__ import annotations

import os
import csv
import time
import argparse
import logging
from urllib.parse import urljoin, urlparse
from typing import Iterator, List, Tuple

import requests
from bs4 import BeautifulSoup
from tqdm import tqdm

# -------------------- HTTP session --------------------
SESSION = requests.Session()
SESSION.headers.update({
    # Keep this descriptive; some sites use it for polite rate limiting / contact
    "User-Agent": "ifml-bib-pdf-grabber/1.2 (+personal research use)"
})
PDF_CT = "application/pdf"

# -------------------- Small helpers --------------------
def safe_name(s: str, maxlen: int = 160) -> str:
    import re
    s = (s or "").strip()
    s = re.sub(r"[^\w\-.]+", "_", s)
    return s[:maxlen] or "paper"

def is_pdf_url(u: str, timeout: int = 15) -> bool:
    try:
        r = SESSION.head(u, allow_redirects=True, timeout=timeout)
        ct = (r.headers.get("Content-Type") or "").lower()
        return r.status_code < 400 and (PDF_CT in ct or r.url.lower().endswith(".pdf"))
    except requests.RequestException:
        return False

def download_pdf(u: str, outpath: str, timeout: int = 60) -> None:
    r = SESSION.get(u, stream=True, allow_redirects=True, timeout=timeout)
    r.raise_for_status()
    ct = (r.headers.get("Content-Type") or "").lower()
    if PDF_CT not in ct and not r.url.lower().endswith(".pdf"):
        raise RuntimeError(f"Not a PDF (Content-Type={ct})")
    with open(outpath, "wb") as f:
        for chunk in r.iter_content(1 << 15):
            if chunk:
                f.write(chunk)

# -------------------- Unpaywall (DOI -> OA PDF) --------------------
def unpaywall_pdf(doi: str, email: str | None = None) -> str:
    if not doi:
        return ""
    email = (email or os.getenv("UNPAYWALL_EMAIL", "")).strip()
    if not email:
        return ""
    doi_norm = doi.replace("https://doi.org/", "").replace("doi:", "").strip().strip("{}")
    url = f"https://api.unpaywall.org/v2/{doi_norm}"
    try:
        resp = SESSION.get(url, params={"email": email}, timeout=20)
        if resp.status_code != 200:
            return ""
        data = resp.json()
        loc = data.get("best_oa_location") or {}
        for cand in [loc.get("url_for_pdf"), loc.get("url")]:
            if cand and is_pdf_url(cand):
                return cand
        for L in data.get("oa_locations") or []:
            for cand in [L.get("url_for_pdf"), L.get("url")]:
                if cand and is_pdf_url(cand):
                    return cand
    except Exception:
        return ""
    return ""

# -------------------- Semantic Scholar (optional) --------------------
def _s2_headers() -> dict | None:
    key = os.getenv("S2_API_KEY", "").strip()
    if not key:
        return None
    return {"x-api-key": key}

def s2_pdf_by_doi(doi: str) -> str:
    headers = _s2_headers()
    if not headers:
        return ""  # skip S2 if no key
    if not doi:
        return ""
    doi_norm = doi.replace("https://doi.org/", "").replace("doi:", "").strip().strip("{}")
    url = f"https://api.semanticscholar.org/graph/v1/paper/DOI:{doi_norm}?fields=openAccessPdf,url,isOpenAccess"
    try:
        resp = SESSION.get(url, headers=headers, timeout=20)
        if resp.status_code != 200:
            return ""
        data = resp.json()
        pdf = (data.get("openAccessPdf") or {}).get("url", "")
        if pdf and is_pdf_url(pdf):
            return pdf
    except Exception:
        return ""
    return ""

def s2_pdf_by_title(title: str) -> str:
    headers = _s2_headers()
    if not headers:
        return ""  # skip S2 if no key
    if not title:
        return ""
    url = "https://api.semanticscholar.org/graph/v1/paper/search"
    try:
        resp = SESSION.get(url, headers=headers, params={
            "query": title,
            "limit": 1,
            "fields": "openAccessPdf,url,isOpenAccess,title",
        }, timeout=20)
        if resp.status_code != 200:
            return ""
        data = (resp.json().get("data") or [])
        if not data:
            return ""
        pdf = (data[0].get("openAccessPdf") or {}).get("url", "")
        if pdf and is_pdf_url(pdf):
            return pdf
    except Exception:
        return ""
    return ""

# -------------------- Scraping helpers --------------------
def extract_meta_pdf(soup: BeautifulSoup) -> str:
    # <meta name="citation_pdf_url" content="...">
    m = soup.find("meta", attrs={"name": "citation_pdf_url"})
    if m and m.get("content"):
        return m["content"].strip()
    return ""

def find_pdf_anchor(soup: BeautifulSoup, base_url: str) -> str:
    # obvious anchors
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        text = (a.get_text() or "").lower()
        u = urljoin(base_url, href)
        if href.lower().endswith(".pdf"):
            return u
        if "pdf" in text and href and not href.startswith("#") and is_pdf_url(u):
            return u
    return ""

def scrape_common_venues(base_url: str, soup: BeautifulSoup) -> str:
    host = urlparse(base_url).netloc.lower()

    # Generic first: obvious anchors
    pdf = find_pdf_anchor(soup, base_url)
    if pdf:
        return pdf

    # ACL Anthology guess: /Pxx-xxxx -> /Pxx-xxxx.pdf
    if "aclanthology.org" in host:
        path = urlparse(base_url).path.rstrip("/")
        if path and not path.endswith(".pdf"):
            guess = f"https://aclanthology.org{path}.pdf"
            if is_pdf_url(guess):
                return guess

    return ""

def scrape_pdf_from_page(url: str) -> str:
    try:
        html = SESSION.get(url, timeout=25).text
        soup = BeautifulSoup(html, "html.parser")
        pdf = extract_meta_pdf(soup)
        if pdf and is_pdf_url(pdf):
            return pdf
        pdf = scrape_common_venues(url, soup)
        if pdf and is_pdf_url(pdf):
            return pdf
        return ""
    except Exception:
        return ""

# -------------------- Candidate assembly --------------------
def candidate_pdfs(row: dict, email: str | None, use_s2: bool) -> Iterator[Tuple[str, str]]:
    """Yield (source, url) candidates in priority order."""
    title   = row.get("title", "")
    landing = row.get("landing_url", "")
    doiurl  = row.get("doi_url", "")
    arxiv   = row.get("arxiv_pdf", "")
    guessed = row.get("guessed_pdf_url", "")

    # 1) Direct candidates
    if arxiv:
        yield ("arxiv", arxiv)
    if guessed:
        yield ("guessed", guessed)

    # Normalize DOI (from doi_url) once
    doi = ""
    if doiurl:
        doi = doiurl.replace("https://doi.org/", "").strip()

    # 2) Unpaywall (from DOI)
    if doi:
        up = unpaywall_pdf(doi, email=email)
        if up:
            yield ("unpaywall", up)

    # 3) Semantic Scholar (optional; requires key unless disabled)
    if use_s2:
        if doi:
            s2 = s2_pdf_by_doi(doi)
            if s2:
                yield ("semanticscholar_doi", s2)
        elif title:
            s2t = s2_pdf_by_title(title)
            if s2t:
                yield ("semanticscholar_title", s2t)

    # 4) Scrape landing and DOI pages
    for u in (landing, doiurl):
        if not u:
            continue
        pdf = scrape_pdf_from_page(u)
        if pdf:
            yield ("scrape", pdf)

# -------------------- Main runner --------------------
def run(csv_in: str, out_dir: str, delay: float = 0.5, max_rows: int = 0,
        email_override: str | None = None, no_s2: bool = False) -> None:
    os.makedirs(out_dir, exist_ok=True)
    report: List[Tuple[str, str, str, str]] = []

    # S2 usage decision
    use_s2 = not no_s2 and (_s2_headers() is not None)
    if not no_s2 and not use_s2:
        logging.warning("S2_API_KEY not set; skipping Semantic Scholar lookups.")

    with open(csv_in, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    if max_rows and max_rows > 0:
        rows = rows[:max_rows]

    for i, row in enumerate(tqdm(rows, desc="Downloading PDFs"), 1):
        key   = row.get("key") or f"row{i}"
        title = row.get("title") or key
        base  = f"{safe_name(key)}__{safe_name(title)}.pdf"
        dest  = os.path.join(out_dir, base)

        if os.path.exists(dest):
            report.append((key, "exists", "", dest))
            continue

        got = False
        tried: List[str] = []
        last_err = ""
        for src, cand in candidate_pdfs(row, email_override, use_s2):
            if not cand or cand in tried:
                continue
            tried.append(cand)
            try:
                if is_pdf_url(cand):
                    download_pdf(cand, dest)
                    report.append((key, "ok", f"{src}:{cand}", dest))
                    got = True
                    break
            except Exception as e:
                last_err = str(e)
                # continue to next candidate
        if not got:
            report.append((key, "no-pdf-found", ";".join(tried) or last_err, ""))

        time.sleep(delay)  # be polite

    log_path = os.path.join(out_dir, "_download_log.csv")
    with open(log_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["key", "status", "source_or_tried", "file"])
        for r in report:
            w.writerow(list(r))

    print(f"Done. PDFs in: {os.path.abspath(out_dir)}")
    print(f"Log: {os.path.abspath(log_path)}")

# -------------------- CLI --------------------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv_in", help="CSV created by bib_urls.py")
    ap.add_argument("--out", default="PDFGrab", help="Output folder (default: PDFGrab)")
    ap.add_argument("--email", help="Unpaywall email (overrides UNPAYWALL_EMAIL)")
    ap.add_argument("--delay", type=float, default=0.5, help="Delay between requests (seconds)")
    ap.add_argument("--max", type=int, default=0, help="Max rows to process (0 = all)")
    ap.add_argument("--no-s2", action="store_true", help="Disable Semantic Scholar lookups")
    args = ap.parse_args()

    # Create output folder (PDFGrab by default)
    os.makedirs(args.out, exist_ok=True)
    print(f"Saving PDFs to: {os.path.abspath(args.out)}")

    run(
        csv_in=args.csv_in,
        out_dir=args.out,
        delay=args.delay,
        max_rows=args.max,
        email_override=args.email,
        no_s2=args.no_s2,
    )

if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    main()


