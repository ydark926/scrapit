"""
Pattern Matcher - Watches match data and results, creates Excel with highlighted winners

This script:
1. Watches matches.csv and match_results.csv for changes
2. When new results are found, matches results to pre-match odds by match_id
3. Creates/updates an Excel file with odds data and actual results highlighted

Matching is done via match_id (date + UK time, e.g. "2026-03-03_18:06")
which is present in both CSVs.

Requirements:
    pip install openpyxl watchdog
"""

import csv
import time
from datetime import datetime
from pathlib import Path
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from openpyxl import Workbook
from openpyxl.styles import PatternFill, Font, Alignment
from openpyxl.utils import get_column_letter


# Configuration
MATCHES_CSV = Path(__file__).parent / "matches.csv"
RESULTS_CSV = Path(__file__).parent / "match_results.csv"
OUTPUT_EXCEL = Path(__file__).parent / "match_analysis.xlsx"

# Highlight colors
WINNER_FILL = PatternFill(start_color="FFD700", end_color="FFD700", fill_type="solid")  # Gold
DRAW_FILL = PatternFill(start_color="87CEEB", end_color="87CEEB", fill_type="solid")    # Sky blue
CORRECT_SCORE_FILL = PatternFill(start_color="90EE90", end_color="90EE90", fill_type="solid")  # Light green
NO_RESULT_FILL = PatternFill(start_color="D3D3D3", end_color="D3D3D3", fill_type="solid")  # Light gray


