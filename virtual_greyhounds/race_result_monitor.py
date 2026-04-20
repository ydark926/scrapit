# race_result_monitor.py
import json
import time
import os
from datetime import datetime
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException, StaleElementReferenceException
import easyocr
from PIL import Image, ImageEnhance, ImageFilter
import numpy as np
import cv2
import csv
import subprocess
from race_result_matcher import RaceResultMatcher

# --- Configuration ---
SCREENSHOT_DIR = "/home/shreyas/code/web_scrapping/screenshots"
SCRAPPED_WINNERS_DIR = "scrapped_winners"
SCRAPPED_RACE_DATA_DIR = "scrapped_race_data"
RANKED_RESULTS_DIR = "ranked_results"

# OCR Configuration for handling video buffering
OCR_CONFIG = {
    "max_attempts": 25,           # Increased from 12 to handle buffering (was 12)
    "initial_delay": 15,          # Seconds to wait before starting OCR
    "quick_delay": 2,             # Delay for first 10 attempts (fast connection)
    "medium_delay": 3,            # Delay for attempts 11-20 (buffering)
    "slow_delay": 4,              # Delay for attempts 21+ (very slow connection)
    "quick_attempt_threshold": 10, # Switch to medium delay after this attempt
    "medium_attempt_threshold": 20 # Switch to slow delay after this attempt
}

# Create directories if they don't exist
os.makedirs(SCRAPPED_WINNERS_DIR, exist_ok=True)
os.makedirs(SCRAPPED_RACE_DATA_DIR, exist_ok=True)
os.makedirs(RANKED_RESULTS_DIR, exist_ok=True)

# Initialize EasyOCR reader (do this once globally for efficiency)
print("[OCR] Initializing EasyOCR reader (this may take a moment on first run)...")
# Using GPU if available, otherwise CPU. Set gpu=False to force CPU usage
reader = easyocr.Reader(['en'], gpu=True)  # Set gpu=False if no CUDA-capable GPU
print("[OCR] EasyOCR reader initialized successfully.")

# --- CSV Export Function ---
def append_ranked_results_to_csv(ranked_results, csv_filename):
    """
    Append ranked results to a single CSV file for all races.
    """
    try:
        if not ranked_results or "ranked_results" not in ranked_results:
            print(f"[CSV] No ranked results to append to CSV")
            return False
        
        results_list = ranked_results["ranked_results"]
        if not results_list:
            print(f"[CSV] Empty ranked results list")
            return False
        
        # Define CSV headers
        headers = [
            "Date", "Race Time", "Meeting Name", "Position", "Runner Number", 
            "Runner Name", "Trainer", "Original Odds", "Match Confidence", 
            "OCR Text Found", "Position Confidence", "Position Source", "Extraction Timestamp"
        ]
        
        # Check if file exists to determine if we need to write headers
        file_exists = os.path.exists(csv_filename)
        
        with open(csv_filename, 'a', newline='', encoding='utf-8') as csvfile:
            writer = csv.writer(csvfile)
            
            # Write header only if file is new
            if not file_exists:
                writer.writerow(headers)
                print(f"[CSV] Created new CSV file with headers: {csv_filename}")
            
            # Extract race metadata
            race_time = ranked_results.get("race_time", "")
            meeting_name = ranked_results.get("meeting_name", "")
            extraction_timestamp = ranked_results.get("extraction_timestamp", "")
            current_date = datetime.now().strftime("%Y-%m-%d")
            
            # Write each result as a row
            for result in results_list:
                row = [
                    current_date,
                    race_time,
                    meeting_name,
                    result.get("position", ""),
                    result.get("runner_number", ""),
                    result.get("runner_name", ""),
                    result.get("trainer", ""),
                    result.get("original_odds", ""),
                    result.get("match_confidence", ""),
                    result.get("ocr_text_found", ""),
                    result.get("position_confidence", ""),
                    result.get("position_source", ""),
                    extraction_timestamp
                ]
                writer.writerow(row)
        
        print(f"[CSV] Successfully appended {len(results_list)} results to {csv_filename}")
        return True
        
    except Exception as e:
        print(f"[CSV] ERROR: Failed to append to CSV file {csv_filename}: {e}")
        return False

