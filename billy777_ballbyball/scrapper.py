from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from selenium.webdriver.common.action_chains import ActionChains
from selenium_stealth import stealth
import time
import random
import csv
import os

def initialize_driver():
    """Initialize Chrome driver with stealth settings"""
    options = webdriver.ChromeOptions()
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-gpu")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option('useAutomationExtension', False)
    
    driver = webdriver.Chrome(options=options)
    
    stealth(driver,
        languages=["en-US", "en"],
        vendor="Google Inc.",
        platform="Linux x86_64",
        webgl_vendor="Intel Inc.",
        renderer="Intel Iris OpenGL Engine",
        fix_hairline=True,
    )
    
    return driver

def human_delay(min_sec=2, max_sec=5):
    """Add random human-like delays"""
    delay = random.uniform(min_sec, max_sec)
    time.sleep(delay)

def human_mouse_move(driver, element):
    """Simulate human-like mouse movement"""
    actions = ActionChains(driver)
    actions.move_to_element(element).perform()
    time.sleep(random.uniform(0.3, 0.8))

def random_scroll(driver):
    """Simulate random scrolling behavior"""
    scroll_amount = random.randint(100, 400)
    driver.execute_script(f"window.scrollBy(0, {scroll_amount});")
    time.sleep(random.uniform(0.5, 1.5))

def close_popup_if_present(driver):
    """Close popup if it appears (with human-like delay)"""
    try:
        close_button = WebDriverWait(driver, 3).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, ".close-home-modal"))
        )
        human_delay(2, 4)
        close_button.click()
        print("Popup closed successfully")
        human_delay(1, 2)
        return True
    except TimeoutException:
        return False

def navigate_to_ball_by_ball(driver):
    """Navigate to the Ball by Ball page - returns True on success"""
    try:
        print("\n" + "="*60)
        print("🔄 STARTING NAVIGATION SEQUENCE")
        print("="*60)
        
        # Step 1: Navigate to billy777.com
        print("Step 1: Navigating to billy777.com...")
        driver.get("https://billy777.com/")
        driver.maximize_window()
        human_delay(3, 5)
        
        random_scroll(driver)
        close_popup_if_present(driver)
        
        # Step 2: Click on Demo button
        print("Step 2: Clicking on Demo button...")
        demo_button = WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, "button.btn-demo.d-none-mobile"))
        )
        human_mouse_move(driver, demo_button)
        demo_button.click()
        print("Demo button clicked")
        human_delay(2, 4)
        
        close_popup_if_present(driver)
        
        # Step 3: Click on Live Casino button in topbar
        print("Step 3: Clicking on Live Casino button...")
        casino_button = WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, "a[href='/owncasino']"))
        )
        human_mouse_move(driver, casino_button)
        casino_button.click()
        print("Live Casino button clicked")
        human_delay(3, 5)
        
        random_scroll(driver)
        human_delay(1, 2)
        close_popup_if_present(driver)
        
        # Step 4: Click on Ball by Ball banner
        print("Step 4: Looking for Ball by Ball banner...")
        ball_by_ball_banner = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "a[href='/casino/ball_by_ball']"))
        )
        
        driver.execute_script("arguments[0].scrollIntoView({behavior: 'smooth', block: 'center'});", ball_by_ball_banner)
        human_delay(2, 3)
        
        try:
            human_mouse_move(driver, ball_by_ball_banner)
        except:
            pass
        
        driver.execute_script("arguments[0].click();", ball_by_ball_banner)
        print("Ball by Ball banner clicked")
        human_delay(3, 5)
        
        close_popup_if_present(driver)
        
        print("✅ Successfully navigated to Ball by Ball page")
        print("="*60 + "\n")
        
        # Wait for page to load completely
        time.sleep(5)
        return True
        
    except Exception as e:
        print(f"❌ Navigation failed: {e}")
        return False

def scrape_latest_result(driver):
    """Scrape latest result from sidebar"""
    try:
        first_result = driver.find_element(By.CSS_SELECTOR, ".casino-video-last-results span.resulttie:first-child")
        first_result.click()
        time.sleep(2)
        
        round_id_element = driver.find_element(By.CSS_SELECTOR, ".casino-result-round div:first-child")
        round_id = round_id_element.text.replace("Round ID: ", "").strip()
        
        result_element = driver.find_element(By.CSS_SELECTOR, ".cricket20ballpopup span")
        result = result_element.text.strip()
        
        close_button = driver.find_element(By.CSS_SELECTOR, ".modal-header button.close")
        close_button.click()
        time.sleep(1)
        
        return {
            "round_id": round_id,
            "result": result,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
        }
    except Exception as e:
        print(f"Error scraping result: {e}")
        try:
            close_button = driver.find_element(By.CSS_SELECTOR, ".modal-header button.close")
            close_button.click()
        except:
            pass
        return None

