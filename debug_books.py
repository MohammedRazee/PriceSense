import asyncio, httpx
from bs4 import BeautifulSoup
from app.services.site_crawler import CRAWL_HEADERS, PRODUCT_CARD_PATTERNS

async def test():
    async with httpx.AsyncClient(headers=CRAWL_HEADERS, follow_redirects=True, timeout=15.0) as client:
        r = await client.get("http://books.toscrape.com/")
        soup = BeautifulSoup(r.text, "html.parser")
        for pattern in PRODUCT_CARD_PATTERNS:
            n = len(soup.select(pattern))
            if n > 0:
                print(f"HIT: {pattern!r} = {n}")

asyncio.run(test())
