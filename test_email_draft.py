import asyncio
import json
from app.services.agent import generate_vendor_dispute_email

async def main():
    invoice = {"total_amount": "2600.00"}
    discrepancies = [{"message": "PO was 2000.00"}]
    print("Testing generate_vendor_dispute_email...")
    res = await generate_vendor_dispute_email(invoice, discrepancies)
    print("Result:")
    print(res)

if __name__ == "__main__":
    asyncio.run(main())
