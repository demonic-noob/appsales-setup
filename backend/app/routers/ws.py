from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from ..security import JWTError

from ..db import SessionLocal
from ..models import User
from ..security import decode_token_details, decode_ws_ticket
from ..services.events import manager

router = APIRouter(tags=["ws"])


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket, token: str = Query(default="")):
    try:
        try:
            username, version = decode_ws_ticket(token)
        except JWTError:
            username, version = decode_token_details(token)
    except JWTError:
        await websocket.close(code=1008)
        return
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if (
            user is None
            or not user.is_active
            or (user.token_version or 0) != version
        ):
            await websocket.close(code=1008)
            return
    finally:
        db.close()

    await manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception:
        manager.disconnect(websocket)
