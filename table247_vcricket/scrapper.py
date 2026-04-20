#!/usr/bin/env python3
"""
Tables247 Virtual Cricket Scraper
- 1 CSV row per ball (no market duplicates)
- Team1 = bats first, Team2 = chases (always correct regardless of DOM order)
- Innings column transitions 1→2
- Consolidated tracking loop (_track_single_match)
- Stable match IDs
"""

import time
import json
import csv
import re
import traceback
from datetime import datetime
from seleniumbase import Driver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException, InvalidSessionIdException, WebDriverException
import os

# --- Constants ---
MAX_BETS = 10

_BASE_HEADERS = [
    'Timestamp', 'Match_ID', 'Innings', 'Ball_Number', 'Runs', 'Is_Four', 'Is_Six', 'Is_Wicket',
    'Team1_Name', 'Team1_Score', 'Team1_Over', 'Team1_Ball', 'Team1_Runs', 'Team1_CRR', 'Team1_RR',
    'Team2_Name', 'Team2_Score', 'Team2_Over', 'Team2_Ball', 'Team2_Runs', 'Team2_CRR', 'Team2_RR',
    'Match_Status',
]

_BET_HEADERS = []
for _i in range(1, MAX_BETS + 1):
    _BET_HEADERS += [
        f'Bet{_i}_Name', f'Bet{_i}_Yes_Odds', f'Bet{_i}_Yes_Vol',
        f'Bet{_i}_No_Odds', f'Bet{_i}_No_Vol',
    ]

CSV_HEADERS = _BASE_HEADERS + _BET_HEADERS


