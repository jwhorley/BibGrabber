#!/usr/bin/env python3

#########################################################################
# This reads your .bib and emits a tidy CSV with one row per entry and the 
# most useful link(s) it can infer (URL, arXiv, DOI page, and a best-guess 
# direct-PDF for common sites like arXiv, OpenReview, PMLR, OJS/AAAI, 
# personal *.pdf links). - J W. | 20 Aug 2025
###########################################################################

import re
import csv
import sys
import pathlib

# Regexes for BibTeX parsing
BIB_KEY_RE   = re.compile(r'^\s*@\w+\s*\{\s*([^,]+),')
FIELD_RE     = re.compile(r'^\s*([a-zA-Z]+)\s*=\s*[\{\"](.+)[\}\"]\s*,?\s*$')

# Extra regex helpers
ARXIV_ID_RE = re.compile(r'(?:arXiv:)?(\d{4}\.\d{4,5})(?:v\d+)?', re.I)
HREF_RE     = re.compile(r'href\s*=\s*["\']([^"\']+)["\']', re.I)


def norm(s: str) -> str:
    return s.strip() if s else ''


def pick_first_href(s: str) -> str:
    """Extract first href="..." link from a string (e.g., comment field)."""
    if not s:
        return ''
    m = HREF_RE.search(s)
    return m.group(1) if m else ''


def extract_arxiv_id(entry: dict) -> str:
    """Try to pull an arXiv ID from common fields."""
    # prefer canonical eprint if present
    eprint = entry.get('eprint', '') or entry.get('arxiv', '')
    for candidate in (eprint, entry.get('journal',''), entry.get('note',''), entry.get('howpublished','')):
        m = ARXIV_ID_RE.search(candidate or '')
        if m:
            return m.group(1)
    return ''


def doi_url(doi: str) -> str:
    """Normalize a DOI into a full https://doi.org/... URL."""
    if not doi:
        return ''
    doi = doi.strip().strip('{}')
    doi = doi.replace('doi:', '').replace('https://doi.org/', '').strip()
    return f'https://doi.org/{doi}' if doi else ''


def best_guess_pdf(url: str, arxiv_id: str) -> str:
    """Heuristic to guess a PDF link from a url/arxiv ID."""
    if url:
        u = url.lower()
        if u.endswith('.pdf'):
            return url
        if 'arxiv.org/abs/' in u:
            return url.replace('/abs/', '/pdf/') + '.pdf'
        if 'openreview.net/forum?' in u:
            return 'https://openreview.net/pdf' + url[url.index('?'):]
        if 'openreview.net/pdf?' in u:
            return url
    if arxiv_id:
        return f'https://arxiv.org/pdf/{arxiv_id}.pdf'
    return ''


def first_nonempty(*vals) -> str:
    for v in vals:
        if v:
            return v
    return ''


def parse_bib(path):
    """Very lightweight BibTeX parser: returns list of dict entries."""
    entries, cur = [], None
    for line in pathlib.Path(path).read_text(encoding='utf-8', errors='ignore').splitlines():
        mkey = BIB_KEY_RE.match(line)
        if mkey:
            if cur:
                entries.append(cur)
            cur = {'key': mkey.group(1), 'raw': []}

        if cur:
            cur['raw'].append(line)
            f = FIELD_RE.match(line)
            if f:
                k, v = f.group(1).lower(), f.group(2).strip()
                cur[k] = v

            if line.strip() == '}':
                entries.append(cur)
                cur = None
    return [e for e in entries if e]


def main(bibfile, out_csv):
    rows = []
    for e in parse_bib(bibfile):
        title = e.get('title','')
        url_field = e.get('url','') or pick_first_href(e.get('comment',''))
        doi      = e.get('doi') or e.get('DOI')
        arxiv_id = extract_arxiv_id(e)

        # direct pdf candidates
        pdf_field = e.get('pdf','') or e.get('file','')
        pdf_field = pdf_field.strip()
        if pdf_field and not pdf_field.lower().startswith(('http://','https://')):
            # ignore local paths, keep only remote links
            pdf_field = ''

        landing = first_nonempty(
            url_field,
            (arxiv_id and f'https://arxiv.org/abs/{arxiv_id}'),
            (doi and doi_url(doi))
        )

        guessed_pdf = first_nonempty(
            (pdf_field if pdf_field.lower().endswith('.pdf') else ''),
            best_guess_pdf(url_field, arxiv_id)
        )

        row = {
            'key': e.get('key',''),
            'title': title,
            'landing_url': landing,
            'doi_url': (doi and doi_url(doi)) or '',
            'arxiv_pdf': (arxiv_id and f'https://arxiv.org/pdf/{arxiv_id}.pdf') or '',
            'guessed_pdf_url': guessed_pdf,
        }
        rows.append(row)

    # Write CSV
    with open(out_csv, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    print(f'Wrote {out_csv} with {len(rows)} rows.')


if __name__ == '__main__':
    if len(sys.argv) < 3:
        print('Usage: bib_urls.py input.bib output.csv')
        sys.exit(1)
    main(sys.argv[1], sys.argv[2])
