"""Parse raw downloaded community directories into CSVs for scripts.community_sources.

Reads the saved files in a folder (e.g. `../community_files`):
  - UIC DCC HTML page (contains "Confirmed Disability Cultural Centers")
  - DREAM HTML page (contains "DREAM Campus Chapters")
  - SDS Excel workbook (*.xlsx with "All Undergraduate Programs" / "All Graduate Programs")
  - NFB HTML page (contains "Rulings, Filings, and Letters")

Matches institution names against Supabase `colleges` (using `scripts.cedar.load.match_colleges`)
and writes `dcc_centers.csv`, `dream_chapters.csv`, `sds_programs.csv`, and `nfb_cases.csv`.
Pass `--no-db` to write draft CSVs without connecting to Supabase (leaving `slug` empty
or preserving any existing slugs).

Examples:
    python -m scripts.community_parsers ../community_files --as-of 2027-01-01
    python -m scripts.community_parsers ../community_files --as-of 2027-01-01 --no-db
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from scripts.cedar.pages import Node, _TreeBuilder  # noqa: E402

_XLSX_NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
_REL_NS = {"r": "http://schemas.openxmlformats.org/package/2006/relationships"}

_STATE_IN_PARENS_RE = re.compile(r"\(([A-Z]{2})\)\s*$")
_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")
_EST_YEAR_RE = re.compile(
    r"\b(?:established|founded|opened|created|launched)\s+(?:in\s+)?(19\d{2}|20\d{2})\b",
    re.IGNORECASE,
)

# Headings under NFB's "Education" section that are K-12 districts, vendors, or
# multi-school groupings rather than a single college/university.
_NFB_NON_COLLEGE_TERMS = (
    "public schools",
    "school district",
    "board of education",
    "department of education",
    "office for civil rights",
    "covid-19",
    "pearson",
    "acs exams",
    "edx",
    "california law schools",
    "nine prominent law schools",
)


@dataclass
class ParsedRecord:
    college_name: str
    state: str
    fields: Dict[str, Any]
    website_hint: str = ""


def _parse_html(html: str) -> Node:
    builder = _TreeBuilder()
    builder.feed(html)
    return builder.root


def _clean(text: str) -> str:
    return " ".join(text.replace("\u200b", " ").replace("\xa0", " ").split())


def parse_uic_dcc_html(html: str) -> List[ParsedRecord]:
    """Extract confirmed Disability Cultural Centers from UIC's saved list page."""
    doc = _parse_html(html)
    confirmed_section: Optional[Node] = None
    for sec in doc.find_all("section"):
        h2 = sec.find("h2")
        if h2 and "Confirmed Disability Cultural Centers" in h2.text():
            confirmed_section = sec
            break
    if confirmed_section is None:
        return []

    records: List[ParsedRecord] = []
    for panel in confirmed_section.find_all("div", css="component-accordion__content"):
        h3 = panel.find("h3")
        college_name = _clean(h3.text()) if h3 else ""
        if not college_name:
            continue
        link = next(
            (
                a
                for a in panel.find_all("a")
                if a.attrs.get("href", "").startswith(("http://", "https://"))
            ),
            None,
        )
        center_name = _clean(link.text()) if link else f"{college_name} DCC"
        url = link.attrs.get("href", "").strip() if link else ""
        est_match = _EST_YEAR_RE.search(panel.text())
        est_year = est_match.group(1) if est_match else ""
        records.append(
            ParsedRecord(
                college_name=college_name,
                state="",
                website_hint=url,
                fields={
                    "name": center_name,
                    "url": url,
                    "established_year": est_year,
                },
            )
        )
    return records