def cleanup_screenshots(race_time_for_result, keep_winner_screenshot=True):
    """
    Delete screenshots after processing results, optionally keeping the winner screenshot.
    Also cleans up temporary full screenshots.
    """
    try:
        safe_time = race_time_for_result.replace(':', '_')
        deleted_count = 0
        kept_count = 0
        
        print(f"[CLEANUP] Starting screenshot cleanup for race {race_time_for_result}")
        
        # Get all files in screenshot directory
        if not os.path.exists(SCREENSHOT_DIR):
            print(f"[CLEANUP] Screenshot directory doesn't exist: {SCREENSHOT_DIR}")
            return
        
        for filename in os.listdir(SCREENSHOT_DIR):
            file_path = os.path.join(SCREENSHOT_DIR, filename)
            should_delete = False
            
            # Check if this screenshot belongs to the current race
            if f"race_{safe_time}" in filename or f"for_race_{safe_time}" in filename:
                should_delete = True
                
                # Keep winner screenshots if requested
                if keep_winner_screenshot and "winner_found" in filename:
                    print(f"[CLEANUP] Keeping winner screenshot: {filename}")
                    kept_count += 1
                    continue
            
            # Also clean up temporary full screenshots (these accumulate over time)
            elif filename.startswith("temp_full_screenshot_"):
                should_delete = True
                print(f"[CLEANUP] Found temporary full screenshot: {filename}")
            
            # Delete the screenshot if it should be deleted
            if should_delete:
                try:
                    os.remove(file_path)
                    print(f"[CLEANUP] Deleted screenshot: {filename}")
                    deleted_count += 1
                except Exception as e:
                    print(f"[CLEANUP] Failed to delete {filename}: {e}")
        
        print(f"[CLEANUP] Cleanup complete for race {race_time_for_result}: {deleted_count} deleted, {kept_count} kept")
        
    except Exception as e:
        print(f"[CLEANUP] ERROR during screenshot cleanup for race {race_time_for_result}: {e}")

def cleanup_temp_screenshots():
    """
    Clean up all temporary screenshots that may have been left behind.
    This runs periodically to prevent accumulation of temp files.
    """
    try:
        if not os.path.exists(SCREENSHOT_DIR):
            return
        
        deleted_count = 0
        for filename in os.listdir(SCREENSHOT_DIR):
            # Clean up any temporary full screenshots
            if filename.startswith("temp_full_screenshot_"):
                file_path = os.path.join(SCREENSHOT_DIR, filename)
                try:
                    os.remove(file_path)
                    deleted_count += 1
                    print(f"[CLEANUP] Deleted temp screenshot: {filename}")
                except Exception as e:
                    print(f"[CLEANUP] Failed to delete temp screenshot {filename}: {e}")
        
        if deleted_count > 0:
            print(f"[CLEANUP] Cleaned up {deleted_count} temporary screenshots")
            
    except Exception as e:
        print(f"[CLEANUP] ERROR during temp screenshot cleanup: {e}")

def update_dashboard_after_results():
    """
    Update the race dashboard after new results are found.
    This runs the simple_dashboard.py script to refresh the combined data.
    """
    try:
        print(f"[DASHBOARD] Updating race dashboard after new results found...")
        
        # Run the dashboard update script
        result = subprocess.run(
            ["python", "simple_dashboard.py"], 
            capture_output=True, 
            text=True, 
            timeout=60  # 60 second timeout
        )
        
        if result.returncode == 0:
            print(f"[DASHBOARD] ✓ Dashboard updated successfully")
            # Print last few lines of output for confirmation
            if result.stdout:
                lines = result.stdout.strip().split('\n')
                for line in lines[-3:]:  # Show last 3 lines
                    if line.strip():
                        print(f"[DASHBOARD]   {line}")
        else:
            print(f"[DASHBOARD] ✗ Dashboard update failed with return code {result.returncode}")
            if result.stderr:
                print(f"[DASHBOARD] Error: {result.stderr}")
                
    except subprocess.TimeoutExpired:
        print(f"[DASHBOARD] ✗ Dashboard update timed out after 60 seconds")
    except Exception as e:
        print(f"[DASHBOARD] ✗ Error updating dashboard: {e}")

def cleanup_processed_race_data(race_time_for_result):
    """
    Clean up scrapped winners and race data files after successful ranking.
    This prevents accumulation of processed intermediate files.
    """
    try:
        safe_time = race_time_for_result.replace(':', '_')
        current_date = datetime.now().strftime("%Y-%m-%d")
        deleted_count = 0
        
        print(f"[CLEANUP] Starting cleanup of processed race data for race {race_time_for_result}")
        
        # Clean up scrapped winners directory
        if os.path.exists(SCRAPPED_WINNERS_DIR):
            for filename in os.listdir(SCRAPPED_WINNERS_DIR):
                # Look for files related to this race
                if f"race_{safe_time}" in filename and current_date in filename:
                    file_path = os.path.join(SCRAPPED_WINNERS_DIR, filename)
                    try:
                        os.remove(file_path)
                        print(f"[CLEANUP] Deleted scrapped winner file: {filename}")
                        deleted_count += 1
                    except Exception as e:
                        print(f"[CLEANUP] Failed to delete scrapped winner file {filename}: {e}")
        
        # Clean up scrapped race data directory
        if os.path.exists(SCRAPPED_RACE_DATA_DIR):
            for filename in os.listdir(SCRAPPED_RACE_DATA_DIR):
                # Look for files related to this race
                if f"race_{safe_time}" in filename and current_date in filename:
                    file_path = os.path.join(SCRAPPED_RACE_DATA_DIR, filename)
                    try:
                        os.remove(file_path)
                        print(f"[CLEANUP] Deleted scrapped race data file: {filename}")
                        deleted_count += 1
                    except Exception as e:
                        print(f"[CLEANUP] Failed to delete scrapped race data file {filename}: {e}")
        
        print(f"[CLEANUP] Processed race data cleanup complete for race {race_time_for_result}: {deleted_count} files deleted")
        
    except Exception as e:
        print(f"[CLEANUP] ERROR during processed race data cleanup for race {race_time_for_result}: {e}")

