import asyncio, httpx
from bs4 import BeautifulSoup
from app.services.site_crawler import CRAWL_HEADERS

async def test():
    async with httpx.AsyncClient(headers=CRAWL_HEADERS, follow_redirects=True, timeout=15.0) as client:
        r = await client.get("https://www.bathdisc.co.uk/showers/")
        soup = BeautifulSoup(r.text, "html.parser")
        cards = soup.select(".card-wrapper.product-card-wrapper")
        print("Matched cards:", len(cards))
        for card in cards[:2]:
            name = card.select_one(".product-title") or card.select_one("h2") or card.select_one("h3") or card.select_one("[class*=title]") or card.select_one("[class*=name]")
            price = card.select_one(".price") or card.select_one("[class*=price]")
            link = card.select_one("a[href]")
            print("Name:", name.get_text(strip=True) if name else "NOT FOUND")
            print("Price:", price.get_text(strip=True) if price else "NOT FOUND")
            print("URL:", link["href"] if link else "NOT FOUND")
            print()

asyncio.run(test())
