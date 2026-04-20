#!/usr/bin/env python3
"""
Live Betfair Cricket Dashboard — Production Ready (24/7)
Reads CSVs from betfair_live_scraper.py and displays real-time
interactive mirror charts and odds movement per match.

Usage:
    python live_dashboard.py
    python live_dashboard.py --data-dir data --port 8080
"""

import argparse
import csv
import hashlib
import logging
import os
import re
import signal
import sys
from datetime import datetime, timezone

from aiohttp import web

# ─────────────────────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("dashboard")


# ─────────────────────────────────────────────────────────────
# CSV Cache — avoids re-reading unchanged files every 5s
# ─────────────────────────────────────────────────────────────

class CSVCache:
    """
    Caches parsed CSV data per file. Only re-reads when file size
    or mtime changes. Thread-safe enough for single-process aiohttp.
    """
    def __init__(self):
        self._cache = {}  # filepath -> {mtime, size, data}

    def get(self, filepath: str) -> list[dict] | None:
        """Return parsed rows if cached and file hasn't changed, else None."""
        try:
            stat = os.stat(filepath)
        except OSError:
            return None

        entry = self._cache.get(filepath)
        if entry and entry["mtime"] == stat.st_mtime and entry["size"] == stat.st_size:
            return entry["data"]
        return None

    def put(self, filepath: str, data: list[dict]):
        """Cache parsed data with current file stat."""
        try:
            stat = os.stat(filepath)
            self._cache[filepath] = {
                "mtime": stat.st_mtime,
                "size": stat.st_size,
                "data": data,
            }
        except OSError:
            pass

    def evict_stale(self, active_files: set[str]):
        """Remove cache entries for files that no longer exist."""
        stale = [k for k in self._cache if k not in active_files]
        for k in stale:
            del self._cache[k]

    def stats(self) -> dict:
        return {"cached_files": len(self._cache)}


csv_cache = CSVCache()


# ─────────────────────────────────────────────────────────────
# Safe CSV Reader — handles partial lines from concurrent writes
# ─────────────────────────────────────────────────────────────

def read_csv_safe(filepath: str) -> list[dict]:
    """
    Read CSV file safely, handling:
    - Partial last line (scraper mid-write)
    - Encoding errors
    - Malformed rows
    """
    # Check cache first
    cached = csv_cache.get(filepath)
    if cached is not None:
        return cached

    rows = []
    try:
        # Retry on Windows file lock (scraper may briefly hold the file)
        content = None
        for attempt in range(3):
            try:
                with open(filepath, "r", encoding="utf-8", errors="replace") as f:
                    content = f.read()
                break
            except (PermissionError, OSError):
                if attempt < 2:
                    import time; time.sleep(0.1)
                else:
                    raise

        if content is None:
            return rows

        # Drop incomplete last line (if scraper is mid-write, last line
        # may not end with newline and could be truncated)
        if content and not content.endswith("\n"):
            last_newline = content.rfind("\n")
            if last_newline > 0:
                content = content[:last_newline + 1]

        reader = csv.DictReader(content.splitlines())
        for row in reader:
            try:
                rows.append(dict(row))
            except Exception:
                continue  # skip malformed rows

        csv_cache.put(filepath, rows)

    except Exception as e:
        log.warning("Error reading %s: %s", filepath, e)

    return rows


# ─────────────────────────────────────────────────────────────
# Path Security
# ─────────────────────────────────────────────────────────────

def safe_path(data_dir: str, league: str, match: str) -> str | None:
    """
    Construct file path and verify it stays within data_dir.
    Prevents directory traversal attacks.
    """
    # Reject obvious traversal attempts
    for part in (league, match):
        if ".." in part or "/" in part or "\\" in part or "\x00" in part:
            return None

    filepath = os.path.join(data_dir, league, match + ".csv")
    real_path = os.path.realpath(filepath)
    real_data = os.path.realpath(data_dir)

    if not real_path.startswith(real_data + os.sep):
        return None

    return filepath


# ─────────────────────────────────────────────────────────────
# API Handlers
# ─────────────────────────────────────────────────────────────

