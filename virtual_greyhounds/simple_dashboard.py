#!/usr/bin/env python3
"""
Simple Race Dashboard - Combines race data with results
Creates both CSV and colored Excel files
"""

import csv
import os
from datetime import datetime
from math import gcd
from fractions import Fraction

# Try to import openpyxl for Excel support
try:
    from openpyxl import Workbook
    from openpyxl.styles import PatternFill, Font
    EXCEL_AVAILABLE = True
except ImportError:
    EXCEL_AVAILABLE = False

print("=== Starting Simple Race Dashboard ===")

def convert_to_decimal(odds_str):
    """Convert fractional odds to decimal format"""
    try:
        if not odds_str or odds_str == '-' or odds_str == '':
            return odds_str
        
        odds_str = str(odds_str).strip()
        
        # If it's in fractional format (contains '/'), convert to decimal
        if '/' in odds_str:
            parts = odds_str.split('/')
            if len(parts) == 2:
                try:
                    numerator = float(parts[0])
                    denominator = float(parts[1])
                    if denominator > 0:
                        # Convert fraction to decimal (5/2 = 2.5)
                        decimal_value = numerator / denominator
                        return f"{decimal_value:.2f}".rstrip('0').rstrip('.')
                except ValueError:
                    pass
        
        # If it's already a decimal, validate and format
        try:
            decimal_odds = float(odds_str)
            if decimal_odds >= 0:
                return f"{decimal_odds:.2f}".rstrip('0').rstrip('.')
        except ValueError:
            pass
        
        # If it's in format like "5-2" or "5 to 2", convert to decimal
        for separator in ['-', ' to ', ' TO ', ':']:
            if separator in odds_str:
                parts = odds_str.split(separator)
                if len(parts) == 2:
                    try:
                        num = float(parts[0].strip())
                        den = float(parts[1].strip())
                        if den > 0:
                            decimal_value = num / den
                            return f"{decimal_value:.2f}".rstrip('0').rstrip('.')
                    except ValueError:
                        pass
        
        # If it's "evens" or "even", return 1.0
        if odds_str.lower() in ['evens', 'even', 'evs']:
            return "1"
        
        # Return original if can't convert
        return odds_str
        
    except Exception:
        return odds_str

def create_colored_excel(dashboard_rows, headers):
    """Create Excel file with colored rows for winners"""
    try:
        wb = Workbook()
        ws = wb.active
        ws.title = "Race Dashboard"
        
        # Define colors
        colors = {
            'gold': PatternFill(start_color='FFD700', end_color='FFD700', fill_type='solid'),      # Gold for 1st
            'silver': PatternFill(start_color='C0C0C0', end_color='C0C0C0', fill_type='solid'),   # Silver for 2nd  
            'bronze': PatternFill(start_color='CD7F32', end_color='CD7F32', fill_type='solid'),   # Bronze for 3rd
            'placed': PatternFill(start_color='E6F3FF', end_color='E6F3FF', fill_type='solid'),   # Light blue for 4th-6th
            'ran': PatternFill(start_color='F0F0F0', end_color='F0F0F0', fill_type='solid'),      # Light gray for others
        }
        
        # Header font
        header_font = Font(bold=True)
        
        # Write headers
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col, value=header)
            cell.font = header_font
        
        # Write data with colors
        for row_idx, row_data in enumerate(dashboard_rows, 2):  # Start from row 2
            position = row_data.get('position', '')
            
            # Determine row color
            fill_color = None
            if position:
                try:
                    pos_num = int(position)
                    if pos_num == 1:
                        fill_color = colors['gold']
                    elif pos_num == 2:
                        fill_color = colors['silver']
                    elif pos_num == 3:
                        fill_color = colors['bronze']
                    elif pos_num <= 6:
                        fill_color = colors['placed']
                    else:
                        fill_color = colors['ran']
                except ValueError:
                    pass
            
            # Write row data (only for headers that are included)
            for col_idx, header in enumerate(headers, 1):
                value = row_data.get(header, '')
                
                # Convert odds to decimal format for Excel
                if header == 'odds':
                    value = convert_to_decimal(value)
                
                cell = ws.cell(row=row_idx, column=col_idx, value=value)
                
                # Apply color to entire row if winner
                if fill_color:
                    cell.fill = fill_color
        
        # Auto-adjust column widths
        for column in ws.columns:
            max_length = 0
            column_letter = column[0].column_letter
            for cell in column:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = min(max_length + 2, 50)  # Cap at 50 characters
            ws.column_dimensions[column_letter].width = adjusted_width
        
        # Save the workbook
        wb.save(OUTPUT_EXCEL)
        print(f"✓ Created colored Excel file: {OUTPUT_EXCEL}")
        print("  📊 Excluded technical columns: scrape_timestamp, match_confidence, race_datetime_full")
        print("  🥇 Gold rows = 1st place")
        print("  🥈 Silver rows = 2nd place") 
        print("  🥉 Bronze rows = 3rd place")
        print("  💙 Light blue rows = 4th-6th place")
        print("  ⚪ Light gray rows = other finishers")
        
    except Exception as e:
        print(f"ERROR creating Excel file: {e}")
        print("Make sure openpyxl is installed: pip install openpyxl")

