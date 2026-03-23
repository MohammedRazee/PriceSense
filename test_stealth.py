import asyncio
import json
import httpx

async def test():
    # Test 1: standard request
    payload = {
        "url": "https://www.nykaa.com/cetaphil-cleansing-lotion/p/22032",
        "waitFor": 3000,
        "gotoOptions": {
            "waitUntil": "networkidle2",
            "timeout": 30000,
        },
    }

    headers = {"Content-Type": "application/json"}

    async with httpx.AsyncClient(timeout=45) as client:
        # Test 1: /content standard
        print("Testing /content standard...")
        r = await client.post(
            "http://browserless:3000/content",
            content=json.dumps(payload),
            headers=headers,
        )
        print(f"Status: {r.status_code}")
        if r.status_code == 200:
            print(f"HTML length: {len(r.text)}")
        else:
            print(f"Response: {r.text[:300]}")

        # Test 2: stealth mode
        print("\nTesting /content with stealth...")
        payload_stealth = {**payload, "stealth": True}
        r2 = await client.post(
            "http://browserless:3000/content",
            content=json.dumps(payload_stealth),
            headers=headers,
        )
        print(f"Status: {r2.status_code}")
        if r2.status_code == 200:
            print(f"HTML length: {len(r2.text)}")
        else:
            print(f"Response: {r2.text[:300]}")

asyncio.run(test())