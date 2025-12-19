from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from scraper import scrape_flights
from datetime import datetime
import asyncio

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/api/flights")
async def get_flights():
    urls = [
        "https://www.google.com/travel/explore?tfs=CBwQAxoSKABgrAJqCwgCEgcvbS8wazNwGhIoAGCsAnILCAISBy9tLzBrM3BAAUgBYGRwAoIBCwj___________8BmAEBsgEEGAEgAQ&tfu=GioaKAoSCfixxXVE-U5AEfv___-_lUtAEhIJjLyLiznvNkARBAAAAMAVQ8A",
        "https://www.google.com/travel/explore?tfs=CBwQAxoOKABgrAJqBwgBEgNSVE0aDigAYKwCcgcIARIDUlRNQAFIAWCWAXACggELCP___________wGYAQGyAQIYAQ&tfu=GioaKAoSCfixxXVE-U5AEfv___-_lUtAEhIJjLyLiznvNkARBAAAAMAVQ8A"
    ]
    
    all_flights = []
    try:
        # We process them sequentially or concurrently. 
        # Concurrent is faster but might be more prone to detection if coming from same IP in short burst.
        # Given it's a small number, we'll do them sequentially for better reliability.
        for url in urls:
            print(f"Scraping URL: {url}")
            flights = await scrape_flights(url)
            all_flights.extend(flights)
            
        # Deduplicate results (if some destination shows up in both searches)
        # Choose the cheapest option for each (destination, dates) pair
        unique_results = {}
        for r in all_flights:
            key = (r['destination'], r['dates'])
            if key not in unique_results or r['price'] < unique_results[key]['price']:
                unique_results[key] = r
                
        # Final sort by price
        sorted_results = sorted(unique_results.values(), key=lambda x: x['price'])
        
        return {
            "last_checked": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "flights": sorted_results
        }
    except Exception as e:
        print(f"API Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