# Configuration
RACE_DATA_FILE = "continuous_race_data/continuous_race_data.csv"
RESULTS_DIR = "ranked_results"
OUTPUT_CSV = "race_dashboard.csv"
OUTPUT_EXCEL = "race_dashboard.xlsx"

def main():
    print(f"1. Checking if race data file exists: {RACE_DATA_FILE}")
    
    if not os.path.exists(RACE_DATA_FILE):
        print(f"ERROR: Race data file not found: {RACE_DATA_FILE}")
        return
    
    print("✓ Race data file found")
    
    print(f"2. Checking if results directory exists: {RESULTS_DIR}")
    
    if not os.path.exists(RESULTS_DIR):
        print(f"⚠️  Results directory not found: {RESULTS_DIR}")
        print("   Creating empty results directory...")
        os.makedirs(RESULTS_DIR, exist_ok=True)
        print("   Dashboard will show race data without results")
    else:
        print("✓ Results directory found")
    
    # Load race data
    print("3. Loading race data...")
    race_data = {}
    
    try:
        with open(RACE_DATA_FILE, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            row_count = 0
            for row in reader:
                race_key = row['race_datetime_full']
                if race_key not in race_data:
                    race_data[race_key] = {
                        'race_info': row,
                        'runners': []
                    }
                race_data[race_key]['runners'].append(row)
                row_count += 1
        
        print(f"✓ Loaded {row_count} race entries into {len(race_data)} races")
        
    except Exception as e:
        print(f"ERROR loading race data: {e}")
        return
    
    # Load results data
    print("4. Loading results data...")
    results_data = {}
    
    try:
        csv_files = [f for f in os.listdir(RESULTS_DIR) if f.endswith('.csv')]
        print(f"Found {len(csv_files)} CSV files in results directory")
        
        if len(csv_files) == 0:
            print("   No result files found - dashboard will show race data only")
        else:
            for csv_file in csv_files:
                file_path = os.path.join(RESULTS_DIR, csv_file)
                print(f"  Loading: {csv_file}")
                
                with open(file_path, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        race_key = f"{row['Date']} {row['Race Time']}"
                        if race_key not in results_data:
                            results_data[race_key] = []
                        results_data[race_key].append(row)
        
        print(f"✓ Loaded results for {len(results_data)} races")
        
    except Exception as e:
        print(f"⚠️  Warning loading results data: {e}")
        print("   Continuing with race data only...")
        results_data = {}
    
    # Create race signatures to detect same runner combinations
    print("5. Analyzing race compositions...")
    race_signatures = {}
    race_history = {}
    
    # First pass: create signatures for each race
    for race_key, race_info in race_data.items():
        # Create signature from sorted runner names
        runner_names = sorted([runner['runner_name'] for runner in race_info['runners']])
        signature = "|".join(runner_names)
        
        race_date = race_info['runners'][0]['race_date']
        race_time = race_info['runners'][0]['race_time']
        scrape_time = race_info['runners'][0]['scrape_timestamp']
        
        if signature not in race_signatures:
            race_signatures[signature] = []
        
        race_signatures[signature].append({
            'race_key': race_key,
            'race_date': race_date,
            'race_time': race_time,
            'scrape_timestamp': scrape_time,
            'meeting_name': race_info['runners'][0]['meeting_name']
        })
    
    # Sort each signature group by date/time to find earliest occurrence
    for signature, races in race_signatures.items():
        races.sort(key=lambda x: (x['race_date'], x['race_time']))
        
        # Mark which races came before
        for i, race in enumerate(races):
            if i == 0:
                # First occurrence
                race_history[race['race_key']] = {
                    'seen_before': 'No',
                    'first_seen_date': '',
                    'first_seen_time': '',
                    'times_seen': len(races)
                }
            else:
                # Subsequent occurrences
                first_race = races[0]
                race_history[race['race_key']] = {
                    'seen_before': 'Yes',
                    'first_seen_date': first_race['race_date'],
                    'first_seen_time': first_race['race_time'],
                    'times_seen': len(races)
                }
    
    print("6. Creating combined dashboard...")
    dashboard_rows = []
    
    for race_key, race_info in race_data.items():
        has_results = race_key in results_data
        results = results_data.get(race_key, [])
        
        # Get race history info
        history = race_history.get(race_key, {
            'seen_before': 'No',
            'first_seen_date': '',
            'first_seen_time': '',
            'times_seen': 1
        })
        
        # Create result lookup
        result_lookup = {}
        if has_results:
            for result in results:
                runner_key = f"{result['Runner Number']}:{result['Runner Name']}"
                result_lookup[runner_key] = result
        
        # Create dashboard rows for each runner
        for runner in race_info['runners']:
            runner_key = f"{runner['runner_number']}:{runner['runner_name']}"
            result = result_lookup.get(runner_key, {})
            
            position = result.get('Position', '')
            color_code = "default"
            
            if position:
                try:
                    pos_num = int(position)
                    if pos_num == 1:
                        color_code = "gold"
                    elif pos_num == 2:
                        color_code = "silver"
                    elif pos_num == 3:
                        color_code = "bronze"
                    elif pos_num <= 6:
                        color_code = "placed"
                    else:
                        color_code = "ran"
                except ValueError:
                    pass
            
            row = {
                'race_datetime_full': race_key,
                'race_date': runner['race_date'],
                'race_time': runner['race_time'],
                'meeting_name': runner['meeting_name'],
                'race_info': runner['race_info'],
                'runner_number': runner['runner_number'],
                'runner_name': runner['runner_name'],
                'trainer_name': runner['trainer_name'],
                'odds': convert_to_decimal(runner['odds']),  # Convert odds to decimal format
                'has_results': 'Yes' if has_results else 'No',
                'position': position,
                'color_code': color_code,
                'match_confidence': result.get('Match Confidence', ''),
                'scrape_timestamp': runner['scrape_timestamp'],
                'seen_before': history['seen_before'],
                'first_seen_date': history['first_seen_date'],
                'first_seen_time': history['first_seen_time'],
                'times_seen': history['times_seen']
            }
            dashboard_rows.append(row)
    
    print(f"✓ Created {len(dashboard_rows)} dashboard entries")
    
    # Export to CSV
    print(f"6. Exporting to {OUTPUT_CSV}...")
    
    try:
        headers = [
            'race_datetime_full', 'race_date', 'race_time', 'meeting_name', 'race_info',
            'runner_number', 'runner_name', 'trainer_name', 'odds',
            'has_results', 'position', 'color_code', 'match_confidence', 'scrape_timestamp',
            'seen_before', 'first_seen_date', 'first_seen_time', 'times_seen'
        ]
        
        with open(OUTPUT_CSV, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=headers)
            writer.writeheader()
            writer.writerows(dashboard_rows)
        
        print(f"✓ Successfully exported to {OUTPUT_CSV}")
        print(f"✓ Dashboard contains {len(dashboard_rows)} entries")
        
        # Export to Excel with colors (with filtered headers)
        if EXCEL_AVAILABLE:
            print(f"7. Creating colored Excel file: {OUTPUT_EXCEL}...")
            # Create filtered headers for Excel (remove technical columns)
            excel_headers = [h for h in headers if h not in ['scrape_timestamp', 'match_confidence', 'race_datetime_full']]
            create_colored_excel(dashboard_rows, excel_headers)
        else:
            print("7. Excel export skipped (openpyxl not installed)")
            print("   To get colored Excel files, install: pip install openpyxl")
        
        # Show summary
        races_with_results = len([r for r in dashboard_rows if r['has_results'] == 'Yes'])
        total_races = len(set(r['race_datetime_full'] for r in dashboard_rows))
        winners = len([r for r in dashboard_rows if r['position'] and r['position'] != ''])
        repeat_races = len([r for r in dashboard_rows if r['seen_before'] == 'Yes'])
        
        print(f"\n=== SUMMARY ===")
        print(f"Total races: {total_races}")
        print(f"Races with results: {races_with_results}")
        print(f"Total runners: {len(dashboard_rows)}")
        print(f"Runners with positions: {winners}")
        print(f"Repeat race compositions: {repeat_races} runners in races seen before")
        print(f"CSV file: {OUTPUT_CSV}")
        if EXCEL_AVAILABLE:
            print(f"Excel file: {OUTPUT_EXCEL} (with colored rows for winners)")
        
        # Show sample race times for debugging
        # Only show debug info if no matches found and we have results data
        if races_with_results == 0 and len(results_data) > 0:
            print(f"\n=== DEBUG INFO ===")
            print("Sample race times from race data:")
            sample_races = list(race_data.keys())[:3]
            for race in sample_races:
                print(f"  {race}")
            
            print("Sample race times from results data:")
            sample_results = list(results_data.keys())[:3]
            for result in sample_results:
                print(f"  {result}")
            
            print(f"No matches found - races and results are from different time periods.")
        elif len(results_data) == 0:
            print(f"\n=== INFO ===")
            print("No results data available yet.")
            print("Excel file created with race data only - results will be added when available.")
        
    except Exception as e:
        print(f"ERROR exporting dashboard: {e}")
        return

if __name__ == "__main__":
    main()