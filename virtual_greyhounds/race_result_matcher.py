"""
Race Result Matcher Module

This module provides functionality to match OCR-extracted race results 
with structured runner data and determine accurate finishing positions.
"""

from typing import Dict, List, Tuple, Optional
import logging
import re
import time
import traceback
from datetime import datetime
from fuzzywuzzy import fuzz, process


# Configuration constants for the ranking system
RANKING_CONFIG = {
    # Matching thresholds
    "fuzzy_threshold": 0.8,           # Minimum similarity score for fuzzy matching (0.0-1.0)
    "confidence_threshold": 0.5,      # Minimum confidence to include a match (0.0-1.0)
    "low_confidence_threshold": 0.3,  # Threshold for flagging low confidence matches
    
    # Position analysis settings
    "max_position_distance": 100,     # Maximum pixel distance for position correlation
    "position_weight": 0.3,           # Weight given to position analysis vs text matching
    
    # Fallback strategies
    "enable_number_fallback": True,   # Use runner numbers when name matching fails
    "enable_partial_matching": True,  # Allow partial name matches
    "min_name_length": 2,            # Minimum length for valid runner names
    "max_edit_distance": 3,          # Maximum character edits for fuzzy matching
    
    # Algorithm settings
    "matching_algorithm": "fuzzy_with_position",  # Primary matching algorithm
    "fallback_algorithms": ["partial_match", "number_match"],  # Fallback strategies
    
    # Logging and debugging
    "debug_logging": True,           # Enable detailed debug logging
    "log_level": "INFO",            # Logging level (DEBUG, INFO, WARNING, ERROR)
    "log_unmatched": True,          # Log unmatched OCR text and runners
    "save_debug_data": False,       # Save intermediate processing data for debugging
    
    # Performance settings
    "max_processing_time": 30,      # Maximum processing time in seconds
    "batch_size": 50,              # Batch size for processing large datasets
    
    # Output formatting
    "include_metadata": True,       # Include detailed metadata in results
    "round_confidence": 3,         # Decimal places for confidence scores
    "sort_by_position": True       # Sort results by finishing position
}

# Confidence level thresholds
CONFIDENCE_LEVELS = {
    "HIGH": 0.8,
    "MEDIUM": 0.5,
    "LOW": 0.3
}

# Position indicators that might appear in OCR text
POSITION_INDICATORS = [
    "1st", "2nd", "3rd", "4th", "5th", "6th",
    "first", "second", "third", "fourth", "fifth", "sixth",
    "winner", "place", "placed"
]


def validate_configuration() -> Tuple[bool, List[str]]:
    """
    Validate the RANKING_CONFIG dictionary for required settings and valid values.
    
    Returns:
        tuple: (is_valid, list_of_errors)
    """
    errors = []
    
    # Check required configuration keys
    required_keys = [
        "fuzzy_threshold", "confidence_threshold", "matching_algorithm",
        "debug_logging", "log_level"
    ]
    
    for key in required_keys:
        if key not in RANKING_CONFIG:
            errors.append(f"Missing required configuration key: {key}")
    
    # Validate threshold values
    for threshold_key in ["fuzzy_threshold", "confidence_threshold", "low_confidence_threshold"]:
        if threshold_key in RANKING_CONFIG:
            value = RANKING_CONFIG[threshold_key]
            if not isinstance(value, (int, float)) or not (0.0 <= value <= 1.0):
                errors.append(f"Invalid {threshold_key}: must be a number between 0.0 and 1.0")
    
    # Validate log level
    if "log_level" in RANKING_CONFIG:
        valid_levels = ["DEBUG", "INFO", "WARNING", "ERROR"]
        if RANKING_CONFIG["log_level"] not in valid_levels:
            errors.append(f"Invalid log_level: must be one of {valid_levels}")
    
    # Validate algorithm settings
    if "matching_algorithm" in RANKING_CONFIG:
        valid_algorithms = ["fuzzy_with_position", "fuzzy_only", "position_only"]
        if RANKING_CONFIG["matching_algorithm"] not in valid_algorithms:
            errors.append(f"Invalid matching_algorithm: must be one of {valid_algorithms}")
    
    # Validate numeric settings
    numeric_settings = {
        "max_position_distance": (1, 1000),
        "min_name_length": (1, 10),
        "max_edit_distance": (1, 10),
        "max_processing_time": (1, 300),
        "batch_size": (1, 1000)
    }
    
    for setting, (min_val, max_val) in numeric_settings.items():
        if setting in RANKING_CONFIG:
            value = RANKING_CONFIG[setting]
            if not isinstance(value, (int, float)) or not (min_val <= value <= max_val):
                errors.append(f"Invalid {setting}: must be a number between {min_val} and {max_val}")
    
    return len(errors) == 0, errors


def setup_logging(log_level: str = None, enable_debug: bool = None) -> logging.Logger:
    """
    Set up logging configuration for the race result matcher.
    
    Args:
        log_level: Logging level (DEBUG, INFO, WARNING, ERROR)
        enable_debug: Whether to enable debug logging
        
    Returns:
        logging.Logger: Configured logger instance
    """
    # Use config values if not provided
    if log_level is None:
        log_level = RANKING_CONFIG.get("log_level", "INFO")
    if enable_debug is None:
        enable_debug = RANKING_CONFIG.get("debug_logging", True)
    
    # Set debug level if enabled
    if enable_debug and log_level == "INFO":
        log_level = "DEBUG"
    
    # Configure logging format
    log_format = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    
    # Set up the logger
    logger = logging.getLogger("race_result_matcher")
    logger.setLevel(getattr(logging, log_level.upper()))
    
    # Remove existing handlers to avoid duplicates
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
    
    # Create console handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(getattr(logging, log_level.upper()))
    console_formatter = logging.Formatter(log_format)
    console_handler.setFormatter(console_formatter)
    logger.addHandler(console_handler)
    
    # Prevent propagation to root logger
    logger.propagate = False
    
    return logger


def handle_processing_error(error: Exception, context: str, logger: logging.Logger, 
                          ocr_data: Dict = None, runner_data: Dict = None) -> Dict:
    """
    Handle processing errors with consistent logging and error reporting.
    
    Args:
        error: The exception that occurred
        context: Description of where the error occurred
        logger: Logger instance for error reporting
        ocr_data: OCR data for context (optional)
        runner_data: Runner data for context (optional)
        
    Returns:
        dict: Error information for inclusion in results
    """
    error_message = f"Error in {context}: {str(error)}"
    
    # Log the error with full traceback if debug logging is enabled
    if RANKING_CONFIG.get("debug_logging", False):
        logger.error(f"{error_message}\nTraceback: {traceback.format_exc()}")
    else:
        logger.error(error_message)
    
    # Create error info dictionary
    error_info = {
        "error_type": type(error).__name__,
        "error_message": str(error),
        "context": context,
        "timestamp": datetime.now().isoformat()
    }
    
    # Add data context if available and debug logging is enabled
    if RANKING_CONFIG.get("debug_logging", False):
        if ocr_data:
            error_info["ocr_data_available"] = True
            error_info["ocr_race_time"] = ocr_data.get("race_time_for_result", "unknown")
        if runner_data:
            error_info["runner_data_available"] = True
            error_info["runner_count"] = len(runner_data.get("runners", []))
    
    return error_info


