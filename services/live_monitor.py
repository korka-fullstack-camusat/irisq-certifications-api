"""
État « en direct » des candidats pendant un examen.

Gardé en mémoire (l'API tourne avec un seul processus uvicorn) : les images de la
webcam ne sont jamais enregistrées en base, seule la dernière est conservée.
Après un redémarrage, l'état se reconstitue au prochain signal des candidats.
"""
import re
import time
from typing import Optional

ONLINE_SECONDS = 20      # sans signal depuis ce délai → « déconnecté »
WATCH_SECONDS = 15       # un surveillant regarde la salle s'il l'a consultée récemment
PRUNE_SECONDS = 6 * 3600
MAX_FRAME_CHARS = 90_000

_FRAME_RE = re.compile(r"data:image/jpeg;base64,[A-Za-z0-9+/]+={0,2}")

_states: dict[str, dict] = {}
_watched_rooms: dict[str, float] = {}


def valid_frame(frame: Optional[str]) -> Optional[str]:
    if not frame or len(frame) > MAX_FRAME_CHARS or not _FRAME_RE.fullmatch(frame):
        return None
    return frame


def record(response_id: str, room_id: str, state: dict, frame: Optional[str]) -> None:
    now = time.time()
    for rid in [r for r, s in _states.items() if now - s["seen"] > PRUNE_SECONDS]:
        _states.pop(rid, None)
    previous = _states.get(response_id, {})
    frame = valid_frame(frame)
    keep_old = state["phase"] == "exam" and previous.get("room_id") == room_id
    _states[response_id] = {
        **state,
        "room_id": room_id,
        "seen": now,
        "frame": frame or (previous.get("frame") if keep_old else None),
        "frame_at": now if frame else (previous.get("frame_at") if keep_old else None),
    }


def get(response_id: str, room_id: str) -> Optional[dict]:
    state = _states.get(response_id)
    if not state or state["room_id"] != room_id:
        return None
    now = time.time()
    return {
        **{k: v for k, v in state.items() if k not in ("seen", "room_id", "frame_at")},
        "online": now - state["seen"] <= ONLINE_SECONDS,
        "seen_ago": int(now - state["seen"]),
        "frame_ago": int(now - state["frame_at"]) if state["frame_at"] else None,
    }


def mark_watched(room_id: str) -> None:
    _watched_rooms[room_id] = time.time()


def is_watched(room_id: str) -> bool:
    return time.time() - _watched_rooms.get(room_id, 0) <= WATCH_SECONDS
