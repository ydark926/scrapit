#!/usr/bin/env python3
"""
Pattern Matcher for 5Five Cricket Data
Matches patterns based on:
1. Over card sequence (same cards in same order)
2. First innings match (exact same 1st innings card sequence)
3. Final score match (exact same final scores for both teams)
4. Full Match Card Sequence (exact same cards for entire match)

Outputs an Excel file identical to input CSV plus analysis columns.
"""

import pandas as pd
import numpy as np
import os
from datetime import datetime

class FiveCricketPatternMatcher:
    """Pattern Matcher for 5Five Cricket game"""
    
    def __init__(self, csv_file, excel_file=None):
        self.csv_file = csv_file
        self.excel_file = excel_file or "5five_cricket_patterns.xlsx"
        self.df = None
        
    def load_data(self):
        """Load CSV data"""
        if not os.path.exists(self.csv_file):
            print(f"File not found: {self.csv_file}")
            return False
        
        try:
            self.df = pd.read_csv(self.csv_file)
            print(f"✓ Loaded {len(self.df)} rows")
            return True
        except Exception as e:
            print(f"Error loading CSV: {e}")
            return False

    def analyze_patterns(self):
        """Analyze data and add pattern columns"""
        if self.df is None or len(self.df) == 0:
            print("⚠️  No data to analyze (empty dataframe)")
            return

        print("🔍 Analyzing patterns...")
        
        # Helper to get card from row
        def get_card(row):
            return str(row.get('Card', row.get('Runs', ''))).strip()

        # Group data by matches
        if 'Timestamp' in self.df.columns:
            self.df = self.df.sort_values(['Timestamp', 'Ball_Number'])
        
        # We need Round_ID
        round_id_col = 'Round_ID' if 'Round_ID' in self.df.columns else 'Match_ID'
        if round_id_col not in self.df.columns:
            print("No Round_ID column found")
            return

        matches_grouped = self.df.groupby(round_id_col, sort=False)
        
        if len(matches_grouped) == 0:
            print("⚠️  No matches found in data")
            return
        
        # HISTORY DATABASES
        # Over Sequence -> List of (Timestamp, MatchID_Inn_OverNum)
        hist_overs = {}
        # 1st Inn Sequence -> List of (Timestamp, MatchID)
        hist_inn1 = {}
        # Final Scores -> List of (Timestamp, MatchID)
        hist_scores = {}
        # Full Match Sequence -> List of (Timestamp, MatchID)
        hist_full = {}
        
        # First Pass: Build History
        print("   Building history...")
        
        match_meta = {} # RoundID -> {timestamp, final_score, inn1_seq}
        
        for round_id, match_rows in matches_grouped:
            match_rows = match_rows.sort_values('Timestamp')
            start_time = match_rows.iloc[0]['Timestamp'] if 'Timestamp' in match_rows.columns else datetime.now().isoformat()
            
            # Identify Innings Split
            inn2_start_idx = -1
            for idx, row in match_rows.iterrows():
                 t2_overs = row.get('Team2_Overs', row.get('Team2_Over', 0))
                 try:
                     t2_val = float(t2_overs) if pd.notna(t2_overs) else 0
                     if t2_val > 0:
                         inn2_start_idx = idx
                         break
                 except: pass
            
            # Split rows
            loc_idx = 0
            if inn2_start_idx != -1:
                try:
                    loc_idx = match_rows.index.get_loc(inn2_start_idx)
                except: loc_idx = 0 # Fallback
            
            inn1_rows = match_rows.iloc[:loc_idx] if inn2_start_idx != -1 else match_rows
            inn2_rows = match_rows.iloc[loc_idx:] if inn2_start_idx != -1 else pd.DataFrame()
            
            # 1. Extract 1st Innings Sequence
            inn1_cards = []
            for _, r in inn1_rows.iterrows():
                c = get_card(r)
                if c and c != 'nan': inn1_cards.append(c)
            
            inn1_seq = ",".join(inn1_cards)
            if inn1_seq:
                if inn1_seq not in hist_inn1: hist_inn1[inn1_seq] = []
                hist_inn1[inn1_seq].append((start_time, round_id))
            
            # 2. Extract Overs (Inn 1)
            for i in range(0, len(inn1_cards), 6):
                chunk = inn1_cards[i:i+6]
                if len(chunk) == 6:
                    seq = ",".join(chunk)
                    over_id = f"{round_id}_1_{i//6 + 1}"
                    if seq not in hist_overs: hist_overs[seq] = []
                    hist_overs[seq].append((start_time, over_id))

            # 3. Extract Overs (Inn 2)
            inn2_cards = []
            for _, r in inn2_rows.iterrows():
                c = get_card(r)
                if c and c != 'nan': inn2_cards.append(c)
                
            for i in range(0, len(inn2_cards), 6):
                chunk = inn2_cards[i:i+6]
                if len(chunk) == 6:
                    seq = ",".join(chunk)
                    over_id = f"{round_id}_2_{i//6 + 1}"
                    if seq not in hist_overs: hist_overs[seq] = []
                    hist_overs[seq].append((start_time, over_id))
                    
            # 4. Final Scores
            last_row = match_rows.iloc[-1]
            s1 = str(last_row.get('Team1_Score', ''))
            s2 = str(last_row.get('Team2_Score', ''))
            
            def parse_score(s):
                if not isinstance(s, str): return 0
                try:
                    main_part = s.split(' ')[0]
                    runs = main_part.split('-')[0].split('/')[0]
                    return int(runs)
                except: return 0
            
            score_tuple = (parse_score(s1), parse_score(s2))
            if score_tuple not in hist_scores: hist_scores[score_tuple] = []
            hist_scores[score_tuple].append((start_time, round_id))
            
            # 5. Full Match Sequence
            full_seq = inn1_seq + "|" + ",".join(inn2_cards)
            if len(inn1_cards) + len(inn2_cards) > 0:
                 if full_seq not in hist_full: hist_full[full_seq] = []
                 hist_full[full_seq].append((start_time, round_id))
            
            # 6. Winner — parse from Match_Status column
            winner = ''
            if 'Match_Status' in match_rows.columns:
                for _, r in match_rows.iterrows():
                    status = str(r.get('Match_Status', ''))
                    if 'won the match' in status.lower():
                        if 'IND' in status:
                            winner = 'IND'
                        elif 'AUS' in status:
                            winner = 'AUS'
                        break
                    elif 'tie' in status.lower() or 'tied' in status.lower() or 'draw' in status.lower():
                        winner = 'TIE'
                        break

            # Fallback: if no winner detected from text, compare final scores
            if not winner and score_tuple[0] > 0 and score_tuple[1] > 0:
                if score_tuple[0] == score_tuple[1]:
                    winner = 'TIE'
                elif score_tuple[0] > score_tuple[1]:
                    winner = 'AUS'
                else:
                    winner = 'IND'
            
            match_meta[round_id] = {
                'start_time': start_time,
                'inn1_seq': inn1_seq,
                'final_score': score_tuple,
                'full_seq': full_seq,
                'inn2_start_idx': inn2_start_idx,
                'winner': winner
            }

        # Second Pass: Populate Columns
        print("   Populating analysis columns...")
        
        # Ensure cols exist
        new_cols = [
            'Pattern_Over_Count', 'Pattern_Over_Last_Occur',
            'Pattern_1stInn_Count', 'Pattern_1stInn_Last_Occur',
            'Pattern_FinalScore_Count', 'Pattern_FinalScore_Last_Occur',
            'Pattern_Match_Card_Count', 'Pattern_Match_Card_Last_Occur'
        ]
        for c in new_cols:
             if c not in self.df.columns: self.df[c] = None
        
        for round_id, match_rows in matches_grouped:
            meta = match_meta.get(round_id)
            if not meta: continue
            
            start_time = meta['start_time']
            
            # Match Level Analysis
            
            # 1. Final Score
            fs_matches = [m for m in hist_scores.get(meta['final_score'], []) if m[0] < start_time]
            fs_count = len(fs_matches)
            fs_last = fs_matches[-1][1] if fs_matches else "None"
            
            # 2. 1st Innings
            inn1_matches = [m for m in hist_inn1.get(meta['inn1_seq'], []) if m[0] < start_time]
            inn1_count = len(inn1_matches)
            inn1_last = inn1_matches[-1][1] if inn1_matches else "None"
            
            # 3. Full Match Card Sequence
            fm_matches = [m for m in hist_full.get(meta['full_seq'], []) if m[0] < start_time]
            fm_count = len(fm_matches)
            fm_last = fm_matches[-1][1] if fm_matches else "None"
            
            # Iterate rows to fill
            inn2_start = meta['inn2_start_idx']
            
            curr_cards = []       # card values for current innings
            curr_indices = []     # corresponding df index labels, parallel to curr_cards

            # Winner for this match
            winner = meta.get('winner', '')
            
            last_match_idx = match_rows.index[-1]
            self.df.at[last_match_idx, 'Winner'] = winner

            for idx, row in match_rows.iterrows():
                # Fill Match Level Stats
                self.df.at[idx, 'Pattern_FinalScore_Count'] = fs_count
                self.df.at[idx, 'Pattern_FinalScore_Last_Occur'] = fs_last

                self.df.at[idx, 'Pattern_Match_Card_Count'] = fm_count
                self.df.at[idx, 'Pattern_Match_Card_Last_Occur'] = fm_last

                # Innings specific — 1st innings pattern is only meaningful
                # during 2nd innings (when 1st innings is fully complete)
                is_inn2 = False
                if inn2_start != -1 and idx >= inn2_start:
                    is_inn2 = True

                if is_inn2:
                    # 1st innings is complete — show how many earlier matches had same 1st inn
                    self.df.at[idx, 'Pattern_1stInn_Count'] = inn1_count
                    self.df.at[idx, 'Pattern_1stInn_Last_Occur'] = inn1_last
                else:
                    # Still in 1st innings — can't compare yet
                    self.df.at[idx, 'Pattern_1stInn_Count'] = 0
                    self.df.at[idx, 'Pattern_1stInn_Last_Occur'] = "Inn1 in progress"

                # Over Analysis
                # Reset card buffer when 2nd innings starts
                if idx == inn2_start:
                    curr_cards = []
                    curr_indices = []

                c = get_card(row)
                if c and c != 'nan':
                    curr_cards.append(c)
                    curr_indices.append(idx)

                # Default: no pattern result yet for this row
                self.df.at[idx, 'Pattern_Over_Count'] = 0
                self.df.at[idx, 'Pattern_Over_Last_Occur'] = "None"

                # Check for completed over (every 6th valid card)
                if len(curr_cards) > 0 and len(curr_cards) % 6 == 0:
                    over_seq = ",".join(curr_cards[-6:])
                    over_idx = len(curr_cards) // 6  # which over number (1-based)
                    curr_inn_num = 2 if is_inn2 else 1

                    all_occurrences = hist_overs.get(over_seq, [])

                    priors = []
                    for t, oid in all_occurrences:
                        if t < start_time:
                            # Different (earlier) match
                            priors.append(oid)
                        elif t == start_time and oid.startswith(str(round_id)):
                            # Same match — only count if it was an earlier over
                            try:
                                parts = oid.split('_')
                                o_inn = int(parts[1])
                                o_num = int(parts[2])
                                if o_inn < curr_inn_num:
                                    priors.append(oid)
                                elif o_inn == curr_inn_num and o_num < over_idx:
                                    priors.append(oid)
                            except: pass

                    o_count = len(priors)
                    o_last = priors[-1] if priors else "None"

                    # Write result to exactly the 6 rows of this over (tracked via curr_indices)
                    for vi in curr_indices[-6:]:
                        self.df.at[vi, 'Pattern_Over_Count'] = o_count
                        self.df.at[vi, 'Pattern_Over_Last_Occur'] = o_last


    def save_excel(self):
        """Save to Excel with formatting"""
        print(f"💾 Saving to {self.excel_file}...")
        try:
            # Reorder columns: Original CSV + Winner after Match_Status + Analysis at end
            cols = list(self.df.columns)
            analy_cols = [
                'Winner',
                'Pattern_Over_Count', 'Pattern_Over_Last_Occur',
                'Pattern_1stInn_Count', 'Pattern_1stInn_Last_Occur',
                'Pattern_FinalScore_Count', 'Pattern_FinalScore_Last_Occur',
                'Pattern_Match_Card_Count', 'Pattern_Match_Card_Last_Occur'
            ]
            
            base_cols = [c for c in cols if c not in analy_cols]
            
            # Insert Winner right after Match_Status
            if 'Match_Status' in base_cols:
                ms_idx = base_cols.index('Match_Status') + 1
                base_cols.insert(ms_idx, 'Winner')
                remaining_analy = [c for c in analy_cols if c != 'Winner']
            else:
                remaining_analy = analy_cols
            
            final_cols = base_cols + remaining_analy
            
            self.df = self.df[final_cols]

            # Insert 2 empty rows between matches (detect by Round_ID change)
            round_id_col = 'Round_ID' if 'Round_ID' in self.df.columns else 'Match_ID'
            empty_row = pd.DataFrame([{c: None for c in final_cols}])
            chunks = []
            prev_round = None
            for _, row in self.df.iterrows():
                curr_round = row[round_id_col]
                if prev_round is not None and curr_round != prev_round:
                    chunks.append(empty_row.copy())
                    chunks.append(empty_row.copy())
                chunks.append(pd.DataFrame([row]))
                prev_round = curr_round
            spaced_df = pd.concat(chunks, ignore_index=True) if chunks else self.df

            spaced_df.to_excel(self.excel_file, index=False)
            
            # Auto-width formatting
            from openpyxl import load_workbook
            from openpyxl.styles import Font, PatternFill, Alignment

            wb = load_workbook(self.excel_file)
            ws = wb.active

            # Header Style
            header_font = Font(bold=True, color="FFFFFF")
            header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")

            for cell in ws[1]:
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = Alignment(horizontal="center")

            # Team column colour scheme: alternates blue/green per match
            team1_cols = ['Team1_Name','Team1_Score','Team1_Wickets','Team1_Overs','Team1_CRR']
            team2_cols = ['Team2_Name','Team2_Score','Team2_Wickets','Team2_Overs','Team2_CRR']

            # Colours: index 0 = blue scheme, index 1 = green scheme
            team1_fills = [
                PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid"),  # dark blue
                PatternFill(start_color="1E4D2B", end_color="1E4D2B", fill_type="solid"),  # dark green
            ]
            team2_fills = [
                PatternFill(start_color="BDD7EE", end_color="BDD7EE", fill_type="solid"),  # light blue
                PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid"),  # light green
            ]

            # Build col index map from header row (1-based)
            col_index = {}
            for cell in ws[1]:
                if cell.value:
                    col_index[cell.value] = cell.column  # 1-based int

            team1_col_indices = [col_index[c] for c in team1_cols if c in col_index]
            team2_col_indices = [col_index[c] for c in team2_cols if c in col_index]

            # Determine match index per excel row using spaced_df Round_ID column
            round_id_col_name = round_id_col  # already set above
            match_order = []  # list of round_ids in appearance order
            seen_rounds = []
            for val in spaced_df[round_id_col_name]:
                if pd.isna(val) or val is None:
                    match_order.append(None)
                else:
                    if val not in seen_rounds:
                        seen_rounds.append(val)
                    match_order.append(val)

            # Row 1 is header, data starts at row 2
            for i, round_val in enumerate(match_order):
                excel_row = i + 2  # +1 for header, +1 for 1-based
                if round_val is None:
                    continue  # empty gap row, no fill
                match_idx = seen_rounds.index(round_val) % 2  # 0=blue, 1=green
                t1_fill = team1_fills[match_idx]
                t2_fill = team2_fills[match_idx]
                for col_i in team1_col_indices:
                    ws.cell(row=excel_row, column=col_i).fill = t1_fill
                for col_i in team2_col_indices:
                    ws.cell(row=excel_row, column=col_i).fill = t2_fill

            # Column Widths
            for column in ws.columns:
                max_length = 0
                col_letter = column[0].column_letter
                for cell in column:
                    try:
                        if len(str(cell.value)) > max_length:
                            max_length = len(str(cell.value))
                    except: pass

                adj_width = min(max_length + 2, 50)
                ws.column_dimensions[col_letter].width = adj_width

            wb.save(self.excel_file)
            print(f"✓ Report saved: {self.excel_file}")
            return True
            
        except Exception as e:
            print(f"Error saving Excel: {e}")
            return False

if __name__ == "__main__":
    import sys
    csv_path = "cricket_data.csv"
    if len(sys.argv) > 1:
        csv_path = sys.argv[1]
        
    matcher = FiveCricketPatternMatcher(csv_path)
    if matcher.load_data():
        matcher.analyze_patterns()
        matcher.save_excel()