# --- OCR Functions ---

def take_screenshot_of_video_area(driver, screenshot_path="temp_video_screenshot.png"):
    """
    Takes a screenshot of the browser window and crops it to the video iframe area.
    Keeps the temporary files for inspection.
    """
    print(f"[OCR] Taking screenshot and cropping to video area...")
    try:
        # 1. Take full page screenshot with a unique name
        timestamp = int(time.time())
        full_screenshot_path = os.path.join(SCREENSHOT_DIR, f"temp_full_screenshot_{timestamp}.png")
        driver.save_screenshot(full_screenshot_path)
        print(f"[OCR] Full screenshot saved to {full_screenshot_path}")

        # 2. Locate the video iframe container element
        iframe_container_selector = "._7d9116011fd56989-container"
        try:
            iframe_container = WebDriverWait(driver, 10).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, iframe_container_selector))
            )
            print(f"[OCR] Found video iframe container using selector: {iframe_container_selector}")
        except TimeoutException:
            # Fallback selector - look for the iframe directly and its parent
            fallback_selector = "._7d9116011fd56989-iframeElement"
            try:
                iframe_element = WebDriverWait(driver, 5).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, fallback_selector))
                )
                iframe_container = iframe_element.find_element(By.XPATH, "./..") # Get immediate parent
                print(f"[OCR] Found video iframe container using fallback selector (parent of iframe): {fallback_selector}")
            except TimeoutException:
                print(f"[OCR] ERROR: Could not find the video iframe container element within timeout.")
                return False

        # Get the location and size of the iframe container
        location = iframe_container.location
        size = iframe_container.size
        print(f"[OCR] Iframe container location: {location}, size: {size}")

        # Calculate crop box (left, upper, right, lower)
        left = location['x']
        top = location['y']
        right = left + size['width']
        lower = top + size['height']
        crop_box = (int(left), int(top), int(right), int(lower))
        print(f"[OCR] Calculated crop box: {crop_box}")

        # 3. Open the full screenshot and crop it
        full_img = Image.open(full_screenshot_path)
        cropped_img = full_img.crop(crop_box)
        cropped_img.save(screenshot_path)
        print(f"[OCR] Cropped video area screenshot saved to {screenshot_path}")
        print(f"      Keeping full screenshot: {full_screenshot_path}")

        return True

    except TimeoutException:
        print("[OCR] ERROR: Could not find the video iframe container element within timeout.")
        return False
    except Exception as e:
        print(f"[OCR] ERROR during screenshot/crop process: {e}")
        return False


def preprocess_image_for_ocr(image_path, output_path=None):
    """
    Preprocesses the image to improve OCR accuracy.
    Returns the path to the preprocessed image.
    """
    try:
        # Read image with PIL
        img = Image.open(image_path)
        
        # Convert to RGB if needed
        if img.mode != 'RGB':
            img = img.convert('RGB')
        
        # Enhance contrast
        enhancer = ImageEnhance.Contrast(img)
        img = enhancer.enhance(2.0)  # Increase contrast
        
        # Enhance sharpness
        enhancer = ImageEnhance.Sharpness(img)
        img = enhancer.enhance(1.5)
        
        # Convert PIL Image to OpenCV format
        img_cv = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        
        # Convert to grayscale
        gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
        
        # Apply adaptive thresholding for better text detection
        thresh = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2
        )
        
        # Denoise
        denoised = cv2.fastNlMeansDenoising(thresh, None, 10, 7, 21)
        
        # Save preprocessed image
        if output_path is None:
            base, ext = os.path.splitext(image_path)
            output_path = f"{base}_preprocessed{ext}"
        
        cv2.imwrite(output_path, denoised)
        print(f"[OCR] Preprocessed image saved to {output_path}")
        
        return output_path
        
    except Exception as e:
        print(f"[OCR] ERROR during image preprocessing: {e}")
        return image_path  # Return original if preprocessing fails


