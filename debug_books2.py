import asyncio, httpx
from bs4 import BeautifulSoup
from app.services.site_crawler import CRAWL_HEADERS

async def test():
    async with httpx.AsyncClient(headers=CRAWL_HEADERS, follow_redirects=True, timeout=15.0) as client:
        r = await client.get("http://books.toscrape.com/")
        soup = BeautifulSoup(r.text, "html.parser")
        articles = soup.select("article")
        print("article count:", len(articles))
        if articles:
            print("First article HTML:", str(articles[0])[:300])

asyncio.run(test())
