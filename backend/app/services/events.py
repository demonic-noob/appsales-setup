import asyncio


class ConnectionManager:
    def __init__(self) -> None:
        self.connections: set = set()
        self.loop: asyncio.AbstractEventLoop | None = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    async def connect(self, websocket) -> None:
        await websocket.accept()
        self.connections.add(websocket)

    def disconnect(self, websocket) -> None:
        self.connections.discard(websocket)

    async def _send_all(self, message: dict) -> None:
        dead = []
        for websocket in list(self.connections):
            try:
                await websocket.send_json(message)
            except Exception:
                dead.append(websocket)
        for websocket in dead:
            self.connections.discard(websocket)

    def broadcast(self, event: str, data: dict | None = None) -> None:
        if self.loop is None or not self.connections:
            return
        message = {"event": event, "data": data or {}}
        asyncio.run_coroutine_threadsafe(self._send_all(message), self.loop)


manager = ConnectionManager()