async def handle_index(request):
    """Serve the main dashboard HTML."""
    return web.Response(text=DASHBOARD_HTML, content_type="text/html")


async def handle_leagues(request):
    """Scan data directory and return leagues + matches."""
    data_dir = request.app["data_dir"]
    result = {}

    if not os.path.isdir(data_dir):
        return web.json_response(result)

    try:
        active_files = set()
        for league in sorted(os.listdir(data_dir)):
            league_path = os.path.join(data_dir, league)
            if not os.path.isdir(league_path):
                continue
            matches = []
            for f in sorted(os.listdir(league_path)):
                if f.endswith(".csv"):
                    match_name = f[:-4]
                    matches.append(match_name)
                    active_files.add(os.path.join(league_path, f))
            if matches:
                result[league] = matches

        # Clean up cache for deleted files
        csv_cache.evict_stale(active_files)

    except OSError as e:
        log.warning("Error scanning data dir: %s", e)

    return web.json_response(result)


async def handle_match_data(request):
    """Read CSV for a specific match and return chart-ready JSON."""
    data_dir = request.app["data_dir"]
    league = request.query.get("league", "")
    match = request.query.get("match", "")

    if not league or not match:
        return web.json_response({"error": "league and match params required"}, status=400)

    filepath = safe_path(data_dir, league, match)
    if filepath is None:
        return web.json_response({"error": "Invalid path"}, status=400)

    if not os.path.isfile(filepath):
        return web.json_response({"error": "CSV not found"}, status=404)

    rows = read_csv_safe(filepath)
    if not rows:
        return web.json_response({
            "team_a_name": "", "team_b_name": "",
            "total_rows": 0, "timestamps": [],
            "team_a_prices": [], "team_b_prices": [],
            "mirror": {"x": [], "y": []},
            "latest_score": {},
        })

    # Extract real team names from event_name (e.g. "Lucknow Super Giants v Delhi Capitals")
    # and filter to only match-winner market rows (exclude player markets)
    event_name = ""
    team_a_name = ""
    team_b_name = ""
    for row in rows:
        en = row.get("event_name", "")
        if en:
            event_name = en
            break

    if event_name and " v " in event_name:
        parts = event_name.split(" v ", 1)
        team_a_name = parts[0].strip()
        team_b_name = parts[1].strip()
        # Filter rows to only match-winner market (where team names are actual teams)
        rows = [r for r in rows if r.get("team_a_name") == team_a_name
                and r.get("team_b_name") == team_b_name]
    else:
        # Fallback: use first row's names
        if rows:
            team_a_name = rows[0].get("team_a_name", "Team A")
            team_b_name = rows[0].get("team_b_name", "Team B")

    # Process filtered rows into chart data
    timestamps = []
    team_a_prices = []
    team_b_prices = []
    mirror_x = []
    mirror_y = []
    latest_score = {}

    for row in rows:
        ts = row.get("timestamp", "")
        timestamps.append(ts)

        a_price = _safe_float(row.get("team_a_back_price", ""))
        b_price = _safe_float(row.get("team_b_back_price", ""))
        team_a_prices.append(a_price)
        team_b_prices.append(b_price)

        # Mirror chart
        home_score = row.get("home_score", "")
        away_score = row.get("away_score", "")
        over_num = _safe_float(row.get("over_number", ""))
        ball_num = _safe_float(row.get("ball_number", ""))

        x_val = _get_x_over(home_score, away_score, over_num, ball_num)
        y_val = _mirror_transform(a_price, b_price)

        if x_val is not None and y_val is not None:
            mirror_x.append(x_val)
            mirror_y.append(y_val)

        # Track latest score
        if home_score or away_score:
            latest_score = {
                "home_score": home_score,
                "away_score": away_score,
                "batting_team": row.get("batting_team", ""),
                "over_number": row.get("over_number", ""),
                "ball_number": row.get("ball_number", ""),
                "bowler": row.get("bowler", ""),
                "batsman": row.get("batsman", ""),
                "market_status": row.get("market_status", ""),
                "total_matched": row.get("total_matched", ""),
                "inplay": row.get("inplay", ""),
            }

    mirror_binned = _bin_mirror_data(mirror_x, mirror_y)

    return web.json_response({
        "team_a_name": team_a_name,
        "team_b_name": team_b_name,
        "event_name": event_name,
        "total_rows": len(rows),
        "timestamps": timestamps,
        "team_a_prices": team_a_prices,
        "team_b_prices": team_b_prices,
        "mirror": mirror_binned,
        "latest_score": latest_score,
    })


