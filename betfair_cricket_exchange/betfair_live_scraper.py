#!/usr/bin/env python3
"""
Betfair Live Cricket Scraper — Continuous Polling
Polls Betfair APIs every ~5s, fetches odds + live scores,
saves per-league CSVs in data/. Only writes when data changes.
"""

import argparse
import asyncio
import csv
import hashlib
import os
import re
import signal
import sys
from collections import defaultdict
from datetime import datetime, timezone

import aiohttp


# --- Constants (same as betfair_api_scraper.py) ---

API_KEY = "nzIFcwyWhrlwYMrh"
CURRENCY = "GBP"
LOCALE = "en_GB"
REGION = "UK"

FACET_URL = "https://scan-inbf.betfair.com/www/sports/navigation/facet/v1/search"
ERO_BYMARKET_URL = "https://ero.betfair.com/www/sports/exchange/readonly/v1/bymarket"
IPS_SCORES_URL = "https://ips.betfair.com/inplayservice/v1/scores"

COMMON_HEADERS = {
    "Accept": "application/json",
    "Origin": "https://www.betfair.com",
    "Referer": "https://www.betfair.com/",
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:148.0) Gecko/20100101 Firefox/148.0",
}

CSV_COLUMNS = [
    "timestamp", "event_id", "event_name", "competition", "country", "inplay",
    "market_id", "market_status", "total_matched", "total_available",
    "team_a_name", "team_b_name",
    "team_a_back_price", "team_a_back_size", "team_a_lay_price", "team_a_lay_size",
    "team_a_last_price_traded", "team_a_status",
    "team_b_back_price", "team_b_back_size", "team_b_lay_price", "team_b_lay_size",
    "team_b_last_price_traded", "team_b_status",
    "home_score", "away_score",
    "batting_team", "over_number", "ball_number", "bowler", "batsman", "match_type",
]


# --- API Functions ---

async def discover_live_cricket_events(session: aiohttp.ClientSession) -> dict:
    payload = {
        "filter": {
            "eventTypeIds": [4],
            "marketBettingTypes": ["ODDS"],
            "productTypes": ["EXCHANGE"],
            "contentGroup": {"language": "en", "regionCode": REGION},
            "selectBy": "FIRST_TO_START",
            "turnInPlayEnabled": True,
            "maxResults": 50,
            "attachments": ["EVENT", "MARKET", "COMPETITION"],
        },
        "currencyCode": CURRENCY,
        "locale": LOCALE,
    }
    url = f"{FACET_URL}?_ak={API_KEY}&alt=json"
    async with session.post(url, json=payload, headers=COMMON_HEADERS) as resp:
        return await resp.json()


async def fetch_market_odds(session: aiohttp.ClientSession, market_ids: list[str]) -> dict:
    params = {
        "_ak": API_KEY,
        "alt": "json",
        "currencyCode": CURRENCY,
        "locale": LOCALE,
        "marketIds": ",".join(market_ids),
        "rollupLimit": 10,
        "rollupModel": "STAKE",
        "types": ",".join([
            "MARKET_STATE", "MARKET_DESCRIPTION", "EVENT",
            "RUNNER_DESCRIPTION", "RUNNER_STATE", "RUNNER_EXCHANGE_PRICES_BEST",
        ]),
    }
    async with session.get(ERO_BYMARKET_URL, params=params, headers=COMMON_HEADERS) as resp:
        return await resp.json()


async def fetch_scores(session: aiohttp.ClientSession, event_ids: list[str]) -> list:
    params = {
        "_ak": API_KEY,
        "alt": "json",
        "eventIds": ",".join(event_ids),
        "locale": LOCALE,
        "productType": "EXCHANGE",
        "regionCode": REGION,
    }
    async with session.get(IPS_SCORES_URL, params=params, headers=COMMON_HEADERS) as resp:
        return await resp.json()


# --- Parsers ---

