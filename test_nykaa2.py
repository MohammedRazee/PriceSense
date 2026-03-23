import asyncio
import json
import httpx

async def test():
    payload = {
        "url": "https://www.nykaa.com/cetaphil-cleansing-lotion/p/22032",
        "waitFor": 3000,
        "gotoOptions": {
            "waitUntil": "networkidle2",
            "timeout": 30000,
        },
        "launch": {
            "args": [
                "--disable-http2",
                "--no-sandbox",
                "--disable-setuid-sandbox",
            ]
        }
    }

    headers = {"Content-Type": "application/json"}

    async with httpx.AsyncClient(timeout=45) as client:
        print("Testing /content with HTTP/2 disabled...")
        r = await client.post(
            "http://browserless:3000/content",
            content=json.dumps(payload),
            headers=headers,
        )
        print(f"Status: {r.status_code}")
        if r.status_code == 200:
            print(f"HTML length: {len(r.text)}")
            # Check if price is in the response
            import re
            matches = re.findall(r'.{30}427.{30}', r.text)
            if matches:
                print("\nPrice found:")
                for m in matches:
                    print(' ', m)
            else:
                print("\nPrice NOT in HTML")
                print("Sample:", r.text[2000:2500])
        else:
            print(f"Response: {r.text[:500]}")

asyncio.run(test())