async def handle_health(request):
    """Health check endpoint for monitoring."""
    return web.json_response({
        "status": "ok",
        "uptime_seconds": (datetime.now(timezone.utc) - request.app["start_time"]).total_seconds(),
        "cache": csv_cache.stats(),
    })


# ─────────────────────────────────────────────────────────────
# Data Helpers
# ─────────────────────────────────────────────────────────────

def _safe_float(val):
    try:
        return float(val) if val else None
    except (ValueError, TypeError):
        return None


def _parse_over(score_str):
    """Extract overs from score string like '135/3 (13.2)' → 13.2"""
    if not score_str:
        return None
    m = re.search(r'\((\d+\.?\d*)\)', str(score_str))
    return float(m.group(1)) if m else None


def _get_x_over(home_score, away_score, over_number, ball_number):
    """
    Map overs to 0–40 timeline using over_number + ball_number.
    First innings (only one score exists) → 0–20.
    Second innings (both scores exist) → 20–40.
    Works regardless of which team is home/away.
    """
    if over_number is None:
        return None

    # Compute current over as decimal (e.g. over 13, ball 2 → 13.2)
    current_over = over_number
    if ball_number is not None:
        current_over = over_number + ball_number * 0.1

    # Detect innings: if both home & away scores have data → 2nd innings
    has_home = bool(home_score and home_score.strip())
    has_away = bool(away_score and away_score.strip())

    if has_home and has_away:
        # Second innings → shift to 20–40 range
        return 20 + current_over
    elif has_home or has_away:
        # First innings → 0–20 range
        return current_over

    return None


def _mirror_transform(a_price, b_price):
    """
    Transform back prices into mirrored Y value.
    Price 2.0 = center, 1.0 = both extremes.
    Team A in range → maps to 4-price (above center)
    Team B in range → uses price directly (below center)
    """
    a_ok = a_price is not None and 1.01 <= a_price <= 2.0
    b_ok = b_price is not None and 1.01 <= b_price <= 2.0

    if a_ok and not b_ok:
        return 4 - a_price
    elif b_ok and not a_ok:
        return b_price
    elif a_ok and b_ok:
        return (4 - a_price) if abs(a_price - 2) >= abs(b_price - 2) else b_price
    return None


def _bin_mirror_data(x_data, y_data):
    """Bin by 0.1 over increments and average for a smoother line."""
    if not x_data:
        return {"x": [], "y": []}

    bins = {}
    for x, y in zip(x_data, y_data):
        b = round(x * 10) / 10
        if b not in bins:
            bins[b] = []
        bins[b].append(y)

    sorted_bins = sorted(bins.keys())
    return {
        "x": sorted_bins,
        "y": [sum(bins[b]) / len(bins[b]) for b in sorted_bins],
    }


