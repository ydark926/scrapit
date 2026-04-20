#!/usr/bin/env python3
"""
Tables247 5Five Cricket API-Based Scraper

Hybrid approach: Selenium for login (Cloudflare bypass), then pure HTTP polling
with AES decryption. Much faster than DOM scraping (~200ms vs seconds per poll).

Key API behaviour:
  - card string only shows current over (6 slots), resets between overs
  - gmid is stable within a match, changes between matches
  - fancy market name (e.g. "Ind Over 3") indicates current over number & batting team
  - scores must be accumulated from cards across overs
"""

import time
import csv
import json
import hashlib
import re
import os
import importlib
import logging
from datetime import datetime

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

from seleniumbase import Driver
from selenium.webdriver.common.by import By

# AES passphrase used by CryptoJS on the site
AES_PASSPHRASE = "cae7b808-8b1e-4f47-87a5-1a4b6a08030e"

BASE_URL = "https://tables247.com"

# Card to runs mapping (same as scrapper.py)
CARD_TO_RUNS = {
    'A': 1,    # Ace = 1 run
    '2': 2,
    '3': 3,
    '4': 4,    # boundary
    '6': 6,    # six
    '10': 0,   # dot ball
    'K': -1,   # wicket
}

RUNS_TO_CARD = {v: k for k, v in CARD_TO_RUNS.items()}

# CSV columns — matches continuous_match_tracker format in scrapper.py
CSV_COLUMNS = [
    'Timestamp', 'Round_ID', 'Match_ID', 'Ball_Number', 'Card', 'Card_Runs',
    'Runs', 'Is_Four', 'Is_Six', 'Is_Wicket', 'Is_Dot',
    'Team1_Name', 'Team1_Score', 'Team1_Wickets', 'Team1_Overs', 'Team1_CRR',
    'Team2_Name', 'Team2_Score', 'Team2_Wickets', 'Team2_Overs', 'Team2_CRR',
    'Match_Status',
    'Bookmaker_Status', 'Bookmaker_MinMax',
    'Bookmaker_AUS_Back_Odd', 'Bookmaker_AUS_Back_Vol', 'Bookmaker_AUS_Lay_Odd', 'Bookmaker_AUS_Lay_Vol',
    'Bookmaker_IND_Back_Odd', 'Bookmaker_IND_Back_Vol', 'Bookmaker_IND_Lay_Odd', 'Bookmaker_IND_Lay_Vol',
    'Fancy_Status', 'Fancy_Name', 'Fancy_No_Odd', 'Fancy_No_Vol', 'Fancy_Yes_Odd', 'Fancy_Yes_Vol', 'Fancy_MinMax'
]

BALLS_PER_OVER = 6
OVERS_PER_INNINGS = 5
BALLS_PER_INNINGS = BALLS_PER_OVER * OVERS_PER_INNINGS  # 30
MAX_WICKETS = 10

# Regex to extract card face: everything before the suit suffix (2 identical suit chars)
# Examples: '4CC' -> '4', 'KCC' -> 'K', '10CC' -> '10', 'ACC' -> 'A', '6HH' -> '6'
_CARD_FACE_RE = re.compile(r'^(.+?)([CDHS])\2$', re.IGNORECASE)

# Regex to parse fancy market name for over info: "Aus Over 3" or "Ind Over 5"
_FANCY_OVER_RE = re.compile(r'(Aus|Ind)\s+Over\s+(\d+)', re.IGNORECASE)


# ─── AES encryption/decryption (CryptoJS OpenSSL compatible) ───

def _evp_kdf(password: bytes, salt: bytes, key_len=32, iv_len=16) -> tuple[bytes, bytes]:
    """OpenSSL-compatible EvpKDF with MD5."""
    d = b""
    d_list = []
    while len(b"".join(d_list)) < key_len + iv_len:
        block = d + password + salt
        d = hashlib.md5(block).digest()
        d_list.append(d)
    derived = b"".join(d_list)
    return derived[:key_len], derived[key_len:key_len + iv_len]


def encrypt(plaintext: str) -> str:
    """Encrypt plaintext using CryptoJS-compatible AES (OpenSSL Salted__ format)."""
    import base64
    salt = os.urandom(8)
    key, iv = _evp_kdf(AES_PASSPHRASE.encode(), salt)
    cipher = AES.new(key, AES.MODE_CBC, iv)
    ct = cipher.encrypt(pad(plaintext.encode(), AES.block_size))
    return base64.b64encode(b"Salted__" + salt + ct).decode()


