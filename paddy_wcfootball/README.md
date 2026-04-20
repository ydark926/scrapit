# Paddy Power Virtual Football World Cup Scraper

Scrapes pre-match odds, captures match results via OCR, and generates an analyzed Excel report.

**Requires a UK/Ireland IP** (VPN or UK VPS).

## Setup

Install Tesseract OCR:
- **Linux:** `sudo pacman -S tesseract` (or `sudo apt install tesseract-ocr`)
- **Mac:** `brew install tesseract`
- **Windows:** Download installer from [UB Mannheim](https://github.com/UB-Mannheim/tesseract/wiki)

```bash
python -m venv venv

# Linux/Mac
source venv/bin/activate
# Windows
venv\Scripts\activate

pip install selenium webdriver-manager pytesseract pillow openpyxl watchdog
```

## Run

Each script in a separate terminal (activate venv first):

```bash
python scraper.py            # Scrapes pre-match odds → matches.csv
python selenium_scraper.py   # OCR screenshot results → match_results.csv
python pattern_matcher.py    # Watches CSVs → match_analysis.xlsx
```

On headless Linux, prefix the first two with `xvfb-run -a`.

Stop any script with `Ctrl+C`.
