import asyncio


class ConnectionManager:
    def __init__(self) -> None:
        # websocket -> (username, role)
        self.connections: dict = {}
        self.loop: asyncio.AbstractEventLoop | None = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    async def connect(self, websocket, username: str = "", role: str = "") -> None:
        await websocket.accept()
        self.connections[websocket] = (username, role)

    def disconnect(self, websocket) -> None:
        self.connections.pop(websocket, None)

    async def _send_to(self, targets: list, message: dict) -> None:
        dead = []
        for websocket in targets:
            try:
                await websocket.send_json(message)
            except Exception:
                dead.append(websocket)
        for websocket in dead:
            self.connections.pop(websocket, None)

    def broadcast(
        self,
        event: str,
        data: dict | None = None,
        only_user: str | None = None,
        roles: tuple[str, ...] | None = None,
    ) -> None:
        if self.loop is None or not self.connections:
            return
        if only_user is None and roles is None:
            targets = list(self.connections)
        else:
            targets = [
                ws
                for ws, (username, role) in self.connections.items()
                if (only_user is not None and username == only_user)
                or (roles is not None and role in roles)
            ]
        if not targets:
            return
        message = {"event": event, "data": data or {}}
        asyncio.run_coroutine_threadsafe(self._send_to(targets, message), self.loop)


manager = ConnectionManager()
