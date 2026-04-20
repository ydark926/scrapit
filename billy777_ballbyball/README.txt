================================================================================
                    BALL BY BALL SCRAPER & PATTERN MATCHER
================================================================================

DESCRIPTION:
-----------
This project contains two scripts:
1. scrapper.py - Main scraper that collects odds and results from Ball by Ball game
2. pattern_matcher.py - Analyzes patterns in the collected data


SYSTEM REQUIREMENTS:
-------------------
- Python 3.7 or higher
- Google Chrome browser
- ChromeDriver (for Selenium)


INSTALLATION:
------------

1. Install Chrome and ChromeDriver:
   
   On macOS:
   brew install --cask google-chrome
   brew install chromedriver

   On Windows:
   Download Chrome from: https://www.google.com/chrome/
   Download ChromeDriver from: https://chromedriver.chromium.org/



3. Install Python dependencies:
   
   pip install selenium selenium-stealth pandas openpyxl


USAGE:
------

IMP-->
Just run the scrapper.py everything will be done automatically including pattern matching

1. RUN THE SCRAPER (scrapper.py):
   
   python scrapper.py
   
   What it does:
   - Opens Chrome browser in stealth mode
   - Navigates to billy777.com
   - Clicks Demo button
   - Goes to Ball by Ball game
   - Continuously scrapes odds and results
   - Saves data to: ball_by_ball_data.csv
   - Automatically runs pattern analysis after each result
   
   To stop: Press Ctrl+C


2. RUN PATTERN MATCHER MANUALLY- pattern_matcher.py
   
   What it does:
   - Reads ball_by_ball_data.csv
   - Finds rounds with identical odds AND results
   - Creates/updates: ball_by_ball_patterns.xlsx
   - Highlights matching patterns in green
   - Shows pattern count and last occurrence
   
   Note: This runs automatically when scraper adds a result,
         but you can also run it manually anytime.


OUTPUT FILES:
------------

1. ball_by_ball_data.csv
   - Raw data with all odds and results
   - Columns: round_id, timestamp, bet_name, odds_value, status, min_max, result

2. ball_by_ball_patterns.xlsx
   - Formatted Excel file with pattern analysis
   - Green highlighting for matching patterns
   - Additional columns: pattern_count, last_seen_round_id
   - Includes borders and auto-sized columns


UNDERSTANDING THE OUTPUT:
-------------------------

Pattern Count:
- Shows how many times this exact pattern (same odds + same result) occurred
- If count > 1, rows are highlighted in green
- If count = 1, it's a unique pattern (no matches yet)

Last Seen Round ID:
- Shows the round ID when this pattern last appeared
- "First occurrence" means this is the first time seeing this pattern
- Helps track pattern frequency and timing


================================================================================


COMMON ISSUES ON MAC:
--------------------

Issue: "numpy.dtype size changed" or "_ARRAY_API not found"
Solution (Upgrade to NumPy 2.x compatible versions):
   pip uninstall pandas numpy pyarrow bottleneck numexpr -y
   pip install --upgrade numpy pandas pyarrow openpyxl

Or use specific versions:
   pip install numpy>=2.0.0 pandas>=2.2.0 pyarrow>=17.0.0 openpyxl

Note: If using Anaconda, use conda instead:
   conda update numpy pandas pyarrow openpyxl -y

This upgrades all packages to be compatible with NumPy 2.x.
