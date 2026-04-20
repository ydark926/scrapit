# Tables247 Virtual Cricket Scraper & Pattern Analyzer

Automated scraper for Tables247 virtual cricket matches with real-time pattern detection and analysis.

## Dependencies

Install required packages:

```bash
pip install seleniumbase pandas openpyxl
```

### Additional Requirements

**Chrome** (for SeleniumBase UC mode):

## Usage

### 1. Run the Scraper

```bash
python scrapper.py
```

**Configuration prompts:**

- Scraping interval (default: 2 seconds)
- Wait time between matches (default: 120 seconds)

The scraper will:

- Login to Tables247
- Find active virtual cricket matches
- Track ball-by-ball data continuously
- Auto-trigger pattern analysis after each over
- Move to next match when current ends
- Run indefinitely until Ctrl+C

### 2. Output Files

#### CSV File: `cricket_data.csv`

Contains all scraped data with columns:

- Timestamp, Match_ID, Ball_Number, Runs
- Team scores, overs, balls, CRR, RR
- Market data (titles, odds, volumes)
- Betting information

#### Excel File: `cricket_data_analysis.xlsx`

Generated automatically after each over with:

- All CSV data
- **Over_Pattern_Match** column (green highlight) - Shows when same over sequence repeats
- **Match_Duplicate** column (orange highlight) - Shows when exact match result repeats

## Pattern Detection

### Over Patterns (Green)

Detects when the same ball sequence appears for the same team:

- Example: Team A's Over 3 = `[4,0,1,6,2,0]`
- If Team A's Over 7 also = `[4,0,1,6,2,0]`
- Both overs highlighted in green

### Match Duplicates (Orange)

Detects when exact same match result occurs:

- Same teams
- Same final scores
- Highlights duplicate match in orange
