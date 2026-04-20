"""
Paddy Power Virtual Football World Cup Scraper - Selenium Firefox Version

This script:
1. Opens Firefox browser
2. Navigates to Paddy Power Virtual Football World Cup
3. Continuously scrapes match data (teams, match odds, total goals odds, correct score odds)
4. Saves to CSV with one match per row

Requirements:
    pip install selenium webdriver-manager
"""

import time
import csv
import os
from collections import deque
from datetime import datetime
from selenium import webdriver
from selenium.webdriver.firefox.service import Service
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.firefox import GeckoDriverManager


CSV_FILE = "matches.csv"

# ── TOGGLE ──────────────────────────────────────────────────
# Set to True  → browser shows IST times, we convert to UK
# Set to False → browser already shows UK times, no conversion
BROWSER_TIME_IS_IST = True
# ────────────────────────────────────────────────────────────


def convert_ist_to_uk(time_str):
    """
    Convert IST time (HH:MM) to UK time.
    UK is 5:30 hours behind IST.
    """
    try:
        parts = time_str.strip().split(':')
        if len(parts) != 2:
            return time_str

        hours = int(parts[0])
        minutes = int(parts[1])

        # Convert to total minutes, subtract 5:30 (330 minutes)
        total_minutes = hours * 60 + minutes - 330

        # Handle day wraparound
        if total_minutes < 0:
            total_minutes += 24 * 60

        uk_hours = total_minutes // 60
        uk_minutes = total_minutes % 60

        return f"{uk_hours:02d}:{uk_minutes:02d}"
    except:
        return time_str