def load_csv(path):
    """Load a CSV file into a list of dicts."""
    if not path.exists():
        return []
    with open(path, 'r', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def build_results_lookup(results):
    """Build a dict mapping match_id -> result row for fast lookup."""
    lookup = {}
    for row in results:
        mid = row.get('match_id', '').strip()
        if mid:
            lookup[mid] = row
    return lookup


def create_excel():
    """Create Excel file with match odds data and highlighted actual results."""
    matches = load_csv(MATCHES_CSV)
    results = load_csv(RESULTS_CSV)

    if not matches:
        print("No match data found in matches.csv")
        return

    results_lookup = build_results_lookup(results)

    wb = Workbook()
    ws = wb.active
    ws.title = "Match Analysis"

    # Define output columns
    headers = [
        "match_id", "match_time_uk", "home_team", "away_team",
        "home_odds", "draw_odds", "away_odds",
        "result", "winner",
        "matchup_count", "last_matchup_id", "same_result_count", "last_same_result_id",
        "correct_score_odds",
        "total_goals_0", "total_goals_1", "total_goals_2",
        "total_goals_3", "total_goals_4",
        "scraped_at",
    ]

    # Collect all correct_score columns from matches data
    all_cs_cols = set()
    for m in matches:
        for k in m.keys():
            if k.startswith("correct_score_"):
                all_cs_cols.add(k)
    cs_cols_sorted = sorted(all_cs_cols)

    full_headers = headers + cs_cols_sorted

    # Write header row
    header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")

    for col, header in enumerate(full_headers, 1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='center')

    # Write data rows
    matched_count = 0

    # History tracking for matchup and result patterns (built up as we iterate)
    matchup_history = {}    # (home_upper, away_upper) -> [match_id, ...]
    result_history = {}     # (home_upper, away_upper, score_str) -> [match_id, ...]

    for row_idx, match in enumerate(matches, 2):
        mid = match.get('match_id', '').strip()
        result = results_lookup.get(mid)

        # Basic match info
        ws.cell(row=row_idx, column=1, value=mid)
        ws.cell(row=row_idx, column=2, value=match.get('match_time_uk', ''))
        ws.cell(row=row_idx, column=3, value=match.get('home_team', ''))
        ws.cell(row=row_idx, column=4, value=match.get('away_team', ''))
        ws.cell(row=row_idx, column=5, value=match.get('home_odds', ''))
        ws.cell(row=row_idx, column=6, value=match.get('draw_odds', ''))
        ws.cell(row=row_idx, column=7, value=match.get('away_odds', ''))

        if result:
            matched_count += 1
            home_goals = result.get('home_goals', '?')
            away_goals = result.get('away_goals', '?')
            winner = result.get('winner', '')
            score_str = f"{home_goals}-{away_goals}"

            # Result column
            result_cell = ws.cell(row=row_idx, column=8, value=score_str)

            # Winner column
            winner_cell = ws.cell(row=row_idx, column=9, value=winner)

            # Highlight the winning odds column
            if winner == match.get('home_team', ''):
                ws.cell(row=row_idx, column=5).fill = WINNER_FILL
                ws.cell(row=row_idx, column=5).font = Font(bold=True)
            elif winner == match.get('away_team', ''):
                ws.cell(row=row_idx, column=7).fill = WINNER_FILL
                ws.cell(row=row_idx, column=7).font = Font(bold=True)
            elif winner == "Draw":
                ws.cell(row=row_idx, column=6).fill = DRAW_FILL
                ws.cell(row=row_idx, column=6).font = Font(bold=True)

            # History columns (10-13): look back at prior rows, then append current
            home_upper = match.get('home_team', '').strip().upper()
            away_upper = match.get('away_team', '').strip().upper()
            matchup_key = (home_upper, away_upper)
            result_key = (home_upper, away_upper, score_str)

            prev_matchups = matchup_history.get(matchup_key, [])
            prev_results = result_history.get(result_key, [])

            ws.cell(row=row_idx, column=10, value=len(prev_matchups))
            ws.cell(row=row_idx, column=11, value=prev_matchups[-1] if prev_matchups else "")
            ws.cell(row=row_idx, column=12, value=len(prev_results))
            ws.cell(row=row_idx, column=13, value=prev_results[-1] if prev_results else "")

            # Append current match to history for future rows
            matchup_history.setdefault(matchup_key, []).append(mid)
            result_history.setdefault(result_key, []).append(mid)

            # Find the correct score odds for the actual result
            cs_key = f"correct_score_{score_str}"
            cs_odds = match.get(cs_key, '')
            ws.cell(row=row_idx, column=14, value=cs_odds)
            if cs_odds:
                ws.cell(row=row_idx, column=14).fill = CORRECT_SCORE_FILL
                ws.cell(row=row_idx, column=14).font = Font(bold=True)
        else:
            # No result yet
            ws.cell(row=row_idx, column=8, value="pending")
            ws.cell(row=row_idx, column=8).fill = NO_RESULT_FILL
            ws.cell(row=row_idx, column=9, value="")
            ws.cell(row=row_idx, column=10, value="")
            ws.cell(row=row_idx, column=11, value="")
            ws.cell(row=row_idx, column=12, value="")
            ws.cell(row=row_idx, column=13, value="")
            ws.cell(row=row_idx, column=14, value="")

        # Total goals columns
        for i, goals in enumerate(["0", "1", "2", "3", "4"]):
            val = match.get(f"total_goals_{goals}", "")
            col_num = 15 + i
            cell = ws.cell(row=row_idx, column=col_num, value=val)

            # Highlight the actual total goals line
            if result:
                try:
                    actual_total = int(result.get('home_goals', 0)) + int(result.get('away_goals', 0))
                    if str(actual_total) == goals:
                        cell.fill = CORRECT_SCORE_FILL
                        cell.font = Font(bold=True)
                except (ValueError, TypeError):
                    pass

        # Scraped at
        ws.cell(row=row_idx, column=20, value=match.get('scraped_at', ''))

        # All correct score columns
        for cs_idx, cs_col in enumerate(cs_cols_sorted):
            col_num = len(headers) + cs_idx + 1
            val = match.get(cs_col, '')
            cell = ws.cell(row=row_idx, column=col_num, value=val)

            # Highlight the actual correct score
            if result:
                home_goals = result.get('home_goals', '?')
                away_goals = result.get('away_goals', '?')
                actual_cs_key = f"correct_score_{home_goals}-{away_goals}"
                if cs_col == actual_cs_key:
                    cell.fill = CORRECT_SCORE_FILL
                    cell.font = Font(bold=True)

    # Auto-fit columns
    for col in range(1, len(full_headers) + 1):
        max_length = 0
        for row in range(1, len(matches) + 2):
            cell = ws.cell(row=row, column=col)
            try:
                if len(str(cell.value)) > max_length:
                    max_length = len(str(cell.value))
            except:
                pass
        ws.column_dimensions[get_column_letter(col)].width = min(max_length + 2, 25)

    # Legend
    legend_row = len(matches) + 4
    ws.cell(row=legend_row, column=1, value="Legend:").font = Font(bold=True)
    ws.cell(row=legend_row + 1, column=1, value="Winner odds").fill = WINNER_FILL
    ws.cell(row=legend_row + 2, column=1, value="Draw odds").fill = DRAW_FILL
    ws.cell(row=legend_row + 3, column=1, value="Correct score/goals").fill = CORRECT_SCORE_FILL
    ws.cell(row=legend_row + 4, column=1, value="No result yet").fill = NO_RESULT_FILL

    wb.save(OUTPUT_EXCEL)
    print(f"Excel updated: {OUTPUT_EXCEL} | {len(matches)} matches, {matched_count} with results")


class CSVFileHandler(FileSystemEventHandler):
    """Watch for changes to matches.csv and match_results.csv."""

    def __init__(self):
        self.last_update = 0
        self.debounce_seconds = 2

    def on_modified(self, event):
        if not event.src_path.endswith('.csv'):
            return
        filename = Path(event.src_path).name
        if filename not in ('matches.csv', 'match_results.csv'):
            return

        current_time = time.time()
        if current_time - self.last_update > self.debounce_seconds:
            self.last_update = current_time
            print(f"\nChange detected in {filename} at {datetime.now().strftime('%H:%M:%S')}")
            create_excel()


def main():
    """Watch for CSV changes and regenerate Excel."""
    print("=" * 60)
    print("Pattern Matcher - Virtual Football World Cup")
    print("=" * 60)
    print(f"Watching: {MATCHES_CSV}")
    print(f"Watching: {RESULTS_CSV}")
    print(f"Output:   {OUTPUT_EXCEL}")
    print("\nPress Ctrl+C to stop\n")

    # Generate initial Excel
    if MATCHES_CSV.exists():
        print("Creating initial Excel file...")
        create_excel()

    # Watch for changes
    handler = CSVFileHandler()
    observer = Observer()
    observer.schedule(handler, str(Path(__file__).parent), recursive=False)
    observer.start()

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n\nStopping pattern matcher...")
        observer.stop()

    observer.join()
    print("Pattern matcher stopped.")


if __name__ == "__main__":
    main()
