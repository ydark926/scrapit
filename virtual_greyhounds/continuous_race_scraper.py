#!/usr/bin/env python3
"""
Continuous Race Data Scraper

This script continuously scrapes race data for all visible races (14-15 races)
from the betting website. It focuses solely on collecting race information
without handling results - that's handled by a separate result scraper.

Key Features:
- Scrapes all visible race times (not just the active one)
- Collects comprehensive race data: times, runners, trainers, odds
- Detects when race lineups change
- Stores data with timestamps for later result matching
- Runs continuously with smart timing
"""

import time
import json
import os
import csv
from datetime import datetime
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.common.action_chains import ActionChains
from selenium.common.exceptions import TimeoutException, NoSuchElementException, WebDriverException
import logging
import subprocess

# Configuration
SCRAPER_CONFIG = {
    "virtual_url": "https://www.betfair.com/betting/view/d-virtuals",
    "csv_filename": "continuous_race_data/continuous_race_data.csv",  # Updated path
    "scan_interval": 30,  # seconds between scans
    "page_load_timeout": 60,  # Increased from 15 to 60 seconds
    "element_wait_timeout": 30,  # Increased from 10 to 30 seconds
    "max_retries": 5,  # Increased from 3 to 5 retries
    "debug_logging": True,
    "page_load_retries": 3  # Number of times to retry page loading
}

# CSS Selectors based on the HTML structure
SELECTORS = {
    # Navigation elements
    "greyhounds_tab": "._2d4e28c0fbd008c6-tab[aria-controls*='tabId=1']",
    "greyhounds_tab_title": "._2d4e28c0fbd008c6-title",
    
    # Race time buttons container
    "race_times_container": "._366fe480a833ad50-selectableItemsContent",
    "race_time_buttons": "._248fc87a896331f4-container",
    "race_time_text": "._248fc87a896331f4-raceTime",
    "active_race_time": "._248fc87a896331f4-raceTimeHighlightedSelected",
    
    # Current race details
    "current_race_time": "._5603ba10916efca5-raceTime",
    "meeting_name": "._5603ba10916efca5-meetingName", 
    "race_info": "._5603ba10916efca5-raceInfoLabel span",
    
    # Runner information
    "runner_lines": "._2c8379da38deee69-virtualRunnerLine",
    "runner_number": "._2c8379da38deee69-virtualRunnerNumber",
    "runner_name": ".typography-h152",
    "trainer_name": "._2c8379da38deee69-description"
}