def decrypt(ciphertext: str) -> str:
    """Decrypt CryptoJS-compatible AES ciphertext."""
    import base64
    raw = base64.b64decode(ciphertext)
    assert raw[:8] == b"Salted__", "Missing OpenSSL Salted__ prefix"
    salt = raw[8:16]
    ct = raw[16:]
    key, iv = _evp_kdf(AES_PASSPHRASE.encode(), salt)
    cipher = AES.new(key, AES.MODE_CBC, iv)
    pt = unpad(cipher.decrypt(ct), AES.block_size)
    return pt.decode()


def parse_card_face(card_code: str) -> str | None:
    """Extract card face from API card code like '4CC', 'KCC', '10CC', 'ACC'.
    Returns the face string matching CARD_TO_RUNS keys: 'A', '2', '3', '4', '6', '10', 'K'.
    Returns None for placeholders ('1') or unrecognised codes."""
    if not card_code or card_code == '1':
        return None
    m = _CARD_FACE_RE.match(card_code)
    if m:
        return m.group(1)
    # Fallback: if no suit suffix detected, return raw if it's a known card
    return card_code if card_code in CARD_TO_RUNS else None


def parse_team_names(ename: str) -> tuple[str, str]:
    """Parse team names from ename like 'Australia Vs India 5Five Cricket'.
    Returns (team1_short, team2_short) e.g. ('AUS', 'IND')."""
    name_map = {
        'australia': 'AUS', 'india': 'IND', 'england': 'ENG',
        'south africa': 'SA', 'pakistan': 'PAK', 'sri lanka': 'SL',
        'new zealand': 'NZ', 'west indies': 'WI', 'bangladesh': 'BAN',
    }
    if not ename:
        return ('AUS', 'IND')
    cleaned = re.sub(r'\d+five\s+cricket', '', ename, flags=re.IGNORECASE).strip()
    parts = re.split(r'\s+[Vv][Ss]\s+', cleaned)
    if len(parts) < 2:
        return ('AUS', 'IND')
    t1 = parts[0].strip().lower()
    t2 = parts[1].strip().lower()
    return (name_map.get(t1, t1[:3].upper()), name_map.get(t2, t2[:3].upper()))


def parse_fancy_over(t2: list) -> tuple[str, int] | None:
    """Extract batting team and over number from fancy market name.
    Returns e.g. ('IND', 3) or None if not available."""
    for market in (t2 or []):
        if market.get('gtype') == 'fancy':
            for sec in market.get('section', []):
                nat = sec.get('nat', '')
                m = _FANCY_OVER_RE.match(nat)
                if m:
                    team = m.group(1).upper()
                    over_num = int(m.group(2))
                    return (team, over_num)
    return None


def setup_verification_logger(log_file="verification.log"):
    """Set up a dedicated logger for verification events.
    Logs to both file and console with timestamps for post-session review."""
    logger = logging.getLogger("verification")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    fmt = logging.Formatter("[%(asctime)s] %(levelname)-5s %(message)s", datefmt="%H:%M:%S")

    fh = logging.FileHandler(log_file, mode='a')
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(fmt)
    logger.addHandler(ch)

    return logger