# ─────────────────────────────────────────────────────────────
# Dashboard HTML (embedded)
# ─────────────────────────────────────────────────────────────

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Betfair Live Cricket Dashboard</title>
<script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap" rel="stylesheet">
<style>
  :root {
    --bg-primary: #0a0e1a;
    --bg-card: #111827;
    --bg-card-hover: #1a2235;
    --border: #1e293b;
    --text-primary: #f1f5f9;
    --text-secondary: #94a3b8;
    --text-muted: #64748b;
    --accent-blue: #3b82f6;
    --accent-cyan: #06b6d4;
    --accent-green: #10b981;
    --accent-amber: #f59e0b;
    --accent-red: #ef4444;
    --accent-purple: #8b5cf6;
    --gradient-1: linear-gradient(135deg, #3b82f6, #06b6d4);
    --gradient-2: linear-gradient(135deg, #8b5cf6, #ec4899);
  }
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    font-family: 'Inter', -apple-system, sans-serif;
    background: var(--bg-primary);
    color: var(--text-primary);
    min-height: 100vh;
  }
  .header {
    background: linear-gradient(180deg, rgba(59,130,246,0.08) 0%, transparent 100%);
    border-bottom: 1px solid var(--border);
    padding: 1.25rem 2rem;
    display: flex;
    align-items: center;
    justify-content: space-between;
    backdrop-filter: blur(20px);
    position: sticky;
    top: 0;
    z-index: 100;
  }
  .header-left { display: flex; align-items: center; gap: 1rem; }
  .logo {
    width: 36px; height: 36px;
    background: var(--gradient-1);
    border-radius: 10px;
    display: flex; align-items: center; justify-content: center;
    font-weight: 700; font-size: 16px; color: white;
  }
  .header h1 {
    font-size: 1.25rem;
    font-weight: 600;
    background: var(--gradient-1);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
  }
  .header-right { display: flex; align-items: center; gap: 1rem; }
  .status-badge {
    display: flex; align-items: center; gap: 6px;
    padding: 6px 14px;
    border-radius: 20px;
    font-size: 0.8rem; font-weight: 500;
    background: rgba(16,185,129,0.1);
    color: var(--accent-green);
    border: 1px solid rgba(16,185,129,0.2);
  }
  .status-dot {
    width: 8px; height: 8px;
    border-radius: 50%;
    background: var(--accent-green);
    animation: pulse 2s infinite;
  }
  @keyframes pulse {
    0%, 100% { opacity: 1; }
    50% { opacity: 0.4; }
  }
  .controls {
    padding: 1.25rem 2rem;
    display: flex; gap: 1rem; flex-wrap: wrap; align-items: center;
  }
  .select-wrap {
    position: relative;
  }
  .select-wrap label {
    display: block;
    font-size: 0.7rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--text-muted);
    margin-bottom: 4px;
  }
  select {
    appearance: none;
    background: var(--bg-card);
    color: var(--text-primary);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 40px 10px 14px;
    font-family: inherit;
    font-size: 0.9rem;
    cursor: pointer;
    min-width: 220px;
    transition: border-color 0.2s;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' fill='%2394a3b8' viewBox='0 0 16 16'%3E%3Cpath d='M8 11L3 6h10z'/%3E%3C/svg%3E");
    background-repeat: no-repeat;
    background-position: right 14px center;
  }
  select:hover { border-color: var(--accent-blue); }
  select:focus { outline: none; border-color: var(--accent-blue); box-shadow: 0 0 0 3px rgba(59,130,246,0.15); }
  .refresh-info {
    margin-left: auto;
    display: flex; align-items: center; gap: 0.5rem;
    font-size: 0.8rem; color: var(--text-muted);
  }
  .err-count {
    font-size: 0.75rem; color: var(--accent-red);
    margin-left: 8px;
  }
  .content { padding: 0 2rem 2rem; }
  .score-bar {
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 1.25rem 1.75rem;
    margin-bottom: 1.5rem;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
    flex-wrap: wrap;
  }
  .team-score {
    display: flex; flex-direction: column; gap: 2px;
    min-width: 180px;
  }
  .team-name {
    font-size: 0.8rem; font-weight: 600;
    text-transform: uppercase; letter-spacing: 0.04em;
    color: var(--text-muted);
  }
  .team-runs {
    font-size: 1.8rem; font-weight: 700;
    font-variant-numeric: tabular-nums;
  }
  .team-a .team-runs { color: var(--accent-cyan); }
  .team-b .team-runs { color: var(--accent-amber); }
  .batting-indicator {
    font-size: 0.7rem; font-weight: 500;
    color: var(--accent-green);
    display: flex; align-items: center; gap: 4px;
  }
  .batting-indicator::before {
    content: '';
    width: 6px; height: 6px;
    border-radius: 50%;
    background: var(--accent-green);
    display: inline-block;
  }
  .vs-badge {
    font-size: 0.9rem; font-weight: 600;
    color: var(--text-muted);
    padding: 8px 16px;
    border-radius: 10px;
    background: rgba(255,255,255,0.03);
    border: 1px solid var(--border);
  }
  .match-meta {
    display: flex; gap: 1.5rem; flex-wrap: wrap;
  }
  .meta-item {
    display: flex; flex-direction: column; gap: 1px;
    font-size: 0.75rem;
  }
  .meta-label { color: var(--text-muted); font-weight: 500; }
  .meta-value { color: var(--text-secondary); font-weight: 600; }
  .charts-grid {
    display: grid;
    grid-template-columns: 1fr;
    gap: 1.5rem;
  }
  .chart-card {
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 16px;
    overflow: hidden;
  }
  .chart-header {
    padding: 1rem 1.5rem;
    border-bottom: 1px solid var(--border);
    display: flex; justify-content: space-between; align-items: center;
  }
  .chart-title {
    font-size: 0.95rem; font-weight: 600;
  }
  .chart-subtitle {
    font-size: 0.75rem; color: var(--text-muted);
  }
  .chart-body { padding: 0.5rem; }
  .empty-state {
    text-align: center;
    padding: 4rem 2rem;
    color: var(--text-muted);
  }
  .empty-state .icon { font-size: 3rem; margin-bottom: 1rem; }
  .empty-state h3 { font-size: 1.1rem; color: var(--text-secondary); margin-bottom: 0.5rem; }
  .empty-state p { font-size: 0.85rem; max-width: 400px; margin: 0 auto; }
  .row-count {
    font-size: 0.75rem;
    color: var(--text-muted);
    padding: 4px 10px;
    border-radius: 8px;
    background: rgba(255,255,255,0.03);
  }
  @media (max-width: 768px) {
    .header, .controls, .content { padding-left: 1rem; padding-right: 1rem; }
    select { min-width: 160px; }
    .score-bar { flex-direction: column; text-align: center; }
    .team-runs { font-size: 1.4rem; }
  }