def parse_discovery(data: dict) -> list[dict]:
    events_map = data.get("attachments", {}).get("events", {})
    markets_map = data.get("attachments", {}).get("markets", {})
    comps_map = data.get("attachments", {}).get("competitions", {})

    events = []
    for result in data.get("results", []):
        event_id = str(result.get("eventId", ""))
        market_id = str(result.get("marketId", ""))
        comp_id = str(result.get("competitionId", ""))

        event_info = events_map.get(event_id, {})
        market_info = markets_map.get(market_id, {})
        comp_info = comps_map.get(comp_id, {})

        runners = market_info.get("runners", [])
        runner_names = {r.get("runnerName", "") for r in runners}
        if runner_names == {"Yes", "No"}:
            continue

        events.append({
            "event_id": event_id,
            "market_id": market_id,
            "event_name": event_info.get("name", ""),
            "competition": comp_info.get("name", comp_info.get("competitionName", "")),
            "country": event_info.get("countryCode", ""),
            "inplay": market_info.get("inplay", False),
            "total_matched": market_info.get("totalMatched", 0),
            "market_status": market_info.get("marketStatus", ""),
            "runners": [
                {"name": r.get("runnerName", ""), "selection_id": r.get("selectionId")}
                for r in runners
            ],
        })
    return events


def parse_odds(data: dict) -> dict:
    odds = {}
    for et in data.get("eventTypes", []):
        for en in et.get("eventNodes", []):
            for mn in en.get("marketNodes", []):
                market_id = mn.get("marketId", "")
                state = mn.get("state", {})
                runners_out = []
                for rn in mn.get("runners", []):
                    desc = rn.get("description", {})
                    rstate = rn.get("state", {})
                    exchange = rn.get("exchange", {})
                    back = exchange.get("availableToBack", [])
                    lay = exchange.get("availableToLay", [])
                    runners_out.append({
                        "selection_id": rn.get("selectionId"),
                        "name": desc.get("runnerName", ""),
                        "status": rstate.get("status", ""),
                        "last_price_traded": rstate.get("lastPriceTraded"),
                        "back_1_price": back[0]["price"] if len(back) > 0 else None,
                        "back_1_size": back[0]["size"] if len(back) > 0 else None,
                        "lay_1_price": lay[0]["price"] if len(lay) > 0 else None,
                        "lay_1_size": lay[0]["size"] if len(lay) > 0 else None,
                    })
                odds[market_id] = {
                    "total_matched": state.get("totalMatched"),
                    "total_available": state.get("totalAvailable"),
                    "status": state.get("status"),
                    "inplay": state.get("inplay"),
                    "runners": runners_out,
                }
    return odds


def parse_scores(data: list) -> dict:
    """Parse scores API response into {event_id: score_data}."""
    scores = {}
    if not isinstance(data, list):
        return scores

    for entry in data:
        event_id = str(entry.get("eventId", ""))
        if not event_id:
            continue

        score = entry.get("score", {})
        home = score.get("home", {})
        away = score.get("away", {})
        sob = entry.get("stateOfBall", {})

        def fmt_innings(team_data):
            """Format innings as 'runs/wickets (overs)' or empty string."""
            parts = []
            for key in ("inning1", "inning2"):
                inn = team_data.get(key, {})
                if inn and inn.get("runs") is not None:
                    r = inn.get("runs", "")
                    w = inn.get("wickets", "")
                    o = inn.get("overs", "")
                    parts.append(f"{r}/{w} ({o})")
            return " & ".join(parts)

        # Determine batting team from highlight field
        batting = ""
        if home.get("highlight"):
            batting = home.get("name", "home")
        elif away.get("highlight"):
            batting = away.get("name", "away")

        scores[event_id] = {
            "home_score": fmt_innings(home),
            "away_score": fmt_innings(away),
            "batting_team": batting,
            "over_number": sob.get("overNumber", ""),
            "ball_number": sob.get("overBallNumber", ""),
            "bowler": sob.get("bowlerName", ""),
            "batsman": sob.get("batsmanName", ""),
            "match_type": entry.get("matchType", ""),
        }
    return scores


# --- Row Building & Change Detection ---

