import asyncio, httpx
from bs4 import BeautifulSoup
from app.services.site_crawler import CRAWL_HEADERS

async def test():
    async with httpx.AsyncClient(headers=CRAWL_HEADERS, follow_redirects=True, timeout=15.0) as client:
        r = await client.get("https://www.bathdisc.co.uk/showers/")
        soup = BeautifulSoup(r.text, "html.parser")
        wrappers = soup.select(".card-wrapper")
        print("card-wrapper count:", len(wrappers))
        product_items = soup.select("[class*=product-item]")
        print("product-item count:", len(product_items))
        for el in product_items[:2]:
            print("CLASS:", el.get("class"))
            print("TEXT:", el.get_text(strip=True)[:100])
        grid = soup.select(".product-grid")
        print("product-grid count:", len(grid))

asyncio.run(test())