class FallbackStrategy:
    """Implements fallback strategies for when primary matching fails."""
    
    def __init__(self, logger: logging.Logger):
        self.logger = logger
    
    def try_number_matching(self, ocr_text: str, runners: List[Dict]) -> List[Dict]:
        """
        Attempt to match runners by their numbers when name matching fails.
        
        Args:
            ocr_text: OCR text to search for numbers
            runners: List of runner data with numbers
            
        Returns:
            list: Matched runners based on number matching
        """
        if not RANKING_CONFIG.get("enable_number_fallback", True):
            return []
        
        self.logger.debug("Attempting number-based fallback matching")
        
        # Extract numbers from OCR text
        number_pattern = r'\b(\d{1,2})\b'  # Match 1-2 digit numbers
        found_numbers = re.findall(number_pattern, ocr_text)
        
        matched_runners = []
        for number in found_numbers:
            # Find runner with matching number
            matching_runner = next(
                (r for r in runners if str(r.get("number", "")).strip() == number.strip()), 
                None
            )
            
            if matching_runner:
                matched_runner = {
                    "text": f"#{number}",
                    "cleaned_text": f"#{number}",
                    "match_confidence": 0.6,  # Medium confidence for number matching
                    "runner_info": matching_runner,
                    "bounding_box": {},
                    "position_info": {},
                    "ocr_confidence": 0.8,
                    "match_method": "number_fallback"
                }
                matched_runners.append(matched_runner)
                self.logger.info(f"Number fallback matched runner #{number}: {matching_runner.get('name', 'Unknown')}")
        
        return matched_runners
    
    def try_partial_matching(self, ocr_names: List[str], runners: List[Dict]) -> List[Dict]:
        """
        Attempt partial name matching for names that didn't match exactly.
        
        Args:
            ocr_names: List of OCR text entries that didn't match
            runners: List of runner data
            
        Returns:
            list: Matched runners based on partial matching
        """
        if not RANKING_CONFIG.get("enable_partial_matching", True):
            return []
        
        self.logger.debug("Attempting partial name matching")
        
        matched_runners = []
        runner_names = [r.get("name", "") for r in runners]
        
        for ocr_name in ocr_names:
            if len(ocr_name) < RANKING_CONFIG.get("min_name_length", 2):
                continue
            
            # Try matching individual words
            ocr_words = ocr_name.split()
            for word in ocr_words:
                if len(word) < 3:  # Skip very short words
                    continue
                
                # Look for runners whose names contain this word
                for runner in runners:
                    runner_name = runner.get("name", "").lower()
                    if word.lower() in runner_name:
                        # Calculate confidence based on word length vs full name
                        confidence = min(0.7, len(word) / len(runner_name))
                        
                        if confidence >= RANKING_CONFIG.get("low_confidence_threshold", 0.3):
                            matched_runner = {
                                "text": ocr_name,
                                "cleaned_text": word,
                                "match_confidence": confidence,
                                "runner_info": runner,
                                "bounding_box": {},
                                "position_info": {},
                                "ocr_confidence": 0.5,
                                "match_method": "partial_word"
                            }
                            matched_runners.append(matched_runner)
                            self.logger.info(f"Partial match: '{word}' -> '{runner_name}' (confidence: {confidence:.3f})")
                            break  # Only match each OCR name once
        
        return matched_runners
    
    def try_partial_matching_with_sequence(self, extracted_names: List[Dict], runners: List[Dict]) -> List[Dict]:
        """
        Attempt partial name matching while preserving sequence indices.
        
        Args:
            extracted_names: List of extracted name objects with sequence indices
            runners: List of runner data
            
        Returns:
            list: Matched runners based on partial matching with sequence indices preserved
        """
        if not RANKING_CONFIG.get("enable_partial_matching", True):
            return []
        
        self.logger.debug("Attempting partial name matching with sequence preservation")
        
        matched_runners = []
        
        for extracted_name in extracted_names:
            ocr_name = extracted_name.get("text", "")
            sequence_index = extracted_name.get("sequence_index", 999)
            
            if len(ocr_name) < RANKING_CONFIG.get("min_name_length", 2):
                continue
            
            # Try matching individual words
            ocr_words = ocr_name.split()
            for word in ocr_words:
                if len(word) < 3:  # Skip very short words
                    continue
                
                # Look for runners whose names contain this word
                for runner in runners:
                    runner_name = runner.get("name", "").lower()
                    if word.lower() in runner_name:
                        # Calculate confidence based on word length vs full name
                        confidence = min(0.7, len(word) / len(runner_name))
                        
                        if confidence >= RANKING_CONFIG.get("low_confidence_threshold", 0.3):
                            matched_runner = {
                                "text": ocr_name,
                                "cleaned_text": word,
                                "match_confidence": confidence,
                                "runner_info": runner,
                                "sequence_index": sequence_index,  # Preserve sequence index
                                "bounding_box": extracted_name.get("bounding_box", {}),
                                "position_info": extracted_name.get("position_info", {}),
                                "ocr_confidence": extracted_name.get("confidence", 0.5),
                                "match_method": "partial_word_with_sequence"
                            }
                            matched_runners.append(matched_runner)
                            self.logger.info(f"Partial match: '{word}' -> '{runner_name}' (confidence: {confidence:.3f}, sequence: {sequence_index})")
                            break  # Only match each OCR name once
        
        return matched_runners
    
    def apply_confidence_boost(self, matches: List[Dict], context: str) -> List[Dict]:
        """
        Apply confidence boosts based on context and validation.
        
        Args:
            matches: List of matched runners
            context: Context for confidence adjustment
            
        Returns:
            list: Matches with adjusted confidence scores
        """
        self.logger.debug(f"Applying confidence adjustments for {context}")
        
        boosted_matches = []
        for match in matches:
            adjusted_match = match.copy()
            original_confidence = match.get("match_confidence", 0.0)
            
            # Boost confidence for high OCR confidence
            ocr_confidence = match.get("ocr_confidence", 0.0)
            if ocr_confidence > 0.9:
                adjusted_match["match_confidence"] = min(1.0, original_confidence * 1.1)
                self.logger.debug(f"Confidence boost for high OCR quality: {original_confidence:.3f} -> {adjusted_match['match_confidence']:.3f}")
            
            # Reduce confidence for very short names
            text_length = len(match.get("cleaned_text", ""))
            if text_length < 4:
                adjusted_match["match_confidence"] = original_confidence * 0.9
                self.logger.debug(f"Confidence reduction for short text: {original_confidence:.3f} -> {adjusted_match['match_confidence']:.3f}")
            
            # Add confidence source tracking
            adjusted_match["confidence_adjustments"] = {
                "original": original_confidence,
                "final": adjusted_match["match_confidence"],
                "adjustments_applied": context
            }
            
            boosted_matches.append(adjusted_match)
        
        return boosted_matches


def initialize_module() -> Tuple[bool, List[str]]:
    """
    Initialize the race result matcher module with configuration validation.
    
    Returns:
        tuple: (success, list_of_issues)
    """
    issues = []
    
    # Validate configuration
    config_valid, config_errors = validate_configuration()
    if not config_valid:
        issues.extend([f"Configuration error: {error}" for error in config_errors])
    
    # Set up logging
    try:
        logger = setup_logging()
        logger.info("Race result matcher module initialized successfully")
        
        if RANKING_CONFIG.get("debug_logging", False):
            logger.debug(f"Configuration: {RANKING_CONFIG}")
        
    except Exception as e:
        issues.append(f"Logging setup failed: {str(e)}")
    
    # Test fuzzy matching library
    try:
        from fuzzywuzzy import fuzz
        test_score = fuzz.ratio("test", "test")
        if test_score != 100:
            issues.append("Fuzzy matching library test failed")
    except ImportError:
        issues.append("fuzzywuzzy library not available - install with: pip install fuzzywuzzy")
    except Exception as e:
        issues.append(f"Fuzzy matching library error: {str(e)}")
    
    return len(issues) == 0, issues


