"""Local web UI for reviewing unmatched and uncertain CeDaR college matches.

Shows every `needs_review` and `unmatched` CeDaR school alongside top candidate
matches from your Supabase `colleges` table, plus a live search box where you
can enter a school's current name, former name, city, state, website domain, or
slug to find the right match.

Approved matches are saved directly to `cedar/approved-matches.csv` in the exact
`cedar_url,college_slug` format accepted by `scripts.cedar.load --matches`.

Usage (from backend/):
    USE_TEST_TABLES=false python -m scripts.cedar.review_matches ../cedar
"""

from __future__ import annotations

import argparse
import csv
from difflib import SequenceMatcher
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
from typing import Any, Dict, List
from urllib.parse import urlparse
import webbrowser

from dotenv import load_dotenv

from app.db import get_supabase, get_table_name
from scripts.cedar.load import match_colleges, read_approved_multi, read_pages
from scripts.crosswalk.enrich_colleges import load_colleges
from scripts.crosswalk.matcher import normalize_name


def _slugify(name: str, city: str, state: str) -> str:
    parts = [p for p in (name, city, state) if p and p.strip()]
    raw = "-".join(parts).lower()
    raw = re.sub(r"[^a-z0-9]+", "-", raw)
    return raw.strip("-")


def _domain(url: Any) -> str:
    if not isinstance(url, str) or not url.strip():
        return ""
    raw = url.strip()
    if "://" not in raw:
        raw = "https://" + raw
    host = (urlparse(raw).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _score_candidate(
    query_name: str,
    query_city: str,
    query_state: str,
    query_domain: str,
    college: Dict[str, Any],
) -> float:
    c_name = normalize_name(college.get("name") or "")
    q_name = normalize_name(query_name)
    score = SequenceMatcher(None, q_name, c_name).ratio() if q_name and c_name else 0.0
    if q_name and q_name in c_name:
        score = max(score, 0.85)
    if query_state and (college.get("state") or "").upper() == query_state.upper():
        score += 0.15
    if query_city and (college.get("city") or "").lower() == query_city.lower():
        score += 0.15
    c_dom = _domain(college.get("inst_url"))
    if query_domain and c_dom and query_domain == c_dom:
        score += 0.4
    return round(min(score, 1.5), 3)


def _college_address(col: Dict[str, Any]) -> str:
    street = str(col.get("address") or col.get("street_address") or "").strip()
    city = str(col.get("city") or "").strip()
    state = str(col.get("state") or "").strip()
    zip_code = str(col.get("zip") or col.get("zip_code") or "").strip()
    locality = ", ".join(p for p in (city, state) if p)
    tail = " ".join(p for p in (locality, zip_code) if p)
    return ", ".join(p for p in (street, tail) if p)


def _college_website(col: Dict[str, Any]) -> str:
    if col.get("inst_url"):
        return str(col["inst_url"])
    summary = col.get("university_summary")
    if isinstance(summary, dict) and summary.get("website_url"):
        return str(summary["website_url"])
    return ""


def _serialize_candidate(c: Dict[str, Any], score: float) -> Dict[str, Any]:
    return {
        "slug": c["slug"],
        "name": c.get("name") or c["slug"],
        "city": c.get("city") or "",
        "state": c.get("state") or "",
        "address": _college_address(c),
        "inst_url": _college_website(c),
        "ipeds_unitid": str(c.get("ipeds_unitid") or ""),
        "score": round(min(score, 1.0), 2),
    }


def _top_candidates(
    cedar_name: str,
    cedar_city: str,
    cedar_state: str,
    cedar_website: str,
    colleges: List[Dict[str, Any]],
    suggested_slug: str = "",
    limit: int = 8,
) -> List[Dict[str, Any]]:
    q_dom = _domain(cedar_website)
    scored = []
    for col in colleges:
        s = _score_candidate(cedar_name, cedar_city, cedar_state, q_dom, col)
        if col["slug"] == suggested_slug:
            s += 1.0
        if s >= 0.45 or col["slug"] == suggested_slug:
            scored.append((s, col))
    scored.sort(key=lambda pair: (-pair[0], pair[1].get("name") or ""))
    return [_serialize_candidate(c, s) for s, c in scored[:limit]]


def _search_colleges(
    query: str, state: str, colleges: List[Dict[str, Any]], limit: int = 15
) -> List[Dict[str, Any]]:
    q = query.strip().lower()
    st = state.strip().upper()
    if not q and not st:
        return []
    q_norm = normalize_name(q)
    results = []
    for col in colleges:
        if st and (col.get("state") or "").upper() != st:
            continue
        haystack = " ".join(
            [
                col.get("name") or "",
                _college_address(col),
                col.get("slug") or "",
                _college_website(col),
                str(col.get("ipeds_unitid") or ""),
            ]
        ).lower()
        if not q:
            score = 0.5
        elif q in haystack:
            score = 1.0
        else:
            score = SequenceMatcher(
                None, q_norm, normalize_name(col.get("name") or "")
            ).ratio()
            if score < 0.45:
                continue
        results.append((score, col))
    results.sort(key=lambda pair: (-pair[0], pair[1].get("name") or ""))
    return [_serialize_candidate(c, s) for s, c in results[:limit]]


def _save_approved(path: Path, approved: Dict[str, List[str]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["cedar_url", "college_slug"])
        for url, slugs in sorted(approved.items()):
            for slug in dict.fromkeys(slugs):
                if url and slug:
                    writer.writerow([url, slug])
                    total += 1
    return total


HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>CeDaR Match Reviewer</title>
  <style>
    :root { --bg: #f6f7f9; --card: #ffffff; --border: #d8dee6; --primary: #1565c0; --text: #1c2430; --muted: #5a6675; --ok: #1b5e20; --warn: #9a3412; }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); line-height: 1.45; }
    header { position: sticky; top: 0; z-index: 10; background: var(--card); border-bottom: 1px solid var(--border); padding: 14px 24px; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; }
    header h1 { margin: 0; font-size: 1.15rem; }
    .meta { color: var(--muted); font-size: 0.9rem; }
    .actions { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
    button { font: inherit; padding: 7px 14px; border-radius: 6px; border: 1px solid var(--border); background: #fff; color: var(--text); cursor: pointer; }
    button.primary { background: var(--primary); color: #fff; border-color: var(--primary); font-weight: 600; }
    button.small { padding: 4px 10px; font-size: 0.85rem; }
    button.selected { background: #e8f5e9; border-color: var(--ok); color: var(--ok); font-weight: 600; }
    main { max-width: 1040px; margin: 20px auto 60px; padding: 0 20px; display: flex; flex-direction: column; gap: 18px; }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 18px 20px; }
    .card.approved { border-left: 5px solid var(--ok); }
    .card-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }
    .badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.78rem; font-weight: 600; text-transform: uppercase; }
    .badge.unmatched { background: #ffebee; color: #b71c1c; }
    .badge.needs_review { background: #fff3e0; color: var(--warn); }
    .badge.matched { background: #e8f5e9; color: var(--ok); }
    .badge.closed { background: #fce4ec; color: #880e4f; }
    .note-box { margin: 8px 0 12px; padding: 9px 12px; border-radius: 6px; font-size: 0.9rem; border-left: 4px solid var(--primary); background: #eef5ff; }
    .note-box.closed { border-left-color: #b71c1c; background: #fff1f2; color: #7f1d1d; }
    .note-box.renamed { border-left-color: var(--ok); background: #f0fdf4; color: #14532d; }
    .note-box.branch, .note-box.department { border-left-color: #1565c0; background: #eff6ff; color: #1e3a8a; }
    .card.is-closed { opacity: 0.78; }
    .school-title { margin: 0 0 4px; font-size: 1.1rem; }
    .details { font-size: 0.9rem; color: var(--muted); }
    .details a { color: var(--primary); }
    .candidates { list-style: none; padding: 0; margin: 10px 0; display: flex; flex-direction: column; gap: 6px; }
    .cand { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px; background: #fafbfc; }
    .cand-info { font-size: 0.9rem; }
    .cand-slug { font-family: ui-monospace, monospace; font-size: 0.8rem; color: var(--muted); }
    .search-row { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px; padding-top: 12px; border-top: 1px dashed var(--border); }
    .search-row input { font: inherit; padding: 7px 10px; border: 1px solid var(--border); border-radius: 6px; }
    .search-row input[type="text"] { flex: 1; min-width: 220px; }
    .search-row input.state { width: 80px; text-transform: uppercase; }
    details.create-box { margin-top: 12px; padding-top: 10px; border-top: 1px dashed var(--border); }
    details.create-box summary { cursor: pointer; font-size: 0.9rem; font-weight: 600; color: var(--primary); }
    .create-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 8px; margin-top: 10px; }
    .create-grid label { display: flex; flex-direction: column; gap: 4px; font-size: 0.82rem; color: var(--muted); }
    .create-grid input { font: inherit; padding: 6px 8px; border: 1px solid var(--border); border-radius: 6px; color: var(--text); }
    .status-bar { font-size: 0.9rem; color: var(--ok); font-weight: 600; }
    .filter-tabs { display: flex; gap: 8px; }
    .filter-tabs button.active { background: var(--text); color: #fff; border-color: var(--text); }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>CeDaR Match Reviewer</h1>
      <div class="meta" id="summary">Loading...</div>
    </div>
    <div class="actions">
      <div class="filter-tabs" role="group" aria-label="Filter list">
        <button type="button" id="tab-all" class="active" onclick="setTab('all')">All</button>
        <button type="button" id="tab-pending" onclick="setTab('pending')">Active Unresolved</button>
        <button type="button" id="tab-closed" onclick="setTab('closed')">Closed</button>
        <button type="button" id="tab-approved" onclick="setTab('approved')">Approved</button>
      </div>
      <button type="button" class="primary" onclick="saveAll()">Save approved-matches.csv</button>
      <span class="status-bar" id="save-status" role="status" aria-live="polite"></span>
    </div>
  </header>
  <main id="list"></main>

  <script>
    let items = [];
    let approved = {};
    let currentTab = 'all';

    async function init() {
      const res = await fetch('/api/items');
      const data = await res.json();
      items = data.items;
      approved = data.approved || {};
      render();
    }

    function setTab(tab) {
      currentTab = tab;
      document.querySelectorAll('.filter-tabs button').forEach(b => b.classList.remove('active'));
      document.getElementById('tab-' + tab).classList.add('active');
      render();
    }

    function toggleMatch(url, slug, checked) {
      const list = Array.isArray(approved[url]) ? [...approved[url]] : [];
      if (checked) {
        if (!list.includes(slug)) list.push(slug);
      } else {
        const idx = list.indexOf(slug);
        if (idx >= 0) list.splice(idx, 1);
      }
      if (list.length) {
        approved[url] = list;
      } else {
        delete approved[url];
      }
      render();
    }

    function clearMatches(url) {
      delete approved[url];
      render();
    }

    async function runSearch(idx) {
      const q = document.getElementById('q-' + idx).value;
      const st = document.getElementById('st-' + idx).value;
      const out = document.getElementById('search-results-' + idx);
      out.innerHTML = '<li class="meta">Searching...</li>';
      const res = await fetch('/api/search?q=' + encodeURIComponent(q) + '&state=' + encodeURIComponent(st));
      const matches = await res.json();
      const item = items[idx];
      if (!matches.length) {
        out.innerHTML = '<li class="meta">No colleges matched that search. Try a shorter name, city, or clear the state filter.</li>';
        return;
      }
      out.innerHTML = matches.map(c => renderCandidate(item.cedar_url, c)).join('');
    }

    function renderCandidate(cedarUrl, c) {
      const chosenList = Array.isArray(approved[cedarUrl]) ? approved[cedarUrl] : [];
      const isSelected = chosenList.includes(c.slug);
      const escUrl = cedarUrl.replace(/'/g, "\\'");
      const escSlug = c.slug.replace(/'/g, "\\'");
      return `<li class="cand" style="${isSelected ? 'background:#e8f5e9;border-color:var(--ok);' : ''}">
        <label style="display:flex;align-items:flex-start;gap:10px;cursor:pointer;flex:1;">
          <input type="checkbox" ${isSelected ? 'checked' : ''} onchange="toggleMatch('${escUrl}', '${escSlug}', this.checked)" style="margin-top:4px;width:16px;height:16px;" />
          <div class="cand-info">
            <strong>${escapeHtml(c.name)}</strong>
            ${c.address ? ` &middot; ${escapeHtml(c.address)}` : ` (${escapeHtml(c.city)}, ${escapeHtml(c.state)})`}
            ${c.inst_url ? ` &middot; <a href="${escapeHtml(c.inst_url)}" target="_blank" rel="noopener">${escapeHtml(c.inst_url)}</a>` : ''}
            <div class="cand-slug">${escapeHtml(c.slug)}${c.ipeds_unitid ? ` &middot; IPEDS ${escapeHtml(c.ipeds_unitid)}` : ''}</div>
          </div>
        </label>
      </li>`;
    }

    function escapeHtml(s) {
      return String(s || '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
    }

    async function createCollege(idx) {
      const item = items[idx];
      const name = document.getElementById('new-name-' + idx).value.trim();
      const city = document.getElementById('new-city-' + idx).value.trim();
      const state = document.getElementById('new-state-' + idx).value.trim().toUpperCase();
      const slug = document.getElementById('new-slug-' + idx).value.trim();
      const inst_url = document.getElementById('new-url-' + idx).value.trim();
      const parent_slug = document.getElementById('new-parent-' + idx).value.trim();
      const scope = document.getElementById('new-scope-' + idx).value;
      const msg = document.getElementById('create-msg-' + idx);
      if (!name || !city || !state || !slug) {
        msg.textContent = 'Name, city, state, and slug are required.';
        msg.style.color = '#b71c1c';
        return;
      }
      msg.textContent = 'Creating campus row...';
      msg.style.color = 'var(--muted)';
      const res = await fetch('/api/create-college', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          cedar_url: item.cedar_url,
          name,
          city,
          state,
          slug,
          inst_url,
          parent_slug,
          university_type: scope === 'department' ? 'Department / Graduate School' : '',
        })
      });
      const data = await res.json();
      if (!res.ok) {
        msg.textContent = data.error || 'Failed to create campus row.';
        msg.style.color = '#b71c1c';
        return;
      }
      item.candidates.unshift(data.candidate);
      const list = Array.isArray(approved[item.cedar_url]) ? [...approved[item.cedar_url]] : [];
      if (!list.includes(data.candidate.slug)) list.push(data.candidate.slug);
      approved[item.cedar_url] = list;
      document.getElementById('save-status').textContent =
        `Created ${data.candidate.slug} and saved approved-matches.csv`;
      render();
    }

    async function saveAll() {
      const status = document.getElementById('save-status');
      status.textContent = 'Saving...';
      const res = await fetch('/api/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ approved })
      });
      const data = await res.json();
      status.textContent = `Saved ${data.count} match rows (${data.schools} schools) to ${data.path}`;
    }

    function render() {
      const approvedCount = items.filter(i => (approved[i.cedar_url] || []).length > 0).length;
      const closedCount = items.filter(i => i.note_category === 'closed').length;
      document.getElementById('summary').textContent =
        `${items.length} schools to review (${approvedCount} approved, ${closedCount} permanently closed)`;

      const visible = items
        .map((item, idx) => ({ item, idx }))
        .filter(({ item }) => {
          const has = (approved[item.cedar_url] || []).length > 0;
          const isClosed = item.note_category === 'closed';
          if (currentTab === 'pending') return !has && !isClosed;
          if (currentTab === 'closed') return isClosed;
          if (currentTab === 'approved') return has;
          return true;
        });

      const list = document.getElementById('list');
      if (!visible.length) {
        list.innerHTML = '<p class="meta">Nothing in this view.</p>';
        return;
      }

      list.innerHTML = visible.map(({ item, idx }) => {
        const chosenList = Array.isArray(approved[item.cedar_url]) ? approved[item.cedar_url] : [];
        const hasChosen = chosenList.length > 0;
        const isClosed = item.note_category === 'closed';
        const escUrl = item.cedar_url.replace(/'/g, "\\'");
        return `<article class="card ${hasChosen ? 'approved' : ''} ${isClosed ? 'is-closed' : ''}">
          <div class="card-head">
            <div>
              <h2 class="school-title">${escapeHtml(item.cedar_name)}</h2>
              <div class="details">
                ${escapeHtml(item.cedar_address || ((item.cedar_city || '') + (item.cedar_city && item.cedar_state ? ', ' : '') + (item.cedar_state || '')))}
                &middot; <a href="${escapeHtml(item.cedar_url)}" target="_blank" rel="noopener">CeDaR page</a>
                ${item.cedar_website ? ` &middot; <a href="${escapeHtml(item.cedar_website)}" target="_blank" rel="noopener">${escapeHtml(item.cedar_website)}</a>` : ''}
                &middot; Auto score: ${item.match_score} (${escapeHtml(item.match_method)})
              </div>
            </div>
            <div>
              ${isClosed ? '<span class="badge closed" style="margin-right:6px;">Closed</span>' : ''}
              <span class="badge ${hasChosen ? 'matched' : item.status}">${hasChosen ? `Approved (${chosenList.length})` : item.status.replace('_', ' ')}</span>
            </div>
          </div>

          ${item.recommendation ? `<div class="note-box ${escapeHtml(item.note_category || '')}">
            <strong>Note:</strong> ${escapeHtml(item.recommendation)}
          </div>` : ''}

          ${hasChosen ? `<div class="details" style="margin-bottom:8px;color:var(--ok);">
            Matched to: ${chosenList.map(s => `<code>${escapeHtml(s)}</code>`).join(', ')}
            <button type="button" class="small" style="margin-left:8px" onclick="clearMatches('${escUrl}')">Clear all</button>
          </div>` : ''}

          <div>
            <strong style="font-size:0.88rem;">Possible matches in database:</strong>
            <ul class="candidates">
              ${item.candidates.length ? item.candidates.map(c => renderCandidate(item.cedar_url, c)).join('') : '<li class="meta">No close automatic candidates found. Use the search below.</li>'}
            </ul>
          </div>

          <div class="search-row">
            <label for="q-${idx}" class="meta" style="align-self:center;">Help match (name, former name, city, domain, or slug):</label>
            <input id="q-${idx}" type="text" placeholder="e.g., Florida Keys, College of the Florida Keys, fkcc.edu..." value="${escapeHtml(item.search_hint || item.cedar_name)}" onkeydown="if(event.key==='Enter'){event.preventDefault();runSearch(${idx});}" />
            <input id="st-${idx}" class="state" type="text" aria-label="State code" placeholder="State" value="${escapeHtml(item.cedar_state)}" onkeydown="if(event.key==='Enter'){event.preventDefault();runSearch(${idx});}" />
            <button type="button" onclick="runSearch(${idx})">Search Colleges</button>
          </div>
          <ul class="candidates" id="search-results-${idx}"></ul>

          <details class="create-box">
            <summary>+ Create new campus or department row in database</summary>
            <div class="create-grid">
              <label>Scope
                <select id="new-scope-${idx}" style="font:inherit;padding:6px 8px;border:1px solid var(--border);border-radius:6px;background:#fff;">
                  <option value="campus" ${item.note_category !== 'department' ? 'selected' : ''}>Branch / satellite campus</option>
                  <option value="department" ${item.note_category === 'department' ? 'selected' : ''}>Specific department / graduate school only</option>
                </select>
              </label>
              <label>Campus or Department Name<input id="new-name-${idx}" type="text" value="${escapeHtml(item.suggested_new_name || item.cedar_name)}" /></label>
              <label>City<input id="new-city-${idx}" type="text" value="${escapeHtml(item.cedar_city)}" /></label>
              <label>State (2-letter)<input id="new-state-${idx}" type="text" value="${escapeHtml(item.cedar_state)}" /></label>
              <label>Slug<input id="new-slug-${idx}" type="text" value="${escapeHtml(item.suggested_new_slug)}" /></label>
              <label>Website (optional)<input id="new-url-${idx}" type="text" value="${escapeHtml(item.cedar_website)}" /></label>
              <label>Parent University Slug (optional)<input id="new-parent-${idx}" type="text" placeholder="e.g., long-island-university-brookville-ny" value="${escapeHtml(item.candidates[0]?.slug || '')}" /></label>
            </div>
            <div style="margin-top:10px;display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
              <button type="button" class="primary small" onclick="createCollege(${idx})">Create Campus &amp; Select Match</button>
              <span id="create-msg-${idx}" class="meta" role="status"></span>
            </div>
          </details>
        </article>`;
      }).join('');
    }

    init();
  </script>
</body>
</html>
"""


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Launch a local web UI to review unmatched/uncertain CeDaR matches."
    )
    parser.add_argument("folder", type=Path, help="Folder of saved CeDaR HTML pages.")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output CSV path (default: <folder>/approved-matches.csv).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Local port to serve the UI on (default: 8765).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open a browser tab.",
    )
    args = parser.parse_args()

    if not args.folder.is_dir():
        parser.error(f"{args.folder} is not a folder")

    output_path = args.output or (args.folder / "approved-matches.csv")
    table = get_table_name("colleges")
    print(f"Reading saved CeDaR pages from {args.folder}...")
    cedar = read_pages(args.folder)
    print(f"Loading colleges from `{table}`...")
    supabase = get_supabase()
    colleges = load_colleges(supabase, table)
    print(f"Matching {len(cedar)} CeDaR records against {len(colleges)} colleges...")
    matches = match_colleges(cedar.values(), colleges)

    approved = read_approved_multi(output_path) if output_path.exists() else {}
    notes_path = args.folder / "match-notes.json"
    notes: Dict[str, Dict[str, str]] = (
        json.loads(notes_path.read_text(encoding="utf-8"))
        if notes_path.exists()
        else {}
    )

    review_items = []
    for m in matches:
        if m.status == "auto_accepted":
            continue
        c_rec = cedar.get(m.external_id)
        note = notes.get(m.external_id, {})
        query_name = note.get("search_hint") or (
            c_rec.name if c_rec else m.external_name
        )
        new_name = note.get("suggested_name") or (
            c_rec.name if c_rec else m.external_name
        )
        review_items.append(
            {
                "status": m.status,
                "match_score": round(m.match_score, 3),
                "match_method": m.match_method,
                "cedar_url": m.external_id,
                "cedar_name": c_rec.name if c_rec else m.external_name,
                "cedar_city": c_rec.city if c_rec else "",
                "cedar_state": c_rec.state if c_rec else "",
                "cedar_address": c_rec.address if c_rec else "",
                "cedar_website": c_rec.website if c_rec else "",
                "note_category": note.get("category", ""),
                "recommendation": note.get("recommendation", ""),
                "search_hint": note.get("search_hint", ""),
                "suggested_new_name": new_name,
                "suggested_new_slug": _slugify(
                    new_name,
                    c_rec.city if c_rec else "",
                    c_rec.state if c_rec else "",
                ),
                "candidates": _top_candidates(
                    cedar_name=query_name,
                    cedar_city=c_rec.city if c_rec else "",
                    cedar_state=c_rec.state if c_rec else "",
                    cedar_website=c_rec.website if c_rec else "",
                    colleges=colleges,
                    suggested_slug=m.college_slug or "",
                ),
            }
        )
    review_items.sort(
        key=lambda r: (
            r["note_category"] == "closed",
            r["status"] != "needs_review",
            r["cedar_name"],
        )
    )

    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, payload: Any, status: int = 200) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/":
                body = HTML_PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if parsed.path == "/api/items":
                self._send_json({"items": review_items, "approved": approved})
                return
            if parsed.path == "/api/search":
                from urllib.parse import parse_qs

                qs = parse_qs(parsed.query)
                q = qs.get("q", [""])[0]
                st = qs.get("state", [""])[0]
                self._send_json(_search_colleges(q, st, colleges))
                return
            self.send_error(404)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/api/save":
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                data = json.loads(raw.decode("utf-8"))
                incoming = data.get("approved") or {}
                approved.clear()
                for k, v in incoming.items():
                    if not isinstance(k, str) or not k:
                        continue
                    if isinstance(v, list):
                        clean = [s for s in v if isinstance(s, str) and s]
                        if clean:
                            approved[k] = list(dict.fromkeys(clean))
                    elif isinstance(v, str) and v:
                        approved[k] = [v]
                total_rows = _save_approved(output_path, approved)
                self._send_json(
                    {
                        "count": total_rows,
                        "schools": len(approved),
                        "path": str(output_path),
                    }
                )
                return
            if parsed.path == "/api/create-college":
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                data = json.loads(raw.decode("utf-8"))
                name = str(data.get("name") or "").strip()
                city = str(data.get("city") or "").strip()
                state = str(data.get("state") or "").strip().upper()
                slug = str(data.get("slug") or "").strip().lower()
                inst_url = str(data.get("inst_url") or "").strip()
                parent_slug = str(data.get("parent_slug") or "").strip().lower()
                university_type = str(data.get("university_type") or "").strip()
                cedar_url = str(data.get("cedar_url") or "").strip()
                if not (name and city and state and slug):
                    self._send_json(
                        {"error": "name, city, state, and slug are required"},
                        status=400,
                    )
                    return
                if any(c.get("slug") == slug for c in colleges):
                    self._send_json(
                        {"error": f"Slug '{slug}' already exists in `{table}`"},
                        status=409,
                    )
                    return
                row: Dict[str, Any] = {
                    "slug": slug,
                    "name": name,
                    "city": city,
                    "state": state,
                }
                if inst_url:
                    row["inst_url"] = inst_url
                if parent_slug:
                    row["parent_slug"] = parent_slug
                if university_type:
                    row["university_type"] = university_type
                try:
                    inserted = supabase.table(table).insert(row).execute()
                    created = (inserted.data or [row])[0]
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=500)
                    return
                colleges.append(created)
                if cedar_url:
                    existing_list = approved.setdefault(cedar_url, [])
                    if slug not in existing_list:
                        existing_list.append(slug)
                    _save_approved(output_path, approved)
                self._send_json({"candidate": _serialize_candidate(created, 1.0)})
                return
            self.send_error(404)

        def log_message(self, format: str, *args: Any) -> None:
            return

    url = f"http://127.0.0.1:{args.port}/"
    print(f"\nFound {len(review_items)} schools to review.")
    print(f"Open {url} in your browser (Press Ctrl+C to stop).")
    print(f"Approved matches will be saved to: {output_path}\n")
    if not args.no_browser:
        webbrowser.open(url)
    HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
