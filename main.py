#!/usr/bin/env python3
"""
Script to monitor internship offers on La bonne alternance and send Telegram notifications.
Runs once, designed to be triggered by GitHub Actions cron every 2 hours.
"""

import os
import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Any, Tuple
import requests
from dotenv import load_dotenv

# Load environment variables from .env file if it exists
load_dotenv()

# Configuration
API_URL = "https://labonnealternance.apprentissage.beta.gouv.fr/api/V1/jobs"
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

# Delay between Telegram notifications to avoid rate limiting (in seconds)
NOTIFICATION_DELAY = 0.5

# Search parameters for internship offers in IT
SEARCH_PARAMS = {
    "romes": "M1802,M1805,M1811,M1819,M1820,M1822,M1823,M1829,M1833,M1835,M1839,M1846,M1847,M1850,M1856,M1860,M1863,M1866,M1868,M1874,M1877,M1879,M1882,M1813,M1814,M1815,M1818,M1821,M1824,M1827,M1831,M1832,M1836,M1837,M1841,M1842,M1844,M1848,M1851,M1852,M1853,M1855,M1858,M1859,M1861,M1883,M1887,M1889,M1892",
    "latitude": 45.182828,
    "longitude": 5.724301,
    "radius": 60,
    "caller": "mon-bot-alternance",
}

# Time threshold: only notify for offers published within the last 2 hours
TIME_THRESHOLD_HOURS = 2

# Date formats to try when parsing offer publication dates
# Tuples of (format_string, is_timezone_aware)
DATE_FORMATS: List[Tuple[str, bool]] = [
    ("%Y-%m-%dT%H:%M:%S.%f%z", True),   # ISO 8601 with microseconds and timezone
    ("%Y-%m-%dT%H:%M:%S%z", True),      # ISO 8601 with timezone
    ("%Y-%m-%dT%H:%M:%S.%f", False),    # ISO 8601 with microseconds
    ("%Y-%m-%dT%H:%M:%S", False),       # ISO 8601 basic
    ("%Y-%m-%d %H:%M:%S", False),       # Standard format
]


def get_internship_offers() -> List[Dict[str, Any]]:
    """
    Fetch internship offers from La bonne alternance API.
    
    Returns:
        List of internship offer dictionaries
    """
    try:
        response = requests.get(API_URL, params=SEARCH_PARAMS, timeout=10)
        response.raise_for_status()
        
        data = response.json()
        # The API returns offers in a 'results' field or as a list directly
        offers = data.get("results", data) if isinstance(data, dict) else data
        
        if not isinstance(offers, list):
            print("Warning: API response format unexpected")
            return []
        
        return offers
    except requests.RequestException as e:
        print(f"Error fetching offers from API: {e}")
        return []


