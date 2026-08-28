import httpx
import asyncio
import json

async def run_live_test():
    url = "http://localhost:8000/api/v1/reconcile-expense"
    
    # Update these filenames if yours are different
    files = [
        ("files", ("receipt1.jpg", open("receipt1.jpg", "rb"), "image/jpeg")),
        ("files", ("receipt2.jpg", open("receipt2.jpg", "rb"), "image/jpeg"))
    ]
    
    data = {
        "advance_amount": "500.00",
        "employee_name": "Stephen Junior"
    }
    
    print("Uploading real receipts to the AI Agent. Please wait...")
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(url, data=data, files=files)
        
    print(f"Status Code: {response.status_code}")
    print("Response Payload:")
    print(json.dumps(response.json(), indent=2))

if __name__ == "__main__":
    asyncio.run(run_live_test())