</style>
</head>
<body>

<div class="header">
  <div class="header-left">
    <div class="logo">B</div>
    <h1>Betfair Live Cricket Dashboard</h1>
  </div>
  <div class="header-right">
    <div class="status-badge" id="statusBadge">
      <span class="status-dot"></span>
      <span id="statusText">Connecting...</span>
    </div>
  </div>
</div>

<div class="controls">
  <div class="select-wrap">
    <label>League / Tournament</label>
    <select id="leagueSelect" onchange="onLeagueChange()">
      <option value="">— Select League —</option>
    </select>
  </div>
  <div class="select-wrap">
    <label>Match</label>
    <select id="matchSelect" onchange="onMatchChange()">
      <option value="">— Select Match —</option>
    </select>
  </div>
  <div class="refresh-info">
    <span id="refreshLabel">Auto-refresh: every <span id="refreshInterval">5</span>s</span>
    <span id="lastUpdate" style="margin-left: 8px;"></span>
    <span class="err-count" id="errCount" style="display:none;"></span>
  </div>
</div>

<div class="content">
  <!-- Score bar (hidden until data loads) -->
  <div class="score-bar" id="scoreBar" style="display:none;">
    <div class="team-score team-a">
      <span class="team-name" id="teamALabel">Team A</span>
      <span class="team-runs" id="teamAScore">—</span>
      <span class="batting-indicator" id="battingA" style="display:none;">batting</span>
    </div>
    <div class="vs-badge">VS</div>
    <div class="team-score team-b">
      <span class="team-name" id="teamBLabel">Team B</span>
      <span class="team-runs" id="teamBScore">—</span>
      <span class="batting-indicator" id="battingB" style="display:none;">batting</span>
    </div>

  </div>

  <!-- Charts -->
  <div class="charts-grid">
    <div class="chart-card">
      <div class="chart-header">
        <div>
          <div class="chart-title">Mirror Price Chart</div>
          <div class="chart-subtitle">Back price movement — 2.0 = even, 1.0 = dominant at both extremes</div>
        </div>
        <span class="row-count" id="rowCount"></span>
      </div>
      <div class="chart-body">
        <div id="mirrorChart" style="width:100%;height:420px;"></div>
      </div>
    </div>

  </div>

  <!-- Empty state -->
  <div class="empty-state" id="emptyState">
    <div class="icon">🏏</div>
    <h3>Select a match to view live odds</h3>
    <p>Choose a league and match from the dropdowns above. Charts will auto-refresh as new data arrives from the scraper.</p>
  </div>