def parse_dream_html(html: str) -> List[ParsedRecord]:
    """Extract DREAM chapters and affiliates from DREAM's saved directory page."""
    doc = _parse_html(html)
    section_kind: Optional[str] = None
    records: List[ParsedRecord] = []

    for node in doc.walk():
        if node.tag == "h2":
            heading = _clean(node.text())
            if "Chapters by College" in heading:
                section_kind = "chapter"
            elif "DREAM Affiliates" in heading:
                section_kind = "affiliate"
            else:
                section_kind = None
            continue

        if (
            section_kind is None
            or node.tag != "div"
            or "paragraph" not in node.attrs.get("class", "").split()
        ):
            continue

        # Walk inline nodes (stopping at <ul>) and split at the first <br>,
        # even when <br> is nested inside <strong> or <span>.
        before_br: List[str] = []
        after_br: List[str] = []
        seen_br = False

        def collect(el: Any) -> None:
            nonlocal seen_br
            if isinstance(el, str):
                text = _clean(el)
                if text:
                    (after_br if seen_br else before_br).append(text)
                return
            if el.tag == "ul":
                return
            if el.tag == "br":
                if not seen_br and before_br:
                    seen_br = True
                return
            for sub in el.children:
                collect(sub)

        for child in node.children:
            if isinstance(child, Node) and child.tag == "ul":
                break
            collect(child)

        raw_college = _clean(" ".join(before_br))
        if not raw_college or "email" not in node.text().lower():
            continue

        state_match = _STATE_IN_PARENS_RE.search(raw_college)
        state = state_match.group(1) if state_match else ""
        college_name = _STATE_IN_PARENS_RE.sub("", raw_college).strip()

        group_name = _clean(" ".join(after_br))
        # Strip trailing email/website text if there was no <ul>
        group_name = re.split(r"\bemails?:", group_name, maxsplit=1, flags=re.I)[0]
        group_name = _clean(group_name) or (
            "DREAM Chapter" if section_kind == "chapter" else "DREAM Affiliate"
        )

        web_link = next(
            (
                a.attrs.get("href", "").strip()
                for a in node.find_all("a")
                if a.attrs.get("href", "").strip().startswith(("http://", "https://"))
            ),
            "",
        )

        records.append(
            ParsedRecord(
                college_name=college_name,
                state=state,
                website_hint=web_link,
                fields={
                    "group_name": group_name,
                    "kind": section_kind,
                    "url": web_link,
                },
            )
        )
    return records


def _col_letters(cell_ref: str) -> str:
    return "".join(ch for ch in cell_ref if ch.isalpha())


def _normalize_sds_focus(raw: str) -> str:
    low = raw.strip().lower()
    if not low:
        return ""
    if "mixed" in low or ("critical" in low and "applied" in low):
        return "mixed"
    if "critical" in low:
        return "critical"
    if "applied" in low:
        return "applied"
    return ""


def _normalize_sds_level(sheet_default: str, program_of_study: str, name: str) -> str:
    combined = f"{program_of_study} {name}".lower()
    if "certificate" in combined and sheet_default == "undergraduate":
        return "certificate"
    return sheet_default


