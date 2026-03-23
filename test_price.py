import asyncio
from app.main import app
from app.services.scraper import _fetch_page
from bs4 import BeautifulSoup

async def test():
    html = await _fetch_page(
        'https://www.vijaysales.com/p/239381/logitech-mx-master-3s-wireless-performance-mouse-8k-dpi-ultra-fast-scrolling-quiet-clicks-track-on-glass-usb-c-bluetooth-multi-device-compatibility-graphite'
    )
    soup = BeautifulSoup(html, 'html.parser')
    el = soup.select_one('p.product__price--price')
    if el:
        print('Raw text:', repr(el.get_text(strip=True)))
        print('Raw HTML:', el)
    else:
        print('Selector matched nothing')

asyncio.run(test())
