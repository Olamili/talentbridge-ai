"""
Phase 8: Mock ERP Webhook Integration — app/api/v1/sync_routes.py
"""

import json
import uuid
from datetime import datetime
from typing import Any, Dict
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, status

sync_router = APIRouter(prefix="/api/v1", tags=["ERP Synchronization"])

ERP_LOG_FILE = Path("erp_sync_log.json")

@sync_router.post(
    "/sync-erp",
    summary="Mock Webhook to sync reconciled data to an ERP",
    status_code=status.HTTP_200_OK,
)
async def sync_to_erp(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """
    Accepts any reconciled JSON payload, generates a unique sync ID, 
    and simulates pushing it to an ERP by appending it to a local JSON log file.
    """
    try:
        sync_id = str(uuid.uuid4())
        
        # Prepare the record
        record = {
            "sync_id": sync_id,
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "payload": payload
        }
        
        # Read existing or create new list
        existing_logs = []
        if ERP_LOG_FILE.exists():
            try:
                with open(ERP_LOG_FILE, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                    if content:
                        existing_logs = json.loads(content)
            except json.JSONDecodeError:
                pass  # If file is corrupted, start fresh or handle it
        
        existing_logs.append(record)
        
        # Write back to file
        with open(ERP_LOG_FILE, "w", encoding="utf-8") as f:
            json.dump(existing_logs, f, indent=2)
            
        return {
            "status": "success",
            "sync_id": sync_id,
            "message": "Successfully synced to ERP"
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to sync with ERP: {str(e)}"
        )
