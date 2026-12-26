"""Live connections, kept in memory. Needs a single server process, which is how the container runs."""
from collections import defaultdict

from fastapi import WebSocket


class Hub:
    def __init__(self):
        self.groups: dict[str, set[WebSocket]] = defaultdict(set)

    def join(self, group: str, ws: WebSocket) -> None:
        self.groups[group].add(ws)

    def leave(self, group: str, ws: WebSocket) -> None:
        self.groups[group].discard(ws)
        if not self.groups[group]:
            del self.groups[group]

    def connected(self, group: str) -> bool:
        return bool(self.groups.get(group))

    async def send(self, group: str, payload: dict, skip: WebSocket | None = None) -> None:
        for ws in list(self.groups.get(group, ())):
            if ws is skip:
                continue
            try:
                await ws.send_json(payload)
            except Exception:  # closed mid-send; its own handler cleans up
                self.groups.get(group, set()).discard(ws)


hub = Hub()


def chat_group(conversation_id: int) -> str:
    return f"chat:{conversation_id}"


def desk_group(astrologer_id: int) -> str:
    return f"desk:{astrologer_id}"