</div>

<script>
const PLOT_LAYOUT_DARK = {
  paper_bgcolor: '#111827',
  plot_bgcolor: '#111827',
  font: { family: 'Inter, sans-serif', color: '#94a3b8', size: 12 },
  margin: { l: 60, r: 30, t: 20, b: 50 },
  xaxis: {
    gridcolor: '#1e293b', gridwidth: 1,
    zerolinecolor: '#1e293b',
    tickfont: { size: 11 },
  },
  yaxis: {
    gridcolor: '#1e293b', gridwidth: 1,
    zerolinecolor: '#1e293b',
    tickfont: { size: 11 },
  },
  legend: {
    bgcolor: 'rgba(0,0,0,0)',
    font: { size: 11 },
    x: 0, y: 1.12, orientation: 'h',
  },
  hovermode: 'x unified',
};

const PLOTLY_CONFIG = {
  responsive: true,
  displayModeBar: true,
  modeBarButtonsToRemove: ['lasso2d', 'select2d'],
  displaylogo: false,
};

let leaguesData = {};
let refreshTimer = null;
let leagueRefreshTimer = null;
let currentLeague = '';
let currentMatch = '';
let consecutiveErrors = 0;
const MAX_RETRY_INTERVAL = 30;  // max 30s between retries on errors

// ─── Init ───
async function init() {
  await refreshLeagues();
  startLeagueRefresh();
}

async function refreshLeagues() {
  try {
    const res = await fetch('/api/leagues');
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const newData = await res.json();

    // Only update dropdown if data actually changed
    const newKeys = JSON.stringify(newData);
    const oldKeys = JSON.stringify(leaguesData);
    if (newKeys !== oldKeys) {
      leaguesData = newData;
      populateLeagues();
      // Also refresh match dropdown if current league has new matches
      if (currentLeague && leaguesData[currentLeague]) {
        const matchSel = document.getElementById('matchSelect');
        const prevMatch = matchSel.value;
        matchSel.innerHTML = '<option value="">— Select Match —</option>';
        for (const match of leaguesData[currentLeague]) {
          const opt = document.createElement('option');
          opt.value = match;
          opt.textContent = formatName(match);
          matchSel.appendChild(opt);
        }
        // Restore previous selection if still valid
        if (prevMatch) matchSel.value = prevMatch;
      }
    }

    setStatus(currentMatch ? 'Live' : 'Ready', true);
    consecutiveErrors = 0;
  } catch (e) {
    consecutiveErrors++;
    setStatus('Connection error', false);
  }
}

function startLeagueRefresh() {
  // Refresh league list every 30s to pick up new matches
  leagueRefreshTimer = setInterval(refreshLeagues, 30000);
}

function setStatus(text, ok) {
  document.getElementById('statusText').textContent = text;
  const badge = document.getElementById('statusBadge');
  const errEl = document.getElementById('errCount');
  if (ok) {
    badge.style.background = 'rgba(16,185,129,0.1)';
    badge.style.color = '#10b981';
    badge.style.borderColor = 'rgba(16,185,129,0.2)';
    errEl.style.display = 'none';
  } else {
    badge.style.background = 'rgba(239,68,68,0.1)';
    badge.style.color = '#ef4444';
    badge.style.borderColor = 'rgba(239,68,68,0.2)';
    if (consecutiveErrors > 1) {
      errEl.style.display = 'inline';
      errEl.textContent = `(${consecutiveErrors} consecutive errors)`;
    }
  }
}

