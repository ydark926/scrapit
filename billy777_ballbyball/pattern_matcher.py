import csv
from collections import Counter, defaultdict
from datetime import datetime
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

def analyze_patterns(csv_filename):
    """
    Analyzes patterns in ball-by-ball cricket data
    Creates a separate Excel file with predictions WITHOUT modifying the original CSV
    """
    
    try:
        # Read CSV data
        with open(csv_filename, 'r', newline='') as csvfile:
            reader = csv.DictReader(csvfile)
            rows = list(reader)
            fieldnames = reader.fieldnames
        
        # Filter rows that have results
        completed_balls = [row for row in rows if row.get('result', '').strip()]
        
        if len(completed_balls) < 5:
            print(f"  ⚠ Not enough data yet ({len(completed_balls)} balls). Need at least 5 balls for analysis.")
            return
        
        print(f"\n{'='*70}")
        print(f"  📊 PATTERN ANALYSIS - {len(completed_balls)} Balls Analyzed")
        print(f"{'='*70}")
        
        # Extract results for analysis
        results = [row['result'].strip() for row in completed_balls]
        
        # 1. Result Frequency Analysis
        print(f"\n{'─'*70}")
        print("  📈 RESULT FREQUENCY")
        print(f"{'─'*70}")
        result_counts = Counter(results)
        total = len(results)
        
        for result, count in result_counts.most_common():
            percentage = (count / total) * 100
            bar = '█' * int(percentage / 2)
            print(f"  {result:12} | {count:4} times | {percentage:5.1f}% | {bar}")
        
        # 2. Last N Balls Pattern
        print(f"\n{'─'*70}")
        print("  🎯 RECENT TRENDS (Last 10 Balls)")
        print(f"{'─'*70}")
        last_10 = results[-10:] if len(results) >= 10 else results
        print(f"  {' → '.join(last_10)}")
        
        if len(last_10) >= 3:
            last_3 = last_10[-3:]
            if len(set(last_3)) == 1:
                print(f"  🔥 HOT STREAK: {last_3[0]} appeared 3 times in a row!")
        
        # 3. Consecutive Pattern Detection
        print(f"\n{'─'*70}")
        print("  🔄 CONSECUTIVE PATTERNS")
        print(f"{'─'*70}")
        
        consecutive_patterns = defaultdict(int)
        for i in range(len(results) - 1):
            pattern = f"{results[i]} → {results[i+1]}"
            consecutive_patterns[pattern] += 1
        
        print("  Top 5 Most Common Sequences:")
        for pattern, count in sorted(consecutive_patterns.items(), key=lambda x: x[1], reverse=True)[:5]:
            print(f"    {pattern:25} | {count:3} times")
        
        # 4. Three-Ball Patterns
        print(f"\n{'─'*70}")
        print("  🎲 THREE-BALL PATTERNS")
        print(f"{'─'*70}")
        
        three_ball_patterns = defaultdict(int)
        for i in range(len(results) - 2):
            pattern = f"{results[i]} → {results[i+1]} → {results[i+2]}"
            three_ball_patterns[pattern] += 1
        
        if three_ball_patterns:
            print("  Top 5 Most Common 3-Ball Sequences:")
            for pattern, count in sorted(three_ball_patterns.items(), key=lambda x: x[1], reverse=True)[:5]:
                if count > 1:
                    print(f"    {pattern:40} | {count:2} times")
        
        # 5. Odds Analysis
        print(f"\n{'─'*70}")
        print("  💰 ODDS ANALYSIS")
        print(f"{'─'*70}")
        
        odds_by_result = defaultdict(list)
        
        for row in completed_balls:
            result = row['result'].strip()
            
            result_mapping = {
                "0 RUN": "0_Runs",
                "1 RUN": "1_Runs",
                "2 RUN": "2_Runs",
                "3 RUN": "3_Runs",
                "4 RUN": "4_Runs",
                "6 RUN": "6_Runs",
                "BOUNDARY": "Boundary",
                "WICKET": "Wicket",
                "CAUGHT": "Wicket",  # Wicket type
                "BOWLED": "Wicket",  # Wicket type
                "LBW": "Wicket",     # Wicket type
                "RUN OUT": "Wicket", # Wicket type
                "STUMPED": "Wicket", # Wicket type
                "EXTRA": "Extra_Runs",
                "EXTRA RUN": "Extra_Runs",
                "EXTRA RUNS": "Extra_Runs",
                "WIDE": "Extra_Runs",     # Extra runs type
                "NO BALL": "Extra_Runs",  # Extra runs type
                "NOBALL": "Extra_Runs",   # Extra runs type (alternate format)
                "NB": "Extra_Runs",       # Extra runs type (short form)
                "WD": "Extra_Runs",       # Extra runs type (short form)
                "BYE": "Extra_Runs",      # Extra runs type
                "LEG BYE": "Extra_Runs",  # Extra runs type
                "BYES": "Extra_Runs",     # Extra runs type
                "LEG BYES": "Extra_Runs"  # Extra runs type
            }
            
            odds_column = result_mapping.get(result.upper())
            if odds_column and row.get(odds_column):
                try:
                    odds_value = float(row[odds_column])
                    odds_by_result[result].append(odds_value)
                except:
                    pass
        
        print("  Average Odds When Result Occurred:")
        for result in result_counts.keys():
            if result in odds_by_result and odds_by_result[result]:
                avg_odds = sum(odds_by_result[result]) / len(odds_by_result[result])
                print(f"    {result:12} | Avg Odds: {avg_odds:.2f}")
        
        # 6. PREDICTION ENGINE - VMM (Variable-Order Markov Model)
        print(f"\n{'─'*70}")
        print("  🔮 PREDICTION ENGINE (VMM - Adaptive Order Selection)")
        print(f"{'─'*70}")
        
        total_balls = len(results)
        print(f"  Total Data: {total_balls} balls")
        
        # Determine mode based on data size
        if total_balls < 100:
            print(f"  Mode: BASIC (Building patterns...)")
            max_order = 2
        elif total_balls < 500:
            print(f"  Mode: INTERMEDIATE (Up to 3-Ball patterns)")
            max_order = 3
        elif total_balls < 2000:
            print(f"  Mode: ADVANCED (Up to 4-Ball patterns)")
            max_order = 4
        else:
            print(f"  Mode: EXPERT (Up to 5-Ball patterns)")
            max_order = 5
        
        # Build all models (1-Ball through max_order)
        models = {}
        
        # 1-Ball model
        models[1] = {}
        for i in range(len(results) - 1):
            current = results[i]
            next_result = results[i + 1]
            if current not in models[1]:
                models[1][current] = []
            models[1][current].append(next_result)
        
        # 2-Ball through max_order models
        for order in range(2, min(max_order + 1, len(results))):
            models[order] = {}
            for i in range(len(results) - order):
                pattern = "→".join(results[i:i+order])
                next_result = results[i + order]
                if pattern not in models[order]:
                    models[order][pattern] = []
                models[order][pattern].append(next_result)
        
        # Overall frequency (fallback)
        overall_freq = Counter(results)
        
        # VMM PREDICTION LOGIC - Evaluate all orders and pick the best
        last_result = results[-1]
        prediction = None
        confidence = 0
        order_used = 0
        strategy_used = ""
        pattern_occurrences = 0
        
        # Minimum occurrences threshold based on data size
        if total_balls < 100:
            min_occurrences = 2
            min_confidence = 30
        elif total_balls < 500:
            min_occurrences = 3
            min_confidence = 35
        else:
            min_occurrences = 3
            min_confidence = 40
        
        # Try from highest order down to lowest
        candidates = []  # Store all viable predictions
        
        for order in range(min(max_order, len(results)), 0, -1):
            if len(results) >= order:
                pattern = "→".join(results[-order:])
                
                if pattern in models[order]:
                    following = models[order][pattern]
                    occurrences = len(following)
                    
                    if occurrences >= min_occurrences:
                        next_prob = Counter(following)
                        most_likely = next_prob.most_common(1)[0]
                        pred_confidence = (most_likely[1] / occurrences) * 100
                        
                        # Add to candidates if meets minimum confidence
                        if pred_confidence >= min_confidence:
                            candidates.append({
                                'order': order,
                                'pattern': pattern,
                                'prediction': most_likely[0],
                                'confidence': pred_confidence,
                                'occurrences': occurrences,
                                'distribution': next_prob
                            })
        
        # Select the best candidate (highest order with good confidence)
        if candidates:
            # Pick highest order candidate
            best = candidates[0]
            prediction = best['prediction']
            confidence = best['confidence']
            order_used = best['order']
            pattern_occurrences = best['occurrences']
            strategy_used = f"{order_used}-Ball VMM"
            
            # Display pattern based on order
            if order_used == 1:
                print(f"\n  Last Ball: {results[-1]}")
            elif order_used == 2:
                print(f"\n  Last 2 Balls: {results[-2]} → {results[-1]}")
            elif order_used == 3:
                print(f"\n  Last 3 Balls: {results[-3]} → {results[-2]} → {results[-1]}")
            elif order_used == 4:
                print(f"\n  Last 4 Balls: {results[-4]} → {results[-3]} → {results[-2]} → {results[-1]}")
            elif order_used == 5:
                print(f"\n  Last 5 Balls: {results[-5]} → {results[-4]} → {results[-3]} → {results[-2]} → {results[-1]}")
            
            print(f"  🎯 PREDICTION: {prediction} (Confidence: {confidence:.1f}%)")
            print(f"  Strategy: {strategy_used} (Pattern seen {pattern_occurrences} times)")
            
            # Show why this order was selected
            if len(candidates) > 1:
                print(f"\n  🧠 VMM Analysis: Evaluated {len(candidates)} viable orders")
                print(f"     Selected {order_used}-Ball (highest order with sufficient data)")
            
            print(f"\n  Historical data after '{best['pattern']}':")
            for next_res, count in best['distribution'].most_common()[:5]:
                prob = (count / pattern_occurrences) * 100
                bar = '█' * int(prob / 3)
                print(f"    {next_res:12} | {prob:5.1f}% ({count}/{pattern_occurrences}) | {bar}")
            
            # Show alternative orders considered (if any)
            if len(candidates) > 1:
                print(f"\n  📊 Other orders evaluated:")
                for alt in candidates[1:4]:  # Show up to 3 alternatives
                    print(f"     {alt['order']}-Ball: {alt['prediction']} ({alt['confidence']:.1f}% confidence, {alt['occurrences']} occurrences)")
        
        # Fallback to overall frequency
        if not prediction:
            most_common = overall_freq.most_common(1)[0]
            prediction = most_common[0]
            confidence = (most_common[1] / len(results)) * 100
            strategy_used = "Overall Frequency (Fallback)"
            order_used = 0
            
            print(f"\n  ⚠️ No patterns meet VMM thresholds")
            print(f"  Last Result: {last_result}")
            print(f"  🎯 FALLBACK PREDICTION: {prediction} (Frequency: {confidence:.1f}%)")
            print(f"  Strategy: {strategy_used}")
            print(f"  Reason: Need {min_occurrences}+ occurrences and {min_confidence}%+ confidence")
        
        if not prediction:
            print(f"  ⚠ Not enough data for prediction")
        
        # 7. CREATE EXCEL FILE WITH PREDICTIONS
        print(f"\n{'─'*70}")
        print("  📊 CREATING EXCEL FILE WITH PREDICTIONS")
        print(f"{'─'*70}")
        
        # Create Excel workbook
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Ball by Ball Analysis"
        
        # Define styles
        header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF", size=11)
        prediction_fill = PatternFill(start_color="90EE90", end_color="90EE90", fill_type="solid")
        prediction_font = Font(bold=True, color="006400")
        result_fill = PatternFill(start_color="FFD700", end_color="FFD700", fill_type="solid")
        correct_fill = PatternFill(start_color="00FF00", end_color="00FF00", fill_type="solid")
        wrong_fill = PatternFill(start_color="FF6B6B", end_color="FF6B6B", fill_type="solid")
        
        border = Border(
            left=Side(style='thin'),
            right=Side(style='thin'),
            top=Side(style='thin'),
            bottom=Side(style='thin')
        )
        
        # Create headers
        headers = list(fieldnames) + ['Next_Ball_Prediction', 'Confidence', 'Match_Status', 
                                       'Last_10_Balls_Pattern', '10_Ball_Frequency', '10_Ball_Last_Seen']
        
        for col_num, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col_num)
            cell.value = header
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal='center', vertical='center')
            cell.border = border
        
        # Build pattern tracking dictionary for 10-ball patterns
        pattern_10_history = {}  # {pattern: [(row_num, timestamp), ...]}
        
        # Pre-process all rows to build pattern history
        for idx, row in enumerate(rows):
            results_up_to_now = []
            for prev_row in rows[:idx+1]:
                prev_result = prev_row.get('result', '').strip()
                if prev_result:
                    results_up_to_now.append(prev_result)
            
            timestamp = row.get('timestamp', '')
            
            # Track 10-ball patterns
            if len(results_up_to_now) >= 10:
                pattern_10 = "→".join(results_up_to_now[-10:])
                if pattern_10 not in pattern_10_history:
                    pattern_10_history[pattern_10] = []
                pattern_10_history[pattern_10].append((idx + 2, timestamp))  # +2 because Excel starts at row 2
        
        # Add data rows with predictions
        for row_num, row in enumerate(rows, 2):
            # Add original data
            for col_num, field in enumerate(fieldnames, 1):
                cell = ws.cell(row=row_num, column=col_num)
                cell.value = row.get(field, '')
                cell.border = border
                cell.alignment = Alignment(horizontal='center', vertical='center')
                
                # Highlight result column
                if field == 'result' and row.get('result', '').strip():
                    cell.fill = result_fill
            
            # Add prediction
            pred_col = len(fieldnames) + 1
            conf_col = len(fieldnames) + 2
            match_col = len(fieldnames) + 3
            pattern_10_col = len(fieldnames) + 4
            freq_10_col = len(fieldnames) + 5
            last_seen_10_col = len(fieldnames) + 6
            
            current_result = row.get('result', '').strip()
            
            if current_result:
                # This ball has a result - predict what comes NEXT using VMM
                # Use 1-Ball model for Excel (simple and consistent)
                if current_result in models[1]:
                    following = models[1][current_result]
                    pred_counter = Counter(following)
                    most_likely = pred_counter.most_common(1)[0]
                    
                    pred_cell = ws.cell(row=row_num, column=pred_col)
                    pred_cell.value = most_likely[0]
                    pred_cell.fill = prediction_fill
                    pred_cell.font = prediction_font
                    pred_cell.border = border
                    pred_cell.alignment = Alignment(horizontal='center', vertical='center')
                    
                    conf_cell = ws.cell(row=row_num, column=conf_col)
                    conf_value = (most_likely[1] / len(following)) * 100
                    conf_cell.value = f"{conf_value:.1f}%"
                    conf_cell.border = border
                    conf_cell.alignment = Alignment(horizontal='center', vertical='center')
                    
                    # Check if prediction matched (compare with next row's result)
                    if row_num - 2 < len(rows) - 1:  # Not the last row
                        next_row_result = rows[row_num - 1].get('result', '').strip()
                        if next_row_result:
                            match_cell = ws.cell(row=row_num, column=match_col)
                            if most_likely[0] == next_row_result:
                                match_cell.value = "✓ MATCHED"
                                match_cell.fill = correct_fill
                                match_cell.font = Font(bold=True, color="006400")
                            else:
                                match_cell.value = f"✗ Got: {next_row_result}"
                                match_cell.fill = wrong_fill
                                match_cell.font = Font(bold=True, color="8B0000")
                            match_cell.border = border
                            match_cell.alignment = Alignment(horizontal='center', vertical='center')
                        else:
                            # Next ball is being played right now
                            match_cell = ws.cell(row=row_num, column=match_col)
                            match_cell.value = "⏳ WAITING..."
                            match_cell.fill = PatternFill(start_color="FFA500", end_color="FFA500", fill_type="solid")
                            match_cell.font = Font(bold=True, color="FFFFFF")
                            match_cell.border = border
                            match_cell.alignment = Alignment(horizontal='center', vertical='center')
            else:
                # This is the current ball (no result yet)
                if prediction:
                    pred_cell = ws.cell(row=row_num, column=pred_col)
                    pred_cell.value = f"🎯 {prediction}"
                    pred_cell.fill = PatternFill(start_color="FFD700", end_color="FFD700", fill_type="solid")
                    pred_cell.font = Font(bold=True, color="FF0000", size=13)
                    pred_cell.border = border
                    pred_cell.alignment = Alignment(horizontal='center', vertical='center')
                    
                    conf_cell = ws.cell(row=row_num, column=conf_col)
                    conf_cell.value = f"{confidence:.1f}%"
                    conf_cell.fill = PatternFill(start_color="FFD700", end_color="FFD700", fill_type="solid")
                    conf_cell.font = Font(bold=True, color="FF0000")
                    conf_cell.border = border
                    conf_cell.alignment = Alignment(horizontal='center', vertical='center')
                    
                    match_cell = ws.cell(row=row_num, column=match_col)
                    match_cell.value = "⏳ LIVE NOW"
                    match_cell.fill = PatternFill(start_color="FFD700", end_color="FFD700", fill_type="solid")
                    match_cell.font = Font(bold=True, color="FF0000")
                    match_cell.border = border
                    match_cell.alignment = Alignment(horizontal='center', vertical='center')
            
            # Add 10-Ball and 20-Ball Pattern columns
            # Get all results up to this row
            results_up_to_now = []
            for prev_row in rows[:row_num-1]:
                prev_result = prev_row.get('result', '').strip()
                if prev_result:
                    results_up_to_now.append(prev_result)
            
            # 10-Ball Pattern
            if len(results_up_to_now) >= 10:
                last_10 = results_up_to_now[-10:]
                pattern_10_str = "→".join(last_10)
                
                # Pattern column
                pattern_10_cell = ws.cell(row=row_num, column=pattern_10_col)
                pattern_10_cell.value = " → ".join(last_10)
                pattern_10_cell.border = border
                pattern_10_cell.alignment = Alignment(horizontal='left', vertical='center', wrap_text=True)
                pattern_10_cell.font = Font(size=9)
                
                # Frequency column - count how many times this pattern appeared BEFORE this row
                if pattern_10_str in pattern_10_history:
                    occurrences_before = [r for r, t in pattern_10_history[pattern_10_str] if r < row_num]
                    freq_count = len(occurrences_before)
                    
                    freq_10_cell = ws.cell(row=row_num, column=freq_10_col)
                    freq_10_cell.value = freq_count
                    freq_10_cell.border = border
                    freq_10_cell.alignment = Alignment(horizontal='center', vertical='center')
                    
                    # Highlight if pattern seen before
                    if freq_count > 0:
                        freq_10_cell.fill = PatternFill(start_color="FFEB9C", end_color="FFEB9C", fill_type="solid")
                        freq_10_cell.font = Font(bold=True, color="9C6500")
                    
                    # Last seen column
                    if freq_count > 0:
                        last_seen_row = occurrences_before[-1]
                        last_seen_timestamp = [t for r, t in pattern_10_history[pattern_10_str] if r == last_seen_row][0]
                        
                        last_seen_10_cell = ws.cell(row=row_num, column=last_seen_10_col)
                        last_seen_10_cell.value = f"Row {last_seen_row} ({last_seen_timestamp})"
                        last_seen_10_cell.border = border
                        last_seen_10_cell.alignment = Alignment(horizontal='left', vertical='center')
                        last_seen_10_cell.font = Font(size=9, color="0066CC")
                    else:
                        last_seen_10_cell = ws.cell(row=row_num, column=last_seen_10_col)
                        last_seen_10_cell.value = "First time"
                        last_seen_10_cell.border = border
                        last_seen_10_cell.alignment = Alignment(horizontal='center', vertical='center')
                        last_seen_10_cell.font = Font(size=9, italic=True, color="999999")
            elif len(results_up_to_now) > 0:
                pattern_10_cell = ws.cell(row=row_num, column=pattern_10_col)
                pattern_10_cell.value = " → ".join(results_up_to_now)
                pattern_10_cell.border = border
                pattern_10_cell.alignment = Alignment(horizontal='left', vertical='center', wrap_text=True)
                pattern_10_cell.font = Font(size=9, color="999999")
                
                freq_10_cell = ws.cell(row=row_num, column=freq_10_col)
                freq_10_cell.value = "N/A"
                freq_10_cell.border = border
                freq_10_cell.alignment = Alignment(horizontal='center', vertical='center')
                freq_10_cell.font = Font(size=9, color="999999")
                
                last_seen_10_cell = ws.cell(row=row_num, column=last_seen_10_col)
                last_seen_10_cell.value = "N/A"
                last_seen_10_cell.border = border
                last_seen_10_cell.alignment = Alignment(horizontal='center', vertical='center')
                last_seen_10_cell.font = Font(size=9, color="999999")
        
        # Auto-adjust column widths
        for col in range(1, len(headers) + 1):
            if col == pattern_10_col:
                ws.column_dimensions[get_column_letter(col)].width = 50  # Wider for 10-ball pattern
            elif col == freq_10_col:
                ws.column_dimensions[get_column_letter(col)].width = 18  # 10-ball frequency
            elif col == last_seen_10_col:
                ws.column_dimensions[get_column_letter(col)].width = 30  # 10-ball last seen
            else:
                ws.column_dimensions[get_column_letter(col)].width = 15
        
        # Save Excel file
        excel_filename = csv_filename.replace('.csv', '_analysis.xlsx')
        wb.save(excel_filename)
        
        print(f"  ✅ Excel file created: {excel_filename}")
        print(f"  ✅ Original CSV remains unchanged!")
        
        # 8. Prediction Accuracy (VMM-based)
        print(f"\n{'─'*70}")
        print("  📊 PREDICTION ACCURACY (VMM)")
        print(f"{'─'*70}")
        
        correct_predictions = 0
        total_predictions = 0
        order_stats = {1: {'correct': 0, 'total': 0}, 
                       2: {'correct': 0, 'total': 0}, 
                       3: {'correct': 0, 'total': 0},
                       4: {'correct': 0, 'total': 0},
                       5: {'correct': 0, 'total': 0}}
        
        # Test VMM on historical data
        for i in range(len(results) - 1):
            next_result = results[i + 1]
            
            # Try to predict using VMM logic
            predicted = None
            pred_order = 0
            
            # Try from highest order down
            for order in range(min(max_order, i + 1), 0, -1):
                if i >= order - 1:
                    pattern = "→".join(results[i - order + 1:i + 1])
                    
                    if pattern in models[order]:
                        following = models[order][pattern]
                        if len(following) >= min_occurrences:
                            pred_counter = Counter(following)
                            most_likely = pred_counter.most_common(1)[0]
                            pred_confidence = (most_likely[1] / len(following)) * 100
                            
                            if pred_confidence >= min_confidence:
                                predicted = most_likely[0]
                                pred_order = order
                                break
            
            # If we made a prediction, check accuracy
            if predicted:
                total_predictions += 1
                if predicted == next_result:
                    correct_predictions += 1
                    if pred_order in order_stats:
                        order_stats[pred_order]['correct'] += 1
                
                if pred_order in order_stats:
                    order_stats[pred_order]['total'] += 1
        
        if total_predictions > 0:
            accuracy = (correct_predictions / total_predictions) * 100
            print(f"  Overall VMM Accuracy: {accuracy:.1f}%")
            print(f"  Correct: {correct_predictions}/{total_predictions}")
            
            if accuracy >= 40:
                print(f"  ✅ Good prediction model!")
            elif accuracy >= 25:
                print(f"  ⚠️ Moderate prediction model")
            else:
                print(f"  ❌ Needs more data for better predictions")
            
            # Show accuracy by order
            print(f"\n  Accuracy by Order:")
            for order in range(1, max_order + 1):
                if order_stats[order]['total'] > 0:
                    order_acc = (order_stats[order]['correct'] / order_stats[order]['total']) * 100
                    print(f"    {order}-Ball: {order_acc:.1f}% ({order_stats[order]['correct']}/{order_stats[order]['total']} predictions)")
        else:
            print(f"  ⚠️ Not enough data for accuracy calculation")
        
        # 9. Hot and Cold
        print(f"\n{'─'*70}")
        print("  🌡️  HOT & COLD ANALYSIS (Last 20 Balls)")
        print(f"{'─'*70}")
        
        last_20 = results[-20:] if len(results) >= 20 else results
        recent_counts = Counter(last_20)
        
        print("  Hot (Most Frequent in Last 20):")
        for result, count in recent_counts.most_common(3):
            print(f"    {result:12} | {count} times")
        
        print("\n  Cold (Least Frequent in Last 20):")
        all_possible_results = set(result_counts.keys())
        for result in all_possible_results:
            if result not in recent_counts:
                print(f"    {result:12} | 0 times (Not seen recently!)")
        
        # 10. Volatility
        print(f"\n{'─'*70}")
        print("  📊 VOLATILITY ANALYSIS")
        print(f"{'─'*70}")
        
        changes = sum(1 for i in range(len(results) - 1) if results[i] != results[i + 1])
        volatility = (changes / (len(results) - 1)) * 100 if len(results) > 1 else 0
        
        print(f"  Result Changes: {changes}/{len(results)-1} transitions")
        print(f"  Volatility Score: {volatility:.1f}%")
        
        if volatility > 80:
            print("  ⚡ HIGH VOLATILITY - Results change frequently")
        elif volatility > 50:
            print("  📈 MODERATE VOLATILITY - Balanced mix")
        else:
            print("  🎯 LOW VOLATILITY - Results tend to repeat")
        
        print(f"\n{'='*70}\n")
        
    except FileNotFoundError:
        print(f"  ❌ Error: CSV file '{csv_filename}' not found!")
    except Exception as e:
        print(f"  ❌ Error analyzing patterns: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    import sys
    
    csv_file = "ball_by_ball_data.csv"
    
    if len(sys.argv) > 1:
        csv_file = sys.argv[1]
    
    print(f"\n🔍 Analyzing patterns from: {csv_file}\n")
    analyze_patterns(csv_file)