"""
Selenium-based Match Results Scraper for Paddy Power Virtual Football World Cup
Uses Firefox for better video codec support

This script:
1. Opens the Paddy Power football stream in Firefox
2. Takes screenshots at intervals
3. Uses OCR (pytesseract) to detect the RESULTS screen
4. Extracts match result (teams + score) from the banner
5. Saves results to a CSV file

Requirements:
    pip install selenium webdriver-manager pytesseract pillow
    # System: tesseract-ocr must be installed
    # Firefox and geckodriver are auto-managed by webdriver-manager
"""

import os
import time
import csv
import re
import platform
from datetime import datetime
from pathlib import Path
from collections import deque
from selenium import webdriver
from selenium.webdriver.firefox.service import Service
from selenium.webdriver.firefox.options import Options
from webdriver_manager.firefox import GeckoDriverManager
import pytesseract
from PIL import Image

# Windows: Set tesseract path if not in PATH
if platform.system() == 'Windows':
    tesseract_path = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
    if os.path.exists(tesseract_path):
        pytesseract.pytesseract.tesseract_cmd = tesseract_path


# ── Configuration ────────────────────────────────────────────
SCREENSHOT_DIR = Path(__file__).parent / "screenshots"
RESULTS_CSV = Path(__file__).parent / "match_results.csv"
STREAMAMG_URL = "https://paddypower.streamamg.com/football2.html"

SCREENSHOT_INTERVAL = 10   # seconds between screenshots
RESTART_TIMEOUT = 240      # 4 minutes - restart if no results for this long
WINDOW_WIDTH = 1400
WINDOW_HEIGHT = 900

# Set to True to keep all screenshots for testing/debugging OCR
# Set to False to delete screenshots after processing (production mode)
KEEP_SCREENSHOTS = True
# ─────────────────────────────────────────────────────────────


def setup_directories():
    """Create necessary directories."""
    SCREENSHOT_DIR.mkdir(exist_ok=True)


def take_screenshot(driver, filename):
    """Take a screenshot and return the path."""
    screenshot_path = SCREENSHOT_DIR / filename
    driver.save_screenshot(str(screenshot_path))
    return screenshot_path


def extract_text_from_image(image_path):
    """
    Use OCR to extract text from a screenshot.
    Returns the extracted text.
    """
    try:
        image = Image.open(image_path)
        # Convert to grayscale for better OCR
        image = image.convert('L')
        text = pytesseract.image_to_string(image)
        return text.strip()
    except Exception as e:
        print(f"Error extracting text: {e}")
        return ""


def is_results_screen(text):
    """
    Detect if the current screen shows the final match results.

    Primary check: STATION present + RESULTS (with OCR-fuzzy matching).
    Fallback check: STATION present + a score line (TEAM 2-1 or TEAM 2 1).
    This fallback catches frames where 'RESULTS' has scrolled off but
    the score banner is still visible.

    OCR often misreads RESULTS as: ResuiTs, RESUITS, RESUiTS, etc.
    """
    text_upper = text.upper()

    # STATION must be present as a reliable anchor
    if 'STATION' not in text_upper:
        return False

    # Check for RESULTS with fuzzy matching for OCR errors
    # Common misreads: L→I, L→1, L→|
    if re.search(r'R\s*E\s*S\s*U\s*[LI1|]\s*T\s*S', text_upper):
        return True
    if re.search(r'[Rr][Ee][Ss][Uu][LlIi1|][Tt][Ss]', text):
        return True

    # Fallback: STATION present + a score pattern (TEAM digit-digit or TEAM digit digit)
    # This catches screenshots 15/16 where RESULTS text isn't visible
    if re.search(r'[A-Z]{3,}\s+\d+\s*[-–—]\s*\d+', text_upper):
        return True
    if re.search(r'[A-Z]{3,}\s+\d+\s+\d+\s+[A-Z]{3,}', text_upper):
        return True

    # Fallback: STATION present + dot-separated score (OCR misreads dash as dots)
    # e.g. "ITALY 2..0" or "ITALY 2.0"
    if re.search(r'[A-Z]{3,}\s+\d+\.+\d+', text_upper):
        return True

    return False


