import asyncio, httpx
from bs4 import BeautifulSoup
from app.services.site_crawler import CRAWL_HEADERS

async def test():
    async with httpx.AsyncClient(headers=CRAWL_HEADERS, follow_redirects=True, timeout=15.0) as client:
        r = await client.get("https://www.bathdisc.co.uk/showers/")
        soup = BeautifulSoup(r.text, "html.parser")
        # Filter card-wrappers that have product-card-wrapper class
        all_wrappers = soup.select(".card-wrapper")
        product_wrappers = [c for c in all_wrappers if "product-card-wrapper" in c.get("class", [])]
        print("product-card-wrapper count:", len(product_wrappers))
        if product_wrappers:
            card = product_wrappers[0]
            print("HTML:", str(card)[:400])

asyncio.run(test())
