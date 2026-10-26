"""API routes: control."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException

from brain_research.api_routes.deps import get_settings
from brain_research.api_routes.schemas import PolicyApprovalRequest
from brain_research.config import Settings
from brain_research.persistence.runtime import (
    EmergencyStop,
    PauseControl,
    PolicyApproval,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/control/emergency-stop")
@router.post("/api/control/emergency-stop")
def set_emergency_stop(settings: Settings = Depends(get_settings)) -> dict[str, bool]:
    stop = EmergencyStop(settings.emergency_stop_path)
    stop.set()
    return {"active": True}


@router.delete("/control/emergency-stop")
@router.delete("/api/control/emergency-stop")
def clear_emergency_stop(settings: Settings = Depends(get_settings)) -> dict[str, bool]:
    stop = EmergencyStop(settings.emergency_stop_path)
    stop.clear()
    return {"active": False}


@router.post("/control/pause")
@router.post("/api/control/pause")
def set_pause(settings: Settings = Depends(get_settings)) -> dict[str, bool]:
    pause = PauseControl(settings.pause_path)
    pause.set()
    return {"paused": True}


@router.delete("/control/pause")
@router.delete("/api/control/pause")
def clear_pause(settings: Settings = Depends(get_settings)) -> dict[str, bool]:
    pause = PauseControl(settings.pause_path)
    pause.clear()
    return {"paused": False}


@router.post("/control/policy-approval")
@router.post("/api/control/policy-approval")
def approve_policy(
    request: PolicyApprovalRequest, settings: Settings = Depends(get_settings)
) -> dict[str, bool]:
    if not request.confirm:
        raise HTTPException(status_code=400, detail="confirm must be true")
    approval = PolicyApproval(settings.policy_approval_path)
    approval.approve()
    return {"approved": True}