def extract_match_time_from_ocr(text):
    """
    Extract the UK match time (e.g. '10:00') from OCR text.
    The time appears near 'STATION ROAD' in the banner.

    Handles OCR variations:
    - "10:00 STATION ROAD" (normal)
    - "10 00 STATION ROAD" (space instead of colon)
    - "1000 STATION" (no separator)

    Returns the time in HH:MM format or empty string if not found.
    """
    patterns = [
        r'(\d{1,2})\s*:\s*(\d{2})\s*STATION',     # 10:00 STATION
        r'(\d{1,2})\s+(\d{2})\s+STATION',           # 10 00 STATION
        r'(\d{2})(\d{2})\s*STATION',                 # 1000 STATION
    ]

    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            hours = int(match.group(1))
            minutes = int(match.group(2))
            if 0 <= hours <= 23 and 0 <= minutes <= 59:
                return f"{hours:02d}:{minutes:02d}"

    return ""


def parse_match_result(text):
    """
    Extract teams and score from the results banner OCR text.

    OCR produces several formats:
      1. Single line:   "BELGIUM 2-1 GERMANY"  or  "BELGIUM 2 1 GERMANY"
      2. Split lines:   "BELGIUM 2-1"  then  "GERMANY"  on next line
      3. Variations:    trailing dots/punctuation, extra spaces

    Returns dict with home_team, away_team, home_goals, away_goals
    or None if parsing fails.
    """
    # Work line-by-line to avoid matching across newlines
    lines = [l.strip() for l in text.upper().split('\n') if l.strip()]

    # Words that appear in the banner/UI but are NOT team names
    skip_words = {'PADDYPOWER', 'PADDY', 'POWER', 'STATION', 'ROAD',
                  'RESULTS', 'RESUITS', 'HALF', 'TIME', 'ODDS', 'MATCH',
                  'BETTING', 'HOME', 'TOTAL', 'GOALS', 'CORRECT', 'SCORE',
                  'MATCHBETTING', 'CORRECTSCORE', 'DRAW', 'AWAY',
                  'SISW', 'OISR', 'SN', 'LIVE', 'BET', 'FWTERMS',
                  'EWTERMS', 'TERMS', 'FORECAST', 'TRICAST'}

    def clean_team(name):
        """Strip non-alpha chars from a team name."""
        return re.sub(r'[^A-Z\s]', '', name).strip()

    def is_valid_team(name):
        """Check if a string looks like a country/team name."""
        if len(name) < 3 or not re.match(r'^[A-Z][A-Z\s]+$', name):
            return False
        # Reject if the name itself is a skip word
        if name in skip_words:
            return False
        # Reject if ANY word in the name is a skip word
        words = name.split()
        if any(w in skip_words for w in words):
            return False
        # At least one word must be 3+ chars (reject OCR noise like "OY O E")
        if not any(len(w) >= 3 for w in words):
            return False
        return True

    # ── Strategy 1: Single line — TEAM1 <score> TEAM2 ──
    for line in lines:
        # With dash: BELGIUM 2-1 GERMANY
        m = re.search(
            r'([A-Z][A-Z]{2,}(?:\s+[A-Z]{2,})*)\s+(\d+)\s*[-–—]\s*(\d+)\s+([A-Z]{2,}(?:\s+[A-Z]{2,})*)',
            line)
        if m:
            home_team = clean_team(m.group(1))
            away_team = clean_team(m.group(4))
            if is_valid_team(home_team) and is_valid_team(away_team):
                return {
                    'home_team': home_team,
                    'away_team': away_team,
                    'home_goals': int(m.group(2)),
                    'away_goals': int(m.group(3)),
                }

        # Dot-separated score: BELGIUM 2..1 GERMANY or BELGIUM 2.1 GERMANY
        m = re.search(
            r'([A-Z][A-Z]{2,}(?:\s+[A-Z]{2,})*)\s+(\d+)\.+(\d+)\s+([A-Z]{2,}(?:\s+[A-Z]{2,})*)',
            line)
        if m:
            home_team = clean_team(m.group(1))
            away_team = clean_team(m.group(4))
            if is_valid_team(home_team) and is_valid_team(away_team):
                return {
                    'home_team': home_team,
                    'away_team': away_team,
                    'home_goals': int(m.group(2)),
                    'away_goals': int(m.group(3)),
                }

        # Space-separated score: BELGIUM 2 1 GERMANY (OCR dropped the dash)
        m = re.search(
            r'([A-Z]{3,}(?:\s+[A-Z]{2,})*)\s+(\d+)\s+(\d+)\s+([A-Z]{3,}(?:\s+[A-Z]{2,})*)',
            line)
        if m:
            home_team = clean_team(m.group(1))
            away_team = clean_team(m.group(4))
            if is_valid_team(home_team) and is_valid_team(away_team):
                return {
                    'home_team': home_team,
                    'away_team': away_team,
                    'home_goals': int(m.group(2)),
                    'away_goals': int(m.group(3)),
                }

    # ── Strategy 2: Split across lines — "TEAM1 2-1" then "TEAM2" on next line ──
    for i, line in enumerate(lines):
        # Match: TEAM1 <score> at end of line (with or without dash, dots, or spaces)
        m = re.search(r'([A-Z]{3,}(?:\s+[A-Z]{2,})*)\s+(\d+)\s*[-–—]\s*(\d+)\s*[^A-Z]*$', line)
        if not m:
            m = re.search(r'([A-Z]{3,}(?:\s+[A-Z]{2,})*)\s+(\d+)\.+(\d+)\s*[^A-Z]*$', line)
        if not m:
            m = re.search(r'([A-Z]{3,}(?:\s+[A-Z]{2,})*)\s+(\d+)\s+(\d+)\s*[^A-Z]*$', line)
        if m:
            home_team = clean_team(m.group(1))
            home_goals = int(m.group(2))
            away_goals = int(m.group(3))

            if not is_valid_team(home_team):
                continue

            # Look for away team in subsequent lines (skip noise lines)
            for j in range(i + 1, min(i + 8, len(lines))):
                candidate = clean_team(lines[j])
                if is_valid_team(candidate):
                    return {
                        'home_team': home_team,
                        'away_team': candidate,
                        'home_goals': home_goals,
                        'away_goals': away_goals,
                    }

    return None


