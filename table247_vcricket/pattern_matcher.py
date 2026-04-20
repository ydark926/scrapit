#!/usr/bin/env python3
"""
Pattern Matcher for Virtual Cricket Data
Creates Excel with CSV data + pattern detection columns

Supports both new CSV format (has Innings column, Team1=bats first, Team2=chases)
and old format (Team1/Team2 = DOM order, no Innings column) with automatic fallback.
"""

import re
import pandas as pd
from datetime import datetime
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
import os


class PatternMatcher:
    def __init__(self, csv_file, excel_file=None):
        self.csv_file = csv_file
        self.excel_file = excel_file or "cricket_data_analysis.xlsx"
        self.df = None
        self._new_format = False  # set after load

    def load_csv(self):
        try:
            self.df = pd.read_csv(self.csv_file)
            print(f"  Loaded {len(self.df)} rows from {self.csv_file}")
            # Detect format: new format has Innings column
            self._new_format = 'Innings' in self.df.columns
            if self._new_format:
                print("  CSV format: new (Team1=bats first, Team2=chases, Innings column)")
            else:
                print("  CSV format: old (Team1/Team2 = DOM order)")
            return True
        except Exception as e:
            print(f"  Error loading CSV: {e}")
            return False

    def _parse_runs(self, score_str):
        """Extract runs from '19-1 (2.0)' -> 19"""
        if pd.isna(score_str) or not isinstance(score_str, str):
            return None
        m = re.search(r'^(\d+)-', str(score_str))
        return int(m.group(1)) if m else None

    def _over_ball_str(self, over, ball):
        """Format as '2.3'"""
        if pd.isna(over):
            return None
        return f"{int(over)}.{int(ball) if pd.notna(ball) else 0}"

    def _get_innings(self, row):
        """1 = first innings, 2 = second innings"""
        # New format: read directly from Innings column
        if self._new_format and 'Innings' in row.index:
            val = row.get('Innings', 1)
            if pd.notna(val):
                return int(val)
        # Old format fallback: if Team2 has overs, it's 2nd innings
        t2o = row.get('Team2_Over', 0)
        t2b = row.get('Team2_Ball', 0)
        if pd.notna(t2o) and pd.notna(t2b) and (t2o > 0 or t2b > 0):
            return 2
        return 1

    def _get_batting_over_ball(self, row):
        """Returns (over, ball) for the batting team. Works with both formats."""
        inn = self._get_innings(row)
        # In both new and old format, Team1=bats first, Team2=bats second
        # New format guarantees this; old format: same column names, innings heuristic
        if inn == 1:
            over = row.get('Team1_Over', 0)
            ball = row.get('Team1_Ball', 0)
        else:
            over = row.get('Team2_Over', 0)
            ball = row.get('Team2_Ball', 0)
        if pd.notna(over):
            return int(over), int(ball) if pd.notna(ball) else 0
        return 0, 0

    def _get_batting_score(self, row):
        """Returns the batting team's score string. Works with both formats."""
        inn = self._get_innings(row)
        if inn == 1:
            return str(row.get('Team1_Score', ''))
        else:
            return str(row.get('Team2_Score', ''))

    def _fmt_timestamp(self, ts):
        """Shorten ISO timestamp for display"""
        try:
            dt = datetime.fromisoformat(str(ts))
            return dt.strftime("%d/%m %H:%M")
        except Exception:
            return str(ts)[:16]

    def find_first_wicket_patterns(self):
        """
        Pattern 1: First wicket of the entire match.
        Compare over.ball position across all previous matches.
        Returns: {match_id: {over_ball, count, last_timestamp, ball_number}}
        """
        unique = self.df.drop_duplicates(subset=['Match_ID', 'Ball_Number'])
        match_ids = list(unique['Match_ID'].unique())

        # Collect first wicket per match
        first_wkts = {}
        for mid in match_ids:
            mdf = unique[unique['Match_ID'] == mid].sort_values('Ball_Number')
            wrows = mdf[mdf['Is_Wicket'] == True]
            if wrows.empty:
                continue
            fw = wrows.iloc[0]
            over, ball = self._get_batting_over_ball(fw)
            ob = self._over_ball_str(over, ball)
            first_wkts[mid] = {
                'over_ball': ob,
                'timestamp': fw.get('Timestamp', ''),
                'ball_number': fw['Ball_Number']
            }

        # Compare each match against all previous
        results = {}
        for i, mid in enumerate(match_ids):
            if mid not in first_wkts:
                continue
            cur = first_wkts[mid]
            count = 0
            last_ts = None
            for j in range(i):
                pmid = match_ids[j]
                if pmid in first_wkts and first_wkts[pmid]['over_ball'] == cur['over_ball']:
                    count += 1
                    last_ts = first_wkts[pmid]['timestamp']
            results[mid] = {
                'over_ball': cur['over_ball'],
                'count': count,
                'last_timestamp': last_ts,
                'ball_number': cur['ball_number']
            }
        return results

    def find_over_score_patterns(self):
        """
        Pattern 2: After each completed over, check if same score
        happened at that over in any previous match.
        1st innings vs 1st innings, 2nd vs 2nd.
        Returns: {(match_id, innings, over_num): {runs, count, last_ts}}
        """
        unique = self.df.drop_duplicates(subset=['Match_ID', 'Ball_Number'])
        match_ids = list(unique['Match_ID'].unique())

        # Collect over completions
        completions = []
        seen = set()
        for mid in match_ids:
            mdf = unique[unique['Match_ID'] == mid].sort_values('Ball_Number')
            for _, row in mdf.iterrows():
                inn = self._get_innings(row)
                to, tb = self._get_batting_over_ball(row)
                sc = self._get_batting_score(row)

                if tb == 0 and to > 0:
                    key = (mid, inn, int(to))
                    if key not in seen:
                        seen.add(key)
                        runs = self._parse_runs(sc)
                        if runs is not None:
                            completions.append({
                                'match_id': mid, 'innings': inn,
                                'over': int(to), 'runs': runs,
                                'timestamp': row.get('Timestamp', ''),
                                'ball_number': row['Ball_Number']
                            })

        # Compare each completion against all previous
        results = {}
        for i, cur in enumerate(completions):
            count = 0
            last_ts = None
            for j in range(i):
                p = completions[j]
                if (p['innings'] == cur['innings'] and
                    p['over'] == cur['over'] and
                    p['runs'] == cur['runs'] and
                    p['match_id'] != cur['match_id']):
                    count += 1
                    last_ts = p['timestamp']
            key = (cur['match_id'], cur['innings'], cur['over'])
            results[key] = {'runs': cur['runs'], 'count': count, 'last_ts': last_ts}

        # Also build ball_number lookup
        ball_lookup = {}
        for c in completions:
            ball_lookup[(c['match_id'], c['ball_number'])] = (c['match_id'], c['innings'], c['over'])

        return results, ball_lookup

    def create_excel_report(self, output_file=None):
        if output_file is None:
            output_file = self.excel_file
        print(f"\n  Creating Excel report: {output_file}")

        wkt_patterns = self.find_first_wicket_patterns()
        over_patterns, over_ball_lookup = self.find_over_score_patterns()

        # Print summary
        wkt_matched = sum(1 for v in wkt_patterns.values() if v['count'] > 0)
        over_matched = sum(1 for v in over_patterns.values() if v['count'] > 0)
        print(f"  Pattern 1 (1st wicket): {len(wkt_patterns)} matches analyzed, {wkt_matched} with historical match")
        print(f"  Pattern 2 (over score): {len(over_patterns)} over completions, {over_matched} with historical match")

        # Build first-wicket ball lookup
        wkt_balls = {}
        for mid, info in wkt_patterns.items():
            wkt_balls[mid] = info['ball_number']

        wb = Workbook()
        ws = wb.active
        ws.title = "Cricket Data Analysis"

        new_cols = ['1stWkt_LastTime', '1stWkt_Count', 'OverScore_LastTime', 'OverScore_Count']
        headers = list(self.df.columns) + new_cols
        ncols = len(self.df.columns)

        # Header row
        for ci, h in enumerate(headers, 1):
            cell = ws.cell(row=1, column=ci, value=h)
            cell.font = Font(color="FFFFFF", bold=True, size=10)
            cell.fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
            cell.alignment = Alignment(horizontal='center', vertical='center')

        # Data rows
        for ri, (_, row) in enumerate(self.df.iterrows(), 2):
            for ci, col in enumerate(self.df.columns, 1):
                ws.cell(row=ri, column=ci, value=row[col])

            mid = row['Match_ID']
            bnum = row['Ball_Number']

            # Pattern 1: first wicket row
            if mid in wkt_balls and bnum == wkt_balls[mid] and mid in wkt_patterns:
                info = wkt_patterns[mid]
                if info['count'] > 0:
                    ws.cell(row=ri, column=ncols+1, value=self._fmt_timestamp(info['last_timestamp']))
                    ws.cell(row=ri, column=ncols+2, value=info['count'])
                    for c in range(1, len(headers)+1):
                        cell = ws.cell(row=ri, column=c)
                        cell.fill = PatternFill(start_color="90EE90", end_color="90EE90", fill_type="solid")
                        cell.font = Font(bold=True)
                else:
                    ws.cell(row=ri, column=ncols+1, value="No prior match")
                    ws.cell(row=ri, column=ncols+2, value=0)

            # Pattern 2: over completion row
            okey = over_ball_lookup.get((mid, bnum))
            if okey and okey in over_patterns:
                info = over_patterns[okey]
                if info['count'] > 0:
                    ws.cell(row=ri, column=ncols+3, value=self._fmt_timestamp(info['last_ts']))
                    ws.cell(row=ri, column=ncols+4, value=info['count'])
                    if not (mid in wkt_balls and bnum == wkt_balls[mid]):
                        for c in range(1, len(headers)+1):
                            cell = ws.cell(row=ri, column=c)
                            cell.fill = PatternFill(start_color="FFA500", end_color="FFA500", fill_type="solid")
                            cell.font = Font(bold=True)
                else:
                    ws.cell(row=ri, column=ncols+3, value="No prior match")
                    ws.cell(row=ri, column=ncols+4, value=0)

        # Column widths
        for ci in range(1, len(headers)+1):
            ws.column_dimensions[get_column_letter(ci)].width = 15

        wb.save(output_file)
        print(f"  Excel report created: {output_file}")
        return output_file

    def run_analysis(self, output_file=None):
        print("\n" + "="*60)
        print("CRICKET PATTERN MATCHER")
        print("="*60)
        if not self.load_csv():
            return False
        excel_file = self.create_excel_report(output_file)
        print("\n" + "="*60)
        print("ANALYSIS COMPLETE")
        print("="*60)
        print(f"Results saved to: {excel_file}")
        return excel_file


def main():
    import sys
    if len(sys.argv) < 2:
        print("Usage: python pattern_matcher.py <csv_file> [output_file]")
        sys.exit(1)
    csv_file = sys.argv[1]
    output_file = sys.argv[2] if len(sys.argv) > 2 else None
    matcher = PatternMatcher(csv_file)
    matcher.run_analysis(output_file)


if __name__ == "__main__":
    main()
