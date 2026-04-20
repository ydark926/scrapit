# Virtual Greyhound Race Scraper & Results System

A comprehensive system for scraping virtual greyhound race data, monitoring race results via OCR, and creating automated dashboards with race analytics.

## System Overview

This system consists of four main components:

1. **Continuous Race Scraper** (`continuous_race_scraper.py`) - Continuously scrapes race data from betting websites
2. **Race Result Monitor** (`race_result_monitor.py`) - Monitors race videos and extracts results using OCR
3. **Race Result Matcher** (`race_result_matcher.py`) - Matches OCR results with scraped race data using fuzzy matching
4. **Dashboard Generator** (`simple_dashboard.py`) - Creates colored Excel dashboards combining race data with results

## Prerequisites

### System Requirements
- **Python**: Version 3.8 or higher
- **Firefox Browser**: Must be installed on the system
- **Internet Connection**: Required for scraping race data

## Installation Guide

### Step 1: Install Firefox Browser
Download and install Firefox from: https://www.mozilla.org/firefox/

### Step 2: Install Python Dependencies

**Option 1: Install all at once**
```bash
pip install easyocr selenium webdriver-manager fuzzywuzzy python-levenshtein openpyxl pillow numpy opencv-python
```

**OR**

**Option 2: Install one by one**
```bash
pip install easyocr
pip install selenium
pip install webdriver-manager
pip install fuzzywuzzy
pip install python-levenshtein
pip install openpyxl
pip install pillow
pip install numpy
pip install opencv-python
```

## Quick Start Guide

### Run these commands in separate terminals:

#### Terminal 1: Start the Continuous Race Scraper
```bash
python continuous_race_scraper.py
```

#### Terminal 2: Start the Race Result Monitor
```bash
python race_result_monitor.py
```


## Excel Dashboard (`race_dashboard.xlsx`)
- **Gold highlighting** - 1st place winners
- **Silver highlighting** - 2nd place
- **Bronze highlighting** - 3rd place




