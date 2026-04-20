# Betfair Cricket Exchange Scraper

## Setup

```bash
pip install aiohttp
```

## Usage

## Record all Matches 

```bash
python betfair_live_scraper.py
```

## Record only live matches

```bash
python betfair_live_scraper.py --only-live
```

### Options

- `--interval N` — Polling interval in seconds (default: 5)
- `--output-dir DIR` — Output directory (default: data/)
- `--only-live` — Only scrape in-play matches