class Tables247FiveCricketAPIScraper:
    def __init__(self, auto_analyze=True):
        self.auto_analyze = auto_analyze
        self.driver = None
        self.vlog = setup_verification_logger()

        # Match state
        self.current_round_id = None
        self._current_match_id = None
        self.csv_file = "cricket_data.csv"
        self.team1_name = 'AUS'
        self.team2_name = 'IND'

        # Card accumulation across overs (API only shows 6 cards per over)
        self.all_match_cards = []       # all cards accumulated across all overs in this match
        self.current_over_dealt = 0     # how many cards we've processed in current over window
        self.last_analyzed_over = 0     # total overs analyzed (1-10 across match)
        self.match_ended_logged = False

    # ─── Login via SeleniumBase Driver (UC mode) ───

    def login(self) -> bool:
        """Login using SeleniumBase Driver with UC mode to bypass Cloudflare WAF.
        Clicks 'Login with demo ID', navigates to cricket page,
        and keeps browser alive for API polling via in-browser fetch()."""
        self.cleanup()
        print("🌐 Starting Chrome (UC mode) for login...")
        driver = None
        try:
            driver = Driver(uc=True, headless2=True)
            driver.get(f"{BASE_URL}/")

            # Wait for login page to fully load and find demo button (up to 20s)
            btn = None
            for attempt in range(20):
                time.sleep(1)
                try:
                    btn = driver.find_element(By.XPATH, "//button[contains(text(), 'Login with demo ID')]")
                    break
                except Exception:
                    if attempt % 5 == 4:
                        print(f"   Waiting for login page... ({attempt + 1}s)")
            if not btn:
                print("   ⚠️  Could not find 'Login with demo ID' button after 20s")
                driver.quit()
                return False
            btn.click()
            print("   Demo login clicked, waiting for session...")

            # Wait for g_token cookie (up to 15s)
            for _ in range(30):
                if any(c['name'] == 'g_token' for c in driver.get_cookies()):
                    break
                time.sleep(0.5)
            else:
                print("   ⚠️  g_token cookie not set — login may have failed")
                driver.quit()
                return False

            # Wait for SPA to finish redirecting to /home (~5s)
            # Navigating away before this completes invalidates the session
            print("   Waiting for SPA redirect to /home...")
            for _ in range(20):
                if '/home' in driver.current_url:
                    break
                time.sleep(0.5)
            else:
                print(f"   ⚠️  SPA redirect didn't reach /home (at: {driver.current_url})")
                # Continue anyway — session may still be valid

            # Brief settle time for session to fully initialize
            time.sleep(1)

            self.driver = driver
            print("   ✓ Login successful, browser kept alive for polling")
            return True

        except Exception as e:
            print(f"   ⚠️  Login error: {e}")
            if driver:
                try:
                    driver.quit()
                except Exception:
                    pass
            return False

    def cleanup(self):
        """Quit the browser if running."""
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None

    # ─── API polling via in-browser fetch() ───

    _FETCH_JS = """
    var payload = arguments[0];
    var callback = arguments[arguments.length - 1];
    fetch('/api/front/casino/data2?gtype=cricketv3', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({data: payload})
    })
    .then(function(r) { return r.text(); })
    .then(function(t) { callback(t); })
    .catch(function(e) { callback('__ERROR__' + e.message); });
    """

    def poll_game_data(self) -> dict | None:
        """Poll the casino data API via browser fetch(), decrypt in Python."""
        payload = encrypt(json.dumps({"type": "cricketv3"}))
        try:
            self.driver.set_script_timeout(10)
            raw = self.driver.execute_async_script(self._FETCH_JS, payload)

            if not raw or (isinstance(raw, str) and raw.startswith('__ERROR__')):
                print(f"   ⚠️  Fetch error: {raw}")
                return None
            try:
                body = json.loads(raw)
            except json.JSONDecodeError:
                return json.loads(decrypt(raw))
            if isinstance(body, dict) and 'data' in body and isinstance(body['data'], str):
                return json.loads(decrypt(body['data']))
            return body
        except Exception as e:
            print(f"   ⚠️  Poll error: {e}")
            return None

    # ─── Card parsing ───

    def parse_over_cards(self, card_string: str) -> list[str]:
        """Parse the current over's 6-slot card string.
        Returns list of dealt card faces (excluding '1' placeholders)."""
        if not card_string:
            return []
        faces = []
        for p in card_string.split('|'):
            p = p.strip()
            if p == '1' or not p:
                continue
            face = parse_card_face(p)
            if face and face in CARD_TO_RUNS:
                faces.append(face)
        return faces

    # ─── Score derivation ───

    def derive_score(self, cards: list[str]) -> dict:
        """Derive runs, wickets, overs, balls from a list of cards."""
        runs = 0
        wickets = 0
        balls = len(cards)
        for c in cards:
            r = CARD_TO_RUNS.get(c, 0)
            if r == -1:
                wickets += 1
            else:
                runs += r

        overs = balls // BALLS_PER_OVER
        over_balls = balls % BALLS_PER_OVER
        crr = round(runs / (balls / BALLS_PER_OVER), 2) if balls > 0 else 0.0

        return {
            'runs': runs, 'wickets': wickets,
            'overs': overs, 'balls': over_balls,
            'total_balls': balls, 'crr': crr,
        }

    def get_innings_scores(self) -> tuple[dict, dict]:
        """Get current scores for both innings from accumulated cards."""
        n = len(self.all_match_cards)
        inn1_end = min(n, BALLS_PER_INNINGS)
        inn1 = self.derive_score(self.all_match_cards[:inn1_end])
        if n > BALLS_PER_INNINGS:
            inn2 = self.derive_score(self.all_match_cards[BALLS_PER_INNINGS:n])
        else:
            inn2 = {'runs': 0, 'wickets': 0, 'overs': 0, 'balls': 0, 'total_balls': 0, 'crr': 0.0}
        return inn1, inn2

    # ─── Market data extraction ───

    def extract_markets(self, t2: list) -> dict:
        """Extract bookmaker and fancy market data from t2 array."""
        bookmaker = {
            'status': '', 'minmax': '',
            'aus_back_odd': '', 'aus_back_vol': '', 'aus_lay_odd': '', 'aus_lay_vol': '',
            'ind_back_odd': '', 'ind_back_vol': '', 'ind_lay_odd': '', 'ind_lay_vol': '',
        }
        fancy = {
            'status': '', 'name': '',
            'no_odd': '', 'no_vol': '', 'yes_odd': '', 'yes_vol': '', 'minmax': '',
        }

        for market in (t2 or []):
            gtype = market.get('gtype', '')
            sections = market.get('section', [])

            if gtype == 'match1':
                bookmaker['minmax'] = f"Min:{market.get('min', '')} Max:{market.get('max', '')}"
                for sec in sections:
                    nat = sec.get('nat', '').upper()
                    sec_status = sec.get('gstatus', '')
                    back_odd, back_vol, lay_odd, lay_vol = '', '', '', ''
                    for o in sec.get('odds', []):
                        if o.get('otype') == 'back':
                            back_odd = o.get('odds', '')
                            back_vol = o.get('size', '')
                        elif o.get('otype') == 'lay':
                            lay_odd = o.get('odds', '')
                            lay_vol = o.get('size', '')
                    if 'AUS' in nat:
                        bookmaker['status'] = sec_status
                        bookmaker['aus_back_odd'] = back_odd
                        bookmaker['aus_back_vol'] = back_vol
                        bookmaker['aus_lay_odd'] = lay_odd
                        bookmaker['aus_lay_vol'] = lay_vol
                    elif 'IND' in nat:
                        bookmaker['status'] = sec_status
                        bookmaker['ind_back_odd'] = back_odd
                        bookmaker['ind_back_vol'] = back_vol
                        bookmaker['ind_lay_odd'] = lay_odd
                        bookmaker['ind_lay_vol'] = lay_vol

            elif gtype == 'fancy':
                if sections:
                    sec = sections[0]
                    fancy['status'] = sec.get('gstatus', '')
                    fancy['name'] = sec.get('nat', '')
                    fancy['minmax'] = f"Min:{sec.get('min', '')} Max:{sec.get('max', '')}"
                    for o in sec.get('odds', []):
                        if o.get('otype') == 'back':
                            fancy['yes_odd'] = o.get('odds', '')
                            fancy['yes_vol'] = o.get('size', '')
                        elif o.get('otype') == 'lay':
                            fancy['no_odd'] = o.get('odds', '')
                            fancy['no_vol'] = o.get('size', '')

        return {'bookmaker': bookmaker, 'fancy': fancy}

    # ─── Match state logic ───

    def _batting_team(self) -> str:
        """Which team is currently batting."""
        if len(self.all_match_cards) <= BALLS_PER_INNINGS:
            return self.team1_name
        return self.team2_name

    def determine_match_status(self) -> str:
        """Determine match status from accumulated cards."""
        n = len(self.all_match_cards)
        t1, t2 = self.team1_name, self.team2_name
        if n == 0:
            return "Waiting"

        inn1, inn2 = self.get_innings_scores()

        if n <= BALLS_PER_INNINGS:
            if inn1['wickets'] >= MAX_WICKETS:
                return f"{t1} All Out ({inn1['runs']})"
            if n == BALLS_PER_INNINGS:
                return f"1st Innings Complete - {t1}: {inn1['runs']}/{inn1['wickets']}"
            return f"1st Innings - {t1} batting"
        else:
            target = inn1['runs'] + 1
            if inn2['runs'] >= target:
                return f"{t2} won by {MAX_WICKETS - inn2['wickets']} wickets"
            if inn2['wickets'] >= MAX_WICKETS:
                if inn2['runs'] == inn1['runs']:
                    return "Match Tied"
                return f"{t1} won by {inn1['runs'] - inn2['runs']} runs"
            if n >= BALLS_PER_INNINGS * 2:
                if inn2['runs'] > inn1['runs']:
                    return f"{t2} won by {MAX_WICKETS - inn2['wickets']} wickets"
                elif inn2['runs'] == inn1['runs']:
                    return "Match Tied"
                else:
                    return f"{t1} won by {inn1['runs'] - inn2['runs']} runs"
            return f"2nd Innings - {t2} batting (Target: {target})"

    def is_match_ended(self) -> bool:
        """Check if match has concluded."""
        n = len(self.all_match_cards)
        if n >= BALLS_PER_INNINGS * 2:
            return True
        if n > BALLS_PER_INNINGS:
            inn1, inn2 = self.get_innings_scores()
            if inn2['runs'] > inn1['runs']:
                return True
            if inn2['wickets'] >= MAX_WICKETS:
                return True
        return False

    # ─── CSV writing ───

    def ensure_csv(self):
        """Create CSV with headers if it doesn't exist."""
        if not os.path.exists(self.csv_file):
            with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
                csv.writer(f).writerow(CSV_COLUMNS)
            print(f"✓ CSV file created: {self.csv_file}")
        else:
            print(f"✓ Using existing CSV file: {self.csv_file}")

    def write_ball_row(self, ball_num: int, card: str, round_id: str, match_id: str,
                       team1: dict, team2: dict, match_status: str, markets: dict):
        """Append a single ball row to CSV."""
        card_runs = CARD_TO_RUNS.get(card, 0)
        runs = max(card_runs, 0) if card_runs != -1 else 0
        bk = markets['bookmaker']
        fc = markets['fancy']

        with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
            csv.writer(f).writerow([
                datetime.now().isoformat(),
                round_id, match_id, ball_num,
                card, card_runs, runs,
                card_runs == 4, card_runs == 6, card_runs == -1, card_runs == 0,
                team1.get('name', ''), team1.get('runs', ''), team1.get('wickets', ''),
                f"{team1.get('overs', 0)}.{team1.get('balls', 0)}", team1.get('crr', ''),
                team2.get('name', ''), team2.get('runs', ''), team2.get('wickets', ''),
                f"{team2.get('overs', 0)}.{team2.get('balls', 0)}", team2.get('crr', ''),
                match_status,
                bk['status'], bk['minmax'],
                bk['aus_back_odd'], bk['aus_back_vol'], bk['aus_lay_odd'], bk['aus_lay_vol'],
                bk['ind_back_odd'], bk['ind_back_vol'], bk['ind_lay_odd'], bk['ind_lay_vol'],
                fc['status'], fc['name'], fc['no_odd'], fc['no_vol'],
                fc['yes_odd'], fc['yes_vol'], fc['minmax'],
            ])

    # ─── Pattern analysis trigger ───

    def trigger_pattern_analysis(self, event_type='over', event_info=None):
        """Run pattern_matcher.py on current CSV data."""
        if event_info is None:
            event_info = {}
        labels = {
            'over': f"OVER {event_info.get('over_num', '?')} COMPLETED",
            'innings': f"INNINGS {event_info.get('innings_num', 1)} COMPLETED",
            'match': "MATCH COMPLETED",
        }
        print(f"\n{'='*60}")
        print(f"🔍 {labels.get(event_type, 'EVENT')} - TRIGGERING PATTERN ANALYSIS")
        print(f"{'='*60}")

        try:
            import pattern_matcher
            importlib.reload(pattern_matcher)
            from pattern_matcher import FiveCricketPatternMatcher

            matcher = FiveCricketPatternMatcher(self.csv_file, "5five_cricket_patterns.xlsx")
            if matcher.load_data():
                matcher.analyze_patterns()
                if matcher.save_excel():
                    print(f"   ✅ Pattern analysis complete!")
                    if event_type == 'over':
                        self.last_analyzed_over = event_info.get('over_num', self.last_analyzed_over)
                else:
                    print(f"   ⚠️  Pattern analysis failed during save")
            else:
                print(f"   ⚠️  Pattern analysis failed to load data")
        except Exception as e:
            print(f"   ⚠️  Error during pattern analysis: {e}")

        print(f"{'='*60}\n")

    # ─── Match state reset ───

    def _reset_match_state(self, round_id: str, ename: str):
        """Reset all state for a new match."""
        self.current_round_id = round_id
        self._current_match_id = f"{round_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        self.all_match_cards = []
        self.current_over_dealt = 0
        self.last_analyzed_over = 0
        self.match_ended_logged = False
        self.team1_name, self.team2_name = parse_team_names(ename)

    # ─── Process a new ball ───

    def _process_ball(self, card: str, round_id: str, markets: dict):
        """Process a single new ball: accumulate, derive scores, log, write CSV."""
        self.all_match_cards.append(card)
        ball_num = len(self.all_match_cards)
        is_inn2 = ball_num > BALLS_PER_INNINGS
        inn_ball = ball_num - BALLS_PER_INNINGS if is_inn2 else ball_num

        inn1, inn2 = self.get_innings_scores()
        batting_team = self._batting_team()
        batting_score = inn2 if is_inn2 else inn1
        match_status = self.determine_match_status()

        team1 = {
            'name': self.team1_name,
            'runs': inn1['runs'], 'wickets': inn1['wickets'],
            'overs': inn1['overs'], 'balls': inn1['balls'], 'crr': inn1['crr'],
        }
        team2 = {
            'name': self.team2_name,
            'runs': inn2['runs'], 'wickets': inn2['wickets'],
            'overs': inn2['overs'], 'balls': inn2['balls'], 'crr': inn2['crr'],
        }

        # Print ball info
        card_runs = CARD_TO_RUNS.get(card, 0)
        inn_label = f"Inn2-{self.team2_name}" if is_inn2 else f"Inn1-{self.team1_name}"
        print(f"🏏 Ball #{ball_num} ({inn_label} #{inn_ball}): Card {card}", end="")
        if card_runs == 4:
            print(" - FOUR! 🎯", end="")
        elif card_runs == 6:
            print(" - SIX! 🚀", end="")
        elif card_runs == -1:
            print(" - WICKET! ❌", end="")
        elif card_runs == 0:
            print(" - DOT", end="")
        else:
            print(f" = {card_runs} run{'s' if card_runs != 1 else ''}", end="")

        if is_inn2:
            target = inn1['runs'] + 1
            need = target - inn2['runs']
            print(f"  | {self.team1_name}: {inn1['runs']}/{inn1['wickets']}"
                  f" | {self.team2_name}: {inn2['runs']}/{inn2['wickets']}"
                  f" ({inn2['overs']}.{inn2['balls']})"
                  f" [Need {need}]")
        else:
            print(f"  | {self.team1_name}: {inn1['runs']}/{inn1['wickets']}"
                  f" ({inn1['overs']}.{inn1['balls']})")

        # Write CSV
        self.write_ball_row(
            ball_num, card, round_id, self._current_match_id,
            team1, team2, match_status, markets,
        )

        # Over completion
        if inn_ball > 0 and inn_ball % BALLS_PER_OVER == 0:
            total_overs = ball_num // BALLS_PER_OVER
            inn_over = inn_ball // BALLS_PER_OVER
            inn_label_short = "Inn2" if is_inn2 else "Inn1"
            over_cards_str = ",".join(self.all_match_cards[ball_num - BALLS_PER_OVER:ball_num])
            self.vlog.info(f"OVER_COMPLETE: {inn_label_short} Over {inn_over} | "
                           f"Cards=[{over_cards_str}] | "
                           f"{batting_team} {batting_score['runs']}/{batting_score['wickets']} | "
                           f"Total balls={ball_num}/60")
            print(f"\n   ✅ OVER {inn_over} COMPLETE ({batting_team})"
                  f" — {batting_score['runs']}/{batting_score['wickets']}")
            if self.auto_analyze and total_overs > self.last_analyzed_over:
                self.trigger_pattern_analysis('over', {'over_num': total_overs})

        # Innings change
        if ball_num == BALLS_PER_INNINGS:
            all_cards_str = ",".join(self.all_match_cards[:BALLS_PER_INNINGS])
            self.vlog.info(f"INNINGS_CHANGE: 1st innings complete at ball {ball_num} | "
                           f"{self.team1_name} {inn1['runs']}/{inn1['wickets']} | "
                           f"Target={inn1['runs'] + 1} | "
                           f"All inn1 cards=[{all_cards_str}]")
            print(f"\n📊 1ST INNINGS COMPLETE — {self.team1_name}: {inn1['runs']}/{inn1['wickets']}")
            print(f"   Target for {self.team2_name}: {inn1['runs'] + 1}")
            if self.auto_analyze:
                self.trigger_pattern_analysis('innings', {'innings_num': 1})

        # Match end
        if not self.match_ended_logged and self.is_match_ended():
            self.match_ended_logged = True
            final_status = self.determine_match_status()
            all_cards_str = ",".join(self.all_match_cards)
            self.vlog.info(f"MATCH_END: {final_status} | "
                           f"Balls={ball_num} | "
                           f"{self.team1_name} {inn1['runs']}/{inn1['wickets']} vs "
                           f"{self.team2_name} {inn2['runs']}/{inn2['wickets']} | "
                           f"All cards=[{all_cards_str}]")
            print(f"\n🏁 MATCH ENDED — {final_status}")
            print(f"   {self.team1_name}: {inn1['runs']}/{inn1['wickets']}"
                  f"  |  {self.team2_name}: {inn2['runs']}/{inn2['wickets']}")

    # ─── Main tracking loop ───

    def _relogin_with_backoff(self) -> bool:
        """Attempt re-login with exponential backoff. Returns True on success.
        Fully kills the old browser before each attempt to avoid stale sessions."""
        backoff_delays = [10, 30, 60, 120, 300]
        for attempt, delay in enumerate(backoff_delays, 1):
            self.vlog.info(f"RE_LOGIN: Attempt {attempt}/{len(backoff_delays)}")
            print(f"\n🔄 Re-login attempt {attempt}/{len(backoff_delays)}...")
            self.cleanup()
            time.sleep(3)
            if self.login():
                self.vlog.info(f"RE_LOGIN: Success on attempt {attempt}")
                return True
            print(f"   Re-login failed, retrying in {delay}s...")
            self.vlog.warning(f"RE_LOGIN: Failed attempt {attempt}, waiting {delay}s")
            time.sleep(delay)
        self.vlog.error(f"RE_LOGIN: All {len(backoff_delays)} attempts failed")
        return False

    def continuous_tracker(self, poll_interval: float = 1.0):
        """Main loop: login once, poll continuously, track matches.

        Browser stays alive across matches. Re-logins only on consecutive errors.
        """
        self.ensure_csv()

        match_count = 0
        last_completed_round_id = None
        consecutive_errors = 0
        max_consecutive_errors = 10

        print("\n🏏 Starting continuous API tracker...")
        print(f"   Poll interval: {poll_interval}s")
        print("   Press Ctrl+C to stop\n")

        # Initial login
        if not self.login():
            print("❌ Initial login failed. Exiting.")
            return

        try:
            while True:
                try:
                    result = self.poll_game_data()
                    if not result:
                        consecutive_errors += 1
                        if consecutive_errors >= max_consecutive_errors:
                            print(f"\n⚠️  {max_consecutive_errors} consecutive poll errors — re-logging in...")
                            self.vlog.warning(f"POLL_ERRORS: {max_consecutive_errors} consecutive, re-login")
                            if not self._relogin_with_backoff():
                                print("❌ Re-login failed. Exiting.")
                                break
                            consecutive_errors = 0
                        time.sleep(poll_interval)
                        continue

                    consecutive_errors = 0

                    data = result.get('data', result)
                    t1 = data.get('t1', {}) if isinstance(data, dict) else {}
                    t2 = data.get('t2', []) if isinstance(data, dict) else []

                    if not t1:
                        time.sleep(poll_interval)
                        continue

                    round_id = str(t1.get('gmid', ''))
                    card_string = t1.get('card', '')
                    ename = t1.get('ename', '')

                    # Skip polls that still return the old completed match
                    if round_id and round_id == last_completed_round_id:
                        time.sleep(poll_interval)
                        continue

                    # Parse current over's dealt cards
                    over_cards = self.parse_over_cards(card_string)
                    n_dealt = len(over_cards)

                    # ─── New match detection (gmid changed) ───
                    if round_id and round_id != self.current_round_id:
                        self.vlog.info(f"NEW_MATCH: gmid changed {self.current_round_id} -> {round_id} | "
                                       f"Previous match had {len(self.all_match_cards)} balls")
                        if self.current_round_id is not None and self.all_match_cards:
                            if self.auto_analyze:
                                self.trigger_pattern_analysis('match', {})
                            print(f"\n{'─'*60}")

                        self._reset_match_state(round_id, ename)
                        match_count += 1

                        print(f"\n{'='*60}")
                        print(f"MATCH #{match_count} — Round ID: {round_id}")
                        print(f"Match ID: {self._current_match_id}")
                        print(f"{self.team1_name} vs {self.team2_name}")
                        if ename:
                            print(f"Name: {ename}")
                        print(f"{'='*60}\n")

                        # If joining mid-over, figure out where we are from fancy market
                        fancy_info = parse_fancy_over(t2)
                        if fancy_info and n_dealt > 0:
                            batting_team_code, over_num = fancy_info
                            if batting_team_code == 'IND':
                                completed_balls = BALLS_PER_INNINGS + (over_num - 1) * BALLS_PER_OVER
                            else:
                                completed_balls = (over_num - 1) * BALLS_PER_OVER

                            self.all_match_cards = ['?'] * completed_balls
                            self.current_over_dealt = 0
                            self.last_analyzed_over = completed_balls // BALLS_PER_OVER

                            print(f"   ⚠️  Joined mid-match: {batting_team_code} Over {over_num}, ball {n_dealt}")
                            print(f"   Past overs not recorded. Recording from current over onward.\n")

                            markets = self.extract_markets(t2)
                            for card in over_cards:
                                self.current_over_dealt += 1
                                self._process_ball(card, round_id, markets)
                        elif n_dealt > 0:
                            self.current_over_dealt = 0
                            markets = self.extract_markets(t2)
                            for card in over_cards:
                                self.current_over_dealt += 1
                                self._process_ball(card, round_id, markets)

                        time.sleep(poll_interval)
                        continue

                    # ─── Same match: detect new cards in current over ───
                    if n_dealt > self.current_over_dealt:
                        new_cards = over_cards[self.current_over_dealt:]
                        markets = self.extract_markets(t2)
                        for card in new_cards:
                            self.current_over_dealt += 1
                            self._process_ball(card, round_id, markets)

                    elif n_dealt == 0 and self.current_over_dealt > 0:
                        self.vlog.debug(f"OVER_RESET: card slots back to placeholders | "
                                        f"Total balls so far={len(self.all_match_cards)} | "
                                        f"current_over_dealt was {self.current_over_dealt}")
                        self.current_over_dealt = 0

                    # ─── Match ended ───
                    if self.all_match_cards and self.is_match_ended():
                        if not self.match_ended_logged:
                            self.match_ended_logged = True
                            last_completed_round_id = self.current_round_id
                            self.vlog.info(f"MATCH_COMPLETE: gmid={round_id} | "
                                           f"Balls={len(self.all_match_cards)}")
                            if self.auto_analyze:
                                self.trigger_pattern_analysis('match', {})

                            # Fresh browser for next match — prevents stale sessions in 24/7 runs
                            print(f"\n🔄 Match complete. Restarting browser for next match...")
                            self.cleanup()
                            time.sleep(5)
                            if not self.login():
                                print("   ⚠️  Post-match re-login failed, trying backoff...")
                                if not self._relogin_with_backoff():
                                    print("❌ Re-login failed after match. Exiting tracker.")
                                    break
                            consecutive_errors = 0
                            print("   ✓ Fresh session ready. Waiting for next match...")

                    time.sleep(poll_interval)

                except KeyboardInterrupt:
                    raise
                except Exception as e:
                    print(f"\n⚠️  Poll loop error: {e}")
                    consecutive_errors += 1
                    time.sleep(poll_interval)

        except KeyboardInterrupt:
            print(f"\n\n🛑 Stopped by user. {match_count} match(es) tracked.")
            print(f"   Total balls recorded: {len(self.all_match_cards)}")
            print(f"   Data saved to: {self.csv_file}")
            self.vlog.info(f"SESSION_END: {match_count} matches | "
                           f"Last match balls={len(self.all_match_cards)} | "
                           f"CSV={self.csv_file}")
            if self.auto_analyze and self.all_match_cards:
                self.trigger_pattern_analysis('match', {})
            raise
        except Exception as e:
            self.vlog.error(f"FATAL_ERROR: {e}")
            print(f"\n❌ Fatal error: {e}")
        finally:
            self.cleanup()