function populateLeagues() {
  const sel = document.getElementById('leagueSelect');
  const prevVal = sel.value;
  sel.innerHTML = '<option value="">— Select League —</option>';
  for (const league of Object.keys(leaguesData).sort()) {
    const opt = document.createElement('option');
    opt.value = league;
    opt.textContent = formatName(league);
    sel.appendChild(opt);
  }
  // Restore previous selection if still valid
  if (prevVal && leaguesData[prevVal]) {
    sel.value = prevVal;
  }
}

function onLeagueChange() {
  currentLeague = document.getElementById('leagueSelect').value;
  const matchSel = document.getElementById('matchSelect');
  matchSel.innerHTML = '<option value="">— Select Match —</option>';
  if (currentLeague && leaguesData[currentLeague]) {
    for (const match of leaguesData[currentLeague]) {
      const opt = document.createElement('option');
      opt.value = match;
      opt.textContent = formatName(match);
      matchSel.appendChild(opt);
    }
  }
  currentMatch = '';
  stopAutoRefresh();
  clearCharts();
}

function onMatchChange() {
  currentMatch = document.getElementById('matchSelect').value;
  if (currentMatch) {
    loadMatchData();
    startAutoRefresh();
  } else {
    stopAutoRefresh();
    clearCharts();
  }
}

function formatName(slug) {
  return slug.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
}

// ─── Data Loading ───
async function loadMatchData() {
  if (!currentLeague || !currentMatch) return;

  try {
    const url = `/api/match?league=${encodeURIComponent(currentLeague)}&match=${encodeURIComponent(currentMatch)}`;
    const res = await fetch(url);
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const data = await res.json();
    if (data.error) {
      setStatus('Error: ' + data.error, false);
      consecutiveErrors++;
      return;
    }
    renderDashboard(data);
    setStatus('Live', true);
    consecutiveErrors = 0;
    document.getElementById('lastUpdate').textContent =
      'Updated: ' + new Date().toLocaleTimeString();
  } catch (e) {
    consecutiveErrors++;
    setStatus('Fetch error', false);
    // Don't kill the auto-refresh — it will retry next cycle
  }
}

function startAutoRefresh() {
  stopAutoRefresh();
  const interval = 5;
  document.getElementById('refreshInterval').textContent = interval;
  refreshTimer = setInterval(loadMatchData, interval * 1000);
}

function stopAutoRefresh() {
  if (refreshTimer) {
    clearInterval(refreshTimer);
    refreshTimer = null;
  }
}

// ─── Rendering ───
function renderDashboard(data) {
  document.getElementById('emptyState').style.display = 'none';
  document.getElementById('scoreBar').style.display = 'flex';
  document.getElementById('rowCount').textContent = data.total_rows + ' data points';

  const sc = data.latest_score || {};
  document.getElementById('teamALabel').textContent = data.team_a_name || 'Team A';
  document.getElementById('teamBLabel').textContent = data.team_b_name || 'Team B';
  document.getElementById('teamAScore').textContent = sc.home_score || '—';
  document.getElementById('teamBScore').textContent = sc.away_score || '—';

  const battA = document.getElementById('battingA');
  const battB = document.getElementById('battingB');
  battA.style.display = 'none';
  battB.style.display = 'none';
  if (sc.batting_team === data.team_a_name) battA.style.display = 'flex';
  else if (sc.batting_team === data.team_b_name) battB.style.display = 'flex';



  renderMirrorChart(data);

}