def perform_ocr_on_image(image_path):
    """
    Performs OCR on a given image using EasyOCR to extract text.
    Looks for keywords indicating a winner/place.
    Returns a tuple: (raw_ocr_text, winner_found_boolean, structured_data)
    """
    print(f"[OCR] Performing EasyOCR on image: {image_path}...")
    try:
        if not os.path.exists(image_path):
            print(f"[OCR] ERROR: Image file {image_path} not found for OCR.")
            return "", False, {}

        # Preprocess the image for better OCR
        preprocessed_path = preprocess_image_for_ocr(image_path)
        
        # Perform OCR with EasyOCR
        # Returns list of (bbox, text, confidence)
        results = reader.readtext(preprocessed_path, detail=1, paragraph=False)
        
        # Extract all text and combine
        ocr_texts = []
        detected_data = {
            "has_results": False,
            "has_1st": False,
            "has_2nd": False,
            "has_3rd": False,
            "positions": [],
            "all_text": []
        }
        
        print(f"[OCR] EasyOCR detected {len(results)} text regions:")
        for idx, (bbox, text, confidence) in enumerate(results):
            ocr_texts.append(text)
            detected_data["all_text"].append({
                "text": text,
                "confidence": confidence
            })
            print(f"      [{idx+1}] '{text}' (confidence: {confidence:.3f})")
        
        # Combine all text
        ocr_result = " ".join(ocr_texts)
        print(f"[OCR] Combined OCR text: {ocr_result}")
        
        # --- Enhanced Parsing Logic to Detect Winner/Results ---
        ocr_upper = ocr_result.upper()
        
        # Check for key indicators
        result_keywords = ["RESULT", "RESULTS"]
        position_keywords = ["1ST", "2ND", "3RD", "FIRST", "SECOND", "THIRD", "WINNER"]
        
        # Check for RESULTS keyword
        detected_data["has_results"] = any(keyword in ocr_upper for keyword in result_keywords)
        
        # Check for position indicators
        detected_data["has_1st"] = any(keyword in ocr_upper for keyword in ["1ST", "FIRST"])
        detected_data["has_2nd"] = any(keyword in ocr_upper for keyword in ["2ND", "SECOND"])
        detected_data["has_3rd"] = any(keyword in ocr_upper for keyword in ["3RD", "THIRD"])
        
        # Determine if winner is found
        # Consider it a winner detection if we see either:
        # 1. "RESULTS" + position indicators, OR
        # 2. Multiple position indicators (1st, 2nd, 3rd)
        winner_found = (
            detected_data["has_results"] or 
            detected_data["has_1st"] or 
            any(keyword in ocr_upper for keyword in position_keywords)
        )
        
        if winner_found:
            print(f"[OCR] ✓ Winner/Results indicator(s) found in OCR text.")
            print(f"      - Has 'RESULTS': {detected_data['has_results']}")
            print(f"      - Has '1ST': {detected_data['has_1st']}")
            print(f"      - Has '2ND': {detected_data['has_2nd']}")
            print(f"      - Has '3RD': {detected_data['has_3rd']}")
        else:
            print(f"[OCR] ✗ No winner/results indicators found in OCR text.")
        
        return ocr_result.strip(), winner_found, detected_data

    except Exception as e:
        print(f"[OCR] ERROR during OCR processing: {e}")
        return "", False, {}


