"""Live dual-feed stream state, JPEG/MJPEG streaming, and WebRTC WHEP signaling endpoints (/api/v1/streams)."""

from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import get_app_settings, get_orchestrator
from backend.authentication.security import decode_token, get_current_user
from backend.database.models import Camera, User
from backend.database.session import get_db, get_session_factory
from engine.sources.rtsp import inject_rtsp_credentials

router = APIRouter(prefix="/api/v1/streams", tags=["streams"])


def _verify_header_or_query_token(request: Request, token: Optional[str]) -> dict:
    auth_hdr = request.headers.get("Authorization", "")
    raw_token = token
    if auth_hdr.lower().startswith("bearer "):
        raw_token = auth_hdr[7:].strip()
    if not raw_token:
        raise HTTPException(status_code=401, detail="Authentication required")
    return decode_token(raw_token)


@router.get("/active")
async def list_active_streams(
    request: Request,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    orch = get_orchestrator(request)
    active = await orch.list_active_streams()
    cams = {c.id: c for c in (await db.execute(select(Camera))).scalars().all()}
    for item in active:
        cam = cams.get(item["camera_id"])
        if cam:
            item["name"] = cam.name
            item["location"] = cam.location
    return active


@router.get("/{camera_id}/state")
async def stream_state(camera_id: str, request: Request, _user: User = Depends(get_current_user)):
    orch = get_orchestrator(request)
    state = await orch.fetch_camera_state(camera_id)
    return state or {"camera_id": camera_id, "objects": [], "overlays": [], "rois": [], "lines": [], "fps": 0.0}


@router.get("/{camera_id}/frame.jpg")
async def stream_frame_jpeg(
    camera_id: str,
    request: Request,
    feed: str = Query("annotated", pattern="^(annotated|raw)$"),
    token: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    _verify_header_or_query_token(request, token)
    orch = get_orchestrator(request)
    frame = await orch.fetch_camera_frame(camera_id, feed=feed)
    if not frame:
        cam = (await db.execute(select(Camera).where(Camera.id == camera_id))).scalar_one_or_none()
        if cam and cam.enabled:
            vault = request.app.state.vault
            creds = vault.decrypt_dict(cam.encrypted_credentials) if cam.encrypted_credentials else {}
            rtsp_url = inject_rtsp_credentials(cam.rtsp_url, creds.get("username"), creds.get("password"))
            st = await asyncio.to_thread(
                request.app.state.direct_preview.get_live_state,
                camera_id,
                rtsp_url,
                cam.transport_protocol,
            )
            if st and st.get("jpeg_bytes"):
                frame = st["jpeg_bytes"]
    if not frame:
        raise HTTPException(status_code=404, detail="No live frame available for this camera yet")
    return Response(content=frame, media_type="image/jpeg")


@router.get("/{camera_id}/mjpeg")
async def stream_mjpeg(
    camera_id: str,
    request: Request,
    feed: str = Query("annotated", pattern="^(annotated|raw)$"),
    token: Optional[str] = Query(None),
):
    _verify_header_or_query_token(request, token)
    orch = get_orchestrator(request)

    async def _generator():
        while True:
            if await request.is_disconnected():
                break
            frame = await orch.fetch_camera_frame(camera_id, feed=feed)
            if not frame:
                async with get_session_factory()() as db:
                    cam = (await db.execute(select(Camera).where(Camera.id == camera_id))).scalar_one_or_none()
                if cam and cam.enabled:
                    creds = (
                        request.app.state.vault.decrypt_dict(cam.encrypted_credentials)
                        if cam.encrypted_credentials
                        else {}
                    )
                    rtsp_url = inject_rtsp_credentials(cam.rtsp_url, creds.get("username"), creds.get("password"))
                    st = await asyncio.to_thread(
                        request.app.state.direct_preview.get_live_state,
                        camera_id,
                        rtsp_url,
                        cam.transport_protocol,
                    )
                    if st and st.get("jpeg_bytes"):
                        frame = st["jpeg_bytes"]
            if frame:
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    + f"Content-Length: {len(frame)}\r\n\r\n".encode("ascii")
                    + frame
                    + b"\r\n"
                )
            await asyncio.sleep(0.1)

    return StreamingResponse(
        _generator(),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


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