def save_results_to_csv(result, match_time):
    """
    Save a parsed match result to match_results.csv.

    Columns: match_time, home_team, away_team, home_goals, away_goals, winner, scraped_at
    """
    file_exists = RESULTS_CSV.exists()

    # Determine winner
    if result['home_goals'] > result['away_goals']:
        winner = result['home_team']
    elif result['away_goals'] > result['home_goals']:
        winner = result['away_team']
    else:
        winner = "Draw"

    # OCR time from the video stream is always UK time, no conversion needed
    today = datetime.now().strftime("%Y-%m-%d")
    match_id = f"{today}_{match_time}" if match_time else ""

    row = {
        'match_time': match_time,
        'match_id': match_id,
        'home_team': result['home_team'],
        'away_team': result['away_team'],
        'home_goals': result['home_goals'],
        'away_goals': result['away_goals'],
        'winner': winner,
        'scraped_at': datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    fieldnames = ['match_time', 'match_id', 'home_team', 'away_team',
                  'home_goals', 'away_goals', 'winner', 'scraped_at']

    with open(RESULTS_CSV, 'a', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists:
            writer.writeheader()
        writer.writerow(row)

    print(f"Saved to {RESULTS_CSV}: {row['home_team']} {row['home_goals']}-{row['away_goals']} {row['away_team']} | Winner: {winner} | Time: {match_time}")


def run_scraper_session():
    """
    Run a single scraper session.
    Returns True if should restart, False if user cancelled.
    """
    setup_directories()

    print("Starting Selenium Firefox Match Results Scraper...")
    print(f"Screenshots dir: {SCREENSHOT_DIR}")
    print(f"Results CSV: {RESULTS_CSV}")

    # Setup Firefox
    firefox_options = Options()
    firefox_options.add_argument(f"--width={WINDOW_WIDTH}")
    firefox_options.add_argument(f"--height={WINDOW_HEIGHT}")

    print("Starting Firefox browser...")
    service = Service(GeckoDriverManager().install())
    driver = webdriver.Firefox(service=service, options=firefox_options)

    screenshot_count = 0
    last_results_text = ""
    last_result_time = time.time()
    captured_match_times = deque(maxlen=10)  # avoid duplicate captures

    try:
        driver.set_window_size(WINDOW_WIDTH, WINDOW_HEIGHT)

        print(f"Navigating to: {STREAMAMG_URL}")
        driver.get(STREAMAMG_URL)

        print("Waiting 5 seconds for video to load...")
        time.sleep(5)

        print(f"Starting OCR capture — screenshots every {SCREENSHOT_INTERVAL}s")
        print(f"Auto-restart if no results for {RESTART_TIMEOUT // 60} minutes")
        print("Press Ctrl+C to stop\n")

        while True:
            # Check restart timeout
            time_since_result = time.time() - last_result_time
            if time_since_result > RESTART_TIMEOUT:
                print(f"\nNo results for {RESTART_TIMEOUT // 60} minutes. Restarting...")
                return True

            # Take screenshot
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"screenshot_{timestamp}.png"
            screenshot_path = take_screenshot(driver, filename)
            screenshot_count += 1

            # OCR
            text = extract_text_from_image(screenshot_path)

            print(f"\n--- Screenshot {screenshot_count} ({timestamp}) ---")

            if text:
                print(f"OCR preview:\n{text[:500]}")

                if is_results_screen(text) and text != last_results_text:
                    print("\nRESULTS SCREEN DETECTED!")

                    # Extract match time from banner
                    match_time = extract_match_time_from_ocr(text)
                    if match_time:
                        print(f"Match time: {match_time}")

                    # Skip if we already captured this match time
                    if match_time and match_time in captured_match_times:
                        print(f"Already captured match at {match_time}, skipping.")
                        if not KEEP_SCREENSHOTS:
                            os.remove(screenshot_path)
                        last_results_text = text
                        time.sleep(SCREENSHOT_INTERVAL)
                        continue

                    # Parse the result
                    result = parse_match_result(text)
                    if result:
                        save_results_to_csv(result, match_time)

                        if match_time:
                            captured_match_times.append(match_time)

                        # Reset timeout
                        last_result_time = time.time()

                        if not KEEP_SCREENSHOTS:
                            os.remove(screenshot_path)
                            print("Screenshot deleted (result saved to CSV)")
                        else:
                            print(f"Screenshot kept: {screenshot_path}")

                        # Cooldown to avoid duplicate captures of same results screen
                        print("Waiting 25 seconds cooldown (avoid duplicates)...")
                        time.sleep(25)
                        last_results_text = text
                        continue
                    else:
                        print("Could not parse team/score from results screen.")
                        if not KEEP_SCREENSHOTS:
                            os.remove(screenshot_path)
                            print("Screenshot deleted (unparseable results)")
                        else:
                            print(f"Screenshot kept: {screenshot_path}")

                    last_results_text = text
                else:
                    if not KEEP_SCREENSHOTS:
                        os.remove(screenshot_path)
                    print("No results detected")
            else:
                print("No text detected in screenshot")
                if not KEEP_SCREENSHOTS:
                    os.remove(screenshot_path)

            time.sleep(SCREENSHOT_INTERVAL)

    except KeyboardInterrupt:
        print("\n\nStopping scraper...")
        return False

    except Exception as e:
        print(f"\nError occurred: {e}")
        print("Will restart in 10 seconds...")
        time.sleep(10)
        return True

    finally:
        try:
            driver.quit()
        except:
            pass
        print(f"\nTotal screenshots taken: {screenshot_count}")
        print(f"Results saved to: {RESULTS_CSV}")


def main():
    """Main function with auto-restart on errors or timeout."""
    restart_count = 0

    while True:
        if restart_count > 0:
            print(f"\n{'='*60}")
            print(f"RESTART #{restart_count}")
            print(f"{'='*60}\n")

        should_restart = run_scraper_session()

        if not should_restart:
            break

        restart_count += 1
        print(f"\nRestarting scraper (attempt #{restart_count + 1})...")

    print("Scraper stopped.")


if __name__ == "__main__":
    main()