def save_race_result(race_time_for_result, ocr_text_result, extraction_timestamp, detected_data, filename_suffix="result"):
    """
    Saves the extracted race result data (OCR text) to organized directories and processes ranking.
    """
    if not ocr_text_result:
        print(f"[RESULT] No OCR text result to save for race {race_time_for_result}.")
        return False

    safe_time = race_time_for_result.replace(':', '_')
    current_date = datetime.now().strftime("%Y-%m-%d")
    timestamp = int(time.time())
    
    # Save original OCR result to scrapped_winners directory with date
    ocr_filename = os.path.join(SCRAPPED_WINNERS_DIR, f"race_{safe_time}_{filename_suffix}_{current_date}_{timestamp}.json")
    result_entry = {
        "race_time_for_result": race_time_for_result,
        "extraction_timestamp": extraction_timestamp,
        "ocr_text_result": ocr_text_result,
        "detected_indicators": detected_data
    }

    try:
        with open(ocr_filename, 'w') as f:
            json.dump(result_entry, f, indent=2)
        print(f"[RESULT] Saved race OCR text result for race {race_time_for_result} to {ocr_filename}")
    except Exception as e:
        print(f"[RESULT] ERROR: Failed to save OCR result to {ocr_filename}: {e}")
        return False

    # Load corresponding odds data for ranking from scrapped_race_data directory
    # Try with current date first, then without date for backward compatibility
    odds_filename_with_date = os.path.join(SCRAPPED_RACE_DATA_DIR, f"race_{safe_time}_odds_initial_{current_date}.json")
    odds_filename = os.path.join(SCRAPPED_RACE_DATA_DIR, f"race_{safe_time}_odds_initial.json")
    runner_data = None
    
    try:
        if os.path.exists(odds_filename_with_date):
            with open(odds_filename_with_date, 'r') as f:
                runner_data = json.load(f)
            print(f"[RANKING] Loaded runner data from {odds_filename_with_date}")
        elif os.path.exists(odds_filename):
            with open(odds_filename, 'r') as f:
                runner_data = json.load(f)
            print(f"[RANKING] Loaded runner data from {odds_filename}")
        else:
            # Try loading from current directory for backward compatibility
            fallback_odds_filename = f"race_{safe_time}_odds_initial.json"
            if os.path.exists(fallback_odds_filename):
                with open(fallback_odds_filename, 'r') as f:
                    runner_data = json.load(f)
                print(f"[RANKING] Loaded runner data from {fallback_odds_filename} (fallback)")
            else:
                print(f"[RANKING] Warning: No odds data found at {odds_filename_with_date}, {odds_filename} or {fallback_odds_filename}")
    except Exception as e:
        print(f"[RANKING] ERROR: Failed to load odds data: {e}")

    # Process ranking if we have both OCR and runner data
    if runner_data and detected_data.get("has_results", False):
        try:
            print(f"[RANKING] Starting ranking process for race {race_time_for_result}")
            
            # Initialize the race result matcher
            matcher = RaceResultMatcher(fuzzy_threshold=0.8, confidence_threshold=0.5)
            
            # Prepare OCR data in the expected format
            ocr_data = {
                "race_time_for_result": race_time_for_result,
                "extraction_timestamp": extraction_timestamp,
                "ocr_text_result": ocr_text_result,
                "detected_indicators": detected_data
            }
            
            # Process the ranking
            ranked_results = matcher.match_and_rank(ocr_data, runner_data)
            
            # Save ranked results to ranked_results directory with date
            ranked_filename = os.path.join(RANKED_RESULTS_DIR, f"race_{safe_time}_ranked_results_{current_date}_{timestamp}.json")
            
            with open(ranked_filename, 'w') as f:
                json.dump(ranked_results, f, indent=2)
            
            print(f"[RANKING] Saved ranked results for race {race_time_for_result} to {ranked_filename}")
            
            # Append to master CSV file for all races
            master_csv_filename = os.path.join(RANKED_RESULTS_DIR, "all_race_results.csv")
            append_ranked_results_to_csv(ranked_results, master_csv_filename)
            print(f"[RANKING] Appended ranked results to master CSV: {master_csv_filename}")
            
            # Update dashboard after winner found
            update_dashboard_after_results()
            
            # Clean up screenshots after successful processing
            cleanup_screenshots(race_time_for_result, keep_winner_screenshot=True)
            print(f"[CLEANUP] Screenshot cleanup completed for race {race_time_for_result}")
            
            # Clean up processed race data files after successful ranking
            cleanup_processed_race_data(race_time_for_result)
            print(f"[CLEANUP] Processed race data cleanup completed for race {race_time_for_result}")
            
            # Print summary of ranking results
            ranked_list = ranked_results.get("ranked_results", [])
            if ranked_list:
                print(f"[RANKING] Successfully ranked {len(ranked_list)} runners:")
                for i, runner in enumerate(ranked_list[:3]):  # Show top 3
                    position = runner.get("position", i+1)
                    name = runner.get("runner_name", "Unknown")
                    confidence = runner.get("match_confidence", 0.0)
                    print(f"  {position}. {name} (confidence: {confidence:.3f})")
            else:
                print(f"[RANKING] No runners could be ranked for race {race_time_for_result}")
                
        except Exception as e:
            print(f"[RANKING] ERROR: Failed to process ranking for race {race_time_for_result}: {e}")
            print(f"[RANKING] Continuing with OCR-only result...")
    else:
        if not runner_data:
            print(f"[RANKING] Skipping ranking - no runner data available for race {race_time_for_result}")
        elif not detected_data.get("has_results", False):
            print(f"[RANKING] Skipping ranking - OCR did not detect results indicators for race {race_time_for_result}")

    return True


