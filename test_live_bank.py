import httpx
import asyncio
import json

async def run_live_bank_test():
    url = "http://127.0.0.1:8000/api/v1/reconcile-bank"
    
    # Ensure these file names match exactly what is in your folder
    files = [
        ("statement_file", ("statement.jpg", open("statement.jpg", "rb"), "image/jpeg")),
        ("ledger_file", ("ledger.csv", open("ledger.csv", "rb"), "text/csv"))
    ]
    
    # Arbitrary boundaries to test the math engine
    data = {
        "opening_balance": "0.00",
        "closing_balance": "3450.00" 
    }
    
    print("Uploading statement and ledger to the Universal Engine. Please wait...")
    async with httpx.AsyncClient(timeout=120.0) as client: # Increased timeout for heavy vision extraction
        response = await client.post(url, data=data, files=files)
        
    print(f"Status Code: {response.status_code}")
    print("Response Payload:")
    print(json.dumps(response.json(), indent=2))

if __name__ == "__main__":
    asyncio.run(run_live_bank_test())