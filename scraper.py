import asyncio
from playwright.async_api import async_playwright
from playwright_stealth import Stealth
from bs4 import BeautifulSoup
import json
from datetime import datetime
import re
import os

async def scrape_flights(url):
    results = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            viewport={'width': 1280, 'height': 800}
        )
        page = await context.new_page()
        
        stealth = Stealth()
        await stealth.apply_stealth_async(page)
        
        print(f"Navigating to {url}")
        await page.goto(url, wait_until="networkidle", timeout=90000)
        
        # Check for cookie consent
        try:
            # Common selectors for Google's "Accept all" button
            consent_button_selector = 'button#L2AGLb, button:has-text("Accept all"), button:has-text("Alle accepteren"), button:has-text("Alles accepteren"), button:has-text("I agree"), button:has-text("Confermo")'
            
            # Wait a bit for the consent dialog to pop up
            await asyncio.sleep(2)
            
            consent_btn = await page.query_selector(consent_button_selector)
            if consent_btn:
                print("Cookie consent found, clicking 'Accept all'...")
                # Ensure the button is visible and clickable
                await consent_btn.scroll_into_view_if_needed()
                await consent_btn.click()
                # Wait for the dialogue to disappear and the page to update
                await page.wait_for_load_state("networkidle")
                await asyncio.sleep(3)
                print("Consent dialog should be gone.")
            else:
                print("No consent button found immediately.")
                
            # If we are still on the consent page (check URL), try a more aggressive click
            if "consent.google.com" in page.url:
                print("Still on consent page, trying broad button click...")
                buttons = await page.query_selector_all('button')
                for btn in buttons:
                    text = await btn.inner_text()
                    if any(x in text for x in ["Accept", "Agree", "Accepteren", "Confermo", "I agree"]):
                        await btn.click()
                        await asyncio.sleep(5)
                        break
        except Exception as e:
            print(f"Error handling consent: {e}")

        # Extra wait for dynamic content
        await asyncio.sleep(3)
        
        # Verify if we reached the flights page
        print(f"Current URL after consent handling: {page.url}")
        
        # Scroll the results list container specifically if found
        try:
            # Common container for the left-side list in Explore
            container_selector = 'div.ql6Nlc, div[role="list"]'
            print("Attempting to scroll results container...")
            
            # Find the container that is actually scrollable
            container = await page.query_selector(container_selector)
            if container:
                for i in range(10):
                    # Use hover to ensure we are targeting the container for mouse wheel
                    await container.hover()
                    await page.mouse.wheel(0, 3000)
                    await asyncio.sleep(1.5)
            else:
                # Fallback to general scroll
                for i in range(10):
                    await page.mouse.wheel(0, 3000)
                    await asyncio.sleep(1.5)
            print("Scrolling finished.")
        except Exception as e:
            print(f"Scroll error: {e}")
        
        # Take a final screenshot for debugging
        await page.screenshot(path="debug_screenshot.png")
        html_content = await page.content()
        with open("debug_page.html", "w") as f:
            f.write(html_content)
        print("Final debug screenshot and HTML saved.")
        
        soup = BeautifulSoup(html_content, 'html.parser')
        
        # Selectors for flight items
        # Standard Explore card selector
        flight_cards = soup.select('li.lPyEac.P0ukfb') or soup.select('div.OgS7ne') or soup.select('li[jsname="I9Yf9b"]')
        
        if not flight_cards:
            # Fallback to a broader search
            print("Specific selectors failed, trying broad search...")
            flight_cards = []
            # Look for h3 inside a list item or div that has a price
            potential = soup.find_all(['li', 'div'], recursive=True)
            for item in potential:
                if item.find('h3') and ('€' in item.text):
                    # Heuristic: must be a relatively small container
                    if len(item.text) < 1000:
                        flight_cards.append(item)
                    
        # Deduplicate potential cards by their text to avoid finding same card multiple times
        unique_cards = []
        seen_texts = set()
        for card in flight_cards:
            t = card.text.strip()
            if t not in seen_texts:
                unique_cards.append(card)
                seen_texts.add(t)
        
        flight_cards = unique_cards
        print(f"Found {len(flight_cards)} unique potential flight cards.")

        for i, card in enumerate(flight_cards):
            try:
                # Price
                price_val = 0
                # Look for span with price or aria-label containing price
                # Added role="text" and broader regex
                price_elem = card.select_one('span[aria-label*="€"], span[aria-label*="euro"], span[aria-label*="price"], span[role="text"]')
                if price_elem:
                    price_text = price_elem.get('aria-label') or price_elem.text
                    digits = re.findall(r'\d+', price_text.replace('.', '').replace(',', ''))
                    if digits:
                        price_val = int(digits[0])
                
                if price_val == 0:
                    # Fallback 1: search all children for €
                    for sub in card.find_all(['span', 'div', 'b']):
                        if '€' in sub.text:
                            m = re.findall(r'\d+', sub.text.replace('.', '').replace(',', ''))
                            if m:
                                price_val = int(m[0])
                                break
                                
                if price_val == 0:
                    # Fallback 2: regex on entire card text
                    # Look for € followed by number or number followed by €
                    text = card.text.replace('\u2009', ' ').replace('\u00a0', ' ')
                    price_text_matches = re.findall(r'(?:€\s?(\d+))|(?:(\d+)\s?€)', text)
                    if price_text_matches:
                        m = price_text_matches[0]
                        price_val = int(m[0] or m[1])
                
                if price_val < 10:
                    # Ignore very small prices as they are likely parsing errors (e.g. duration 6h -> €6)
                    if i < 15:
                        print(f"Skipping card {i} (price {price_val} too low, likely parsing error). Text sample: {card.text[:60].strip()}...")
                    continue
                
                # Destination
                dest_elem = card.find('h3')
                # If h3 is missing, try looking for direct text or other specific classes
                destination = dest_elem.text.strip() if dest_elem else "Unknown"
                if destination == "Unknown":
                    # Fallback: first div with text but no €
                    for d in card.find_all('div'):
                        if d.text and '€' not in d.text and len(d.text) < 30:
                            destination = d.text.strip()
                            break

                # Dates
                dates_str = "N/A"
                # Use subagent suggested selectors + original ones
                date_elem = card.select_one('div.CQYfx') or card.select_one('div.AD7p9b') or card.select_one('div.pIdS7b')
                if date_elem:
                    dates_str = date_elem.text.strip()
                else:
                    # Look for text with a dash that looks like a date range
                    for div in card.find_all(['div', 'span']):
                        if '–' in div.text and len(div.text) < 50 and any(m in div.text for m in ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']):
                            dates_str = div.text.strip()
                            break

                # Duration (Nights)
                nights = 0
                # Try to find "nights" or "nachten" or calculate from dates
                duration_match = re.search(r'(\d+)\s?(?:nights?|nachten|nuit|noches)', card.text.lower())
                if duration_match:
                    nights = int(duration_match.group(1))
                elif "–" in dates_str:
                    try:
                        # Clean up the string (Google sometimes uses non-breaking spaces or thin spaces)
                        clean_dates = dates_str.replace('\u2009', ' ').replace('\u00a0', ' ').strip()
                        parts = clean_dates.split("–")
                        if len(parts) == 2:
                            start_str = parts[0].strip()
                            end_str = parts[1].strip()
                            
                            current_year = datetime.now().year
                            
                            # End date parsing
                            # Format examples: "Feb 5, 2026", "Feb 5", "14, 2026", "14"
                            # If year is missing, add current year
                            if "," not in end_str:
                                end_str_with_year = f"{end_str}, {current_year}"
                            else:
                                end_str_with_year = end_str
                            
                            # Find month in end_str or start_str
                            months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
                            end_month = next((m for m in months if m in end_str), None)
                            start_month = next((m for m in months if m in start_str), None)
                            
                            if not end_month and start_month:
                                # Case "Jan 8 – 14" -> end_month is Jan
                                end_month = start_month
                                # Reconstruct end_str_with_year with inferred month
                                day_year = end_str_with_year # e.g. "14, 2026"
                                end_str_with_year = f"{end_month} {day_year}"
                            
                            # Final attempt to parse end date
                            end_date = None
                            for fmt in ["%b %d, %Y", "%d %b, %Y"]:
                                try:
                                    end_date = datetime.strptime(end_str_with_year, fmt)
                                    break
                                except: continue
                            
                            if end_date:
                                # Start date parsing
                                # If month is missing, use end_month
                                if not start_month:
                                    start_month = end_month
                                    start_str_with_year = f"{start_month} {start_str}, {end_date.year}"
                                else:
                                    start_str_with_year = f"{start_str}, {end_date.year}"
                                
                                start_date = None
                                for fmt in ["%b %d, %Y", "%d %b, %Y"]:
                                    try:
                                        start_date = datetime.strptime(start_str_with_year, fmt)
                                        break
                                    except: continue
                                
                                if start_date and end_date:
                                    nights = (end_date - start_date).days
                    except Exception as e:
                        print(f"Date parsing error for {dates_str}: {e}")
                        nights = 0

                results.append({
                    "price": price_val,
                    "price_display": f"€{price_val}",
                    "destination": destination,
                    "dates": dates_str,
                    "nights": nights
                })
            except Exception as e:
                print(f"Error parsing card: {e}")
                continue

        await browser.close()
    
    # Deduplicate and sort
    unique_results = {}
    for r in results:
        key = (r['destination'], r['dates'])
        if key not in unique_results or r['price'] < unique_results[key]['price']:
            unique_results[key] = r
            
    sorted_results = sorted(unique_results.values(), key=lambda x: x['price'])
    return sorted_results

if __name__ == "__main__":
    test_url = "https://www.google.com/travel/explore?tfs=CBwQAxoSKABgrAJqCwgCEgcvbS8wazNwGhIoAGCsAnILCAISBy9tLzBrM3BAAUgBYGRwAoIBCwj___________8BmAEBsgEEGAEgAQ&tfu=GioaKAoSCfixxXVE-U5AEfv___-_lUtAEhIJjLyLiznvNkARBAAAAMAVQ8A"
    data = asyncio.run(scrape_flights(test_url))
    print(f"Scraped {len(data)} results.")
    print(json.dumps(data[:5], indent=2))