class Tables247Scraper:
    def __init__(self, headless=True, auto_analyze=True):
        """Initialize the scraper with SeleniumBase UC mode"""
        self.headless = headless
        self.driver = None
        self.wait = None
        self.auto_analyze = auto_analyze

        # Tracking data
        self.previous_score = {}
        self.previous_ball_num = None
        self.current_match_id = None
        self.csv_file = None
        self.last_analyzed_over = 0
        self.previous_over_info = {'over': 0, 'ball': 0}

        # Innings tracking
        self.current_innings = 1
        self.joined_mid_match = False
        self.match_start_time = None
        # Which DOM index (0 or 1) is Team1 (bats first). Locked once during 1st innings.
        self.team1_dom_idx = None

        # Match state tracking
        self.match_started = False
        self.match_ended = False
        self.consecutive_errors = 0
        self.max_consecutive_errors = 20
        self.waiting_iterations = 0
        self.max_waiting_iterations = 30
        self.completed_match_urls = []  # ordered list for FIFO removal
        self.max_completed_matches = 1

    def start_driver(self):
        """Start the Chrome driver via SeleniumBase UC mode"""
        try:
            self.driver = Driver(uc=True, headless2=self.headless)
            self.wait = WebDriverWait(self.driver, 15)
            print("Chrome driver started successfully (SeleniumBase UC mode)")
        except Exception as e:
            print(f"Error starting Chrome driver: {e}")
            raise

    def close_driver(self):
        """Close the browser driver"""
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None
            self.wait = None
            print("Browser driver closed")

    def close_welcome_popup(self):
        """Close the welcome popup that appears after login"""
        try:
            print("Looking for welcome popup...")
            time.sleep(2)

            close_button = self.wait.until(
                EC.element_to_be_clickable((By.CSS_SELECTOR, "button.btn-close"))
            )
            close_button.click()
            print("Welcome popup closed successfully")
            time.sleep(1)
            return True
        except TimeoutException:
            print("No welcome popup found or already closed")
            return False
        except Exception as e:
            print(f"Error closing welcome popup: {e}")
            return False

    def navigate_to_cricket_tab(self):
        """Navigate to the Cricket tab from the header"""
        try:
            print("Navigating to Cricket tab...")

            cricket_link = self.wait.until(
                EC.element_to_be_clickable((By.CSS_SELECTOR, "a.nav-link[href='/all-sports/4']"))
            )
            cricket_link.click()
            print("Clicked on Cricket tab")

            time.sleep(3)
            self.wait.until(EC.presence_of_element_located((By.CLASS_NAME, "bet-table")))
            print("Cricket page loaded successfully")
            return True

        except Exception as e:
            print(f"Error navigating to Cricket tab: {e}")
            return False

    def find_first_virtual_cricket_match(self):
        """Find and click on the first active virtual cricket match"""
        try:
            print("Looking for active virtual cricket matches...")

            bet_rows = self.driver.find_elements(By.CLASS_NAME, "bet-table-row")
            print(f"Found {len(bet_rows)} betting rows")

            for idx, row in enumerate(bet_rows, 1):
                try:
                    virtual_icon = row.find_elements(By.CSS_SELECTOR, "img[src='/static/front/img/game-icon.svg']")
                    active_game_icon = row.find_elements(By.CSS_SELECTOR, "div.game-icons div.game-icon span.active")

                    has_game_icon = len(virtual_icon) > 0
                    is_active = len(active_game_icon) > 0

                    if not has_game_icon:
                        continue

                    if not is_active:
                        print(f"  Skipping row {idx} - has game icon but not active")
                        continue

                    print(f"  Found active virtual cricket match in row {idx}")

                    match_link = row.find_element(By.CSS_SELECTOR, "a.bet-nation-game-name")
                    match_name = match_link.text.strip()
                    match_url = match_link.get_attribute("href")

                    # Skip if we've already completed this match
                    if match_url in self.completed_match_urls:
                        print(f"  Skipping row {idx} - already completed this match")
                        continue

                    print(f"  Active Virtual Cricket Match: {match_name}")
                    print(f"  URL: {match_url}")

                    match_link.click()
                    print("  Clicked on virtual cricket match")

                    time.sleep(5)

                    # Try to extract match time from header for stable ID
                    match_time = self._extract_match_time_from_header()
                    self.match_start_time = match_time
                    self.current_match_id = self.generate_match_id(match_name, match_time)

                    return {
                        'match_name': match_name,
                        'match_url': match_url,
                        'match_id': self.current_match_id,
                        'is_active': True
                    }

                except NoSuchElementException:
                    continue

            print("No active virtual cricket match found")
            return None

        except Exception as e:
            print(f"Error finding virtual cricket match: {e}")
            return None

    def generate_match_id(self, match_name, match_time=None):
        """Generate a unique match ID, preferring scheduled match time for stability"""
        if match_time:
            timestamp = match_time.replace(" ", "_").replace(":", "").replace("/", "")
        else:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"{match_name}_{timestamp}".replace(" ", "_")

    def _extract_match_time_from_header(self):
        """Read scheduled match time from casino-header for stable Match ID"""
        try:
            casino_header = self.driver.find_element(By.CLASS_NAME, "casino-header")
            header_spans = casino_header.find_elements(By.TAG_NAME, "span")
            if len(header_spans) >= 2:
                return header_spans[1].text.strip()
        except Exception:
            pass
        return None

    def _identify_batting_team_index(self, teams):
        """
        Returns 0 or 1 for which team in the DOM-ordered list is currently batting.
        Logic:
        - Team whose innings is done (over>=10 or wickets==10) -> not batting
        - Team with active overs progressing (ball > 0) -> batting
        - Fallback: team with lower overs (hasn't finished) -> batting
        - Last resort: 0
        """
        if len(teams) < 2:
            return 0

        t0_over = teams[0].get('current_over', 0)
        t0_ball = teams[0].get('current_ball', 0)
        t0_wkts = teams[0].get('wickets', 0)
        t1_over = teams[1].get('current_over', 0)
        t1_ball = teams[1].get('current_ball', 0)
        t1_wkts = teams[1].get('wickets', 0)

        t0_done = (t0_over >= 10) or (t0_wkts == 10)
        t1_done = (t1_over >= 10) or (t1_wkts == 10)

        # If one team is done and the other isn't, the other is batting
        if t0_done and not t1_done:
            return 1
        if t1_done and not t0_done:
            return 0

        # Both done = match over; return the last one that was batting (team 1 = idx 1)
        if t0_done and t1_done:
            return 1

        # Neither done: check who has ball > 0 (actively mid-over)
        if t1_ball > 0 and t0_ball == 0:
            return 1
        if t0_ball > 0 and t1_ball == 0:
            return 0

        # Both have ball > 0 or both 0: check if team1 (idx 1) has started
        # In 2nd innings, team at idx 1 has overs progressing while team 0 is static
        if t1_over > 0 and t1_over < 10 and t0_over > 0:
            # Both have overs; the one with lower overs is likely batting (2nd innings)
            # But if team0 is static (not changing) and team1 is changing, team1 is batting
            # Heuristic: if team0 has higher overs, team1 is batting
            if t0_over > t1_over:
                return 1
            elif t1_over > t0_over:
                return 0

        # Fallback: team with ball > 0
        if t0_ball > 0:
            return 0
        if t1_ball > 0:
            return 1

        # Last resort
        return 0

    def _detect_innings(self, teams):
        """
        Returns 1 or 2.
        If either team's innings is complete (over>=10 or wickets==10) and the other
        team has started, return 2.
        """
        if len(teams) < 2:
            return 1

        t0_over = teams[0].get('current_over', 0)
        t0_wkts = teams[0].get('wickets', 0)
        t1_over = teams[1].get('current_over', 0)
        t1_ball = teams[1].get('current_ball', 0)
        t1_wkts = teams[1].get('wickets', 0)
        t0_ball = teams[0].get('current_ball', 0)

        t0_done = (t0_over >= 10) or (t0_wkts == 10)
        t1_done = (t1_over >= 10) or (t1_wkts == 10)

        # If team 0 is done and team 1 has started (or vice versa), it's 2nd innings
        if t0_done and (t1_over > 0 or t1_ball > 0):
            return 2
        if t1_done and (t0_over > 0 or t0_ball > 0):
            return 2

        return 1

    def _check_match_ended(self, teams, match_status):
        """
        Returns (bool, reason_str). Consolidates match-end logic.
        """
        if len(teams) < 2:
            return False, ""

        t0 = teams[0]
        t1 = teams[1]
        t0_over = t0.get('current_over', 0)
        t1_over = t1.get('current_over', 0)
        t0_wkts = t0.get('wickets', 0)
        t1_wkts = t1.get('wickets', 0)
        t0_runs = t0.get('runs', 0) or 0
        t1_runs = t1.get('runs', 0) or 0

        t0_done = (t0_over == 10) or (t0_wkts == 10)
        t1_done = (t1_over == 10) or (t1_wkts == 10)

        # 1. Both innings completed
        if t0_done and t1_done:
            return True, "Both innings completed"

        # 2. Match status shows result
        if match_status and ('won' in match_status.lower() or 'lost' in match_status.lower()):
            return True, f"Status: {match_status}"

        # 3. Team chased the target (2nd innings started, chasing team runs exceed)
        batting_idx = self._identify_batting_team_index(teams)
        bowling_idx = 1 - batting_idx
        batting_team = teams[batting_idx]
        bowling_team = teams[bowling_idx]

        # If it's 2nd innings and batting team surpasses bowling team's total
        innings = self._detect_innings(teams)
        if innings == 2:
            batting_runs = batting_team.get('runs', 0) or 0
            bowling_runs = bowling_team.get('runs', 0) or 0
            if batting_runs > bowling_runs:
                return True, "Target chased"

            # 4. Batting team all-out in 2nd innings
            batting_wkts = batting_team.get('wickets', 0)
            if batting_wkts == 10:
                return True, "Batting team all out in 2nd innings"

        return False, ""

    def _compute_ball_number(self, batting_over, batting_ball, innings=None):
        """Returns ball number with innings offset. Innings 1: 1-60, Innings 2: 61-120."""
        base = int(batting_over) * 6 + int(batting_ball)
        inn = innings if innings is not None else self.current_innings
        if inn >= 2:
            base += 60  # 10 overs * 6 balls = 60 balls per innings
        return base

    def _build_csv_row(self, ball, match_data, markets_data, ball_number):
        """
        Builds a single CSV row. Team1 = bats first, Team2 = chases.
        Uses self.team1_dom_idx to map DOM order → Team1/Team2.
        Flattens all bets into Bet1..Bet10 columns. Returns one list.
        """
        teams = match_data.get('teams', [])
        t1_idx = self.team1_dom_idx if self.team1_dom_idx is not None else 0
        t2_idx = 1 - t1_idx

        team1 = teams[t1_idx] if len(teams) > t1_idx else {}
        team2 = teams[t2_idx] if len(teams) > t2_idx else {}

        innings = match_data.get('innings', self.current_innings)

        row = [
            datetime.now().isoformat(),
            self.current_match_id,
            innings,
            ball_number,
            ball['runs'],
            ball['is_four'],
            ball['is_six'],
            ball['is_wicket'],
            # Team1 (bats first)
            team1.get('name', ''),
            team1.get('score', ''),
            team1.get('current_over', ''),
            team1.get('current_ball', ''),
            team1.get('runs', ''),         # total runs (team total)
            team1.get('crr', ''),
            team1.get('rr', ''),
            # Team2 (chases)
            team2.get('name', ''),
            team2.get('score', ''),
            team2.get('current_over', ''),
            team2.get('current_ball', ''),
            team2.get('runs', ''),         # total runs (team total)
            team2.get('crr', ''),
            team2.get('rr', ''),
            # Status
            match_data.get('match_status', ''),
        ]

        # Flatten all bets into Bet1..Bet10
        all_bets = []
        for market in (markets_data or []):
            for bet in market.get('bets', []):
                all_bets.append(bet)
        # Cap at MAX_BETS
        all_bets = all_bets[:MAX_BETS]

        for bet in all_bets:
            row += [
                bet.get('bet_name', ''),
                bet.get('yes_odds', ''),
                bet.get('yes_volume', ''),
                bet.get('no_odds', ''),
                bet.get('no_volume', ''),
            ]
        # Pad remaining bet columns with empty strings
        remaining = MAX_BETS - len(all_bets)
        row += [''] * (remaining * 5)

        return row

    def login(self, username=None, password=None):
        """Login to tables247.com using demo account"""
        try:
            print("Navigating to login page...")
            self.driver.get("https://tables247.com/")

            self.wait.until(EC.presence_of_element_located((By.XPATH, "//button[contains(text(), 'Login with demo')]")))
            print("Login page loaded")

            demo_button = self.driver.find_element(By.XPATH, "//button[contains(text(), 'Login with demo')]")
            demo_button.click()
            print("Login with demo ID button clicked, waiting for SPA redirect...")

            # Wait for SPA to redirect to /home (critical — navigating away early kills session)
            for _ in range(20):
                if '/home' in self.driver.current_url:
                    break
                time.sleep(0.5)
            else:
                print(f"  SPA redirect didn't reach /home (at: {self.driver.current_url})")

            time.sleep(1)

            if self.driver.current_url == "https://tables247.com/":
                print("Login may have failed - still on login page")
                return False

            print("Login successful - redirected from login page")
            self.close_welcome_popup()
            return True

        except Exception as e:
            print(f"Error during login: {e}")
            return False

    def check_match_state(self):
        """Check if match is active, waiting to start, or ended"""
        try:
            try:
                scorecard = WebDriverWait(self.driver, 2).until(
                    EC.presence_of_element_located((By.CLASS_NAME, "scorecard"))
                )

                team_rows = scorecard.find_elements(By.CSS_SELECTOR, "p.team-1")
                if team_rows:
                    if len(team_rows) >= 2:
                        # Build minimal team dicts for _check_match_ended
                        teams_for_check = []
                        for tr in team_rows[:2]:
                            spans = tr.find_elements(By.TAG_NAME, "span")
                            td = {}
                            if len(spans) >= 2:
                                score_text = spans[1].text.strip()
                                over_match = re.search(r'\((\d+)\.(\d+)\)', score_text)
                                if over_match:
                                    td['current_over'] = int(over_match.group(1))
                                    td['current_ball'] = int(over_match.group(2))
                                wkt_match = re.search(r'^\d+-(\d+)', score_text)
                                if wkt_match:
                                    td['wickets'] = int(wkt_match.group(1))
                                runs_m = re.search(r'^(\d+)-', score_text)
                                if runs_m:
                                    td['runs'] = int(runs_m.group(1))
                            teams_for_check.append(td)

                        # Check match status text
                        match_status_text = ''
                        try:
                            status_divs = scorecard.find_elements(By.CLASS_NAME, "text-xl-end")
                            for div in status_divs:
                                text = div.text.strip()
                                if text and ('won' in text.lower() or 'lost' in text.lower()):
                                    match_status_text = text
                                    break
                        except Exception:
                            pass

                        ended, reason = self._check_match_ended(teams_for_check, match_status_text)
                        if ended:
                            if not self.match_ended:
                                print(f"\n  Match ending detected: {reason}")
                            return "ended"

                    if not self.match_started:
                        print("  Match has started!")
                        self.match_started = True
                    return "active"
                else:
                    return "waiting"

            except TimeoutException:
                if self.match_started:
                    return "ended"
                else:
                    return "waiting"

        except Exception:
            return "unknown"

    def extract_match_info(self):
        """Extract detailed match information including ball-by-ball data"""
        match_info = {
            'timestamp': datetime.now().isoformat(),
            'match_title': None,
            'match_time': None,
            'teams': [],
            'ball_by_ball': [],
            'match_status': None,
            'batting_team_idx': 0,
            'innings': 1,
        }

        try:
            match_state = self.check_match_state()

            if match_state == "waiting":
                if not self.match_started:
                    self.waiting_iterations += 1

                    if self.waiting_iterations <= 3 or self.waiting_iterations % 10 == 0:
                        print(f"  Waiting for match to start... ({self.waiting_iterations}/{self.max_waiting_iterations})")

                    if self.waiting_iterations >= self.max_waiting_iterations:
                        print(f"\n  Match did not start after {self.max_waiting_iterations} iterations")
                        print("   Moving to next match...")
                        self.match_ended = True
                        return match_info

                return match_info

            if match_state != "waiting":
                self.waiting_iterations = 0

            if match_state == "ended":
                if not self.match_ended:
                    print("  Match ending detected - extracting final ball data...")

            # Reset error counter on successful state check
            self.consecutive_errors = 0

            # Extract match header
            casino_header = self.driver.find_element(By.CLASS_NAME, "casino-header")
            header_spans = casino_header.find_elements(By.TAG_NAME, "span")
            if len(header_spans) >= 2:
                match_info['match_title'] = header_spans[0].text.strip()
                match_info['match_time'] = header_spans[1].text.strip()

            # Extract scorecard
            scorecard = self.driver.find_element(By.CLASS_NAME, "scorecard")

            # Extract team scores
            team_rows = scorecard.find_elements(By.CSS_SELECTOR, "p.team-1")
            for row in team_rows:
                team_data = {}
                spans = row.find_elements(By.TAG_NAME, "span")

                if len(spans) >= 2:
                    team_data['name'] = spans[0].text.strip()
                    team_data['score'] = spans[1].text.strip()

                    print(f"DEBUG SCORE: name={team_data['name']}, score={team_data['score']}")

                    # Extract runs and wickets
                    runs_match = re.search(r'^(\d+)-(\d+)', team_data['score'])
                    if runs_match:
                        team_data['runs'] = int(runs_match.group(1))
                        team_data['wickets'] = int(runs_match.group(2))

                    # Extract over info: "(6.3)" -> over=6, ball=3
                    # Also matches "(10.0)" -> over=10, ball=0
                    score_match = re.search(r'\((\d+)\.(\d+)\)', team_data['score'])
                    if score_match:
                        team_data['current_over'] = int(score_match.group(1))
                        team_data['current_ball'] = int(score_match.group(2))
                        print(f"DEBUG PARSED: over={team_data['current_over']}, ball={team_data['current_ball']}")

                    # Extract CRR and RR if available
                    if len(spans) >= 3:
                        extra_info = spans[2].text.strip()
                        if 'CRR' in extra_info:
                            parts = extra_info.split()
                            for i, part in enumerate(parts):
                                if part == 'CRR' and i + 1 < len(parts):
                                    team_data['crr'] = parts[i + 1]
                                if part == 'RR' and i + 1 < len(parts):
                                    team_data['rr'] = parts[i + 1]

                    match_info['teams'].append(team_data)

            # Identify batting team and innings after building teams list
            if match_info['teams']:
                match_info['batting_team_idx'] = self._identify_batting_team_index(match_info['teams'])
                match_info['innings'] = self._detect_innings(match_info['teams'])

                # Lock team1_dom_idx once: the team that batted first IS Team1
                if self.team1_dom_idx is None:
                    if match_info['innings'] == 1:
                        # Normal case: we're in 1st innings, batting team is Team1
                        self.team1_dom_idx = match_info['batting_team_idx']
                    else:
                        # Joined mid-match during 2nd innings: the team whose innings
                        # is complete (over >= 10 or wickets == 10) batted first = Team1
                        teams = match_info['teams']
                        for idx, t in enumerate(teams):
                            if t.get('current_over', 0) >= 10 or t.get('wickets', 0) == 10:
                                self.team1_dom_idx = idx
                                break
                        # Fallback: non-batting team batted first
                        if self.team1_dom_idx is None:
                            self.team1_dom_idx = 1 - match_info['batting_team_idx']
                    t1_name = match_info['teams'][self.team1_dom_idx].get('name', '?')
                    print(f"  Team1 (bats first) locked: DOM idx {self.team1_dom_idx} = {t1_name}")

            # Extract ball-by-ball
            try:
                ball_by_ball_elem = scorecard.find_element(By.CLASS_NAME, "ball-by-ball")
                ball_runs = ball_by_ball_elem.find_elements(By.CLASS_NAME, "ball-runs")
                match_info['ball_by_ball'] = []

                for ball in ball_runs:
                    ball_data = {
                        'runs': ball.text.strip(),
                        'is_four': 'four' in ball.get_attribute('class'),
                        'is_six': 'six' in ball.get_attribute('class'),
                        'is_wicket': 'wicket' in ball.get_attribute('class')
                    }
                    match_info['ball_by_ball'].append(ball_data)
            except NoSuchElementException:
                pass

            # Extract match status
            try:
                status_divs = scorecard.find_elements(By.CLASS_NAME, "text-xl-end")
                for div in status_divs:
                    text = div.text.strip()
                    if text and ('won' in text.lower() or 'lost' in text.lower() or 'needed' in text.lower()):
                        match_info['match_status'] = text
                        break
            except NoSuchElementException:
                pass

        except NoSuchElementException:
            self.consecutive_errors += 1
            if self.match_started and self.consecutive_errors < 5:
                print(f"  Element not found (attempt {self.consecutive_errors})")
        except Exception as e:
            self.consecutive_errors += 1
            if self.consecutive_errors < 5:
                print(f"  Error extracting match info: {e}")

        return match_info

    def extract_market_data(self):
        """Extract all betting market data"""
        markets_data = []

        try:
            game_markets = self.driver.find_elements(By.CLASS_NAME, "game-market")

            for market in game_markets:
                market_data = self.extract_single_market(market)
                if market_data:
                    markets_data.append(market_data)

        except Exception:
            pass

        return markets_data

    def extract_single_market(self, market_element):
        """Extract data from a single betting market"""
        try:
            market_data = {
                'market_title': None,
                'market_status': None,
                'bets': []
            }

            try:
                title_element = market_element.find_element(By.CSS_SELECTOR, ".market-title span")
                market_data['market_title'] = title_element.text.strip()
            except NoSuchElementException:
                pass

            try:
                status_element = market_element.find_element(By.CSS_SELECTOR, ".market-body")
                market_data['market_status'] = status_element.get_attribute('data-title')
            except NoSuchElementException:
                pass

            fancy_markets = market_element.find_elements(By.CLASS_NAME, "fancy-market")

            for fancy in fancy_markets:
                market_rows = fancy.find_elements(By.CLASS_NAME, "market-row")
                for row in market_rows:
                    bet_data = self.extract_bet_data(row)
                    if bet_data:
                        market_data['bets'].append(bet_data)

            return market_data if market_data['bets'] else None

        except Exception:
            return None

    def extract_bet_data(self, row_element):
        """Extract Yes/No betting data from a market row"""
        try:
            bet_data = {
                'bet_name': None,
                'no_odds': None,
                'no_volume': None,
                'yes_odds': None,
                'yes_volume': None,
            }

            try:
                name_element = row_element.find_element(By.CLASS_NAME, "market-nation-name")
                bet_data['bet_name'] = name_element.text.strip()
            except NoSuchElementException:
                pass

            try:
                lay_box = row_element.find_element(By.CSS_SELECTOR, ".market-odd-box.lay")
                no_odds = lay_box.find_element(By.CLASS_NAME, "market-odd").text.strip()
                no_volume = lay_box.find_element(By.CLASS_NAME, "market-volume").text.strip()
                bet_data['no_odds'] = no_odds
                bet_data['no_volume'] = no_volume
            except NoSuchElementException:
                pass

            try:
                back_box = row_element.find_element(By.CSS_SELECTOR, ".market-odd-box.back")
                yes_odds = back_box.find_element(By.CLASS_NAME, "market-odd").text.strip()
                yes_volume = back_box.find_element(By.CLASS_NAME, "market-volume").text.strip()
                bet_data['yes_odds'] = yes_odds
                bet_data['yes_volume'] = yes_volume
            except NoSuchElementException:
                pass

            if bet_data['bet_name'] and (bet_data['yes_odds'] or bet_data['no_odds']):
                return bet_data

        except Exception:
            pass

        return None

    def detect_changes(self, current_data):
        """Detect changes in balls and scores"""
        changes = {
            'new_balls': [],
            'score_changed': False,
            'over_completed': False,
            'timestamp': datetime.now().isoformat()
        }

        current_balls = current_data['match_info'].get('ball_by_ball', [])
        current_teams = current_data['match_info'].get('teams', [])

        # Use batting_team_idx from match_data
        batting_idx = current_data['match_info'].get('batting_team_idx', 0)

        # Detect innings transition FIRST (before computing ball number,
        # so the innings offset is correct)
        new_innings = current_data['match_info'].get('innings', 1)
        if new_innings != self.current_innings:
            print(f"\n  INNINGS TRANSITION: {self.current_innings} -> {new_innings}")
            self.current_innings = new_innings
            # Reset over tracking for new innings
            self.previous_over_info = {'over': 0, 'ball': 0}
            self.last_analyzed_over = 0
            # Set previous_ball_num to None so the first ball of the new innings
            # is detected as a new ball (not suppressed)
            self.previous_ball_num = None

        # Get current ball number from the batting team (with innings offset)
        current_ball_num = None
        if len(current_teams) > batting_idx:
            batting_team = current_teams[batting_idx]
            team_over = batting_team.get('current_over', 0)
            team_ball = batting_team.get('current_ball', 0)
            if team_over > 0 or team_ball > 0:
                current_ball_num = self._compute_ball_number(team_over, team_ball)

        # Check if ball number increased
        prev_ball_num = self.previous_ball_num

        if current_ball_num is not None and current_ball_num != prev_ball_num:
            if current_balls and len(current_balls) > 0:
                changes['new_balls'] = [current_balls[-1]]
            self.previous_ball_num = current_ball_num

        # Check for score changes and over completion
        if current_teams != self.previous_score:
            changes['score_changed'] = True
            changes['score_details'] = current_teams

            if len(current_teams) > batting_idx:
                batting_team = current_teams[batting_idx]
                current_over = batting_team.get('current_over', 0)
                current_ball = batting_team.get('current_ball', 0)

                prev_over = self.previous_over_info.get('over', 0)
                prev_ball = self.previous_over_info.get('ball', 0)

                print(f"DEBUG: current={current_over}.{current_ball}, prev={prev_over}.{prev_ball}, batting={batting_team.get('name', 'Unknown')}")

                # Over completed when we see X.0 (X overs just finished)
                if current_ball == 0 and current_over > prev_over and current_over > 0:
                    changes['over_completed'] = True
                    changes['completed_over_number'] = current_over
                    print(f"  OVER {current_over} COMPLETED! (moved from {prev_over}.{prev_ball} to {current_over}.{current_ball})")

                self.previous_over_info = {'over': current_over, 'ball': current_ball}

            self.previous_score = current_teams.copy()

        return changes

    def trigger_pattern_analysis(self, completed_over):
        """Trigger pattern matcher analysis"""
        if completed_over > self.last_analyzed_over and completed_over > 0:
            print(f"\n{'='*60}")
            print(f"  OVER {completed_over} COMPLETED - TRIGGERING PATTERN ANALYSIS")
            print(f"{'='*60}")

            try:
                from pattern_matcher import PatternMatcher

                excel_file = "cricket_data_analysis.xlsx"

                matcher = PatternMatcher(self.csv_file, excel_file)
                result = matcher.run_analysis()

                if result:
                    print(f"\n  Pattern analysis complete!")
                    print(f"   Report updated: {excel_file}")
                    print(f"   Over {completed_over} analysis added")
                    self.last_analyzed_over = completed_over
                else:
                    print(f"\n  Pattern analysis failed")

            except ImportError:
                print(f"\n  pattern_matcher.py not found in current directory")
            except Exception as e:
                print(f"\n  Error during pattern analysis: {e}")

            print(f"{'='*60}\n")

    def _ensure_csv(self):
        """Ensure CSV file exists with correct headers. Migrate old format if needed."""
        if not self.csv_file:
            self.csv_file = "cricket_data.csv"

        if os.path.exists(self.csv_file):
            # Check if old format (missing Innings column)
            try:
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.reader(f)
                    header = next(reader, None)
                    if header and 'Innings' not in header:
                        print(f"  Old CSV format detected, renaming to cricket_data_old.csv")
                        os.rename(self.csv_file, "cricket_data_old.csv")
                        # Create fresh file with new headers
                        with open(self.csv_file, 'w', newline='', encoding='utf-8') as nf:
                            writer = csv.writer(nf)
                            writer.writerow(CSV_HEADERS)
                        print(f"  New CSV file created: {self.csv_file}")
                        return
            except Exception as e:
                print(f"  Error checking CSV format: {e}")

            print(f"  Using existing CSV file: {self.csv_file}")
        else:
            with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow(CSV_HEADERS)
            print(f"  CSV file created: {self.csv_file}\n")

    def _track_single_match(self, match_info, scrape_interval=2):
        """
        Core tracking loop for a single match. Handles extraction, change detection,
        innings tracking, CSV writing, over analysis triggering, and match-end detection.
        Returns (ball_count, match_truly_completed) tuple.
        match_truly_completed is False if interrupted by session expiry or browser crash.
        """
        ball_count = 0
        iteration = 0
        match_truly_completed = False

        while not self.match_ended:
            iteration += 1

            try:
                # Check for session expiry
                if self.is_logged_out():
                    print("\n  Session expired - logged out detected!")
                    self.match_ended = True
                    break

                # Extract current data
                match_data = self.extract_match_info()
                markets_data = self.extract_market_data()

                current_data = {
                    'match_info': match_data,
                    'markets': markets_data
                }

                # Only reset error counter if we got valid team data
                teams = match_data.get('teams', [])
                if teams:
                    self.consecutive_errors = 0

                # Check for too many consecutive errors
                if self.consecutive_errors >= self.max_consecutive_errors:
                    print(f"\n  Too many consecutive errors ({self.consecutive_errors})")
                    if self.match_started:
                        print("   Match likely ended. Moving to next match.")
                    else:
                        print("   Cannot start match. Moving to next match.")
                    self.match_ended = True
                    break

                # Detect changes
                changes = self.detect_changes(current_data)

                # Log and write new balls
                if changes['new_balls']:
                    for ball in changes['new_balls']:
                        ball_count += 1

                        # Compute actual ball number from batting team's over.ball
                        batting_idx = match_data.get('batting_team_idx', 0)
                        if len(teams) > batting_idx:
                            bt = teams[batting_idx]
                            actual_ball_num = self._compute_ball_number(
                                bt.get('current_over', 0),
                                bt.get('current_ball', 0)
                            )
                        else:
                            actual_ball_num = ball_count

                        print(f"\n  BALL #{ball_count}: {ball['runs']} runs", end="")
                        if ball['is_four']:
                            print(" - FOUR!", end="")
                        if ball['is_six']:
                            print(" - SIX!", end="")
                        if ball['is_wicket']:
                            print(" - WICKET!", end="")
                        print()

                        # Build single CSV row (skip if no match ID)
                        if not self.current_match_id:
                            print("  WARNING: No match ID set, skipping CSV write")
                            continue

                        row = self._build_csv_row(ball, match_data, markets_data, actual_ball_num)

                        with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
                            writer = csv.writer(f)
                            writer.writerow(row)

                # Log score changes
                if changes['score_changed']:
                    print(f"\n  SCORE UPDATE:")
                    for team in changes.get('score_details', []):
                        print(f"   {team.get('name', 'Unknown')}: {team.get('score', 'N/A')}")
                        if 'crr' in team:
                            print(f"      CRR: {team['crr']}", end="")
                        if 'rr' in team:
                            print(f" | RR: {team['rr']}", end="")
                        print()

                # Trigger analysis on over completion
                if changes.get('over_completed') and self.auto_analyze:
                    completed_over = changes.get('completed_over_number', 0)
                    print(f"\n  OVER {completed_over} COMPLETED!")
                    self.trigger_pattern_analysis(completed_over)

                # Check if match ended using consolidated logic
                match_status = match_data.get('match_status', '')
                ended, reason = self._check_match_ended(teams, match_status)
                if ended and not self.match_ended:
                    print(f"\n  Match finished - {reason}")
                    self.match_ended = True
                    match_truly_completed = True

                # Print status every 10 iterations
                if iteration % 10 == 0 and self.match_started:
                    if teams:
                        batting_idx = match_data.get('batting_team_idx', 0)
                        if len(teams) > batting_idx:
                            bt = teams[batting_idx]
                            actual_over = bt.get('current_over', 0)
                            actual_ball = bt.get('current_ball', 0)
                            print(f"\n  Iteration {iteration} | Innings {self.current_innings} | Over {actual_over}.{actual_ball} ({ball_count} balls total)")

                time.sleep(scrape_interval)

            except KeyboardInterrupt:
                print(f"\n\n  Tracking stopped by user")
                print(f"Total balls recorded: {ball_count}")
                print(f"Total overs analyzed: {self.last_analyzed_over}")
                print(f"Data saved to: {self.csv_file}")

                # Final analysis
                if self.auto_analyze and self.previous_over_info['over'] > 0:
                    print("\n  Running final pattern analysis...")
                    final_over = self.previous_over_info['over']
                    if self.previous_over_info['ball'] > 0:
                        final_over -= 1
                    if final_over > self.last_analyzed_over:
                        self.trigger_pattern_analysis(final_over)

                self.match_ended = True
                break

            except Exception as e:
                print(f"\n  Error in iteration {iteration}: {e}")
                traceback.print_exc()
                self.consecutive_errors += 1

                # Check if browser crashed
                if self.is_browser_dead():
                    print("\n  Browser crashed mid-match - will restart browser")
                    self.match_ended = True
                    break

                # Check if logged out
                if self.is_logged_out():
                    print("\n  Session expired mid-match - will re-login")
                    self.match_ended = True
                    break

                if self.consecutive_errors >= self.max_consecutive_errors:
                    print(f"\n  Too many consecutive errors ({self.consecutive_errors})")
                    self.match_ended = True
                    break

                time.sleep(scrape_interval)
                continue

        # Final summary for this match
        if self.match_ended and ball_count > 0:
            if self.auto_analyze:
                print("\n  Running final analysis for remaining overs...")
                current_over = self.previous_over_info.get('over', 0)
                current_ball = self.previous_over_info.get('ball', 0)

                if current_ball == 0 and current_over > 0:
                    final_over = current_over
                elif current_over > 0:
                    final_over = current_over - 1
                else:
                    final_over = 0

                if final_over > self.last_analyzed_over:
                    for over_num in range(self.last_analyzed_over + 1, final_over + 1):
                        print(f"\n   Analyzing over {over_num}...")
                        self.trigger_pattern_analysis(over_num)

        return ball_count, match_truly_completed

    def is_browser_dead(self):
        """Check if the browser process has crashed or session is invalid"""
        try:
            _ = self.driver.current_url
            return False
        except (InvalidSessionIdException, WebDriverException):
            return True
        except Exception:
            return True

    def _cleanup_browser(self):
        """Clean up browser resources"""
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
        self.driver = None
        self.wait = None

    def restart_driver(self, username, password):
        """Close dead browser and start a fresh one, then login"""
        print("\n  Restarting browser...")
        self._cleanup_browser()
        self.start_driver()
        print("=== Re-logging in after browser restart ===")
        if not self.login(username, password):
            print("Re-login failed after restart")
            return False
        print("  Browser restarted and logged in successfully")
        return True

    def is_logged_out(self):
        """Check if the site has redirected us to the login page"""
        try:
            current_url = self.driver.current_url
            if 'tables247.com' in current_url:
                login_buttons = self.driver.find_elements(By.XPATH, "//button[contains(text(), 'Login with demo')]")
                if login_buttons:
                    return True
            return False
        except Exception:
            return False

    def continuous_ball_by_ball_tracking(self, username, password, scrape_interval=2):
        """Continuously track a single match ball by ball (thin wrapper around _track_single_match)"""
        try:
            self.start_driver()

            print("\n=== Logging in ===")
            if not self.login(username, password):
                print("Login failed")
                return

            print("\n=== Navigating to Cricket ===")
            if not self.navigate_to_cricket_tab():
                print("Navigation failed")
                return

            print("\n=== Finding Virtual Cricket Match ===")
            match_info = self.find_first_virtual_cricket_match()
            if not match_info:
                print("No match found")
                return

            print(f"\n{'='*60}")
            print(f"STARTING BALL-BY-BALL TRACKING")
            print(f"Match: {match_info['match_name']}")
            print(f"Match ID: {match_info['match_id']}")
            print(f"Update interval: {scrape_interval} seconds")
            if self.auto_analyze:
                print(f"Auto-analysis: ENABLED (triggers after each over)")
            print(f"{'='*60}\n")

            self._ensure_csv()

            ball_count, _ = self._track_single_match(match_info, scrape_interval)

            print(f"\n{'='*60}")
            print(f"MATCH COMPLETED - FINAL SUMMARY")
            print(f"{'='*60}")
            print(f"Total balls recorded: {ball_count}")
            print(f"Total overs analyzed: {self.last_analyzed_over}")
            print(f"Data saved to: {self.csv_file}")
            print(f"{'='*60}\n")

        finally:
            self.close_driver()

    def _fresh_browser_session(self, username, password):
        """Start a fresh browser, login, and navigate to cricket. Returns True on success."""
        self.start_driver()
        print("\n=== Logging in ===")
        if not self.login(username, password):
            print("Login failed")
            return False
        return True

    def _reset_match_state(self):
        """Reset all per-match tracking state for a new match."""
        self.match_started = False
        self.match_ended = False
        self.waiting_iterations = 0
        self.consecutive_errors = 0
        self.previous_score = {}
        self.previous_ball_num = None
        self.previous_over_info = {'over': 0, 'ball': 0}
        self.last_analyzed_over = 0
        self.current_innings = 1
        self.joined_mid_match = False
        self.team1_dom_idx = None
        self.current_match_id = None
        self.match_start_time = None

    def continuous_match_tracker(self, username, password, scrape_interval=2, wait_between_matches=120):
        """Continuously find and track matches, never stop.
        Restarts browser between matches to prevent memory leaks."""
        match_count = 0
        consecutive_nav_failures = 0
        max_nav_failures = 3

        while True:
            try:
                # Fresh browser session if driver is dead or too many failures
                if self.driver is None or self.is_browser_dead() or consecutive_nav_failures >= max_nav_failures:
                    if consecutive_nav_failures >= max_nav_failures:
                        print(f"\n  {consecutive_nav_failures} consecutive failures — forcing browser restart...")
                    elif self.driver is not None:
                        print("\n  Browser dead, cleaning up...")
                    self._cleanup_browser()
                    consecutive_nav_failures = 0
                    time.sleep(3)

                    if not self._fresh_browser_session(username, password):
                        print("Browser startup failed, retrying in 30 seconds...")
                        time.sleep(30)
                        continue

                # Check if logged out and re-login if needed
                if self.is_logged_out():
                    print("\n  Session expired - restarting browser...")
                    self._cleanup_browser()
                    consecutive_nav_failures = 0
                    time.sleep(3)
                    if not self._fresh_browser_session(username, password):
                        print("Re-login failed, retrying in 30 seconds...")
                        time.sleep(30)
                        continue

                match_count += 1
                print(f"\n{'='*60}")
                print(f"LOOKING FOR MATCH #{match_count}")
                print(f"{'='*60}")

                # Navigate to cricket page
                print("\n=== Navigating to Cricket ===")
                if not self.navigate_to_cricket_tab():
                    consecutive_nav_failures += 1
                    print(f"Navigation failed ({consecutive_nav_failures}/{max_nav_failures}), retrying in 30 seconds...")
                    time.sleep(30)
                    continue

                consecutive_nav_failures = 0

                # Reset match state before finding new match
                self._reset_match_state()

                # Find active match
                print("\n=== Finding Virtual Cricket Match ===")
                match_info = self.find_first_virtual_cricket_match()

                if not match_info:
                    print(f"\n  No active virtual cricket match found")
                    print(f"   Waiting {wait_between_matches} seconds before checking again...")
                    time.sleep(wait_between_matches)
                    continue

                print(f"\n{'='*60}")
                print(f"STARTING BALL-BY-BALL TRACKING")
                print(f"Match: {match_info['match_name']}")
                print(f"Match ID: {match_info['match_id']}")
                print(f"Update interval: {scrape_interval} seconds")
                if self.auto_analyze:
                    print(f"Auto-analysis: ENABLED (triggers after each over)")
                print(f"{'='*60}\n")

                self._ensure_csv()

                # Track this match using shared method
                ball_count, truly_completed = self._track_single_match(match_info, scrape_interval)

                # Match ended - print summary
                print(f"\n{'='*60}")
                print(f"MATCH #{match_count} {'COMPLETED' if truly_completed else 'INTERRUPTED'}")
                print(f"{'='*60}")
                print(f"Total balls recorded: {ball_count}")
                print(f"Total overs analyzed: {self.last_analyzed_over}")
                print(f"{'='*60}\n")

                # Only mark as completed if match truly ended (not interrupted by logout/crash)
                if truly_completed and match_info and 'match_url' in match_info:
                    self.completed_match_urls.append(match_info['match_url'])
                    print(f"  Marked match as completed (total completed: {len(self.completed_match_urls)})")

                    # Remove oldest if limit reached (FIFO)
                    if len(self.completed_match_urls) > self.max_completed_matches:
                        removed = self.completed_match_urls.pop(0)
                        print(f"  Removed oldest completed match from tracking")
                    print()
                elif not truly_completed:
                    print(f"  Match interrupted - will try to re-join after re-login\n")

                # Close browser after each match to free memory
                print("  Closing browser to free memory...")
                self._cleanup_browser()

                # Wait before looking for next match
                print(f"  Waiting 10 seconds before starting fresh browser...\n")
                time.sleep(10)

            except KeyboardInterrupt:
                print(f"\n\n  Continuous tracking stopped by user")
                print(f"Total matches tracked: {match_count}")
                print(f"Data saved to: {self.csv_file}")
                break
            except Exception as e:
                print(f"\n  Error in match tracking: {e}")
                traceback.print_exc()
                self._cleanup_browser()
                print(f"\n   Waiting 30 seconds before retry...")
                time.sleep(30)
                continue

        # Final cleanup
        self._cleanup_browser()


def main():
    """Main function to run the scraper"""
    print("="*60)
    print("TABLES247 VIRTUAL CRICKET - AUTO PATTERN ANALYZER")
    print("="*60)

    scraper = Tables247Scraper(headless=True, auto_analyze=True)

    print("\nFeatures:")
    print("  - Ball-by-ball data collection (1 row per ball)")
    print("  - Market data flattened into bet columns")
    print("  - Team1=bats first, Team2=chases (correct regardless of DOM order)")
    print("  - Automatic pattern analysis after each over")
    print("  - Excel reports with pattern detection")
    print("  - Continuous match tracking (never stops)")
    print("  - Auto-finds next match when current ends")
    print("  - Waits and retries if no active matches")
    print("\nPress Ctrl+C to stop tracking\n")

    interval = 2
    wait_time = 30

    print(f"\nStarting continuous tracker:")
    print(f"  - Scraping interval: {interval} seconds")
    print(f"  - Wait between matches: {wait_time} seconds")
    print(f"  - Script will run indefinitely until Ctrl+C\n")

    scraper.continuous_match_tracker(None, None, interval, wait_time)


if __name__ == "__main__":
    main()
