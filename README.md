# Bib "PDF" Grabber

Tools to extract URLs from a BibTeX file and aggressively (but lawfully) fetch open-access PDFs. Designed for fast triage on large `.bib` files exported from Overleaf/Zotero/etc.

## What’s inside

* **`bib_urls.py`** – parses your `.bib` and emits a CSV (`bib_links.csv`) with the best landing links and PDF guesses per entry.
* **`pdf_grabber.py`** – downloads PDFs to `./PDFGrab/` using:

  1. direct links from the CSV (arXiv, OpenReview, \*.pdf)
  2. Unpaywall (from DOI) → `best_oa_location.url_for_pdf`
  3. Semantic Scholar Graph API (optional; only if `S2_API_KEY` is set)
  4. lightweight page scraping (citation meta tags and obvious PDF anchors)
* **`requirements.txt`** – Python dependencies.
* **`.env.example`** – template for environment variables.
* **`.gitignore`** – ignores build artifacts, `PDFGrab/` downloads, virtualenvs, and `.env`.

> Also a sample `.bib` file is included from our https://ifml.institute/ annual reporting as a sample of both open access and restricted PDFs.

## Install

```bash\python3 -m venv .venv && source .venv/bin/activate  # optional but recommended
pip install -r requirements.txt
```

## Configure

Create a `.env` in the project root (or export these as environment variables):

```
UNPAYWALL_EMAIL=your_email@example.com
# Optional, only if you have a key:
# S2_API_KEY=your_semantic_scholar_api_key
```

Notes:

* Unpaywall requires **only a contact email**; no API key.
* Semantic Scholar is optional. If `S2_API_KEY` is unset or you pass `--no-s2`, those lookups are skipped.

## 1) Extract URLs from your .bib

The extractor reads a `.bib` and produces a CSV with helpful columns:

* `key` – the BibTeX key
* `title` – the paper title (if present)
* `landing_url` – best landing page (prefers `url`, else arXiv abs page, else DOI page)
* `doi_url` – canonical DOI URL (`https://doi.org/...`) if a DOI exists
* `arxiv_pdf` – direct arXiv PDF if an arXiv ID is detected (from `eprint`, `journal`, `note`, `howpublished`, `arxiv` fields)
* `guessed_pdf_url` – heuristic best guess for a direct PDF link

Run:

```bash
python3 bib_urls.py your.bib bib_links.csv
```

Tip: you can inspect the CSV to sanity‑check links before downloading.

## 2) Download PDFs

By default, downloads go into `./PDFGrab/`. You can override with `--out PATH`.

```bash
# Use email from .env
python3 pdf_grabber.py bib_links.csv

# Or override the email on the command line
python3 pdf_grabber.py bib_links.csv --email you@example.com

# Optional flags
python3 pdf_grabber.py bib_links.csv \
  --out PDFGrab \
  --delay 0.5 \
  --max 0 \
  --no-s2
```

Behavior:

* Confirms `Content-Type: application/pdf` before saving.
* Writes a run log to `PDFGrab/_download_log.csv` with status per entry.
* Polite rate limiting via `--delay`.

## Troubleshooting

* **Missing URLs in CSV** – some entries have no `url`/`doi`/`eprint`. Add them or re-export from your source. The extractor also parses `<a href=...>` inside `comment` fields and detects arXiv IDs in several common fields.
* **No PDF found** – try opening the `landing_url` manually. Closed‑access venues (IEEE/ACM/Springer) may require institutional access; the script does not use your browser session/cookies.
* **Rate limits** – Unpaywall is generous for typical use. Increase `--delay` if you hit throttling, or run in smaller batches.
* **Semantic Scholar not used** – ensure `S2_API_KEY` is set, or omit it and pass `--no-s2` to silence warnings.

## Project structure

```
.
├── bib_urls.py          # URL extractor → CSV
├── pdf_grabber.py       # PDF downloader → PDFGrab/
├── requirements.txt
├── .env.example         # copy to .env and fill in
├── .gitignore
└── README.md
```

## Notes on legality and ethics

This toolkit only fetches PDFs that are openly accessible on the public web or via publisher-provided OA endpoints (e.g., Unpaywall). It does not circumvent paywalls.

## Changelog

* v1.1 – dotenv support; improved arXiv/DOI/comment parsing and robust CSV header writing.
* v1.0 – initial extractor and downloader.
