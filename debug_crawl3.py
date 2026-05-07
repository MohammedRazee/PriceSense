import asyncio, httpx
from bs4 import BeautifulSoup
from app.services.site_crawler import CRAWL_HEADERS

async def test():
    async with httpx.AsyncClient(headers=CRAWL_HEADERS, follow_redirects=True, timeout=15.0) as client:
        r = await client.get("https://www.bathdisc.co.uk/showers/")
        soup = BeautifulSoup(r.text, "html.parser")
        for selector in [".card-wrapper", "li.card-wrapper", "div.card-wrapper"]:
            cards = soup.select(selector)
            print(selector, "->", len(cards))
        cards = soup.select(".card-wrapper")
        if cards:
            card = cards[0]
            print("First card HTML:", str(card)[:300])

asyncio.run(test())