def main():
    print("=" * 60)
    print("TABLES247 5FIVE CRICKET — API-BASED SCRAPER")
    print("=" * 60)

    print("\nFeatures:")
    print("  ✓ SeleniumBase UC mode (Cloudflare bypass)")
    print("  ✓ In-browser API polling with AES decryption")
    print("  ✓ Ball-by-ball data accumulated across overs")
    print("  ✓ Score/wickets/overs derived from cards")
    print("  ✓ Market data (bookmaker + fancy odds)")
    print("  ✓ Automatic pattern analysis after each over")
    print("  ✓ Continuous 24/7 match tracking (auto-restart)")
    print("\nPress Ctrl+C to stop\n")

    restart_delay = 10
    while True:
        try:
            scraper = Tables247FiveCricketAPIScraper(auto_analyze=True)
            scraper.continuous_tracker(poll_interval=1.0)
        except KeyboardInterrupt:
            print("\n\n🛑 Stopped by user. Exiting.")
            break
        except Exception as e:
            print(f"\n❌ Unexpected crash: {e}")
        print(f"\n🔁 Restarting scraper in {restart_delay}s...")
        try:
            time.sleep(restart_delay)
        except KeyboardInterrupt:
            print("\n\n🛑 Stopped by user. Exiting.")
            break


if __name__ == "__main__":
    main()