def save_to_csv(match_data):
    """
    Save match data to CSV with one match per row.
    Columns: match_time, match_time_uk, home_team, away_team,
             home_odds, draw_odds, away_odds,
             total_goals_0, total_goals_1, ...,
             correct_score_1-0, correct_score_2-0, ...
    """
    file_exists = os.path.isfile(CSV_FILE)

    raw_time = match_data["match_time"]

    if BROWSER_TIME_IS_IST:
        match_time_ist = raw_time
        match_time_uk = convert_ist_to_uk(raw_time)
    else:
        match_time_ist = raw_time  # already UK time
        match_time_uk = raw_time

    today = datetime.now().strftime("%Y-%m-%d")
    match_id = f"{today}_{match_time_uk}"

    row = {
        "match_time": match_time_ist,
        "match_time_uk": match_time_uk,
        "match_id": match_id,
        "scraped_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "home_team": match_data["home_team"],
        "away_team": match_data["away_team"],
        "home_odds": match_data["match_odds"].get("home", "N/A"),
        "draw_odds": match_data["match_odds"].get("draw", "N/A"),
        "away_odds": match_data["match_odds"].get("away", "N/A"),
    }

    # Add total goals odds
    for goal_entry in match_data.get("total_goals", []):
        col = f"total_goals_{goal_entry['goals']}"
        row[col] = goal_entry["odds"]

    # Add correct score odds
    for score_entry in match_data.get("correct_scores", []):
        col = f"correct_score_{score_entry['score']}"
        row[col] = score_entry["odds"]

    # Read existing file to get all column names
    existing_columns = set()
    if file_exists:
        with open(CSV_FILE, mode='r', newline='', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            existing_columns = set(reader.fieldnames or [])

    # Merge existing columns with new columns
    all_columns = existing_columns.union(set(row.keys()))

    # Sort columns logically
    base_cols = [
        "match_time", "match_time_uk", "match_id", "home_team", "away_team",
        "home_odds", "draw_odds", "away_odds", "scraped_at"
    ]

    # Separate total_goals and correct_score columns
    total_goals_cols = sorted(
        [c for c in all_columns if c.startswith("total_goals_")],
        key=lambda x: int(x.replace("total_goals_", "")) if x.replace("total_goals_", "").isdigit() else 999
    )
    correct_score_cols = sorted(
        [c for c in all_columns if c.startswith("correct_score_")]
    )

    # Any remaining columns
    known = set(base_cols + total_goals_cols + correct_score_cols)
    other_cols = sorted([c for c in all_columns if c not in known])

    fieldnames = base_cols + total_goals_cols + correct_score_cols + other_cols

    # Read existing data
    existing_rows = []
    if file_exists:
        with open(CSV_FILE, mode='r', newline='', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            existing_rows = list(reader)

    # Write all data back with updated columns
    with open(CSV_FILE, mode='w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
        writer.writeheader()

        for existing_row in existing_rows:
            writer.writerow(existing_row)

        writer.writerow(row)

    goals_count = len(match_data.get("total_goals", []))
    scores_count = len(match_data.get("correct_scores", []))
    print(f"Data saved to {CSV_FILE} | {match_data['home_team']} v {match_data['away_team']} | "
          f"Match odds: {row['home_odds']}/{row['draw_odds']}/{row['away_odds']} | "
          f"{goals_count} goal lines | {scores_count} correct scores")


# Configuration for auto-restart
RESTART_TIMEOUT = 240  # 4 minutes - restart if no new data for this long


def scrape_match_card(driver, wait):
    """
    Scrape data from the currently displayed match card.
    Returns match_data dict or None if scraping failed.
    """
    match_data = {
        "match_time": "",
        "home_team": "",
        "away_team": "",
        "match_odds": {},
        "total_goals": [],
        "correct_scores": []
    }

    # Get match title: "16:18 Nigeria v Argentina"
    # Scoped to virtuals-avb component to avoid picking up other card titles
    try:
        title_elem = wait.until(EC.presence_of_element_located(
            (By.CSS_SELECTOR, "virtuals-avb .card__title")
        ))
        title_text = title_elem.text.strip()
        print(f"  Raw title: '{title_text}'")
        # Parse: "16:18 Nigeria v Argentina" or "17:45 England v Iran"
        # Time is always HH:MM at the start
        parts = title_text.split(" ", 1)
        if len(parts) == 2 and ":" in parts[0]:
            match_data["match_time"] = parts[0]
            teams = parts[1]
            # Split on " v " to get home and away
            team_parts = teams.split(" v ")
            if len(team_parts) == 2:
                match_data["home_team"] = team_parts[0].strip()
                match_data["away_team"] = team_parts[1].strip()
            else:
                match_data["home_team"] = teams
                match_data["away_team"] = "N/A"
        else:
            match_data["match_time"] = title_text
    except Exception as e:
        print(f"  Error getting match title: {e}")
        return None

    # Get all market sections (cardItems)
    try:
        card_items = driver.find_elements(By.CSS_SELECTOR, ".virtuals-avb__card-item")
        print(f"  Found {len(card_items)} market sections")

        for card_item in card_items:
            # Get the market name from subheader
            try:
                market_name_elem = card_item.find_element(
                    By.CSS_SELECTOR, ".virtuals-sport__market-name .subheader__text--title span"
                )
                market_name = market_name_elem.text.strip()
            except:
                market_name = ""

            if market_name == "Match Odds":
                # Horizontal buttons: Home / Draw / Away
                try:
                    odds_buttons = card_item.find_elements(By.CSS_SELECTOR, ".btn-odds__label")
                    if len(odds_buttons) >= 3:
                        match_data["match_odds"] = {
                            "home": odds_buttons[0].text.strip(),
                            "draw": odds_buttons[1].text.strip(),
                            "away": odds_buttons[2].text.strip()
                        }
                        print(f"  Match Odds: Home={odds_buttons[0].text} Draw={odds_buttons[1].text} Away={odds_buttons[2].text}")
                except Exception as e:
                    print(f"  Error getting match odds: {e}")

            elif market_name == "Total Number of Goals":
                # One-column list: goal count -> odds
                try:
                    items = card_item.find_elements(By.CSS_SELECTOR, "outright-item")
                    for item in items:
                        try:
                            goals = item.find_element(By.CSS_SELECTOR, ".outright-item__runner-name").text.strip()
                            odds = item.find_element(By.CSS_SELECTOR, ".btn-odds__label").text.strip()
                            match_data["total_goals"].append({"goals": goals, "odds": odds})
                        except:
                            pass
                    print(f"  Total Goals: {len(match_data['total_goals'])} lines")
                except Exception as e:
                    print(f"  Error getting total goals: {e}")

            elif market_name == "Correct Score":
                # One-column list: score -> odds
                try:
                    items = card_item.find_elements(By.CSS_SELECTOR, "outright-item")
                    for item in items:
                        try:
                            score = item.find_element(By.CSS_SELECTOR, ".outright-item__runner-name").text.strip()
                            odds = item.find_element(By.CSS_SELECTOR, ".btn-odds__label").text.strip()
                            match_data["correct_scores"].append({"score": score, "odds": odds})
                        except:
                            pass
                    print(f"  Correct Scores: {len(match_data['correct_scores'])} lines")
                except Exception as e:
                    print(f"  Error getting correct scores: {e}")

    except Exception as e:
        print(f"  Error getting market sections: {e}")

    return match_data


def run_scraper_session():
    """
    Run a single scraper session.
    Returns True if should restart, False if user cancelled.
    """
    last_scraped_times = deque(maxlen=10)  # Only keep last 10 timestamps in memory
    last_data_time = time.time()

    # Setup Firefox options
    firefox_options = Options()
    firefox_options.add_argument("--width=1400")
    firefox_options.add_argument("--height=900")

    # Initialize Firefox driver
    print("Starting Firefox browser...")
    service = Service(GeckoDriverManager().install())
    driver = webdriver.Firefox(service=service, options=firefox_options)
    driver.set_window_size(1400, 900)

    target_url = "https://www.paddypower.com/virtuals?tab=football-world-cup"

    try:
        # Navigate to home page first to initialize session
        print("Navigating to home page first to initialize session...")
        driver.get("https://www.paddypower.com/")
        time.sleep(5)

        # Handle cookie consent if it appears
        try:
            accept_button = driver.find_element(By.ID, "onetrust-accept-btn-handler")
            if accept_button.is_displayed():
                print("Accepting cookies...")
                accept_button.click()
                time.sleep(2)
        except:
            print("Cookie handling skipped")

        # Navigate to target URL with retries
        max_retries = 3
        for attempt in range(max_retries):
            print(f"Navigating to target: {target_url} (attempt {attempt + 1}/{max_retries})...")
            driver.get(target_url)
            time.sleep(5)

            current_url = driver.current_url
            print(f"Current URL: {current_url}")

            if "virtuals" in current_url:
                print("Successfully navigated to virtuals page!")
                break

            if current_url.endswith("/bet") or current_url == "https://www.paddypower.com/":
                print("Redirected to bet/home page, retrying...")
            else:
                print(f"On unexpected page: {current_url}")
                time.sleep(2)

        # Wait a bit more for page to fully load
        time.sleep(5)

        print(f"\nAuto-refresh if no new data for {RESTART_TIMEOUT // 60} minutes")
        print(f"Browser restart after 2 consecutive refreshes without data")

        refresh_count = 0
        MAX_REFRESHES = 2

        # Main scraping loop
        while True:
            # Check if we need to refresh (no new data for too long)
            time_since_data = time.time() - last_data_time
            if time_since_data > RESTART_TIMEOUT:
                refresh_count += 1
                print(f"\nNo new data for {RESTART_TIMEOUT // 60} minutes. Refresh attempt {refresh_count}/{MAX_REFRESHES}...")

                if refresh_count >= MAX_REFRESHES:
                    print(f"Still no data after {MAX_REFRESHES} refreshes. Restarting browser...")
                    return True

                try:
                    driver.get(target_url)
                    time.sleep(5)

                    current_url = driver.current_url
                    if "virtuals" not in current_url:
                        print(f"Not on virtuals page ({current_url}). Navigating...")
                        driver.get(target_url)
                        time.sleep(5)

                    print("Page refreshed, continuing...")
                    last_data_time = time.time()
                except Exception as e:
                    print(f"Refresh failed: {e}. Restarting browser...")
                    return True

            try:
                print("\nChecking for matches...")

                # Wait for tabs to be visible
                wait = WebDriverWait(driver, 30)
                wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "abc-tab-bar.virtuals-sport__tabs")))

                # Get all time tabs — scoped to the virtuals tab bar only
                tabs = driver.find_elements(By.CSS_SELECTOR, "abc-tab-bar.virtuals-sport__tabs abc-tab")

                if len(tabs) == 0:
                    print("No match tabs found.")
                    print("Sleeping for 60 seconds...")
                    time.sleep(60)
                    continue

                print(f"Found {len(tabs)} match tabs")

                # Collect all tab times
                today = datetime.now().strftime("%Y-%m-%d")
                tab_times = []
                for tab in tabs:
                    try:
                        tab_time = tab.find_element(By.CSS_SELECTOR, ".tab__title").text.strip()
                        tab_times.append(tab_time)
                    except:
                        tab_times.append("")

                # Find tabs we haven't scraped yet (keyed by date + time)
                new_tabs = []
                for i, tab_time in enumerate(tab_times):
                    key = f"{today}_{tab_time}"
                    if tab_time and key not in last_scraped_times:
                        new_tabs.append((i, tab_time, key))

                if not new_tabs:
                    print(f"All {len(tabs)} matches already scraped. Waiting for new matches...")
                else:
                    print(f"Found {len(new_tabs)} new match(es) to scrape: {[t[1] for t in new_tabs]}")

                    for tab_index, tab_time, tab_key in new_tabs:
                        try:
                            # Re-fetch tabs (DOM may have changed)
                            tabs = driver.find_elements(By.CSS_SELECTOR, "abc-tab-bar.virtuals-sport__tabs abc-tab")
                            if tab_index >= len(tabs):
                                print(f"  Tab index {tab_index} out of range, skipping...")
                                continue

                            print(f"\n  Clicking tab for {tab_time}...")
                            tabs[tab_index].click()
                            time.sleep(3)

                            # Scrape the match card
                            match_data = scrape_match_card(driver, wait)

                            if match_data and match_data["home_team"]:
                                # Use the tab time if card title didn't have one
                                if not match_data["match_time"]:
                                    match_data["match_time"] = tab_time

                                save_to_csv(match_data)
                                last_scraped_times.append(tab_key)
                                last_data_time = time.time()
                                refresh_count = 0
                            else:
                                print(f"  Failed to scrape match data for {tab_time}")

                        except Exception as e:
                            print(f"  Error scraping tab {tab_time}: {e}")

            except Exception as e:
                print(f"Error during loop: {e}")
                try:
                    print("Reloading page...")
                    driver.refresh()
                    time.sleep(5)
                except:
                    pass

            # Wait before next check
            print("\nSleeping for 60 seconds...")
            time.sleep(60)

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


def scrape_continuous():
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
    scrape_continuous()