# Initialize the module when imported
_initialization_success, _initialization_issues = initialize_module()
if not _initialization_success:
    import warnings
    warnings.warn(f"Race result matcher initialization issues: {_initialization_issues}")
    
    # Set up basic logging even if initialization had issues
    try:
        _logger = logging.getLogger("race_result_matcher")
        _logger.setLevel(logging.WARNING)
        _handler = logging.StreamHandler()
        _handler.setFormatter(logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s"))
        _logger.addHandler(_handler)
        _logger.warning(f"Module initialized with issues: {_initialization_issues}")
    except Exception:
        pass  # If even basic logging fails, continue silently


class NameMatcher:
    """Handles fuzzy matching between OCR text and runner names."""
    
    def __init__(self, threshold: float = 0.8):
        self.threshold = threshold
    
    def find_best_match(self, ocr_name: str, runner_names: List[str]) -> Tuple[Optional[str], float, Optional[Dict]]:
        """
        Find the best matching runner name for OCR text.
        
        Args:
            ocr_name: Name extracted from OCR
            runner_names: List of available runner names
            
        Returns:
            tuple: (matched_name, confidence_score, runner_info)
        """
        if not ocr_name or not runner_names:
            return None, 0.0, None
        
        # Clean the OCR name for better matching
        cleaned_ocr_name = self._clean_name(ocr_name)
        
        # Use fuzzywuzzy to find the best match
        best_match, score = process.extractOne(
            cleaned_ocr_name, 
            runner_names,
            scorer=fuzz.ratio
        )
        
        # Convert score to 0-1 range
        confidence = score / 100.0
        
        # Only return match if it meets the threshold
        if confidence >= self.threshold:
            return best_match, confidence, {"original_ocr": ocr_name, "cleaned_ocr": cleaned_ocr_name}
        
        return None, confidence, {"original_ocr": ocr_name, "cleaned_ocr": cleaned_ocr_name}
    
    def extract_names_from_ocr(self, ocr_text: str, all_text_data: List[Dict]) -> List[Dict]:
        """
        Extract potential runner names from OCR text with sequence index tracking.
        
        Args:
            ocr_text: Combined OCR text
            all_text_data: List of OCR text entries with confidence in sequence order
            
        Returns:
            list: Extracted names with confidence, position info, and sequence index
        """
        extracted_names = []
        
        # Process each text entry from OCR with sequence index
        for sequence_index, text_entry in enumerate(all_text_data):
            text = text_entry.get("text", "").strip()
            confidence = text_entry.get("confidence", 0.0)
            
            # Skip empty text or position indicators
            if not text or text.lower() in [indicator.lower() for indicator in POSITION_INDICATORS]:
                continue
            
            # Skip very short text (likely not runner names)
            if len(text) < 2:
                continue
            
            # Skip purely numeric text (likely race numbers or times)
            if text.isdigit():
                continue
            
            # Clean and validate the text as a potential name
            cleaned_text = self._clean_name(text)
            if self._is_likely_runner_name(cleaned_text):
                extracted_names.append({
                    "text": text,
                    "cleaned_text": cleaned_text,
                    "confidence": confidence,
                    "sequence_index": sequence_index,  # Track order in OCR sequence
                    "position_info": text_entry.get("position", {}),
                    "bounding_box": text_entry.get("bbox", {})
                })
        
        # Sort by sequence index (maintain OCR order) instead of confidence
        extracted_names.sort(key=lambda x: x["sequence_index"])
        
        return extracted_names
    
    def _clean_name(self, name: str) -> str:
        """
        Clean a name for better matching by removing common OCR artifacts.
        
        Args:
            name: Raw name from OCR
            
        Returns:
            str: Cleaned name
        """
        if not name:
            return ""
        
        # Remove extra whitespace and convert to title case
        cleaned = " ".join(name.strip().split())
        
        # Remove common OCR artifacts
        artifacts = [".", ",", ":", ";", "!", "?", "(", ")", "[", "]", "{", "}", "|"]
        for artifact in artifacts:
            cleaned = cleaned.replace(artifact, "")
        
        # Remove numbers that might be attached to names
        cleaned = re.sub(r'\d+', '', cleaned).strip()
        
        return cleaned
    
    def _is_likely_runner_name(self, text: str) -> bool:
        """
        Determine if text is likely to be a runner name.
        
        Args:
            text: Cleaned text to evaluate
            
        Returns:
            bool: True if likely a runner name
        """
        if not text or len(text) < 2:
            return False
        
        # Check if it's mostly alphabetic characters
        alpha_ratio = sum(c.isalpha() or c.isspace() for c in text) / len(text)
        if alpha_ratio < 0.7:  # At least 70% alphabetic/space
            return False
        
        # Check for common non-name patterns
        non_name_patterns = [
            "time", "odds", "trainer", "jockey", "weight", "form",
            "race", "meeting", "track", "distance", "going", "class"
        ]
        
        text_lower = text.lower()
        for pattern in non_name_patterns:
            if pattern in text_lower:
                return False
        
        # Must contain at least one letter
        if not any(c.isalpha() for c in text):
            return False
        
        return True


class PositionAnalyzer:
    """Determines finishing positions based on OCR text sequence order."""
    
    def __init__(self):
        self.position_keywords = {
            "1st": 1, "first": 1, "winner": 1, "won": 1,
            "2nd": 2, "second": 2, "place": 2, "placed": 2,
            "3rd": 3, "third": 3,
            "4th": 4, "fourth": 4,
            "5th": 5, "fifth": 5,
            "6th": 6, "sixth": 6
        }
        self.logger = logging.getLogger(__name__)
    
    def determine_positions(self, matched_names: List[Dict], ocr_sequence_data: List[Dict]) -> List[Dict]:
        """
        Determine race finishing order based on OCR text sequence (top to bottom in image).
        
        Args:
            matched_names: List of matched runner names with confidence
            ocr_sequence_data: OCR text entries in the order they appear in the image
            
        Returns:
            list: Runners sorted by finishing position (1st name found = 1st place)
        """
        if not matched_names:
            return []
        
        self.logger.debug(f"Determining positions for {len(matched_names)} matched names using OCR sequence order")
        
        # Step 1: Merge partial names for the same runner
        merged_runners = self.merge_partial_names(matched_names)
        
        # Step 2: Assign positions based on OCR sequence order
        positioned_runners = self._assign_sequence_positions(merged_runners, ocr_sequence_data)
        
        # Step 3: Sort by position
        positioned_runners.sort(key=lambda r: r.get("position", 999))
        
        self.logger.info(f"Final positioning: {[(r.get('runner_info', {}).get('name', 'Unknown'), r.get('position')) for r in positioned_runners]}")
        
        return positioned_runners
    
    def merge_partial_names(self, matched_names: List[Dict]) -> List[Dict]:
        """
        Combine partial name matches for the same runner (e.g., "Freaky" + "Steps" = "Freaky Steps").
        
        Args:
            matched_names: List of matched names that may include partial matches
            
        Returns:
            list: Consolidated list with merged partial names
        """
        if not matched_names:
            return []
        
        self.logger.debug(f"Merging partial names from {len(matched_names)} matches")
        
        # Group matches by runner
        runner_groups = {}
        
        for match in matched_names:
            runner_info = match.get("runner_info", {})
            runner_name = runner_info.get("name", "")
            runner_number = runner_info.get("number", "")
            
            # Use runner number as primary key, name as fallback
            runner_key = runner_number if runner_number else runner_name
            
            if runner_key not in runner_groups:
                runner_groups[runner_key] = []
            
            runner_groups[runner_key].append(match)
        
        # For each runner, keep the match with earliest sequence position (for positioning) but highest confidence (for reliability)
        merged_runners = []
        
        for runner_key, matches in runner_groups.items():
            if not matches:
                continue
            
            # Sort by sequence order (earliest first), then by confidence (highest first)
            matches.sort(key=lambda m: (m.get("sequence_index", 999), -m.get("match_confidence", 0)))
            
            # Take the match with earliest sequence position
            best_match = matches[0].copy()
            
            # If there are multiple matches, combine OCR text found but keep earliest sequence index
            if len(matches) > 1:
                ocr_texts = [m.get("text", "") for m in matches if m.get("text")]
                combined_text = " + ".join(ocr_texts)
                best_match["text"] = combined_text
                best_match["ocr_text_found"] = combined_text
                
                # Use the earliest sequence index for positioning
                earliest_sequence = min(m.get("sequence_index", 999) for m in matches)
                best_match["sequence_index"] = earliest_sequence
                
                self.logger.debug(f"Merged {len(matches)} partial matches for {runner_key}: {combined_text} (earliest sequence: {earliest_sequence})")
            
            merged_runners.append(best_match)
        
        self.logger.info(f"Merged {len(matched_names)} matches into {len(merged_runners)} unique runners")
        return merged_runners
    
    def _assign_sequence_positions(self, merged_runners: List[Dict], ocr_sequence_data: List[Dict]) -> List[Dict]:
        """
        Assign positions based on the order names appear in OCR sequence.
        
        Args:
            merged_runners: List of unique matched runners
            ocr_sequence_data: OCR text entries in sequence order
            
        Returns:
            list: Runners with positions assigned based on OCR sequence
        """
        if not merged_runners:
            return []
        
        # For merged runners, the sequence_index should already be set from the merging process
        # We just need to sort by the existing sequence_index
        
        # Assign sequence index to each runner (use existing if available)
        for runner in merged_runners:
            # If sequence_index is already set (from merging), use it
            if "sequence_index" not in runner or runner.get("sequence_index") == 999:
                # Fallback: try to find in OCR sequence map
                ocr_text = runner.get("text", "").strip()
                sequence_index = 999  # Default fallback
                
                # Create a mapping of OCR text to sequence index
                for i, ocr_entry in enumerate(ocr_sequence_data):
                    text = ocr_entry.get("text", "").strip()
                    if text and text.lower() == ocr_text.lower():
                        sequence_index = i
                        break
                
                runner["sequence_index"] = sequence_index
            
            runner_name = runner.get("runner_info", {}).get("name", "Unknown")
            sequence_index = runner.get("sequence_index", 999)
            self.logger.debug(f"Runner {runner_name}: sequence index {sequence_index}")
        
        # Sort by sequence index (earliest first)
        merged_runners.sort(key=lambda r: r.get("sequence_index", 999))
        
        # Assign positions (1st, 2nd, 3rd, etc.)
        positioned_runners = []
        for i, runner in enumerate(merged_runners):
            runner_copy = runner.copy()
            runner_copy["position"] = i + 1
            runner_copy["position_confidence"] = 0.9  # High confidence for sequence-based positioning
            runner_copy["position_source"] = "ocr_sequence"
            
            positioned_runners.append(runner_copy)
            
            runner_name = runner_copy.get("runner_info", {}).get("name", "Unknown")
            self.logger.info(f"Position {i + 1}: {runner_name} (sequence index: {runner.get('sequence_index', 'N/A')})")
        
        return positioned_runners
    
    def _find_explicit_positions(self, matched_names: List[Dict], ocr_layout_data: List[Dict]) -> List[Dict]:
        """
        Find runners with explicit position indicators in the OCR text.
        
        Args:
            matched_names: List of matched runner names
            ocr_layout_data: OCR text with layout information
            
        Returns:
            list: Runners with explicit positions found
        """
        positioned_runners = []
        
        for runner in matched_names:
            runner_copy = runner.copy()
            runner_copy["position"] = None
            runner_copy["position_confidence"] = 0.0
            runner_copy["position_source"] = "none"
            
            # Look for position indicators near this runner's text
            runner_text = runner.get("text", "").lower()
            
            # Check if position indicator is in the same text entry
            for text_entry in ocr_layout_data:
                entry_text = text_entry.get("text", "").lower()
                
                # Check if this text entry contains the runner name
                if runner_text in entry_text or any(
                    word in entry_text for word in runner_text.split() if len(word) > 2
                ):
                    # Look for position indicators in the same text
                    position = self._extract_position_from_text(entry_text)
                    if position:
                        runner_copy["position"] = position
                        runner_copy["position_confidence"] = 0.9
                        runner_copy["position_source"] = "explicit_same_text"
                        break
            
            # If no position found in same text, look for nearby position indicators
            if runner_copy["position"] is None:
                nearby_position = self._find_nearby_position_indicator(runner, ocr_layout_data)
                if nearby_position:
                    runner_copy["position"] = nearby_position["position"]
                    runner_copy["position_confidence"] = nearby_position["confidence"]
                    runner_copy["position_source"] = "explicit_nearby"
            
            positioned_runners.append(runner_copy)
        
        return positioned_runners
    
    def _extract_position_from_text(self, text: str) -> Optional[int]:
        """
        Extract position number from text containing position indicators.
        
        Args:
            text: Text to analyze for position indicators
            
        Returns:
            int or None: Position number if found
        """
        text_lower = text.lower().strip()
        
        # Direct keyword matching
        for keyword, position in self.position_keywords.items():
            if keyword in text_lower:
                return position
        
        # Look for numeric positions (1, 2, 3, etc.)
        position_pattern = r'\b([1-6])\s*(?:st|nd|rd|th)?\b'
        matches = re.findall(position_pattern, text_lower)
        if matches:
            try:
                return int(matches[0])
            except ValueError:
                pass
        
        return None
    
    def _find_nearby_position_indicator(self, runner: Dict, ocr_layout_data: List[Dict]) -> Optional[Dict]:
        """
        Find position indicators near a runner's text based on layout.
        
        Args:
            runner: Runner information with bounding box
            ocr_layout_data: All OCR text with layout information
            
        Returns:
            dict or None: Position info if found nearby
        """
        runner_bbox = runner.get("bounding_box", {})
        if not runner_bbox:
            return None
        
        runner_x = runner_bbox.get("x", 0)
        runner_y = runner_bbox.get("y", 0)
        
        max_distance = RANKING_CONFIG.get("max_position_distance", 100)
        
        for text_entry in ocr_layout_data:
            entry_text = text_entry.get("text", "")
            entry_bbox = text_entry.get("bbox", {})
            
            # Skip if no bounding box info
            if not entry_bbox:
                continue
            
            # Check if this text contains position indicators
            position = self._extract_position_from_text(entry_text)
            if not position:
                continue
            
            # Calculate distance from runner text
            entry_x = entry_bbox.get("x", 0)
            entry_y = entry_bbox.get("y", 0)
            
            distance = ((runner_x - entry_x) ** 2 + (runner_y - entry_y) ** 2) ** 0.5
            
            if distance <= max_distance:
                # Closer indicators have higher confidence
                confidence = max(0.3, 1.0 - (distance / max_distance))
                return {
                    "position": position,
                    "confidence": confidence,
                    "distance": distance
                }
        
        return None
    
    def _analyze_text_layout(self, unpositioned_runners: List[Dict], ocr_layout_data: List[Dict]) -> List[Dict]:
        """
        Analyze text layout to infer positions for runners without explicit indicators.
        
        Args:
            unpositioned_runners: Runners without explicit positions
            ocr_layout_data: OCR layout data
            
        Returns:
            list: Runners with inferred positions
        """
        if not unpositioned_runners:
            return []
        
        # Sort runners by their text position (top to bottom, left to right)
        runners_with_layout = []
        
        for runner in unpositioned_runners:
            runner_copy = runner.copy()
            bbox = runner.get("bounding_box", {})
            
            # Use text position for ordering (Y coordinate primarily, X as secondary)
            y_pos = bbox.get("y", 0)
            x_pos = bbox.get("x", 0)
            
            runner_copy["layout_y"] = y_pos
            runner_copy["layout_x"] = x_pos
            runner_copy["position"] = None
            runner_copy["position_confidence"] = 0.5  # Medium confidence for layout-based
            runner_copy["position_source"] = "layout_analysis"
            
            runners_with_layout.append(runner_copy)
        
        # Sort by Y position (top to bottom), then X position (left to right)
        runners_with_layout.sort(key=lambda r: (r["layout_y"], r["layout_x"]))
        
        # Assign positions based on sorted order
        for i, runner in enumerate(runners_with_layout):
            runner["position"] = i + 1  # Start from position 1
            
            # Adjust confidence based on how clear the layout ordering is
            if len(runners_with_layout) <= 3:
                runner["position_confidence"] = 0.7  # Higher confidence for fewer runners
            else:
                runner["position_confidence"] = 0.5  # Lower confidence for many runners
        
        return runners_with_layout
    
    def _assign_final_positions(self, positioned_runners: List[Dict]) -> List[Dict]:
        """
        Assign final positions, handling conflicts and gaps.
        
        Args:
            positioned_runners: All runners with position information
            
        Returns:
            list: Runners with final positions assigned
        """
        if not positioned_runners:
            return []
        
        # Separate runners with explicit positions from layout-based positions
        explicit_runners = [r for r in positioned_runners 
                          if r.get("position_source", "").startswith("explicit")]
        layout_runners = [r for r in positioned_runners 
                         if r.get("position_source") == "layout_analysis"]
        
        # Sort explicit runners by position, then by confidence
        explicit_runners.sort(key=lambda r: (r.get("position", 999), -r.get("position_confidence", 0)))
        
        # Handle position conflicts in explicit runners
        final_runners = []
        used_positions = set()
        
        for runner in explicit_runners:
            position = runner.get("position")
            if position and position not in used_positions:
                used_positions.add(position)
                final_runners.append(runner)
            elif position:
                # Position conflict - assign next available position
                next_pos = max(used_positions) + 1 if used_positions else 1
                runner["position"] = next_pos
                runner["position_confidence"] *= 0.8  # Reduce confidence due to conflict
                used_positions.add(next_pos)
                final_runners.append(runner)
        
        # Add layout-based runners to remaining positions
        for runner in layout_runners:
            next_pos = max(used_positions) + 1 if used_positions else 1
            runner["position"] = next_pos
            used_positions.add(next_pos)
            final_runners.append(runner)
        
        # Final sort by position
        final_runners.sort(key=lambda r: r.get("position", 999))
        
        return final_runners


class ResultFormatter:
    """Formats final results into structured JSON output."""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
    
    def format_ranked_results(self, ranked_runners: List[Dict], race_metadata: Dict) -> Dict:
        """
        Create final JSON structure with ranked results.
        
        Args:
            ranked_runners: List of runners in finishing order
            race_metadata: Additional race information
            
        Returns:
            dict: Complete race result with rankings and metadata
        """
        try:
            # Handle None inputs
            if ranked_runners is None:
                ranked_runners = []
            if race_metadata is None:
                race_metadata = {}
            
            # Extract basic race information from metadata
            race_time = race_metadata.get("race_time", "")
            meeting_name = race_metadata.get("meeting_name", "")
            race_info = race_metadata.get("race_info", "")
            extraction_timestamp = race_metadata.get("extraction_timestamp", "")
            
            # Prepare ranked results list
            formatted_results = []
            unmatched_ocr_text = race_metadata.get("unmatched_ocr_text", [])
            unmatched_runners = race_metadata.get("unmatched_runners", [])
            
            # Process each ranked runner
            for runner in ranked_runners:
                if not runner:
                    continue
                
                # Extract runner information
                runner_info = runner.get("runner_info", {})
                position = runner.get("position", 0)
                match_confidence = runner.get("match_confidence", 0.0)
                ocr_text_found = runner.get("text", "")
                
                # Create formatted result entry
                result_entry = {
                    "position": position,
                    "runner_number": str(runner_info.get("number", "")),
                    "runner_name": runner_info.get("name", ""),
                    "trainer": runner_info.get("trainer", ""),
                    "original_odds": str(runner_info.get("odds", "")),
                    "match_confidence": round(match_confidence, 3),
                    "ocr_text_found": ocr_text_found
                }
                
                # Add optional fields if available
                if runner_info.get("jockey"):
                    result_entry["jockey"] = runner_info["jockey"]
                
                if runner.get("position_confidence"):
                    result_entry["position_confidence"] = round(runner.get("position_confidence", 0.0), 3)
                
                if runner.get("position_source"):
                    result_entry["position_source"] = runner.get("position_source")
                
                formatted_results.append(result_entry)
            
            # Calculate matching statistics
            total_runners_matched = len(formatted_results)
            high_confidence_matches = len([r for r in formatted_results 
                                         if r.get("match_confidence", 0) >= CONFIDENCE_LEVELS["HIGH"]])
            medium_confidence_matches = len([r for r in formatted_results 
                                           if CONFIDENCE_LEVELS["MEDIUM"] <= r.get("match_confidence", 0) < CONFIDENCE_LEVELS["HIGH"]])
            low_confidence_matches = total_runners_matched - high_confidence_matches - medium_confidence_matches
            
            # Prepare processing notes
            processing_notes = []
            
            if low_confidence_matches > 0:
                processing_notes.append(f"{low_confidence_matches} runner(s) matched with low confidence")
            
            if unmatched_ocr_text:
                processing_notes.append(f"{len(unmatched_ocr_text)} OCR text entries could not be matched")
            
            if unmatched_runners:
                processing_notes.append(f"{len(unmatched_runners)} runners from odds data were not found in results")
            
            # Create ranking metadata
            ranking_metadata = {
                "matching_algorithm": RANKING_CONFIG.get("matching_algorithm", "fuzzy_with_position"),
                "confidence_threshold": self._get_confidence_threshold(race_metadata),
                "fuzzy_threshold": race_metadata.get("fuzzy_threshold", RANKING_CONFIG.get("fuzzy_threshold", 0.8)),
                "total_runners_matched": total_runners_matched,
                "confidence_breakdown": {
                    "high_confidence": high_confidence_matches,
                    "medium_confidence": medium_confidence_matches,
                    "low_confidence": low_confidence_matches
                },
                "processing_notes": processing_notes,
                "processing_timestamp": race_metadata.get("processing_timestamp", extraction_timestamp)
            }
            
            # Add algorithm-specific metadata if available
            if race_metadata.get("algorithm_details"):
                ranking_metadata["algorithm_details"] = race_metadata["algorithm_details"]
            
            # Create the complete result structure
            complete_result = {
                "race_time": race_time,
                "meeting_name": meeting_name,
                "race_info": race_info,
                "extraction_timestamp": extraction_timestamp,
                "ranking_metadata": ranking_metadata,
                "ranked_results": formatted_results,
                "unmatched_ocr_text": unmatched_ocr_text,
                "unmatched_runners": unmatched_runners
            }
            
            # Add original OCR data for reference if requested
            if race_metadata.get("include_raw_ocr", False):
                complete_result["raw_ocr_data"] = race_metadata.get("raw_ocr_data", {})
            
            # Add original runner data for reference if requested
            if race_metadata.get("include_raw_runner_data", False):
                complete_result["raw_runner_data"] = race_metadata.get("raw_runner_data", {})
            
            self.logger.info(f"Formatted results for race {race_time}: {total_runners_matched} runners ranked")
            
            return complete_result
            
        except Exception as e:
            self.logger.error(f"Error formatting ranked results: {str(e)}")
            
            # Return a minimal error structure
            return {
                "race_time": race_metadata.get("race_time", ""),
                "meeting_name": race_metadata.get("meeting_name", ""),
                "race_info": race_metadata.get("race_info", ""),
                "extraction_timestamp": race_metadata.get("extraction_timestamp", ""),
                "ranking_metadata": {
                    "matching_algorithm": "error",
                    "confidence_threshold": 0.0,
                    "total_runners_matched": 0,
                    "processing_notes": [f"Error during result formatting: {str(e)}"],
                    "error": True
                },
                "ranked_results": [],
                "unmatched_ocr_text": [],
                "unmatched_runners": []
            }
    
    def _get_confidence_threshold(self, race_metadata: Dict) -> float:
        """
        Get the confidence threshold used for matching.
        
        Args:
            race_metadata: Metadata containing threshold information
            
        Returns:
            float: Confidence threshold value
        """
        return race_metadata.get("confidence_threshold", RANKING_CONFIG.get("confidence_threshold", 0.5))
    
    def validate_result_structure(self, result: Dict) -> Tuple[bool, List[str]]:
        """
        Validate that the result structure contains all required fields.
        
        Args:
            result: Formatted result dictionary to validate
            
        Returns:
            tuple: (is_valid, list_of_errors)
        """
        errors = []
        
        # Check required top-level fields
        required_fields = [
            "race_time", "meeting_name", "race_info", "extraction_timestamp",
            "ranking_metadata", "ranked_results", "unmatched_ocr_text", "unmatched_runners"
        ]
        
        for field in required_fields:
            if field not in result:
                errors.append(f"Missing required field: {field}")
        
        # Check ranking_metadata structure
        if "ranking_metadata" in result:
            metadata = result["ranking_metadata"]
            required_metadata_fields = [
                "matching_algorithm", "confidence_threshold", "total_runners_matched", "processing_notes"
            ]
            
            for field in required_metadata_fields:
                if field not in metadata:
                    errors.append(f"Missing required metadata field: {field}")
        
        # Check ranked_results structure
        if "ranked_results" in result:
            for i, runner_result in enumerate(result["ranked_results"]):
                required_runner_fields = [
                    "position", "runner_number", "runner_name", "trainer", 
                    "original_odds", "match_confidence", "ocr_text_found"
                ]
                
                for field in required_runner_fields:
                    if field not in runner_result:
                        errors.append(f"Missing required field in ranked_results[{i}]: {field}")
        
        return len(errors) == 0, errors
    
    def create_summary_statistics(self, result: Dict) -> Dict:
        """
        Create summary statistics from the formatted result.
        
        Args:
            result: Formatted result dictionary
            
        Returns:
            dict: Summary statistics
        """
        if not result or "ranked_results" not in result:
            return {}
        
        ranked_results = result["ranked_results"]
        metadata = result.get("ranking_metadata", {})
        
        # Calculate basic statistics
        total_positions = len(ranked_results)
        avg_match_confidence = 0.0
        
        if ranked_results:
            confidences = [r.get("match_confidence", 0.0) for r in ranked_results]
            avg_match_confidence = sum(confidences) / len(confidences)
        
        # Count position sources
        position_sources = {}
        for runner in ranked_results:
            source = runner.get("position_source", "unknown")
            position_sources[source] = position_sources.get(source, 0) + 1
        
        # Create summary
        summary = {
            "total_positions_filled": total_positions,
            "average_match_confidence": round(avg_match_confidence, 3),
            "confidence_breakdown": metadata.get("confidence_breakdown", {}),
            "position_source_breakdown": position_sources,
            "unmatched_ocr_count": len(result.get("unmatched_ocr_text", [])),
            "unmatched_runners_count": len(result.get("unmatched_runners", [])),
            "processing_notes_count": len(metadata.get("processing_notes", []))
        }
        
        return summary


class RaceResultMatcher:
    """Main orchestrator for matching OCR results with runner data."""
    
    def __init__(self, fuzzy_threshold: float = None, confidence_threshold: float = None):
        # Use config defaults if not provided
        self.fuzzy_threshold = fuzzy_threshold or RANKING_CONFIG.get("fuzzy_threshold", 0.8)
        self.confidence_threshold = confidence_threshold or RANKING_CONFIG.get("confidence_threshold", 0.5)
        
        # Initialize component classes
        self.name_matcher = NameMatcher(threshold=self.fuzzy_threshold)
        self.position_analyzer = PositionAnalyzer()
        self.result_formatter = ResultFormatter()
        self.fallback_strategy = FallbackStrategy(None)  # Logger will be set after setup
        
        # Set up enhanced logging
        self.logger = setup_logging()
        self.fallback_strategy.logger = self.logger
        
        # Initialize processing statistics
        self.processing_stats = {
            "total_processed": 0,
            "successful_matches": 0,
            "failed_matches": 0,
            "fallback_used": 0,
            "average_processing_time": 0.0
        }
        
        self.logger.info(f"RaceResultMatcher initialized with fuzzy_threshold={self.fuzzy_threshold}, confidence_threshold={self.confidence_threshold}")
    
    def match_and_rank(self, ocr_data: Dict, runner_data: Dict) -> Dict:
        """
        Main method to process OCR results and return ranked winners.
        
        Args:
            ocr_data: OCR result JSON with detected text
            runner_data: Initial odds JSON with runner information
            
        Returns:
            dict: Ranked results with positions and confidence scores
        """
        start_time = time.time()
        processing_errors = []
        
        try:
            self.logger.info("Starting race result matching and ranking process")
            self.processing_stats["total_processed"] += 1
            
            # Validate input data with detailed error reporting
            validation_result = self._validate_input_data(ocr_data, runner_data)
            if not validation_result["valid"]:
                error_msg = f"Input validation failed: {', '.join(validation_result['errors'])}"
                self.logger.error(error_msg)
                self.processing_stats["failed_matches"] += 1
                return self._create_error_result(error_msg, ocr_data, runner_data)
            
            # Extract race metadata
            race_metadata = self._extract_race_metadata(ocr_data, runner_data)
            
            # Check processing timeout
            max_time = RANKING_CONFIG.get("max_processing_time", 30)
            if time.time() - start_time > max_time:
                error_msg = f"Processing timeout exceeded ({max_time}s)"
                self.logger.error(error_msg)
                return self._create_error_result(error_msg, ocr_data, runner_data)
            
            # Step 1: Extract runner names from OCR text
            self.logger.info("Extracting runner names from OCR text")
            ocr_text = ocr_data.get("ocr_text_result", "")
            all_text_data = ocr_data.get("detected_indicators", {}).get("all_text", [])
            
            if not all_text_data:
                self.logger.warning("No OCR text data found in detected_indicators")
                return self._create_error_result("No OCR text data available", ocr_data, runner_data)
            
            extracted_names = self.name_matcher.extract_names_from_ocr(ocr_text, all_text_data)
            self.logger.info(f"Extracted {len(extracted_names)} potential runner names from OCR")
            
            # Step 2: Match OCR names with runner data
            self.logger.info("Matching OCR names with runner database")
            runners = runner_data.get("runners", [])
            
            if not runners:
                self.logger.warning("No runners found in runner data")
                return self._create_error_result("No runner data available", ocr_data, runner_data)
            
            runner_names = [runner.get("name", "") for runner in runners]
            matched_runners = []
            unmatched_ocr_text = []
            
            # Primary matching attempt
            for extracted_name in extracted_names:
                ocr_name = extracted_name.get("text", "")
                
                try:
                    # Try to find a match
                    matched_name, confidence, match_info = self.name_matcher.find_best_match(
                        ocr_name, runner_names
                    )
                    
                    # Lower threshold for partial matches that could be combined later
                    partial_match_threshold = max(0.4, self.confidence_threshold * 0.8)
                    
                    if matched_name and confidence >= self.confidence_threshold:
                        # Find the full runner information
                        runner_info = next((r for r in runners if r.get("name") == matched_name), None)
                        
                        if runner_info:
                            matched_runner = {
                                "text": ocr_name,
                                "cleaned_text": extracted_name.get("cleaned_text", ""),
                                "match_confidence": confidence,
                                "runner_info": runner_info,
                                "sequence_index": extracted_name.get("sequence_index", 999),  # Preserve OCR sequence order
                                "bounding_box": extracted_name.get("bounding_box", {}),
                                "position_info": extracted_name.get("position_info", {}),
                                "ocr_confidence": extracted_name.get("confidence", 0.0),
                                "match_method": "primary_fuzzy"
                            }
                            matched_runners.append(matched_runner)
                            self.logger.info(f"Matched '{ocr_name}' to '{matched_name}' with confidence {confidence:.3f}")
                        else:
                            self.logger.warning(f"Runner info not found for matched name: {matched_name}")
                            unmatched_ocr_text.append(ocr_name)
                    elif matched_name and confidence >= partial_match_threshold:
                        # Medium confidence - could be partial match, include with lower confidence
                        runner_info = next((r for r in runners if r.get("name") == matched_name), None)
                        
                        if runner_info:
                            matched_runner = {
                                "text": ocr_name,
                                "cleaned_text": extracted_name.get("cleaned_text", ""),
                                "match_confidence": confidence,
                                "runner_info": runner_info,
                                "sequence_index": extracted_name.get("sequence_index", 999),  # Preserve OCR sequence order
                                "bounding_box": extracted_name.get("bounding_box", {}),
                                "position_info": extracted_name.get("position_info", {}),
                                "ocr_confidence": extracted_name.get("confidence", 0.0),
                                "match_method": "partial_primary"
                            }
                            matched_runners.append(matched_runner)
                            self.logger.info(f"Partial matched '{ocr_name}' to '{matched_name}' with confidence {confidence:.3f}")
                        else:
                            unmatched_ocr_text.append(ocr_name)
                    else:
                        # Low confidence match or no match - add to unmatched for fallback
                        if confidence > 0:
                            self.logger.debug(f"Low confidence match for '{ocr_name}': {matched_name} ({confidence:.3f})")
                        else:
                            self.logger.debug(f"No match found for OCR text: '{ocr_name}'")
                        unmatched_ocr_text.append(ocr_name)
                        
                except Exception as e:
                    error_info = handle_processing_error(e, f"matching OCR name '{ocr_name}'", self.logger)
                    processing_errors.append(error_info)
                    unmatched_ocr_text.append(ocr_name)
            
            # Step 2b: Apply fallback strategies if primary matching didn't find enough matches
            if len(matched_runners) == 0 or (len(unmatched_ocr_text) > 0 and len(matched_runners) < 3):
                self.logger.info(f"Primary matching found {len(matched_runners)} matches. Applying fallback strategies...")
                self.processing_stats["fallback_used"] += 1
                
                try:
                    # Try number-based matching
                    ocr_text_combined = ocr_data.get("ocr_text_result", "")
                    number_matches = self.fallback_strategy.try_number_matching(ocr_text_combined, runners)
                    
                    # Add number matches that don't conflict with existing matches
                    existing_runner_names = [m["runner_info"]["name"] for m in matched_runners]
                    for number_match in number_matches:
                        if number_match["runner_info"]["name"] not in existing_runner_names:
                            matched_runners.append(number_match)
                            self.logger.info(f"Added number-based match: {number_match['runner_info']['name']}")
                    
                    # Try partial matching for remaining unmatched text
                    if unmatched_ocr_text:
                        # Find the extracted name objects for unmatched text (to preserve sequence indices)
                        unmatched_extracted_names = [
                            extracted_name for extracted_name in extracted_names 
                            if extracted_name.get("text", "") in unmatched_ocr_text
                        ]
                        
                        partial_matches = self.fallback_strategy.try_partial_matching_with_sequence(unmatched_extracted_names, runners)
                        
                        # Add partial matches that don't conflict
                        for partial_match in partial_matches:
                            if partial_match["runner_info"]["name"] not in existing_runner_names:
                                matched_runners.append(partial_match)
                                # Remove from unmatched list
                                if partial_match["text"] in unmatched_ocr_text:
                                    unmatched_ocr_text.remove(partial_match["text"])
                                self.logger.info(f"Added partial match: {partial_match['runner_info']['name']}")
                    
                except Exception as e:
                    error_info = handle_processing_error(e, "applying fallback strategies", self.logger)
                    processing_errors.append(error_info)
            
            # Step 2c: Apply confidence adjustments
            if matched_runners:
                try:
                    matched_runners = self.fallback_strategy.apply_confidence_boost(matched_runners, "post_matching")
                except Exception as e:
                    error_info = handle_processing_error(e, "applying confidence adjustments", self.logger)
                    processing_errors.append(error_info)
            
            # Handle case where no matches were found
            if not matched_runners:
                self.logger.warning("No runners matched with sufficient confidence")
                race_metadata.update({
                    "unmatched_ocr_text": unmatched_ocr_text,
                    "unmatched_runners": runners,
                    "processing_timestamp": datetime.now().isoformat()
                })
                return self.result_formatter.format_ranked_results([], race_metadata)
            
            # Step 3: Determine positions using layout analysis
            self.logger.info("Analyzing positions for matched runners")
            ranked_runners = self.position_analyzer.determine_positions(matched_runners, all_text_data)
            
            # Step 4: Identify unmatched runners
            matched_runner_names = [r.get("runner_info", {}).get("name", "") for r in ranked_runners]
            unmatched_runners = [r for r in runners if r.get("name", "") not in matched_runner_names]
            
            # Step 5: Add metadata for result formatting
            race_metadata.update({
                "unmatched_ocr_text": unmatched_ocr_text,
                "unmatched_runners": unmatched_runners,
                "fuzzy_threshold": self.fuzzy_threshold,
                "confidence_threshold": self.confidence_threshold,
                "processing_timestamp": datetime.now().isoformat(),
                "algorithm_details": {
                    "total_ocr_entries": len(all_text_data),
                    "extracted_names": len(extracted_names),
                    "matched_runners": len(matched_runners),
                    "final_ranked": len(ranked_runners)
                }
            })
            
            # Step 6: Format final results
            self.logger.info(f"Formatting final results with {len(ranked_runners)} ranked runners")
            final_result = self.result_formatter.format_ranked_results(ranked_runners, race_metadata)
            
            # Step 7: Validate result structure
            is_valid, validation_errors = self.result_formatter.validate_result_structure(final_result)
            if not is_valid:
                self.logger.warning(f"Result validation failed: {validation_errors}")
                # Add validation errors to processing notes
                if "ranking_metadata" in final_result:
                    final_result["ranking_metadata"]["processing_notes"].extend(
                        [f"Validation error: {error}" for error in validation_errors]
                    )
            
            # Update processing statistics
            processing_time = time.time() - start_time
            self.processing_stats["successful_matches"] += 1
            self.processing_stats["average_processing_time"] = (
                (self.processing_stats["average_processing_time"] * (self.processing_stats["successful_matches"] - 1) + processing_time) /
                self.processing_stats["successful_matches"]
            )
            
            # Add processing errors to metadata if any occurred
            if processing_errors:
                if "ranking_metadata" in final_result:
                    final_result["ranking_metadata"]["processing_errors"] = processing_errors
            
            self.logger.info(f"Race result matching completed successfully in {processing_time:.2f}s with {len(ranked_runners)} ranked runners")
            return final_result
            
        except Exception as e:
            # Update failure statistics
            processing_time = time.time() - start_time
            self.processing_stats["failed_matches"] += 1
            
            # Handle the error with detailed logging
            error_info = handle_processing_error(e, "match_and_rank process", self.logger, ocr_data, runner_data)
            
            self.logger.error(f"Match and rank process failed after {processing_time:.2f}s")
            return self._create_error_result(f"Processing error: {str(e)}", ocr_data, runner_data, error_info)
    
    def _extract_race_metadata(self, ocr_data: Dict, runner_data: Dict) -> Dict:
        """
        Extract race metadata from OCR and runner data.
        
        Args:
            ocr_data: OCR result data
            runner_data: Runner information data
            
        Returns:
            dict: Race metadata for result formatting
        """
        metadata = {}
        
        # Extract race time
        race_time = (ocr_data.get("race_time_for_result") or 
                    runner_data.get("race_time") or 
                    "")
        metadata["race_time"] = race_time
        
        # Extract meeting information
        metadata["meeting_name"] = runner_data.get("meeting_name", "")
        metadata["race_info"] = runner_data.get("race_info", "")
        
        # Extract extraction timestamp
        extraction_timestamp = (ocr_data.get("extraction_timestamp") or 
                              datetime.now().isoformat())
        metadata["extraction_timestamp"] = extraction_timestamp
        
        # Add raw data if debugging is enabled
        if RANKING_CONFIG.get("debug_logging", False):
            metadata["include_raw_ocr"] = True
            metadata["include_raw_runner_data"] = True
            metadata["raw_ocr_data"] = ocr_data
            metadata["raw_runner_data"] = runner_data
        
        return metadata
    
    def _validate_input_data(self, ocr_data: Dict, runner_data: Dict) -> Dict:
        """
        Validate input data for processing.
        
        Args:
            ocr_data: OCR result data to validate
            runner_data: Runner information data to validate
            
        Returns:
            dict: Validation result with 'valid' boolean and 'errors' list
        """
        errors = []
        
        # Validate OCR data
        if not ocr_data:
            errors.append("OCR data is None or empty")
        else:
            if "detected_indicators" not in ocr_data:
                errors.append("OCR data missing 'detected_indicators' field")
            elif not ocr_data["detected_indicators"].get("all_text"):
                errors.append("OCR data has no 'all_text' entries")
            
            if not ocr_data.get("ocr_text_result"):
                errors.append("OCR data missing 'ocr_text_result' field")
        
        # Validate runner data
        if not runner_data:
            errors.append("Runner data is None or empty")
        else:
            if "runners" not in runner_data:
                errors.append("Runner data missing 'runners' field")
            elif not runner_data["runners"]:
                errors.append("Runner data has empty 'runners' list")
            else:
                # Validate runner entries
                for i, runner in enumerate(runner_data["runners"]):
                    if not runner.get("name"):
                        errors.append(f"Runner {i} missing 'name' field")
                    if not runner.get("number"):
                        errors.append(f"Runner {i} missing 'number' field")
        
        # Log validation results
        if errors:
            self.logger.warning(f"Input validation failed with {len(errors)} errors: {errors}")
        else:
            self.logger.debug("Input validation passed")
        
        return {
            "valid": len(errors) == 0,
            "errors": errors
        }
    
    def get_processing_statistics(self) -> Dict:
        """
        Get current processing statistics.
        
        Returns:
            dict: Processing statistics and performance metrics
        """
        return self.processing_stats.copy()
    
    def reset_statistics(self):
        """Reset processing statistics."""
        self.processing_stats = {
            "total_processed": 0,
            "successful_matches": 0,
            "failed_matches": 0,
            "fallback_used": 0,
            "average_processing_time": 0.0
        }
        self.logger.info("Processing statistics reset")
    
    def _create_error_result(self, error_message: str, ocr_data: Dict, runner_data: Dict, error_info: Dict = None) -> Dict:
        """
        Create an error result structure when processing fails.
        
        Args:
            error_message: Description of the error
            ocr_data: Original OCR data (may be None)
            runner_data: Original runner data (may be None)
            error_info: Additional error information from handle_processing_error
            
        Returns:
            dict: Error result structure
        """
        # Extract basic information if available
        race_time = ""
        meeting_name = ""
        race_info = ""
        extraction_timestamp = datetime.now().isoformat()
        
        try:
            if ocr_data:
                race_time = ocr_data.get("race_time_for_result", "")
                extraction_timestamp = ocr_data.get("extraction_timestamp", extraction_timestamp)
            
            if runner_data:
                race_time = race_time or runner_data.get("race_time", "")
                meeting_name = runner_data.get("meeting_name", "")
                race_info = runner_data.get("race_info", "")
        except Exception as e:
            self.logger.error(f"Error extracting metadata for error result: {str(e)}")
        
        # Prepare processing notes
        processing_notes = [error_message]
        if error_info:
            processing_notes.append(f"Error type: {error_info.get('error_type', 'Unknown')}")
            if RANKING_CONFIG.get("debug_logging", False):
                processing_notes.append(f"Context: {error_info.get('context', 'Unknown')}")
        
        # Create comprehensive error metadata
        error_metadata = {
            "matching_algorithm": "error",
            "confidence_threshold": self.confidence_threshold,
            "fuzzy_threshold": self.fuzzy_threshold,
            "total_runners_matched": 0,
            "confidence_breakdown": {
                "high_confidence": 0,
                "medium_confidence": 0,
                "low_confidence": 0
            },
            "processing_notes": processing_notes,
            "processing_timestamp": datetime.now().isoformat(),
            "error": True,
            "processing_statistics": self.get_processing_statistics()
        }
        
        # Add detailed error info if available and debug logging is enabled
        if error_info and RANKING_CONFIG.get("debug_logging", False):
            error_metadata["error_details"] = error_info
        
        error_result = {
            "race_time": race_time,
            "meeting_name": meeting_name,
            "race_info": race_info,
            "extraction_timestamp": extraction_timestamp,
            "ranking_metadata": error_metadata,
            "ranked_results": [],
            "unmatched_ocr_text": [],
            "unmatched_runners": []
        }
        
        # Add available runner data for debugging if enabled
        if runner_data and RANKING_CONFIG.get("debug_logging", False):
            try:
                error_result["unmatched_runners"] = runner_data.get("runners", [])
            except Exception:
                pass  # Ignore errors when adding debug data
        
        return error_result