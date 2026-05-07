import asyncio
import httpx
from bs4 import BeautifulSoup

async def test():
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    async with httpx.AsyncClient(headers=headers, follow_redirects=True, timeout=8) as client:
        url = 'https://www.centralheat.co.uk/burlington-arcade-bath-shower-mixer-wall-mounted-chrome-with-crosshead-handle.html'
        r = await client.get(url)
        soup = BeautifulSoup(r.text, 'html.parser')

        # Breadcrumb
        el = soup.select_one('.breadcrumbs')
        if el:
            print('Breadcrumb:', el.get_text(' > ', strip=True))
        else:
            print('No .breadcrumbs found')

        # Meta category tags
        for meta in soup.select('meta[property*=category], meta[name*=category]'):
            print('Meta:', meta)

        # JSON-LD structured data
        for script in soup.select('script[type="application/ld+json"]'):
            text = script.get_text()
            if 'breadcrumb' in text.lower() or 'category' in text.lower():
                print('JSON-LD:', text[:500])

asyncio.run(test())