def build_rows(events: list[dict], odds: dict, scores: dict, timestamp: str) -> list[dict]:
    """One row per market, combining both runners into a single row."""
    rows = []
    for ev in events:
        mid = ev["market_id"]
        eid = ev["event_id"]
        market_odds = odds.get(mid, {})
        runners_odds = {r["selection_id"]: r for r in market_odds.get("runners", [])}
        sc = scores.get(eid, {})

        runners = ev["runners"]
        team_a = runners_odds.get(runners[0]["selection_id"], {}) if len(runners) > 0 else {}
        team_b = runners_odds.get(runners[1]["selection_id"], {}) if len(runners) > 1 else {}

        rows.append({
            "timestamp": timestamp,
            "event_id": eid,
            "event_name": ev["event_name"],
            "competition": ev["competition"],
            "country": ev["country"],
            "inplay": market_odds.get("inplay", ev["inplay"]),
            "market_id": mid,
            "market_status": market_odds.get("status", ev["market_status"]),
            "total_matched": market_odds.get("total_matched", ev["total_matched"]),
            "total_available": market_odds.get("total_available", ""),
            "team_a_name": runners[0]["name"] if len(runners) > 0 else "",
            "team_b_name": runners[1]["name"] if len(runners) > 1 else "",
            "team_a_back_price": team_a.get("back_1_price", ""),
            "team_a_back_size": team_a.get("back_1_size", ""),
            "team_a_lay_price": team_a.get("lay_1_price", ""),
            "team_a_lay_size": team_a.get("lay_1_size", ""),
            "team_a_last_price_traded": team_a.get("last_price_traded", ""),
            "team_a_status": team_a.get("status", ""),
            "team_b_back_price": team_b.get("back_1_price", ""),
            "team_b_back_size": team_b.get("back_1_size", ""),
            "team_b_lay_price": team_b.get("lay_1_price", ""),
            "team_b_lay_size": team_b.get("lay_1_size", ""),
            "team_b_last_price_traded": team_b.get("last_price_traded", ""),
            "team_b_status": team_b.get("status", ""),
            "home_score": sc.get("home_score", ""),
            "away_score": sc.get("away_score", ""),
            "batting_team": sc.get("batting_team", ""),
            "over_number": sc.get("over_number", ""),
            "ball_number": sc.get("ball_number", ""),
            "bowler": sc.get("bowler", ""),
            "batsman": sc.get("batsman", ""),
            "match_type": sc.get("match_type", ""),
        })
    return rows


def compute_market_hash(rows: list[dict]) -> str:
    """Hash all non-timestamp fields for a set of rows (one market)."""
    # Exclude timestamp so we detect only data changes
    content = ""
    for r in rows:
        content += "|".join(str(r.get(c, "")) for c in CSV_COLUMNS if c != "timestamp")
        content += "\n"
    return hashlib.md5(content.encode()).hexdigest()


def sanitize_filename(name: str) -> str:
    """'One Day Internationals' -> 'one_day_internationals'"""
    name = name.lower().strip()
    name = re.sub(r"[^a-z0-9]+", "_", name)
    name = name.strip("_")
    return name or "unknown_league"


# --- CSV Output ---