class ContinuousRaceScraper:
    def __init__(self):
        self.setup_logging()
        self.setup_csv_file()
        self.driver = None
        self.last_race_lineup = []  # Store ordered list of race times
        self.scrape_count = 0
        self.scraped_races = set()  # Track races already scraped (date+time)
        
    def setup_logging(self):
        """Set up logging configuration"""
        log_level = logging.DEBUG if SCRAPER_CONFIG["debug_logging"] else logging.INFO
        logging.basicConfig(
            level=log_level,
            format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler('continuous_race_scraper.log'),
                logging.StreamHandler()
            ]
        )
        self.logger = logging.getLogger(__name__)
        
    def setup_csv_file(self):
        """Initialize CSV file with headers if it doesn't exist"""
        self.csv_file_path = SCRAPER_CONFIG["csv_filename"]
        
        # Create directory if it doesn't exist
        csv_dir = os.path.dirname(self.csv_file_path)
        if csv_dir and not os.path.exists(csv_dir):
            os.makedirs(csv_dir, exist_ok=True)
            self.logger.info(f"Created directory: {csv_dir}")
        
        # Check if CSV file exists, if not create it with headers
        if not os.path.exists(self.csv_file_path):
            headers = [
                'scrape_timestamp',
                'race_date',
                'race_time', 
                'race_datetime_full',
                'meeting_name',
                'race_info',
                'runner_number',
                'runner_name',
                'trainer_name',
                'odds',
                'scraper_version'
            ]
            
            with open(self.csv_file_path, 'w', newline='', encoding='utf-8') as csvfile:
                writer = csv.writer(csvfile)
                writer.writerow(headers)
            
            self.logger.info(f"Created new CSV file: {self.csv_file_path}")
        else:
            self.logger.info(f"Using existing CSV file: {self.csv_file_path}")
            
    def detect_new_races(self, current_race_times):
        """Detect only NEW races that appeared in the lineup"""
        try:
            # Get current race times (only non-disabled ones)
            current_times = [rt["time"] for rt in current_race_times if not rt["is_disabled"]]
            
            if not self.last_race_lineup:
                # First run - all races are "new"
                self.last_race_lineup = current_times.copy()
                self.logger.info(f"Initial lineup detected: {len(current_times)} races available")
                return current_race_times  # Return all races for first run
                
            # Find races that are in current but not in last lineup
            old_set = set(self.last_race_lineup)
            new_set = set(current_times)
            new_race_times = new_set - old_set
            
            if new_race_times:
                self.logger.info(f"NEW races detected: {list(new_race_times)}")
                
                # Find the race objects for the new times
                new_races = []
                for race_time_info in current_race_times:
                    if race_time_info["time"] in new_race_times and not race_time_info["is_disabled"]:
                        new_races.append(race_time_info)
                
                # Update the lineup
                self.last_race_lineup = current_times.copy()
                return new_races
            else:
                # Check if any races were removed (completed)
                removed_races = old_set - new_set
                if removed_races:
                    self.logger.info(f"Races completed/removed: {list(removed_races)}")
                    # Update the lineup
                    self.last_race_lineup = current_times.copy()
                
                return []  # No new races
                
        except Exception as e:
            self.logger.error(f"Error detecting new races: {e}")
            return []
        
    def setup_driver(self):
        """Initialize Firefox WebDriver with optimized settings"""
        try:
            firefox_options = Options()
            # firefox_options.add_argument("--headless")  # Commented out for debugging
            firefox_options.add_argument("--no-sandbox")
            firefox_options.add_argument("--disable-dev-shm-usage")
            firefox_options.add_argument("--window-size=1920,1080")
            
            # Firefox specific preferences
            firefox_options.set_preference("media.volume_scale", "0.0")
            firefox_options.set_preference("dom.webdriver.enabled", False)
            firefox_options.set_preference("useAutomationExtension", False)
            
            self.driver = webdriver.Firefox(options=firefox_options)
            self.driver.set_page_load_timeout(SCRAPER_CONFIG["page_load_timeout"])
            self.logger.info("Firefox WebDriver initialized successfully")
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to initialize WebDriver: {e}")
            return False
            
    def load_page(self):
        """Load the betting page and navigate to greyhounds with retry logic"""
        for attempt in range(SCRAPER_CONFIG["page_load_retries"]):
            try:
                self.logger.info(f"Navigating to Virtual Sports page (attempt {attempt + 1}/{SCRAPER_CONFIG['page_load_retries']}): {SCRAPER_CONFIG['virtual_url']}")
                
                # Navigate to the page
                self.driver.get(SCRAPER_CONFIG["virtual_url"])
                
                # Wait for page to load with increased timeout
                wait = WebDriverWait(self.driver, SCRAPER_CONFIG["element_wait_timeout"])
                self.logger.info("Waiting for Virtual Sports page to load...")
                wait.until(EC.presence_of_element_located((By.TAG_NAME, "body")))
                
                # Additional wait for page to fully render
                time.sleep(3)
                
                # Basic protection check
                try:
                    title_element = wait.until(EC.presence_of_element_located((By.TAG_NAME, "title")))
                    title_text = self.driver.title.lower()
                    if any(keyword in title_text for keyword in ["just a moment", "access denied", "blocked", "cloudflare"]):
                        self.logger.error(f"Potential protection detected: '{self.driver.title}'")
                        self.logger.error(f"Current URL: {self.driver.current_url}")
                        if attempt < SCRAPER_CONFIG["page_load_retries"] - 1:
                            self.logger.info(f"Retrying in 10 seconds...")
                            time.sleep(10)
                            continue
                        return False
                except TimeoutException:
                    self.logger.error("Timed out waiting for title element.")
                    if attempt < SCRAPER_CONFIG["page_load_retries"] - 1:
                        self.logger.info(f"Retrying in 5 seconds...")
                        time.sleep(5)
                        continue
                    return False
                
                self.logger.info("Virtual Sports page loaded successfully.")
                
                # Handle cookie consent popup if present
                self.handle_cookie_consent()
                
                # Navigate to Greyhounds tab
                if not self.navigate_to_greyhounds():
                    self.logger.error("Failed to navigate to Greyhounds tab")
                    if attempt < SCRAPER_CONFIG["page_load_retries"] - 1:
                        self.logger.info(f"Retrying navigation in 5 seconds...")
                        time.sleep(5)
                        continue
                    return False
                
                # Wait for race times container to load
                try:
                    WebDriverWait(self.driver, SCRAPER_CONFIG["element_wait_timeout"]).until(
                        EC.presence_of_element_located((By.CSS_SELECTOR, SELECTORS["race_times_container"]))
                    )
                    self.logger.info("Race times container loaded successfully")
                except TimeoutException:
                    self.logger.warning("Race times container not found, but continuing")
                
                self.logger.info("Page loaded and navigated to Greyhounds successfully")
                return True
                
            except TimeoutException as e:
                self.logger.error(f"Page load timeout on attempt {attempt + 1}: {e}")
                if attempt < SCRAPER_CONFIG["page_load_retries"] - 1:
                    self.logger.info(f"Retrying page load in 10 seconds...")
                    time.sleep(10)
                else:
                    self.logger.error("All page load attempts failed due to timeout")
                    return False
            except Exception as e:
                self.logger.error(f"Error loading page on attempt {attempt + 1}: {e}")
                if attempt < SCRAPER_CONFIG["page_load_retries"] - 1:
                    self.logger.info(f"Retrying page load in 5 seconds...")
                    time.sleep(5)
                else:
                    self.logger.error("All page load attempts failed")
                    return False
        
        return False
            
    def handle_cookie_consent(self):
        """Handle cookie consent popup if present"""
        try:
            self.logger.info("Checking for cookie consent popup...")
            
            # Look for common cookie consent selectors
            cookie_selectors = [
                "#onetrust-accept-btn-handler",  # OneTrust Accept All
                ".onetrust-close-btn-handler",   # OneTrust Close
                "button[id*='accept']",          # Generic accept button
                "button[class*='accept']",       # Generic accept button
                ".ot-pc-refuse-all-handler",     # OneTrust Reject All (as fallback)
            ]
            
            cookie_handled = False
            for selector in cookie_selectors:
                try:
                    cookie_button = WebDriverWait(self.driver, 3).until(
                        EC.element_to_be_clickable((By.CSS_SELECTOR, selector))
                    )
                    self.logger.info(f"Found cookie consent button with selector: {selector}")
                    cookie_button.click()
                    self.logger.info("✓ Cookie consent handled")
                    cookie_handled = True
                    time.sleep(2)  # Wait for popup to disappear
                    break
                except TimeoutException:
                    continue
                except Exception as e:
                    self.logger.debug(f"Error with cookie selector {selector}: {e}")
                    continue
            
            if not cookie_handled:
                self.logger.info("No cookie consent popup found or already handled")
                
        except Exception as e:
            self.logger.error(f"Error handling cookie consent: {e}")
            
    def navigate_to_greyhounds(self):
        """Navigate to the Greyhounds tab using the same method as race_result_monitor.py with better timeout handling"""
        try:
            self.logger.info("Finding 'Greyhounds' tab button...")
            
            # Use the exact same XPath selector as race_result_monitor.py with increased timeout
            wait = WebDriverWait(self.driver, SCRAPER_CONFIG["element_wait_timeout"])
            
            # Wait for the tab to be present first
            greyhounds_tab_button = wait.until(
                EC.presence_of_element_located((By.XPATH, "//button[contains(@aria-controls, 'tabId=1') and .//span[text()='Greyhounds']]"))
            )
            
            # Then wait for it to be clickable
            greyhounds_tab_button = wait.until(
                EC.element_to_be_clickable((By.XPATH, "//button[contains(@aria-controls, 'tabId=1') and .//span[text()='Greyhounds']]"))
            )
            self.logger.info("Found 'Greyhounds' tab button.")
            
            # Check if already selected
            is_selected = greyhounds_tab_button.get_attribute("aria-selected") == "true"
            self.logger.info(f"'Greyhounds' tab is currently selected: {is_selected}")
            
            if not is_selected:
                self.logger.info("Clicking 'Greyhounds' tab...")
                greyhounds_tab_button.click()
                self.logger.info("Clicked 'Greyhounds' tab.")
                
                # Wait longer for the tab to activate
                time.sleep(3)
                
                # Verify it was selected with retry
                for retry in range(3):
                    try:
                        is_selected_after_click = greyhounds_tab_button.get_attribute("aria-selected") == "true"
                        if is_selected_after_click:
                            break
                        elif retry < 2:
                            self.logger.debug(f"Tab not selected yet, waiting... (retry {retry + 1})")
                            time.sleep(2)
                    except Exception as e:
                        self.logger.debug(f"Error checking tab selection status: {e}")
                        if retry < 2:
                            time.sleep(2)
                
                self.logger.info(f"'Greyhounds' tab selected after click: {is_selected_after_click}")
                
                if not is_selected_after_click:
                    self.logger.warning("Warning: 'Greyhounds' tab did not seem to select after clicking.")
                    return False
            else:
                self.logger.info("Greyhounds tab was already selected.")
            
            # Additional wait for content to load
            time.sleep(2)
            
            self.logger.info("Successfully navigated to the Virtual Greyhounds section.")
            return True
            
        except TimeoutException:
            self.logger.error(f"Could not find the 'Greyhounds' tab button within {SCRAPER_CONFIG['element_wait_timeout']} seconds.")
            return False
        except Exception as e:
            self.logger.error(f"Error navigating to Greyhounds tab: {e}")
            return False
            
    def get_available_race_times(self):
        """Get all available race times from the timestamp buttons"""
        try:
            race_times = []
            
            # Find all race time buttons
            time_buttons = self.driver.find_elements(By.CSS_SELECTOR, SELECTORS["race_time_buttons"])
            
            for button in time_buttons:
                try:
                    # Get the race time text
                    time_element = button.find_element(By.CSS_SELECTOR, SELECTORS["race_time_text"])
                    race_time = time_element.text.strip()
                    
                    # Check if this is the currently selected/active race
                    is_active = "raceTimeHighlightedSelected" in time_element.get_attribute("class")
                    
                    # Check if button is disabled (past race)
                    is_disabled = button.get_attribute("disabled") is not None
                    
                    race_times.append({
                        "time": race_time,
                        "is_active": is_active,
                        "is_disabled": is_disabled,
                        "button_element": button
                    })
                    
                except Exception as e:
                    self.logger.debug(f"Error processing race time button: {e}")
                    continue
                    
            self.logger.info(f"Found {len(race_times)} race times")
            return race_times
            
        except Exception as e:
            self.logger.error(f"Error getting race times: {e}")
            return []
            
    def click_race_time(self, race_time_button):
        """Click on a specific race time to load its data"""
        try:
            # Scroll to button if needed
            self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", race_time_button)
            time.sleep(0.5)
            
            # Try multiple clicking strategies
            clicked = False
            
            # Strategy 1: Regular click
            try:
                race_time_button.click()
                clicked = True
                self.logger.debug("Successfully clicked with regular click")
            except Exception as e:
                self.logger.debug(f"Regular click failed: {e}")
            
            # Strategy 2: JavaScript click if regular click failed
            if not clicked:
                try:
                    self.driver.execute_script("arguments[0].click();", race_time_button)
                    clicked = True
                    self.logger.debug("Successfully clicked with JavaScript")
                except Exception as e:
                    self.logger.debug(f"JavaScript click failed: {e}")
            
            # Strategy 3: Click on the span element inside the button
            if not clicked:
                try:
                    span_element = race_time_button.find_element(By.CSS_SELECTOR, SELECTORS["race_time_text"])
                    self.driver.execute_script("arguments[0].click();", span_element)
                    clicked = True
                    self.logger.debug("Successfully clicked span element with JavaScript")
                except Exception as e:
                    self.logger.debug(f"Span click failed: {e}")
            
            # Strategy 4: Use ActionChains to move to element and click
            if not clicked:
                try:
                    actions = ActionChains(self.driver)
                    actions.move_to_element(race_time_button).click().perform()
                    clicked = True
                    self.logger.debug("Successfully clicked with ActionChains move_to_element")
                except Exception as e:
                    self.logger.debug(f"ActionChains move_to_element failed: {e}")
            
            # Strategy 5: Try clicking parent container
            if not clicked:
                try:
                    parent_container = race_time_button.find_element(By.XPATH, "..")
                    self.driver.execute_script("arguments[0].click();", parent_container)
                    clicked = True
                    self.logger.debug("Successfully clicked parent container")
                except Exception as e:
                    self.logger.debug(f"Parent container click failed: {e}")
            
            if clicked:
                # Wait a moment for the data to load
                time.sleep(2)
                return True
            else:
                self.logger.warning("All click strategies failed")
                return False
            
        except Exception as e:
            self.logger.error(f"Error clicking race time button: {e}")
            return False
            
    def scrape_current_race_data(self):
        """Scrape data for the currently selected race"""
        try:
            current_datetime = datetime.now()
            race_data = {
                "scrape_timestamp": current_datetime.isoformat(),
                "race_date": current_datetime.strftime("%Y-%m-%d"),
                "race_time": None,
                "race_datetime_full": None,
                "meeting_name": None,
                "race_info": None,
                "runners": []
            }
            
            # Get race details
            try:
                race_time_elem = self.driver.find_element(By.CSS_SELECTOR, SELECTORS["current_race_time"])
                race_time = race_time_elem.text.strip()
                race_data["race_time"] = race_time
                
                # Create full datetime string (date + time)
                race_data["race_datetime_full"] = f"{race_data['race_date']} {race_time}"
            except NoSuchElementException:
                self.logger.warning("Could not find race time element")
                
            try:
                meeting_elem = self.driver.find_element(By.CSS_SELECTOR, SELECTORS["meeting_name"])
                race_data["meeting_name"] = meeting_elem.text.strip()
            except NoSuchElementException:
                self.logger.warning("Could not find meeting name element")
                
            try:
                race_info_elem = self.driver.find_element(By.CSS_SELECTOR, SELECTORS["race_info"])
                race_data["race_info"] = race_info_elem.text.strip()
            except NoSuchElementException:
                self.logger.warning("Could not find race info element")
                
            # Get runners data - need to find the runner base elements that contain both info and odds
            try:
                # Find the market section that contains the runners with odds
                main_card_container = self.driver.find_element(By.CSS_SELECTOR, ".a555e14c6d7430fd-cardContainer")
                market_section = main_card_container.find_element(By.CSS_SELECTOR, "section._8f0a373f08853731-cardItem:nth-of-type(2)")
                runners_list = market_section.find_element(By.CSS_SELECTOR, ".eb19060529e30517-runnersList")
                runner_base_elements = runners_list.find_elements(By.CSS_SELECTOR, ".fab7be3206dfee4e-runnerBase")
                
                self.logger.debug(f"Found {len(runner_base_elements)} runner base elements with odds")
                
                for runner_base_elem in runner_base_elements:
                    try:
                        runner_data = {}
                        
                        # Get runner info from the runner line
                        runner_line = runner_base_elem.find_element(By.CSS_SELECTOR, "._2c8379da38deee69-virtualRunnerLine")
                        
                        # Runner number
                        try:
                            number_elem = runner_line.find_element(By.CSS_SELECTOR, SELECTORS["runner_number"])
                            runner_data["number"] = number_elem.text.strip()
                        except NoSuchElementException:
                            runner_data["number"] = ""
                            
                        # Runner name
                        try:
                            name_elem = runner_line.find_element(By.CSS_SELECTOR, SELECTORS["runner_name"])
                            runner_data["name"] = name_elem.text.strip()
                        except NoSuchElementException:
                            runner_data["name"] = ""
                            
                        # Trainer name
                        try:
                            trainer_elem = runner_line.find_element(By.CSS_SELECTOR, SELECTORS["trainer_name"])
                            runner_data["trainer"] = trainer_elem.text.strip()
                        except NoSuchElementException:
                            runner_data["trainer"] = ""
                            
                        # Get odds from the price button (same as race_result_monitor.py)
                        try:
                            price_button = runner_base_elem.find_element(By.CSS_SELECTOR, ".fab7be3206dfee4e-sportsbookButtonsContainer .c84e4011151df22b-button")
                            price_label_span = price_button.find_element(By.CSS_SELECTOR, ".c84e4011151df22b-label")
                            runner_data["odds"] = price_label_span.text.strip()
                        except NoSuchElementException:
                            runner_data["odds"] = "-"
                            
                        # Only add runner if we have at least a name
                        if runner_data["name"]:
                            race_data["runners"].append(runner_data)
                            
                    except Exception as e:
                        self.logger.debug(f"Error processing runner base element: {e}")
                        continue
                        
            except NoSuchElementException:
                # Fallback to the old method if the market section is not found
                self.logger.warning("Market section not found, falling back to runner lines only (no odds)")
                runner_lines = self.driver.find_elements(By.CSS_SELECTOR, SELECTORS["runner_lines"])
                
                for runner_line in runner_lines:
                    try:
                        runner_data = {}
                        
                        # Runner number
                        try:
                            number_elem = runner_line.find_element(By.CSS_SELECTOR, SELECTORS["runner_number"])
                            runner_data["number"] = number_elem.text.strip()
                        except NoSuchElementException:
                            runner_data["number"] = ""
                            
                        # Runner name
                        try:
                            name_elem = runner_line.find_element(By.CSS_SELECTOR, SELECTORS["runner_name"])
                            runner_data["name"] = name_elem.text.strip()
                        except NoSuchElementException:
                            runner_data["name"] = ""
                            
                        # Trainer name
                        try:
                            trainer_elem = runner_line.find_element(By.CSS_SELECTOR, SELECTORS["trainer_name"])
                            runner_data["trainer"] = trainer_elem.text.strip()
                        except NoSuchElementException:
                            runner_data["trainer"] = ""
                            
                        # No odds available in fallback mode
                        runner_data["odds"] = "-"
                            
                        # Only add runner if we have at least a name
                        if runner_data["name"]:
                            race_data["runners"].append(runner_data)
                            
                    except Exception as e:
                        self.logger.debug(f"Error processing runner line: {e}")
                        continue
                    
            self.logger.info(f"Scraped race {race_data['race_time']}: {len(race_data['runners'])} runners")
            return race_data
            
        except Exception as e:
            self.logger.error(f"Error scraping race data: {e}")
            return None
            
    def save_race_data(self, race_data):
        """Save race data to CSV file"""
        try:
            if not race_data or not race_data.get("race_time"):
                self.logger.warning("No valid race data to save")
                return False
            
            if not race_data.get("runners"):
                self.logger.warning("No runners data to save")
                return False
                
            # Prepare rows for CSV (one row per runner)
            rows_to_add = []
            
            for runner in race_data["runners"]:
                row = [
                    race_data["scrape_timestamp"],
                    race_data["race_date"],
                    race_data["race_time"],
                    race_data["race_datetime_full"],
                    race_data.get("meeting_name", ""),
                    race_data.get("race_info", ""),
                    runner.get("number", ""),
                    runner.get("name", ""),
                    runner.get("trainer", ""),
                    runner.get("odds", ""),
                    "2.0"  # scraper_version
                ]
                rows_to_add.append(row)
            
            # Append to CSV file
            with open(self.csv_file_path, 'a', newline='', encoding='utf-8') as csvfile:
                writer = csv.writer(csvfile)
                writer.writerows(rows_to_add)
                
            self.logger.info(f"Saved {len(rows_to_add)} runner records for race {race_data['race_datetime_full']} to CSV")
            return True
            
        except Exception as e:
            self.logger.error(f"Error saving race data to CSV: {e}")
            return False
            
    def scrape_new_races_only(self, new_races):
        """Scrape data only for the new races detected"""
        try:
            if not new_races:
                self.logger.info("No new races to scrape")
                return 0
                
            self.logger.info(f"Scraping {len(new_races)} new races")
            scraped_count = 0
            
            for race_time_info in new_races:
                race_time = race_time_info["time"]
                current_date = datetime.now().strftime("%Y-%m-%d")
                race_datetime_id = f"{current_date} {race_time}"
                
                try:
                    # Click on the race time to load its data
                    if self.click_race_time(race_time_info["button_element"]):
                        # Scrape the race data
                        race_data = self.scrape_current_race_data()
                        
                        if race_data and self.save_race_data(race_data):
                            # Mark this race as scraped
                            self.scraped_races.add(race_datetime_id)
                            scraped_count += 1
                            self.logger.info(f"Successfully scraped NEW race: {race_datetime_id}")
                        else:
                            self.logger.warning(f"Failed to scrape/save race: {race_datetime_id}")
                    else:
                        self.logger.warning(f"Failed to click race time: {race_datetime_id}")
                        
                except Exception as e:
                    self.logger.error(f"Error scraping new race {race_datetime_id}: {e}")
                    continue
                    
            self.logger.info(f"Completed scraping {scraped_count} new races")
            
            # Update dashboard after scraping new races
            if scraped_count > 0:
                self.update_dashboard_after_scraping()
            
            return scraped_count
            
        except Exception as e:
            self.logger.error(f"Error in scrape_new_races_only: {e}")
            return 0
            
    def scrape_all_races_initial(self):
        """Scrape all races on first run only"""
        try:
            self.logger.info("Initial scrape - getting all available races")
            
            # Get all available race times
            race_times = self.get_available_race_times()
            if not race_times:
                self.logger.warning("No race times found")
                return False
                
            scraped_count = 0
            
            # Scrape each race (skip disabled/past races only)
            for race_time_info in race_times:
                if race_time_info["is_disabled"]:
                    self.logger.debug(f"Skipping disabled race: {race_time_info['time']}")
                    continue
                    
                race_time = race_time_info["time"]
                current_date = datetime.now().strftime("%Y-%m-%d")
                race_datetime_id = f"{current_date} {race_time}"
                
                try:
                    # Click on the race time to load its data
                    if self.click_race_time(race_time_info["button_element"]):
                        # Scrape the race data
                        race_data = self.scrape_current_race_data()
                        
                        if race_data and self.save_race_data(race_data):
                            # Mark this race as scraped
                            self.scraped_races.add(race_datetime_id)
                            scraped_count += 1
                            self.logger.info(f"Successfully scraped initial race: {race_datetime_id}")
                        else:
                            self.logger.warning(f"Failed to scrape/save race: {race_datetime_id}")
                    else:
                        self.logger.warning(f"Failed to click race time: {race_datetime_id}")
                        
                except Exception as e:
                    self.logger.error(f"Error scraping race {race_datetime_id}: {e}")
                    continue
                    
            self.logger.info(f"Initial scrape completed: {scraped_count} races scraped")
            
            # Update dashboard after initial scraping
            if scraped_count > 0:
                self.update_dashboard_after_scraping()
            
            return scraped_count > 0
            
        except Exception as e:
            self.logger.error(f"Error in scrape_all_races_initial: {e}")
            return False
            
    def update_dashboard_after_scraping(self):
        """
        Update the race dashboard after scraping new races.
        This runs the simple_dashboard.py script to refresh the combined data.
        """
        try:
            self.logger.info("Updating race dashboard after scraping new races...")
            
            # Run the dashboard update script
            result = subprocess.run(
                ["python", "simple_dashboard.py"], 
                capture_output=True, 
                text=True, 
                timeout=60  # 60 second timeout
            )
            
            if result.returncode == 0:
                self.logger.info("✓ Dashboard updated successfully")
                # Extract summary info from output
                if result.stdout and "SUMMARY" in result.stdout:
                    lines = result.stdout.strip().split('\n')
                    for line in lines:
                        if "Total races:" in line or "Repeat race compositions:" in line:
                            self.logger.info(f"  Dashboard: {line.strip()}")
            else:
                self.logger.warning(f"Dashboard update failed with return code {result.returncode}")
                if result.stderr:
                    self.logger.error(f"Dashboard error: {result.stderr}")
                    
        except subprocess.TimeoutExpired:
            self.logger.warning("Dashboard update timed out after 60 seconds")
        except Exception as e:
            self.logger.error(f"Error updating dashboard: {e}")

    def reset_session_tracking(self):
        """Reset session-specific tracking data"""
        # Reset lineup tracking
        self.last_race_lineup = []
        self.logger.info("Session tracking reset")

    def run_continuous_scraping(self):
        """Main continuous scraping loop"""
        self.logger.info("Starting continuous race data scraper")
        
        # Reset session tracking
        self.reset_session_tracking()
        
        # Initialize WebDriver
        if not self.setup_driver():
            self.logger.error("Failed to setup WebDriver")
            return
            
        try:
            # Load the page initially
            if not self.load_page():
                self.logger.error("Failed to load initial page")
                return
                
            while True:
                try:
                    self.scrape_count += 1
                    self.logger.info(f"=== Scrape cycle {self.scrape_count} ===")
                    
                    # Get current race lineup
                    race_times = self.get_available_race_times()
                    
                    if not race_times:
                        self.logger.warning("No races found, refreshing page")
                        if not self.load_page():
                            self.logger.error("Failed to refresh page")
                            break
                        continue
                    
                    # First run - scrape all available races
                    if self.scrape_count == 1:
                        self.logger.info("First run - scraping all available races")
                        self.scrape_all_races_initial()
                        # Set initial lineup
                        current_times = [rt["time"] for rt in race_times if not rt["is_disabled"]]
                        self.last_race_lineup = current_times.copy()
                    else:
                        # Detect and scrape only NEW races
                        new_races = self.detect_new_races(race_times)
                        if new_races:
                            self.scrape_new_races_only(new_races)
                        else:
                            self.logger.info("No new races detected, waiting for next scan")
                        
                    # Wait before next scan
                    self.logger.info(f"Waiting {SCRAPER_CONFIG['scan_interval']} seconds until next scan")
                    time.sleep(SCRAPER_CONFIG["scan_interval"])
                    
                except KeyboardInterrupt:
                    self.logger.info("Received interrupt signal, stopping scraper")
                    break
                except WebDriverException as e:
                    self.logger.error(f"WebDriver error in scraping loop: {e}")
                    self.logger.info("Attempting to restart WebDriver...")
                    try:
                        self.cleanup()
                        self.reset_session_tracking()  # Reset tracking on restart
                        if self.setup_driver() and self.load_page():
                            self.logger.info("WebDriver restarted successfully")
                        else:
                            self.logger.error("Failed to restart WebDriver")
                            break
                    except Exception as restart_error:
                        self.logger.error(f"Failed to restart WebDriver: {restart_error}")
                        break
                except Exception as e:
                    self.logger.error(f"Error in scraping loop: {e}")
                    time.sleep(10)  # Wait before retrying
                    
        finally:
            self.cleanup()
            
    def cleanup(self):
        """Clean up resources"""
        try:
            if self.driver:
                self.driver.quit()
                self.logger.info("WebDriver closed")
        except Exception as e:
            self.logger.error(f"Error during cleanup: {e}")
            
def main():
    """Main entry point"""
    scraper = ContinuousRaceScraper()
    
    try:
        scraper.run_continuous_scraping()
    except KeyboardInterrupt:
        print("\nScraper stopped by user")
    except Exception as e:
        print(f"Scraper failed: {e}")
        
if __name__ == "__main__":
    main()