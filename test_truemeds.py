import asyncio
from app.main import app
from app.services.scraper import _fetch_page_slow
from bs4 import BeautifulSoup
import re

async def test():
    html = await _fetch_page_slow(
        'https://www.truemeds.in/otc/cetaphil-gentle-skin-cleanser-125-ml-tm-loes1-000749'
    )
    print('HTML length:', len(html))

    # Search for the price digits
    matches = re.findall(r'.{40}364.{40}', html)
    if matches:
        print('\nPrice found in HTML:')
        for m in matches:
            print(' ', m)
    else:
        print('\nPrice NOT found in rendered HTML')
        print('Sample (chars 2000-3000):')
        print(html[2000:3000])

asyncio.run(test())