def filter_recent_offers(offers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Filter offers to only include those published within the last TIME_THRESHOLD_HOURS hours.
    
    Args:
        offers: List of internship offers from the API. Each offer should contain
                at least one of: createdAt, publishedAt, or date field (ISO 8601 format)
        
    Returns:
        Filtered list of recent offers (published within TIME_THRESHOLD_HOURS)
    """
    recent_offers = []
    now = datetime.now(timezone.utc)
    threshold = now - timedelta(hours=TIME_THRESHOLD_HOURS)
    
    for offer in offers:
        try:
            # Try different possible date field names
            date_str = offer.get("createdAt") or offer.get("publishedAt") or offer.get("date")
            
            if not date_str:
                continue
            
            # Parse the date - handle ISO format with timezone information
            if isinstance(date_str, str):
                # Try parsing with different formats that preserve timezone
                offer_date = None
                for fmt, is_tz_aware in DATE_FORMATS:
                    try:
                        if is_tz_aware:
                            # Handle timezone-aware format
                            # Replace 'Z' (UTC indicator) with '+0000' for strptime compatibility
                            normalized_date = re.sub(r'Z$', '+0000', date_str)
                            offer_date = datetime.strptime(normalized_date, fmt)
                        else:
                            # Handle timezone-naive format, assume UTC
                            # Remove timezone suffix if present (e.g., +01:00, Z)
                            normalized_date = re.sub(r'[+-]\d{2}:\d{2}$|Z$', '', date_str)
                            offer_date = datetime.strptime(normalized_date, fmt)
                            if offer_date.tzinfo is None:
                                offer_date = offer_date.replace(tzinfo=timezone.utc)
                        break
                    except ValueError:
                        continue
                
                if offer_date is None:
                    # If no format matched, skip this offer
                    continue
            else:
                # Assume it's already a datetime object, ensure it's timezone-aware
                offer_date = date_str
                if isinstance(offer_date, datetime) and offer_date.tzinfo is None:
                    offer_date = offer_date.replace(tzinfo=timezone.utc)
            
            # Check if offer is within threshold
            if offer_date >= threshold:
                recent_offers.append(offer)
        except (ValueError, AttributeError, KeyError, TypeError) as e:
            print(f"Error parsing date for offer: {e}")
            continue
    
    return recent_offers


def format_telegram_message(offer: Dict[str, Any]) -> str:
    """
    Format an internship offer as a Telegram message.
    
    Args:
        offer: Internship offer dictionary from the API. Expected fields:
               - title: str - Job title
               - company: str - Company name
               - location: str (optional) - Job location
               - url: str (optional) - Link to the job offer
        
    Returns:
        Formatted message string ready to send via Telegram with MarkdownV2 formatting
    """
    title = offer.get("title", "Unknown Title")
    company = offer.get("company", "Unknown Company")
    location = offer.get("location", "")
    url = offer.get("url", "")
    
    # Escape special characters for MarkdownV2
    def escape_markdown(text):
        if not text:
            return ""
        # Complete set of MarkdownV2 special characters that require escaping
        # as per Telegram's documentation
        special_chars = r"_*[\]()~`>#+-=|{}.!"
        for char in special_chars:
            text = text.replace(char, f"\\{char}")
        return text
    
    title_escaped = escape_markdown(title)
    company_escaped = escape_markdown(company)
    location_escaped = escape_markdown(location) if location else ""
    
    # Build the message
    message = f"*{title_escaped}*\n"
    message += f"Company: {company_escaped}\n"
    
    if location_escaped:
        message += f"Location: {location_escaped}\n"
    
    if url:
        # URL doesn't need escaping in MarkdownV2
        message += f"[See offer]({url})"
    
    return message


def send_telegram_notification(message: str) -> bool:
    """
    Send a message via Telegram API.
    
    Args:
        message: Message text to send
        
    Returns:
        True if successful, False otherwise
    """
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("Error: TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID not configured")
        return False
    
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "MarkdownV2",
    }
    
    try:
        response = requests.post(url, json=payload, timeout=10)
        response.raise_for_status()
        print(f"Successfully sent Telegram message")
        return True
    except requests.RequestException as e:
        print(f"Error sending Telegram notification: {e}")
        return False


def main():
    """Main function to orchestrate the monitoring process."""
    print(f"Starting internship offer monitoring at {datetime.now(timezone.utc)}")
    
    # Fetch offers from API
    print("Fetching internship offers...")
    offers = get_internship_offers()
    
    if not offers:
        print("No offers found or API error")
        return
    
    print(f"Found {len(offers)} total offers")
    
    # Filter for recent offers
    recent_offers = filter_recent_offers(offers)
    print(f"Found {len(recent_offers)} offers published in the last {TIME_THRESHOLD_HOURS} hours")
    
    if not recent_offers:
        print("No new offers to notify about")
        return
    
    # Send notifications for each recent offer
    for i, offer in enumerate(recent_offers):
        message = format_telegram_message(offer)
        send_telegram_notification(message)
        # Add delay between notifications to avoid rate limiting
        # (skip delay on the last offer)
        if i < len(recent_offers) - 1:
            time.sleep(NOTIFICATION_DELAY)
    
    print(f"Monitoring complete. Notified about {len(recent_offers)} new offers.")


if __name__ == "__main__":
    main()
