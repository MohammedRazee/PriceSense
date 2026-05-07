import asyncio, httpx
from bs4 import BeautifulSoup
from app.services.site_crawler import CRAWL_HEADERS

async def test():
    async with httpx.AsyncClient(headers=CRAWL_HEADERS, follow_redirects=True, timeout=15.0) as client:
        r = await client.get("https://www.bathdisc.co.uk/showers/")
        soup = BeautifulSoup(r.text, "html.parser")
        links = [a["href"] for a in soup.select("a[href]") if "shower" in a.get("href","").lower()]
        for l in sorted(set(links))[:20]:
            print(l)

asyncio.run(test())