function renderMirrorChart(data) {
  const m = data.mirror;
  if (!m || !m.x || !m.x.length) {
    Plotly.purge('mirrorChart');
    return;
  }

  const trace = {
    x: m.x, y: m.y,
    type: 'scatter', mode: 'lines',
    line: { color: '#3b82f6', width: 2.5, shape: 'spline' },
    name: 'Price Movement',
    hovertemplate: 'Over: %{x:.1f}<br>Price: %{customdata:.2f}<extra></extra>',
    customdata: m.y.map(v => v <= 2 ? v : 4 - v),
  };

  const refLine = {
    x: [0, 40], y: [2, 2],
    type: 'scatter', mode: 'lines',
    line: { color: '#64748b', width: 1, dash: 'dash' },
    name: 'Even (2.0)',
    hoverinfo: 'skip',
  };

  const maxOver = Math.max(20, Math.ceil(Math.max(...m.x) / 5) * 5);

  const yTicks = [1.0, 1.2, 1.4, 1.6, 1.8, 2.0, 2.2, 2.4, 2.6, 2.8, 3.0];
  const yLabels = ['1.0', '1.2', '1.4', '1.6', '1.8', '2.0', '1.8', '1.6', '1.4', '1.2', '1.0'];

  const layout = {
    ...PLOT_LAYOUT_DARK,
    xaxis: {
      ...PLOT_LAYOUT_DARK.xaxis,
      title: { text: 'Overs Timeline', font: { size: 12, color: '#64748b' } },
      range: [0, maxOver],
      dtick: 5,
    },
    yaxis: {
      ...PLOT_LAYOUT_DARK.yaxis,
      title: { text: 'Back Price (mirrored)', font: { size: 12, color: '#64748b' } },
      range: [0.95, 3.05],
      tickvals: yTicks,
      ticktext: yLabels,
    },
    annotations: [
      {
        x: 0.01, y: 0.98, xref: 'paper', yref: 'paper',
        text: `↑ ${data.team_a_name} favourite`,
        showarrow: false, font: { size: 10, color: '#06b6d4' },
        xanchor: 'left', yanchor: 'top',
      },
      {
        x: 0.01, y: 0.02, xref: 'paper', yref: 'paper',
        text: `↓ ${data.team_b_name} favourite`,
        showarrow: false, font: { size: 10, color: '#f59e0b' },
        xanchor: 'left', yanchor: 'bottom',
      },
    ],
    shapes: maxOver > 20 ? [{
      type: 'line', x0: 20, x1: 20, y0: 0.95, y1: 3.05,
      line: { color: '#334155', width: 1.5, dash: 'dot' },
    }] : [],
  };

  Plotly.react('mirrorChart', [trace, refLine], layout, PLOTLY_CONFIG);
}



function clearCharts() {
  document.getElementById('emptyState').style.display = 'block';
  document.getElementById('scoreBar').style.display = 'none';
  document.getElementById('rowCount').textContent = '';
  Plotly.purge('mirrorChart');
}

// ─── Boot ───
init();
</script>
</body>
</html>"""


# ─────────────────────────────────────────────────────────────
# Server Setup
# ─────────────────────────────────────────────────────────────

async def on_startup(app):
    app["start_time"] = datetime.now(timezone.utc)
    log.info("Dashboard started — data_dir=%s", app["data_dir"])


async def on_shutdown(app):
    log.info("Dashboard shutting down gracefully")


def create_app(data_dir: str) -> web.Application:
    app = web.Application()
    app["data_dir"] = data_dir
    app.on_startup.append(on_startup)
    app.on_shutdown.append(on_shutdown)
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/leagues", handle_leagues)
    app.router.add_get("/api/match", handle_match_data)
    app.router.add_get("/api/health", handle_health)
    return app


def main():
    parser = argparse.ArgumentParser(
        description="Live Betfair Cricket Dashboard — serves a real-time odds dashboard"
    )
    parser.add_argument(
        "--data-dir", type=str, default="data",
        help="Directory containing league/match CSVs (default: data/)",
    )
    parser.add_argument(
        "--port", type=int, default=8080,
        help="Port to serve the dashboard on (default: 8080)",
    )
    args = parser.parse_args()

    print(f"🏏 Betfair Live Cricket Dashboard")
    print(f"   Data directory: {args.data_dir}/")
    print(f"   Open http://localhost:{args.port} in your browser")
    print(f"   Health check: http://localhost:{args.port}/api/health")
    print()

    app = create_app(args.data_dir)
    web.run_app(app, host="0.0.0.0", port=args.port, print=None)


if __name__ == "__main__":
    main()