def save_rows_to_csv(rows: list[dict], filepath: str):
    """Append rows to CSV, writing header if file is new."""
    if not rows:
        return
    file_exists = os.path.exists(filepath)
    with open(filepath, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        if not file_exists:
            writer.writeheader()
        writer.writerows(rows)


# --- Main Scrape Cycle ---

async def scrape_cycle(
    session: aiohttp.ClientSession,
    last_state: dict,
    only_live: bool,
) -> tuple[dict[str, list[dict]], int, int, dict]:
    """
    One poll cycle. Returns (rows_by_league, total_events, changed_count, score_summaries).
    Updates last_state in-place.
    """
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # 1. Discover events
    discovery_data = await discover_live_cricket_events(session)
    events = parse_discovery(discovery_data)

    if only_live:
        events = [e for e in events if e["inplay"]]

    if not events:
        return {}, 0, 0, {}

    # 2. Fetch odds (batch by 20)
    market_ids = [ev["market_id"] for ev in events]
    batch_size = 20
    batches = [market_ids[i:i + batch_size] for i in range(0, len(market_ids), batch_size)]
    odds_tasks = [fetch_market_odds(session, b) for b in batches]

    # 3. Fetch scores
    event_ids = list({ev["event_id"] for ev in events})
    scores_task = fetch_scores(session, event_ids)

    # Run odds + scores concurrently
    results = await asyncio.gather(*odds_tasks, scores_task, return_exceptions=True)

    odds_results = results[:-1]
    scores_result = results[-1]

    all_odds = {}
    for result in odds_results:
        if isinstance(result, Exception):
            continue
        all_odds.update(parse_odds(result))

    all_scores = {}
    if not isinstance(scores_result, Exception):
        all_scores = parse_scores(scores_result)

    # 4. Build all rows
    all_rows = build_rows(events, all_odds, all_scores, timestamp)

    # 5. Group by market, detect changes
    rows_by_market = defaultdict(list)
    for row in all_rows:
        rows_by_market[row["market_id"]].append(row)

    changed_count = 0
    rows_by_league_event = defaultdict(lambda: defaultdict(list))

    for mid, market_rows in rows_by_market.items():
        h = compute_market_hash(market_rows)
        if last_state.get(mid) != h:
            last_state[mid] = h
            changed_count += 1
            league = market_rows[0]["competition"] or "unknown"
            event_name = market_rows[0]["event_name"] or "unknown_match"
            rows_by_league_event[league][event_name].extend(market_rows)

    # Prune last_state of markets no longer active
    active_mids = set(rows_by_market.keys())
    for mid in list(last_state):
        if mid not in active_mids:
            del last_state[mid]

    # Build score summaries for status line
    score_summaries = {}
    for eid, sc in all_scores.items():
        if sc["home_score"] or sc["away_score"]:
            score_summaries[eid] = f"{sc['home_score']} vs {sc['away_score']}"

    return dict(rows_by_league_event), len(events), changed_count, score_summaries


async def run_continuous(interval: int, output_dir: str, only_live: bool):
    """Main polling loop. Runs until Ctrl+C."""
    os.makedirs(output_dir, exist_ok=True)

    last_state = {}
    cycle_count = 0
    total_rows_written = 0

    # Graceful shutdown
    stop_event = asyncio.Event()

    if sys.platform != "win32":
        loop = asyncio.get_event_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, lambda: stop_event.set())

    print(f"Betfair Live Cricket Scraper")
    print(f"  Polling every {interval}s | Output: {output_dir}/ | Only live: {only_live}")
    print(f"  Press Ctrl+C to stop\n")

    try:
        async with aiohttp.ClientSession() as session:
            while not stop_event.is_set():
                cycle_count += 1
                now = datetime.now().strftime("%H:%M:%S")

                try:
                    rows_by_league, total_events, changed, score_sums = await scrape_cycle(
                        session, last_state, only_live
                    )

                    # Write changed rows to per-league/per-match CSVs
                    rows_this_cycle = 0
                    for league, events_dict in rows_by_league.items():
                        league_dir = os.path.join(output_dir, sanitize_filename(league))
                        os.makedirs(league_dir, exist_ok=True)
                        for event_name, rows in events_dict.items():
                            filename = sanitize_filename(event_name) + ".csv"
                            filepath = os.path.join(league_dir, filename)
                            save_rows_to_csv(rows, filepath)
                            rows_this_cycle += len(rows)

                    total_rows_written += rows_this_cycle

                    # Status line
                    score_snippet = ""
                    if score_sums:
                        first_eid = next(iter(score_sums))
                        ename = first_eid
                        for events_dict in rows_by_league.values():
                            for event_name, rows in events_dict.items():
                                for r in rows:
                                    if r["event_id"] == first_eid:
                                        ename = r["event_name"]
                                        break
                        score_snippet = f" | {ename}: {score_sums[first_eid]}"

                    print(
                        f"[{now}] {total_events} events | "
                        f"{changed} changed | "
                        f"{rows_this_cycle} rows written"
                        f"{score_snippet}"
                    )

                except Exception as e:
                    print(f"[{now}] Error in cycle {cycle_count}: {e}")

                # Wait for interval or stop signal
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=interval)
                except asyncio.TimeoutError:
                    pass

    except asyncio.CancelledError:
        pass

    # Print summary
    print(f"\n--- Stopped after {cycle_count} cycles ---")
    print(f"  Total rows written: {total_rows_written}")
    print(f"  Output directory: {output_dir}/")


def main():
    parser = argparse.ArgumentParser(
        description="Continuous Betfair cricket scraper with live scores"
    )
    parser.add_argument(
        "--interval", type=int, default=5,
        help="Polling interval in seconds (default: 5)",
    )
    parser.add_argument(
        "--output-dir", type=str, default="data",
        help="Output directory for CSV files (default: data/)",
    )
    parser.add_argument(
        "--only-live", action="store_true",
        help="Only scrape in-play (live) matches, skip upcoming",
    )
    args = parser.parse_args()
    while True:
        try:
            asyncio.run(run_continuous(args.interval, args.output_dir, args.only_live))
            break  # Clean shutdown (Ctrl+C), exit
        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"\nFatal error: {e}")
            print("Restarting in 10s...\n")
            import time
            time.sleep(10)


if __name__ == "__main__":
    main()