def scrape_odds(driver):
    """Scrape odds data - returns single row structure"""
    try:
        # Get Round ID
        round_id_element = driver.find_element(By.CSS_SELECTOR, ".casino-video-rid")
        round_id = round_id_element.text.replace("Round ID: ", "").strip()
        
        # Initialize odds data with round info
        odds_data = {
            "round_id": round_id,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "min_max": ""
        }
        
        # Find all betting options
        bet_rows = driver.find_elements(By.CSS_SELECTOR, ".fancy-tripple")
        
        for bet_row in bet_rows:
            try:
                # Get bet name (0 Runs, 1 Runs, etc.)
                bet_name_element = bet_row.find_element(By.CSS_SELECTOR, ".nation-name p")
                bet_name = bet_name_element.text.strip().replace(" ", "_")
                
                # Get odds value
                odds_element = bet_row.find_element(By.CSS_SELECTOR, ".bl-box.back .odds")
                odds_value = odds_element.text.strip()
                
                # Get min/max values (only need to get once)
                if not odds_data["min_max"]:
                    odds_data["min_max"] = bet_row.find_element(By.CSS_SELECTOR, ".fancy-min-max").text
                
                # Add odds as a field in the dictionary
                odds_data[bet_name] = odds_value
                
            except:
                continue
        
        return odds_data
    except Exception as e:
        raise Exception(f"Scraping error: {e}")

def save_to_csv(csv_filename, csv_headers, odds_data):
    """Save odds to CSV in single row format"""
    try:
        with open(csv_filename, 'a', newline='') as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=csv_headers)
            
            # Create a row with all data
            row = {
                "round_id": odds_data["round_id"],
                "timestamp": odds_data["timestamp"],
                "0_Runs": odds_data.get("0_Runs", ""),
                "1_Runs": odds_data.get("1_Runs", ""),
                "2_Runs": odds_data.get("2_Runs", ""),
                "3_Runs": odds_data.get("3_Runs", ""),
                "4_Runs": odds_data.get("4_Runs", ""),
                "6_Runs": odds_data.get("6_Runs", ""),
                "Boundary": odds_data.get("Boundary", ""),
                "Wicket": odds_data.get("Wicket", ""),
                "Extra_Runs": odds_data.get("Extra_Runs", ""),
                "min_max": odds_data["min_max"],
                "result": ""
            }
            
            writer.writerow(row)
        return True
    except Exception as e:
        print(f"Error saving to CSV: {e}")
        return False

def update_result_in_csv(csv_filename, csv_headers, round_id, result):
    """Update result in CSV for a specific round_id"""
    try:
        # Read all rows
        rows = []
        with open(csv_filename, 'r', newline='') as csvfile:
            reader = csv.DictReader(csvfile)
            rows = list(reader)
        
        # Update rows with matching round_id
        updated = False
        for row in rows:
            if row["round_id"] == round_id and not row["result"]:
                row["result"] = result
                updated = True
        
        # Write back to CSV
        if updated:
            with open(csv_filename, 'w', newline='') as csvfile:
                writer = csv.DictWriter(csvfile, fieldnames=csv_headers)
                writer.writeheader()
                writer.writerows(rows)
            
            # Trigger pattern analysis after result is added
            try:
                from pattern_matcher import analyze_patterns
                print(f"\n📊 Running pattern analysis...")
                analyze_patterns(csv_filename)
            except Exception as e:
                print(f"  ⚠ Pattern analysis failed: {e}")
            
            return True
        return False
    except Exception as e:
        print(f"Error updating result in CSV: {e}")
        return False

