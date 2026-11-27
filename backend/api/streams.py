"""Live stream state and WebRTC WHEP signaling endpoints (/api/v1/streams)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from backend.api.deps import get_app_settings, get_orchestrator
from backend.authentication.security import get_current_user
from backend.database.models import User

router = APIRouter(prefix="/api/v1/streams", tags=["streams"])


@router.get("/{camera_id}/state")
async def stream_state(camera_id: str, request: Request, _user: User = Depends(get_current_user)):
    orch = get_orchestrator(request)
    state = await orch.fetch_camera_state(camera_id)
    return state or {"camera_id": camera_id, "objects": [], "overlays": [], "fps": 0.0}


@router.post("/{camera_id}/webrtc/offer")
async def webrtc_offer(
    camera_id: str,
    body: dict,
    request: Request,
    _user: User = Depends(get_current_user),
):
    """Returns WebRTC WHEP endpoint descriptor when MediaMTX profile is enabled, else WS fallback."""
    settings = get_app_settings(request)
    return {
        "camera_id": camera_id,
        "whep_url": f"{settings.webrtc_whep_base_url}/{camera_id}/whep",
        "fallback_ws": f"/ws/streams/{camera_id}",
        "sdp_received": bool(body.get("sdp")),
    }