def parse_sds_xlsx(path: Path) -> List[ParsedRecord]:
    """Extract active undergraduate and graduate programs from SDS's Excel workbook."""
    records: List[ParsedRecord] = []
    with zipfile.ZipFile(path) as zf:
        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        sheets = wb.findall(".//m:sheet", _XLSX_NS)

        strings: List[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_xml = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            strings = [
                "".join(t.text or "" for t in si.findall(".//m:t", _XLSX_NS))
                for si in ss_xml.findall(".//m:si", _XLSX_NS)
            ]

        for idx, sheet in enumerate(sheets, 1):
            sheet_name = (sheet.attrib.get("name") or "").strip()
            if "removed" in sheet_name.lower():
                continue
            if "undergraduate" in sheet_name.lower():
                default_level = "undergraduate"
            elif "graduate" in sheet_name.lower():
                default_level = "graduate"
            else:
                continue

            rels: Dict[str, str] = {}
            rels_path = f"xl/worksheets/_rels/sheet{idx}.xml.rels"
            if rels_path in zf.namelist():
                rels_xml = ET.fromstring(zf.read(rels_path))
                for rel in rels_xml.findall(".//r:Relationship", _REL_NS):
                    target = rel.attrib.get("Target", "")
                    if target.startswith(("http://", "https://")):
                        rels[rel.attrib.get("Id", "")] = target

            s_xml = ET.fromstring(zf.read(f"xl/worksheets/sheet{idx}.xml"))
            cell_links: Dict[str, str] = {}
            for hl in s_xml.findall(".//m:hyperlinks/m:hyperlink", _XLSX_NS):
                ref = hl.attrib.get("ref", "")
                rid = hl.attrib.get(
                    "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id",
                    "",
                )
                if ref and rid in rels:
                    cell_links[ref] = rels[rid]

            rows = s_xml.findall(".//m:sheetData/m:row", _XLSX_NS)
            if not rows:
                continue

            for row in rows[1:]:
                cells: Dict[str, str] = {}
                links_by_col: Dict[str, str] = {}
                for cell in row.findall("m:c", _XLSX_NS):
                    ref = cell.attrib.get("r", "")
                    col = _col_letters(ref)
                    if ref in cell_links:
                        links_by_col[col] = cell_links[ref]
                    v = cell.find("m:v", _XLSX_NS)
                    if v is None or v.text is None:
                        continue
                    if cell.attrib.get("t") == "s":
                        cells[col] = _clean(strings[int(v.text)])
                    else:
                        cells[col] = _clean(v.text)

                college_name = cells.get("A", "")
                program_name = cells.get("B", "")
                if not college_name or not program_name:
                    continue

                program_of_study = (
                    cells.get("C", "") if default_level == "undergraduate" else ""
                )
                focus = (
                    _normalize_sds_focus(cells.get("E", ""))
                    if default_level == "undergraduate"
                    else ""
                )
                url = links_by_col.get("B") or links_by_col.get("A") or ""

                records.append(
                    ParsedRecord(
                        college_name=college_name,
                        state="",
                        website_hint=url,
                        fields={
                            "program_name": program_name,
                            "level": _normalize_sds_level(
                                default_level, program_of_study, program_name
                            ),
                            "focus": focus,
                            "url": url,
                        },
                    )
                )
    return records


def _infer_nfb_status(text: str) -> str:
    low = text.lower()
    if "consent decree" in low:
        return "consent_decree"
    if "resolution agreement" in low or "ocr" in low:
        return "ocr_resolution"
    if any(w in low for w in ("settlement", "resolve", "agreement", "win")):
        return "settled"
    return "active"


def parse_nfb_html(html: str) -> List[ParsedRecord]:
    """Extract higher-education legal cases from NFB's Rulings, Filings, and Letters page."""
    doc = _parse_html(html)
    records: List[ParsedRecord] = []

    # Locate the parent container holding <h2>Education</h2> and its <h3>/<ul> siblings
    ed_parent: Optional[Node] = None
    for node in doc.walk():
        if any(
            isinstance(c, Node) and c.tag == "h2" and _clean(c.text()) == "Education"
            for c in node.children
        ):
            ed_parent = node
            break
    if ed_parent is None:
        return []

    in_ed = False
    current_heading = ""
    current_items: List[Tuple[str, str]] = []

    def flush() -> None:
        if not current_heading or not current_items:
            return
        low = current_heading.lower()
        if any(term in low for term in _NFB_NON_COLLEGE_TERMS):
            return
        combined_text = " ".join(text for text, _ in current_items)
        years = [int(y) for y in _YEAR_RE.findall(combined_text)]
        if not years:
            return
        # Prefer the first item with a link (NFB lists newest first)
        primary_text, primary_url = next(
            ((t, u) for t, u in current_items if u), current_items[0]
        )
        if not primary_url:
            return
        status = _infer_nfb_status(combined_text)
        # Strip leading date ("April 6, 2026, ") from topic
        topic = re.sub(
            r"^[A-Z][a-z]+\s+\d{1,2},\s+\d{4},?\s*", "", primary_text
        ).strip()
        summary = f"{len(current_items)} NFB legal filing(s)/document(s) listed; latest: {primary_text}."
        records.append(
            ParsedRecord(
                college_name=current_heading,
                state="",
                fields={
                    "year": max(years),
                    "status": status,
                    "topic": topic[:140] or "Higher education accessibility",
                    "summary": summary[:280],
                    "url": primary_url,
                },
            )
        )

    for child in ed_parent.children:
        if not isinstance(child, Node):
            continue
        if child.tag == "h2":
            if in_ed:
                flush()
                break
            if _clean(child.text()) == "Education":
                in_ed = True
            continue
        if not in_ed:
            continue
        if child.tag == "h3":
            flush()
            current_heading = _clean(child.text())
            current_items = []
        elif child.tag == "ul" and current_heading:
            for li in child.find_all("li"):
                txt = _clean(li.text())
                a = li.find("a")
                href = a.attrs.get("href", "").strip() if a else ""
                if href.startswith("/"):
                    href = f"https://nfb.org{href}"
                if txt:
                    current_items.append((txt, href))

    if in_ed:
        flush()
    return records


def find_raw_files(folder: Path) -> Dict[str, Path]:
    """Identify UIC DCC, DREAM, SDS, and NFB source files inside `folder`."""
    found: Dict[str, Path] = {}
    for path in sorted(folder.iterdir()):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix == ".xlsx" and "disability studies" in path.name.lower():
            found["sds"] = path
        elif suffix in (".html", ".htm"):
            head = path.read_text(encoding="utf-8", errors="replace")
            if "Confirmed Disability Cultural Centers" in head:
                found["dcc"] = path
            elif "DREAM Campus Chapters" in head:
                found["dream"] = path
            elif "Rulings, Filings, and Letters" in head:
                found["nfb_cases"] = path
    return found


def _row_website(row: Dict[str, Any]) -> Optional[str]:
    summary = row.get("university_summary")
    if isinstance(summary, dict) and summary.get("website_url"):
        return str(summary["website_url"])
    return row.get("inst_url")


def match_records_to_colleges(
    records: List[ParsedRecord], colleges: List[Dict[str, Any]]
) -> List[Tuple[ParsedRecord, str, str]]:
    """Match parsed records to Supabase college slugs using crosswalk.matcher."""
    from collections import defaultdict

    from scripts.crosswalk.matcher import (
        CanonicalCollege,
        ExternalRecord,
        build_crosswalk,
        normalize_domain,
        root_domain,
    )

    all_canonical: List[CanonicalCollege] = []
    by_state: Dict[str, List[CanonicalCollege]] = defaultdict(list)
    by_root: Dict[str, List[CanonicalCollege]] = defaultdict(list)

    for row in colleges:
        website = _row_website(row)
        cand = CanonicalCollege(
            ipeds_unitid=str(row.get("ipeds_unitid") or row.get("id") or ""),
            slug=row["slug"],
            name=row["name"],
            city=row.get("city") or "",
            state=row.get("state") or "",
            opeid=row.get("opeid"),
            website_url=website,
        )
        all_canonical.append(cand)
        if cand.state:
            by_state[cand.state.upper()].append(cand)
        host = normalize_domain(website)
        if host:
            by_root[root_domain(host)].append(cand)

    results: List[Tuple[ParsedRecord, str, str]] = []
    for i, rec in enumerate(records):
        ext = ExternalRecord(
            external_id=f"rec://{i}",
            name=rec.college_name,
            state=rec.state or None,
            website_url=rec.website_hint or None,
        )
        # Narrow candidates by state when known, or by root domain when the
        # website matches a known college domain (fast + accurate without state).
        host = normalize_domain(rec.website_hint)
        root_hits = by_root.get(root_domain(host), []) if host else []
        if rec.state and rec.state.upper() in by_state:
            candidates = by_state[rec.state.upper()]
        elif root_hits:
            candidates = root_hits
        else:
            candidates = all_canonical

        matched = build_crosswalk(candidates, [ext])
        m = matched[0] if matched else None

        # If a subdomain (e.g. ese.syr.edu) matched a single root-domain college
        # with strong name similarity, promote to auto-accepted.
        if (
            m
            and m.status == "needs_review"
            and m.match_method == "root_domain_and_name"
            and len(root_hits) == 1
            and m.match_score >= 0.80
        ):
            results.append((rec, m.college_slug, ""))
        elif m and m.status == "auto_accepted" and m.college_slug:
            results.append((rec, m.college_slug, ""))
        elif m and m.college_slug:
            results.append((rec, "", f"review:{m.college_slug} ({m.match_score:.2f})"))
        else:
            results.append((rec, "", "unmatched"))
    return results


def _write_csv(path: Path, fieldnames: List[str], rows: List[Dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


_REVIEW_HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>College Score — Review Community Source Matches</title>
  <style>
    :root {
      --bg: #f8f9fa; --card: #ffffff; --ink: #1a1d21; --muted: #525860;
      --border: #d0d7de; --accent: #0b57d0; --ok-bg: #e6f4ea; --ok-ink: #137333;
      --warn-bg: #fef7e0; --warn-ink: #8a5300; --bad-bg: #fce8e6; --bad-ink: #a50e0e;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg); color: var(--ink); line-height: 1.45;
    }
    header {
      background: var(--card); border-bottom: 1px solid var(--border);
      padding: 1rem 1.5rem;
    }
    header h1 { margin: 0 0 0.25rem; font-size: 1.35rem; }
    header p { margin: 0; color: var(--muted); font-size: 0.92rem; }
    main { max-width: 1320px; margin: 0 auto; padding: 1.25rem 1.5rem 3rem; }
    .toolbar {
      display: flex; flex-wrap: wrap; gap: 0.75rem; align-items: center;
      justify-content: space-between; margin-bottom: 1rem;
    }
    .tabs { display: flex; flex-wrap: wrap; gap: 0.4rem; }
    .tab {
      border: 1px solid var(--border); background: var(--card); color: var(--ink);
      padding: 0.5rem 0.9rem; border-radius: 6px; cursor: pointer; font-weight: 600;
      font-size: 0.9rem;
    }
    .tab[aria-selected="true"] {
      background: var(--accent); color: #fff; border-color: var(--accent);
    }
    .controls {
      display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center;
      margin-bottom: 0.9rem;
    }
    input[type="search"], input[type="text"], select {
      border: 1px solid var(--border); border-radius: 5px; padding: 0.4rem 0.55rem;
      font: inherit; font-size: 0.88rem; background: #fff; color: var(--ink);
    }
    .btn {
      border: 1px solid var(--border); background: var(--card); color: var(--ink);
      padding: 0.42rem 0.75rem; border-radius: 6px; cursor: pointer;
      font: inherit; font-size: 0.88rem; font-weight: 600;
    }
    .btn.primary { background: var(--accent); color: #fff; border-color: var(--accent); }
    .btn.small { padding: 0.25rem 0.5rem; font-size: 0.8rem; }
    .btn:focus-visible, .tab:focus-visible, input:focus-visible, select:focus-visible {
      outline: 3px solid #1a73e8; outline-offset: 1px;
    }
    .summary {
      font-size: 0.9rem; color: var(--muted); margin-bottom: 0.75rem;
    }
    .table-wrap {
      background: var(--card); border: 1px solid var(--border);
      border-radius: 8px; overflow-x: auto;
    }
    table { width: 100%; border-collapse: collapse; font-size: 0.88rem; }
    th, td {
      text-align: left; padding: 0.55rem 0.65rem;
      border-bottom: 1px solid var(--border); vertical-align: top;
    }
    th { background: #f1f3f5; font-weight: 700; white-space: nowrap; }
    tr:last-child td { border-bottom: none; }
    .badge {
      display: inline-block; padding: 0.15rem 0.45rem; border-radius: 999px;
      font-size: 0.76rem; font-weight: 700; white-space: nowrap;
    }
    .badge.ok { background: var(--ok-bg); color: var(--ok-ink); }
    .badge.review { background: var(--warn-bg); color: var(--warn-ink); }
    .badge.unmatched { background: var(--bad-bg); color: var(--bad-ink); }
    .slug-input { width: 230px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.82rem; }
    .wide-input { width: 240px; }
    .muted { color: var(--muted); font-size: 0.82rem; }
    a { color: var(--accent); }
    .file-label {
      display: inline-flex; align-items: center; gap: 0.4rem;
    }
  </style>
</head>
<body>
  <header>
    <h1>College Score — Review Community Source Matches</h1>
    <p>Check auto-matched slugs, accept suggestions, edit NFB case details, and download updated CSVs for <code>scripts.community_sources</code>.</p>
  </header>
  <main>
    <div class="toolbar">
      <div class="tabs" role="tablist" aria-label="Source datasets" id="tabs"></div>
      <div class="controls" style="margin:0">
        <label class="btn file-label">
          Load updated CSVs
          <input type="file" id="csvUpload" accept=".csv" multiple hidden>
        </label>
        <button type="button" class="btn primary" id="downloadCurrent">Download current CSV</button>
      </div>
    </div>

    <div class="controls">
      <label for="statusFilter" class="muted">Filter:</label>
      <select id="statusFilter">
        <option value="all">All rows</option>
        <option value="needs_review">Needs review / unmatched</option>
        <option value="matched">Matched only</option>
      </select>
      <label for="searchBox" class="muted">Search:</label>
      <input type="search" id="searchBox" placeholder="College, program, group, or slug...">
      <button type="button" class="btn" id="acceptAllReview">Accept all suggested matches in tab</button>
    </div>

    <div class="summary" id="summary" aria-live="polite"></div>
    <div class="table-wrap">
      <table>
        <thead id="thead"></thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>
  </main>

  <script id="initial-data" type="application/json">__INITIAL_DATA__</script>
  <script>
    const DATASETS = JSON.parse(document.getElementById("initial-data").textContent);
    const LABELS = {
      dcc: "DCC Centers",
      dream: "DREAM Chapters",
      sds: "SDS Programs",
      nfb_cases: "NFB Legal Cases",
    };
    const NFB_STATUSES = ["active", "settled", "ocr_resolution", "consent_decree"];

    let activeKey = Object.keys(DATASETS)[0];
    const tabsEl = document.getElementById("tabs");
    const theadEl = document.getElementById("thead");
    const tbodyEl = document.getElementById("tbody");
    const summaryEl = document.getElementById("summary");
    const statusFilterEl = document.getElementById("statusFilter");
    const searchBoxEl = document.getElementById("searchBox");

    function suggestedSlug(note) {
      const m = /^review:([a-z0-9-]+)/i.exec((note || "").trim());
      return m ? m[1] : "";
    }

    function rowState(row) {
      if ((row.slug || "").trim()) return "matched";
      if (suggestedSlug(row.match_note)) return "review";
      return "unmatched";
    }

    function renderTabs() {
      tabsEl.innerHTML = "";
      for (const key of Object.keys(DATASETS)) {
        const ds = DATASETS[key];
        const matched = ds.rows.filter(r => rowState(r) === "matched").length;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "tab";
        btn.setAttribute("role", "tab");
        btn.setAttribute("aria-selected", String(key === activeKey));
        btn.textContent = `${LABELS[key] || key} (${matched}/${ds.rows.length})`;
        btn.addEventListener("click", () => {
          activeKey = key;
          renderTabs();
          renderTable();
        });
        tabsEl.appendChild(btn);
      }
    }

    function escapeHtml(s) {
      return String(s ?? "")
        .replace(/&/g, "&amp;").replace(/</g, "&lt;")
        .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    }

    function renderTable() {
      const ds = DATASETS[activeKey];
      const filter = statusFilterEl.value;
      const q = searchBoxEl.value.trim().toLowerCase();

      const matchedCount = ds.rows.filter(r => rowState(r) === "matched").length;
      const reviewCount = ds.rows.filter(r => rowState(r) === "review").length;
      const unmatchedCount = ds.rows.length - matchedCount - reviewCount;

      const visible = ds.rows.map((row, idx) => ({ row, idx })).filter(({ row }) => {
        const st = rowState(row);
        if (filter === "matched" && st !== "matched") return false;
        if (filter === "needs_review" && st === "matched") return false;
        if (q) {
          const hay = Object.values(row).join(" ").toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });

      summaryEl.textContent =
        `${ds.filename}: ${matchedCount} matched, ${reviewCount} suggested for review, ` +
        `${unmatchedCount} unmatched — showing ${visible.length} of ${ds.rows.length} rows.`;

      const isNfb = activeKey === "nfb_cases";
      theadEl.innerHTML = isNfb
        ? "<tr><th>Status</th><th>College</th><th>Slug</th><th>Year</th><th>Case Status</th><th>Topic &amp; Summary</th><th>Link</th></tr>"
        : "<tr><th>Status</th><th>College</th><th>Slug</th><th>Details</th><th>Link</th></tr>";

      tbodyEl.innerHTML = "";
      for (const { row, idx } of visible) {
        const tr = document.createElement("tr");
        const st = rowState(row);
        const sug = suggestedSlug(row.match_note);
        const badgeClass = st === "matched" ? "ok" : (st === "review" ? "review" : "unmatched");
        const badgeLabel = st === "matched" ? "Matched" : (st === "review" ? "Review" : "Unmatched");

        const slugCell = document.createElement("td");
        const slugInput = document.createElement("input");
        slugInput.type = "text";
        slugInput.className = "slug-input";
        slugInput.value = row.slug || "";
        slugInput.placeholder = sug ? `Suggested: ${sug}` : "college-slug";
        slugInput.setAttribute("aria-label", `Slug for ${row.college_name || idx}`);
        slugInput.addEventListener("input", (e) => {
          row.slug = e.target.value.trim();
          if (row.slug) row.match_note = "";
          renderTabs();
        });
        slugCell.appendChild(slugInput);

        if (sug && !row.slug) {
          const noteDiv = document.createElement("div");
          noteDiv.className = "muted";
          noteDiv.style.marginTop = "0.25rem";
          const acceptBtn = document.createElement("button");
          acceptBtn.type = "button";
          acceptBtn.className = "btn small";
          acceptBtn.textContent = `Use ${sug}`;
          acceptBtn.addEventListener("click", () => {
            row.slug = sug;
            row.match_note = "";
            renderTabs();
            renderTable();
          });
          noteDiv.appendChild(acceptBtn);
          slugCell.appendChild(noteDiv);
        } else if (row.match_note && !row.slug) {
          const noteDiv = document.createElement("div");
          noteDiv.className = "muted";
          noteDiv.textContent = row.match_note;
          slugCell.appendChild(noteDiv);
        }

        const statusTd = document.createElement("td");
        statusTd.innerHTML = `<span class="badge ${badgeClass}">${badgeLabel}</span>`;
        const collegeTd = document.createElement("td");
        collegeTd.innerHTML = `<strong>${escapeHtml(row.college_name || "")}</strong>`;

        tr.appendChild(statusTd);
        tr.appendChild(collegeTd);
        tr.appendChild(slugCell);

        if (isNfb) {
          const yearTd = document.createElement("td");
          yearTd.textContent = row.year || "";
          tr.appendChild(yearTd);

          const caseStatusTd = document.createElement("td");
          const sel = document.createElement("select");
          sel.setAttribute("aria-label", `Case status for ${row.college_name}`);
          for (const opt of NFB_STATUSES) {
            const o = document.createElement("option");
            o.value = opt; o.textContent = opt;
            if (row.status === opt) o.selected = true;
            sel.appendChild(o);
          }
          sel.addEventListener("change", (e) => { row.status = e.target.value; });
          caseStatusTd.appendChild(sel);
          tr.appendChild(caseStatusTd);

          const detailTd = document.createElement("td");
          const topicIn = document.createElement("input");
          topicIn.type = "text";
          topicIn.className = "wide-input";
          topicIn.value = row.topic || "";
          topicIn.setAttribute("aria-label", `Topic for ${row.college_name}`);
          topicIn.addEventListener("input", (e) => { row.topic = e.target.value; });
          const sumDiv = document.createElement("div");
          sumDiv.className = "muted";
          sumDiv.style.marginTop = "0.25rem";
          sumDiv.textContent = row.summary || "";
          detailTd.appendChild(topicIn);
          detailTd.appendChild(sumDiv);
          tr.appendChild(detailTd);
        } else {
          const detailTd = document.createElement("td");
          if (activeKey === "dcc") {
            detailTd.innerHTML = `${escapeHtml(row.name)}${row.established_year ? ` <span class="muted">(est. ${escapeHtml(row.established_year)})</span>` : ""}`;
          } else if (activeKey === "dream") {
            detailTd.innerHTML = `${escapeHtml(row.group_name)} <span class="muted">(${escapeHtml(row.kind)})</span>`;
          } else if (activeKey === "sds") {
            detailTd.innerHTML = `${escapeHtml(row.program_name)} <span class="muted">(${escapeHtml(row.level)}${row.focus ? `, ${escapeHtml(row.focus)}` : ""})</span>`;
          }
          tr.appendChild(detailTd);
        }

        const linkTd = document.createElement("td");
        if (row.url) {
          linkTd.innerHTML = `<a href="${escapeHtml(row.url)}" target="_blank" rel="noopener noreferrer">Open</a>`;
        } else {
          linkTd.innerHTML = `<span class="muted">—</span>`;
        }
        tr.appendChild(linkTd);
        tbodyEl.appendChild(tr);
      }
    }

    function csvEscape(val) {
      const s = String(val ?? "");
      return /[",\\r\\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    }

    function toCsv(fieldnames, rows) {
      const lines = [fieldnames.map(csvEscape).join(",")];
      for (const r of rows) {
        lines.push(fieldnames.map(f => csvEscape(r[f])).join(","));
      }
      return lines.join("\\r\\n") + "\\r\\n";
    }

    document.getElementById("downloadCurrent").addEventListener("click", () => {
      const ds = DATASETS[activeKey];
      const blob = new Blob([toCsv(ds.fieldnames, ds.rows)], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = ds.filename;
      a.click();
      URL.revokeObjectURL(url);
    });

    document.getElementById("acceptAllReview").addEventListener("click", () => {
      const ds = DATASETS[activeKey];
      for (const row of ds.rows) {
        const sug = suggestedSlug(row.match_note);
        if (!row.slug && sug) {
          row.slug = sug;
          row.match_note = "";
        }
      }
      renderTabs();
      renderTable();
    });

    function parseCsvText(text) {
      const rows = [];
      let cur = [], field = "", inQuotes = false;
      for (let i = 0; i < text.length; i++) {
        const ch = text[i];
        if (inQuotes) {
          if (ch === '"' && text[i + 1] === '"') { field += '"'; i++; }
          else if (ch === '"') inQuotes = false;
          else field += ch;
        } else if (ch === '"') {
          inQuotes = true;
        } else if (ch === ",") {
          cur.push(field); field = "";
        } else if (ch === "\\n" || ch === "\\r") {
          if (ch === "\\r" && text[i + 1] === "\\n") i++;
          cur.push(field); field = "";
          if (cur.some(c => c !== "")) rows.push(cur);
          cur = [];
        } else {
          field += ch;
        }
      }
      if (field || cur.length) { cur.push(field); rows.push(cur); }
      if (!rows.length) return { fieldnames: [], rows: [] };
      const fieldnames = rows[0].map(h => h.replace(/^\\ufeff/, ""));
      return {
        fieldnames,
        rows: rows.slice(1).map(vals => {
          const obj = {};
          fieldnames.forEach((h, i) => { obj[h] = vals[i] ?? ""; });
          return obj;
        }),
      };
    }

    document.getElementById("csvUpload").addEventListener("change", async (e) => {
      const mapByFile = {
        "dcc_centers.csv": "dcc",
        "dream_chapters.csv": "dream",
        "sds_programs.csv": "sds",
        "nfb_cases.csv": "nfb_cases",
      };
      for (const file of e.target.files) {
        const key = mapByFile[file.name];
        if (!key) continue;
        const parsed = parseCsvText(await file.text());
        DATASETS[key] = { filename: file.name, ...parsed };
      }
      renderTabs();
      renderTable();
      e.target.value = "";
    });

    statusFilterEl.addEventListener("change", renderTable);
    searchBoxEl.addEventListener("input", renderTable);
    renderTabs();
    renderTable();
  </script>
</body>
</html>
"""


def write_review_html(path: Path, datasets: Dict[str, Dict[str, Any]]) -> None:
    """Write a standalone HTML page for reviewing and editing matched CSV rows."""
    payload = json.dumps(datasets, ensure_ascii=False).replace("</", "<\\/")
    html = _REVIEW_HTML_TEMPLATE.replace("__INITIAL_DATA__", payload)
    path.write_text(html, encoding="utf-8")


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Parse downloaded UIC DCC, DREAM, SDS, and NFB files into CSVs."
    )
    parser.add_argument(
        "folder", type=Path, help="Folder with downloaded source files."
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="Output folder for generated CSVs (defaults to the input folder).",
    )
    parser.add_argument(
        "--as-of",
        default=date.today().isoformat(),
        help="Source date YYYY-MM-DD to record in each CSV (default: today).",
    )
    parser.add_argument(
        "--no-db",
        action="store_true",
        help="Skip Supabase slug matching and write draft CSVs with college_name.",
    )
    args = parser.parse_args()
    out_dir = args.out or args.folder
    out_dir.mkdir(parents=True, exist_ok=True)

    raw_files = find_raw_files(args.folder)
    if not raw_files:
        print(f"No recognized source files found in {args.folder}.", file=sys.stderr)
        return 1

    colleges: List[Dict[str, Any]] = []
    if not args.no_db:
        from app.db import get_supabase, get_table_name
        from scripts.crosswalk.enrich_colleges import load_colleges

        colleges = load_colleges(get_supabase(), get_table_name("colleges"))

    def _from_html(
        parser_fn: Callable[[str], List[ParsedRecord]],
    ) -> Callable[[Path], List[ParsedRecord]]:
        return lambda path: parser_fn(
            path.read_text(encoding="utf-8", errors="replace")
        )

    specs: List[Tuple[str, str, Callable[[Path], List[ParsedRecord]], List[str]]] = [
        (
            "dcc",
            "dcc_centers.csv",
            _from_html(parse_uic_dcc_html),
            [
                "slug",
                "name",
                "url",
                "established_year",
                "as_of",
                "college_name",
                "match_note",
            ],
        ),
        (
            "dream",
            "dream_chapters.csv",
            _from_html(parse_dream_html),
            [
                "slug",
                "group_name",
                "kind",
                "url",
                "as_of",
                "college_name",
                "match_note",
            ],
        ),
        (
            "sds",
            "sds_programs.csv",
            parse_sds_xlsx,
            [
                "slug",
                "program_name",
                "level",
                "focus",
                "url",
                "as_of",
                "college_name",
                "match_note",
            ],
        ),
        (
            "nfb_cases",
            "nfb_cases.csv",
            _from_html(parse_nfb_html),
            [
                "slug",
                "year",
                "status",
                "topic",
                "summary",
                "url",
                "as_of",
                "college_name",
                "match_note",
            ],
        ),
    ]

    datasets_for_html: Dict[str, Dict[str, Any]] = {}
    for key, out_name, fn, fieldnames in specs:
        src = raw_files.get(key)
        if not src:
            continue
        parsed = fn(src)
        matched = (
            match_records_to_colleges(parsed, colleges)
            if colleges
            else [(rec, "", "unmatched (--no-db)") for rec in parsed]
        )
        out_rows = [
            {
                "slug": slug,
                **rec.fields,
                "as_of": args.as_of,
                "college_name": rec.college_name,
                "match_note": note,
            }
            for rec, slug, note in matched
        ]
        _write_csv(out_dir / out_name, fieldnames, out_rows)
        datasets_for_html[key] = {
            "filename": out_name,
            "fieldnames": fieldnames,
            "rows": out_rows,
        }
        auto = sum(1 for _, slug, _ in matched if slug)
        print(
            f"{out_name}: {len(out_rows)} rows ({auto} matched, "
            f"{len(out_rows) - auto} need review)"
        )
    if datasets_for_html:
        review_path = out_dir / "review-matches.html"
        write_review_html(review_path, datasets_for_html)
        print(f"Wrote review page: {review_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