def main():
    # CSV file setup
    csv_filename = "ball_by_ball_data.csv"
    csv_headers = [
        "round_id", "timestamp", 
        "0_Runs", "1_Runs", "2_Runs", "3_Runs", "4_Runs", "6_Runs", 
        "Boundary", "Wicket", "Extra_Runs", 
        "min_max", "result"
    ]
    
    # Create CSV file with headers if it doesn't exist
    if not os.path.exists(csv_filename):
        with open(csv_filename, 'w', newline='') as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=csv_headers)
            writer.writeheader()
        print(f"Created new CSV file: {csv_filename}")
    else:
        print(f"Using existing CSV file: {csv_filename}")
    
    driver = None
    consecutive_errors = 0
    MAX_CONSECUTIVE_ERRORS = 5  # Restart after 5 consecutive errors
    
    try:
        while True:  # Outer loop for automatic recovery
            try:
                # Initialize driver and navigate
                if driver is None:
                    driver = initialize_driver()
                
                if not navigate_to_ball_by_ball(driver):
                    print("⚠️ Navigation failed, retrying in 30 seconds...")
                    time.sleep(30)
                    continue
                
                # Reset error counter after successful navigation
                consecutive_errors = 0
                
                # Start monitoring odds and results
                print("\n" + "="*60)
                print("🎯 Starting odds and results monitoring...")
                print("="*60)
                
                last_round_id = None
                saved_rounds = set()
                rounds_with_results = set()
                
                while True:  # Inner loop for scraping
                    try:
                        odds_data = scrape_odds(driver)
                        
                        # Reset error counter on successful scrape
                        consecutive_errors = 0
                        
                        if odds_data:
                            current_round_id = odds_data["round_id"]
                            
                            # Check if round ID changed
                            if current_round_id != last_round_id:
                                print(f"\n{'='*60}")
                                print(f"🆕 NEW ROUND DETECTED!")
                                print(f"{'='*60}")
                                print(f"Round ID: {current_round_id}")
                                print(f"Timestamp: {odds_data['timestamp']}")
                                print(f"{'-'*60}")
                                
                                # When new round starts, try to get result of previous round
                                if last_round_id and last_round_id not in rounds_with_results:
                                    print(f"\n🔍 Fetching result for previous round: {last_round_id}")
                                    result_data = scrape_latest_result(driver)
                                    if result_data and result_data["round_id"] == last_round_id:
                                        if update_result_in_csv(csv_filename, csv_headers, last_round_id, result_data["result"]):
                                            rounds_with_results.add(last_round_id)
                                            print(f"  ✓ Result updated | Round ID: {last_round_id} | Result: {result_data['result']}")
                                        else:
                                            print(f"  ✗ Failed to update result for Round ID: {last_round_id}")
                                    else:
                                        print(f"  ⚠ Result not yet available for Round ID: {last_round_id}")
                                
                                last_round_id = current_round_id
                            
                            # Only save if this round hasn't been saved yet
                            if current_round_id not in saved_rounds:
                                if save_to_csv(csv_filename, csv_headers, odds_data):
                                    saved_rounds.add(current_round_id)
                                    print(f"\n✓ Odds saved | Round ID: {current_round_id} | Time: {odds_data['timestamp']}")
                                    
                                    # Print odds data in a nice format
                                    print(f"  0 Runs: {odds_data.get('0_Runs', 'N/A'):>6} | 1 Runs: {odds_data.get('1_Runs', 'N/A'):>6} | 2 Runs: {odds_data.get('2_Runs', 'N/A'):>6}")
                                    print(f"  3 Runs: {odds_data.get('3_Runs', 'N/A'):>6} | 4 Runs: {odds_data.get('4_Runs', 'N/A'):>6} | 6 Runs: {odds_data.get('6_Runs', 'N/A'):>6}")
                                    print(f"  Boundary: {odds_data.get('Boundary', 'N/A'):>4} | Wicket: {odds_data.get('Wicket', 'N/A'):>5} | Extra: {odds_data.get('Extra_Runs', 'N/A'):>6}")
                                    print(f"  {odds_data['min_max']}")
                                else:
                                    print(f"\n✗ Failed to save odds | Round ID: {current_round_id}")
                            else:
                                print(f"\n⏭ Odds already saved | Round ID: {current_round_id}")
                        
                        # Wait before next scrape
                        time.sleep(2)
                        
                    except Exception as e:
                        consecutive_errors += 1
                        print(f"\n⚠️ Error in scraping loop (#{consecutive_errors}): {e}")
                        
                        if consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                            print(f"\n🔄 Too many consecutive errors ({consecutive_errors}). Restarting navigation...")
                            # Close current driver
                            try:
                                driver.quit()
                            except:
                                pass
                            driver = None
                            time.sleep(5)
                            break  # Break inner loop to restart navigation
                        
                        time.sleep(2)
            
            except KeyboardInterrupt:
                raise
            
            except Exception as e:
                print(f"\n❌ Critical error in outer loop: {e}")
                print("🔄 Restarting in 30 seconds...")
                try:
                    if driver:
                        driver.quit()
                except:
                    pass
                driver = None
                time.sleep(30)
    
    except KeyboardInterrupt:
        print("\n\n🛑 Shutting down gracefully...")
        if driver:
            driver.quit()
        print("✅ Browser closed")
    
    except Exception as e:
        print(f"\n❌ Fatal error: {str(e)}")
        import traceback
        traceback.print_exc()
    finally:
        if driver:
            try:
                driver.quit()
            except:
                pass

if __name__ == "__main__":
    main()