# --- Main Scraping and Monitoring Logic ---
def monitor_and_save_once_per_race_with_continuous_ocr():
    """Main function combining scraping and continuous OCR until winner found."""
    # Setup Firefox options
    options = Options()
    options.set_preference("general.useragent.override", "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0")
    # options.add_argument("--headless")  # Run in background (remove for debugging)
    options.set_preference("dom.webnotifications.enabled", False)

    driver = webdriver.Firefox(options=options)

    try:
        virtual_url = "https://www.betfair.com/betting/view/d-virtuals"
        print(f"Navigating to Virtual Sports page: {virtual_url}")
        driver.get(virtual_url)

        wait = WebDriverWait(driver, 30)
        print("Waiting for Virtual Sports page to load...")
        wait.until(EC.presence_of_element_located((By.TAG_NAME, "body")))

        # Basic protection check
        try:
            title_element = wait.until(EC.presence_of_element_located((By.TAG_NAME, "title")))
            title_text = driver.title.lower()
            if any(keyword in title_text for keyword in ["just a moment", "access denied", "blocked", "cloudflare"]):
                 print(f"Potential protection detected: '{driver.title}'")
                 print(f"Current URL: {driver.current_url}")
                 return
        except TimeoutException:
            print("Timed out waiting for title element.")
            return

        print("Virtual Sports page loaded successfully.")

        # Handle cookie consent popup if present
        print("Checking for cookie consent popup...")
        try:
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
                    cookie_button = WebDriverWait(driver, 3).until(
                        EC.element_to_be_clickable((By.CSS_SELECTOR, selector))
                    )
                    print(f"Found cookie consent button with selector: {selector}")
                    cookie_button.click()
                    print("✓ Cookie consent handled")
                    cookie_handled = True
                    time.sleep(2)  # Wait for popup to disappear
                    break
                except TimeoutException:
                    continue
                except Exception as e:
                    print(f"Error with cookie selector {selector}: {e}")
                    continue
            
            if not cookie_handled:
                print("No cookie consent popup found or already handled")
                
        except Exception as e:
            print(f"Error handling cookie consent: {e}")

        # Find the 'Greyhounds' tab button and click it if not already selected
        print("Finding 'Greyhounds' tab button...")
        try:
            greyhounds_tab_button = wait.until(
                EC.element_to_be_clickable((By.XPATH, "//button[contains(@aria-controls, 'tabId=1') and .//span[text()='Greyhounds']]"))
            )
            print("Found 'Greyhounds' tab button.")

            is_selected = greyhounds_tab_button.get_attribute("aria-selected") == "true"
            print(f"'Greyhounds' tab is currently selected: {is_selected}")

            if not is_selected:
                print("Clicking 'Greyhounds' tab...")
                greyhounds_tab_button.click()
                print("Clicked 'Greyhounds' tab.")
                time.sleep(1)

                is_selected_after_click = greyhounds_tab_button.get_attribute("aria-selected") == "true"
                print(f"'Greyhounds' tab selected after click: {is_selected_after_click}")
                if not is_selected_after_click:
                    print("Warning: 'Greyhounds' tab did not seem to select after clicking.")
                    return
            else:
                print("Greyhounds tab was already selected.")

        except TimeoutException:
            print("Could not find the 'Greyhounds' tab button.")
            return

        print("Successfully navigated to the Virtual Greyhounds section.")
        print("Starting monitoring loop for odds and preparing for continuous OCR result extraction...")

        # --- State Tracking Variables ---
        last_confirmed_active_race_time = None
        initial_odds_saved_for_current_race = False
        skip_first_race_flag = True
        loop_counter = 0  # For periodic temp cleanup
        print(f"  -> Initial state: skip_first_race_flag = {skip_first_race_flag}")

        while True:
            try:
                loop_counter += 1
                current_time_str = datetime.now().strftime("%H:%M")
                print(f"\n--- Checking active race card at system time: {current_time_str} ---")
                
                # Periodic cleanup of temp screenshots (every 10 loops)
                if loop_counter % 10 == 0:
                    cleanup_temp_screenshots()

                # --- Scrape Race Details and Odds ---
                main_card_container = driver.find_element(By.CSS_SELECTOR, ".a555e14c6d7430fd-cardContainer")
                race_details_section = main_card_container.find_element(By.CSS_SELECTOR, "section._8f0a373f08853731-cardItem:first-of-type")
                race_details_container = race_details_section.find_element(By.CSS_SELECTOR, "._5603ba10916efca5-raceDetails")

                card_race_time_elem = race_details_container.find_element(By.CSS_SELECTOR, "._5603ba10916efca5-raceTime")
                card_race_time = card_race_time_elem.text if card_race_time_elem else "N/A"
                meeting_name_elem = race_details_container.find_element(By.CSS_SELECTOR, "._5603ba10916efca5-meetingName")
                meeting_name = meeting_name_elem.text if meeting_name_elem else "N/A"
                race_info_elem = race_details_container.find_element(By.CSS_SELECTOR, "._5603ba10916efca5-raceInfoLabel")
                race_info = race_info_elem.text if race_info_elem else "N/A"

                print(f"  Race details found in card: Time={card_race_time}, Meeting={meeting_name}, Info={race_info}")

                # --- Lifecycle Logic ---
                if card_race_time != last_confirmed_active_race_time:
                    print(f"  *** NEW RACE DETECTED in card: {card_race_time} at {meeting_name} ***")

                    if skip_first_race_flag:
                        print(f"    -> Skipping data saving for the FIRST detected race: {card_race_time}")
                        skip_first_race_flag = False
                        last_confirmed_active_race_time = card_race_time
                        initial_odds_saved_for_current_race = False
                        print(f"    -> Flag 'skip_first_race_flag' reset to False. Ready to process the next race.")
                        time.sleep(5)
                        continue

                    race_time_for_ocr_context = last_confirmed_active_race_time
                    last_confirmed_active_race_time = card_race_time
                    initial_odds_saved_for_current_race = False
                    print(f"    -> Flags reset for new race {card_race_time}.")

                    # --- Save Initial Odds ---
                    market_section = main_card_container.find_element(By.CSS_SELECTOR, "section._8f0a373f08853731-cardItem:nth-of-type(2)")
                    runners_list = market_section.find_element(By.CSS_SELECTOR, ".eb19060529e30517-runnersList")
                    runner_base_elements = runners_list.find_elements(By.CSS_SELECTOR, ".fab7be3206dfee4e-runnerBase")

                    print(f"    Found {len(runner_base_elements)} runners in the race card for {card_race_time}.")

                    runners_data = []
                    all_odds_are_dash_in_this_check = True
                    for k, runner_base_elem in enumerate(runner_base_elements):
                        try:
                            runner_line = runner_base_elem.find_element(By.CSS_SELECTOR, "._2c8379da38deee69-virtualRunnerLine")
                            runner_number_elem = runner_line.find_element(By.CSS_SELECTOR, "._2c8379da38deee69-virtualRunnerNumber")
                            runner_number = runner_number_elem.text.strip() if runner_number_elem else "N/A"
                            runner_name_elem = runner_line.find_element(By.CSS_SELECTOR, ".typography-h152")
                            runner_name = runner_name_elem.text.strip() if runner_name_elem else "N/A"
                            runner_trainer_elem = runner_line.find_element(By.CSS_SELECTOR, "._2c8379da38deee69-description")
                            runner_trainer = runner_trainer_elem.text.strip() if runner_trainer_elem else "N/A"

                            price_button = runner_base_elem.find_element(By.CSS_SELECTOR, ".fab7be3206dfee4e-sportsbookButtonsContainer .c84e4011151df22b-button")
                            price_label_span = price_button.find_element(By.CSS_SELECTOR, ".c84e4011151df22b-label")
                            runner_odds = price_label_span.text.strip()

                            if runner_odds != "-":
                                all_odds_are_dash_in_this_check = False

                            runner_data = {
                                "number": runner_number,
                                "name": runner_name,
                                "trainer": runner_trainer,
                                "odds": runner_odds,
                            }
                            runners_data.append(runner_data)
                            print(f"      - Runner {k+1}: #{runner_number} {runner_name} (Trainer: {runner_trainer}) - Odds: {runner_odds}")
                        except NoSuchElementException as e:
                            print(f"        - Could not find all details for runner {k+1}: {e}")
                            continue

                    current_race_data_snapshot = {
                        "snapshot_timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "race_time": card_race_time,
                        "meeting_name": meeting_name,
                        "race_info": race_info,
                        "status": "active_race_snapshot",
                        "runners": runners_data
                    }

                    if runners_data and not all_odds_are_dash_in_this_check and not initial_odds_saved_for_current_race and not skip_first_race_flag:
                        print(f"    -> Initial odds (non-dash) detected for race {card_race_time}.")

                        safe_time = card_race_time.replace(':', '_')
                        current_date = datetime.now().strftime("%Y-%m-%d")
                        filename = os.path.join(SCRAPPED_RACE_DATA_DIR, f"race_{safe_time}_odds_initial_{current_date}.json")
                        print(f"    -> Saving initial odds snapshot for race {card_race_time} to {filename}")

                        try:
                            with open(filename, 'w') as f:
                                json.dump(current_race_data_snapshot, f, indent=2)
                            print(f"    -> Successfully saved data to {filename}")
                        except Exception as e:
                            print(f"    -> Failed to save data to {filename}: {e}")

                        initial_odds_saved_for_current_race = True
                        print(f"    -> Flag 'initial_odds_saved_for_current_race' set to True for race {card_race_time}.")

                        # --- Continuous OCR Loop ---
                        if race_time_for_ocr_context:
                            print(f"[{datetime.now().strftime('%H:%M:%S')}] - New race {card_race_time} detected. Will start OCR for PREVIOUS RACE {race_time_for_ocr_context} after {OCR_CONFIG['initial_delay']}-second delay...")
                            
                            time.sleep(OCR_CONFIG['initial_delay'])
                            
                            print(f"[{datetime.now().strftime('%H:%M:%S')}] - STARTING CONTINUOUS OCR CAPTURE for PREVIOUS RACE {race_time_for_ocr_context}!")

                            ocr_attempt_count = 0
                            max_ocr_attempts = OCR_CONFIG['max_attempts']
                            winner_found_in_ocr = False
                            ocr_result_text_final = ""
                            detected_data_final = {}
                            
                            estimated_total_time = (max_ocr_attempts * 2.5)  # Rough estimate
                            print(f"[OCR] Extended OCR window: {max_ocr_attempts} attempts over ~{estimated_total_time:.0f} seconds to handle video buffering")

                            while not winner_found_in_ocr and ocr_attempt_count < max_ocr_attempts:
                                ocr_attempt_count += 1
                                print(f"[{datetime.now().strftime('%H:%M:%S')}] - OCR Attempt {ocr_attempt_count}/{max_ocr_attempts} for race {race_time_for_ocr_context}")

                                timestamp_for_ocr = int(time.time())
                                screenshot_path = os.path.join(
                                    SCREENSHOT_DIR,
                                    f"ocr_screenshot_for_race_{race_time_for_ocr_context.replace(':', '_')}_{timestamp_for_ocr}_attempt_{ocr_attempt_count}.png"
                                )
                                
                                if not take_screenshot_of_video_area(driver, screenshot_path):
                                    print(f"[RESULT] Failed to take/crop screenshot for OCR attempt {ocr_attempt_count}. Retrying...")
                                    time.sleep(2)
                                    continue

                                ocr_result_text_raw, winner_found_in_ocr, detected_data = perform_ocr_on_image(screenshot_path)
                                ocr_result_text_final = ocr_result_text_raw
                                detected_data_final = detected_data

                                if winner_found_in_ocr:
                                    print(f"[{datetime.now().strftime('%H:%M:%S')}] - ✓ WINNER INDICATOR FOUND in OCR text for race {race_time_for_ocr_context}!")
                                    extraction_ts = time.strftime("%Y-%m-%d %H:%M:%S")
                                    save_race_result(race_time_for_ocr_context, ocr_result_text_final, extraction_ts, detected_data_final, f"ocr_result_winner_found_{timestamp_for_ocr}")
                                    print(f"[RESULT] Keeping OCR screenshot (winner found): {screenshot_path}")
                                    break
                                else:
                                    print(f"[{datetime.now().strftime('%H:%M:%S')}] - ✗ No winner indicator in OCR text for race {race_time_for_ocr_context}.")
                                    print(f"[RESULT] Keeping OCR screenshot (no winner yet): {screenshot_path}")
                                    if ocr_attempt_count < max_ocr_attempts:
                                        # Progressive delay: shorter delays early, longer delays later for buffering
                                        if ocr_attempt_count <= OCR_CONFIG['quick_attempt_threshold']:
                                            delay = OCR_CONFIG['quick_delay']  # Quick attempts first
                                        elif ocr_attempt_count <= OCR_CONFIG['medium_attempt_threshold']:
                                            delay = OCR_CONFIG['medium_delay']  # Medium delay for buffering
                                        else:
                                            delay = OCR_CONFIG['slow_delay']  # Longer delay for very slow connections
                                        
                                        print(f"      -> Waiting {delay} seconds before next OCR attempt...")
                                        time.sleep(delay)

                            # Calculate total OCR time for monitoring
                            total_ocr_time = (max_ocr_attempts - 1) * 2.5  # Approximate average delay
                            
                            if not winner_found_in_ocr:
                                print(f"[{datetime.now().strftime('%H:%M:%S')}] - STOPPED OCR for race {race_time_for_ocr_context} after {max_ocr_attempts} attempts (~{total_ocr_time:.0f} seconds). No winner indicator found.")
                                print(f"[OCR] Extended window completed - may have been video buffering or results not displayed")
                                # Clean up screenshots since no winner was found
                                cleanup_screenshots(race_time_for_ocr_context, keep_winner_screenshot=False)
                                print(f"[CLEANUP] Cleaned up screenshots for race {race_time_for_ocr_context} (no winner found)")
                            else:
                                print(f"[{datetime.now().strftime('%H:%M:%S')}] - ✓ SUCCESSFULLY STOPPED OCR for race {race_time_for_ocr_context} as winner was found after {ocr_attempt_count} attempts.")
                                if ocr_attempt_count > 12:
                                    print(f"[OCR] ⚠️  Results found in extended window (attempt {ocr_attempt_count}) - likely video buffering occurred")
                                else:
                                    print(f"[OCR] ✓ Results found in normal window (attempt {ocr_attempt_count}) - good connection")

                else:
                    print(f"  Race time ({card_race_time}) unchanged since last check.")

                time.sleep(10)

            except (NoSuchElementException, StaleElementReferenceException) as e:
                print(f"Element error during monitoring: {e}")
                time.sleep(5)
            except Exception as e:
                print(f"An unexpected error occurred during monitoring: {e}")
                time.sleep(5)

    except KeyboardInterrupt:
        print("\nMonitoring interrupted by user.")
    except Exception as e:
        print(f"An unexpected error occurred in the main loop: {e}")
    finally:
        pass
        print("Browser remains open. You can inspect the page or stop the script manually.")


if __name__ == "__main__":
    # Create screenshot directory if it doesn't exist
    os.makedirs(SCREENSHOT_DIR, exist_ok=True)
    monitor_and_save_once_per_race_with_continuous_ocr()