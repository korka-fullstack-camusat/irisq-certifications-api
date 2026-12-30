"""
État « en direct » d'une session d'examen.

Tout est gardé en mémoire (l'API tourne avec un seul processus uvicorn), rien n'est
enregistré en base. La vidéo passe directement du candidat au surveillant (WebRTC) :
le serveur ne fait que transmettre l'offre et la réponse de connexion. Si la liaison
directe est impossible (réseau trop fermé), le candidat envoie des images à la place.
"""
import re
import time
from typing import Optional

ONLINE_SECONDS = 20      # sans signal depuis ce délai → « déconnecté »
VIEWER_SECONDS = 15      # un surveillant est présent s'il a consulté la session récemment
PRUNE_SECONDS = 6 * 3600
MAX_FRAME_CHARS = 90_000

_FRAME_RE = re.compile(r"data:image/jpeg;base64,[A-Za-z0-9+/]+={0,2}")

_states: dict[str, dict] = {}                    # candidat → dernier état
_viewers: dict[tuple[str, str], dict] = {}       # (salle, surveillant) → présence
_offers: dict[str, dict[tuple[str, str], dict]] = {}   # candidat → offres à lui transmettre
_answers: dict[tuple[str, str], dict[str, dict]] = {}  # (salle, surveillant) → réponses


def _prune() -> None:
    now = time.time()
    for rid in [r for r, s in _states.items() if now - s["seen"] > PRUNE_SECONDS]:
        _states.pop(rid)
    for key in [k for k, v in _viewers.items() if now - v["seen"] > VIEWER_SECONDS]:
        _viewers.pop(key)
        _answers.pop(key, None)
    for rid in list(_offers):
        _offers[rid] = {k: o for k, o in _offers[rid].items() if k in _viewers}
        if not _offers[rid]:
            _offers.pop(rid)


# ─── Côté candidat ────────────────────────────────────────────────────────────

def record(response_id: str, room_id: str, state: dict, frame: Optional[str]) -> None:
    _prune()
    now = time.time()
    previous = _states.get(response_id, {})
    if frame and (len(frame) > MAX_FRAME_CHARS or not _FRAME_RE.fullmatch(frame)):
        frame = None
    keep_old = state["camera"] and previous.get("room_id") == room_id
    _states[response_id] = {
        **state,
        "room_id": room_id,
        "seen": now,
        "frame": frame or (previous.get("frame") if keep_old else None),
        "frame_at": now if frame else (previous.get("frame_at") if keep_old else None),
    }


def add_answer(response_id: str, room_id: str, viewer_id: str, conn_id: str, sdp: str) -> None:
    key = (room_id, viewer_id)
    if key in _viewers:
        _answers.setdefault(key, {})[response_id] = {
            "response_id": response_id, "conn_id": conn_id, "sdp": sdp,
        }


def take_offers(response_id: str, room_id: str) -> list[dict]:
    offers = _offers.pop(response_id, {})
    return [{"viewer_id": k[1], **o} for k, o in offers.items() if k[0] == room_id]


def viewer_needs(response_id: str, room_id: str) -> tuple[bool, bool]:
    """(quelqu'un regarde la session, quelqu'un a besoin d'images fixes de ce candidat)"""
    viewers = [v for k, v in _viewers.items() if k[0] == room_id]
    return bool(viewers), any(response_id not in v["connected"] for v in viewers)


# ─── Côté surveillant ─────────────────────────────────────────────────────────

def viewer_poll(room_id: str, viewer_id: str, connected: set[str], offers: list[dict]) -> list[dict]:
    """Note la présence du surveillant, dépose ses offres et lui rend les réponses reçues."""
    _prune()
    key = (room_id, viewer_id)
    _viewers[key] = {"seen": time.time(), "connected": connected}
    for o in offers:
        _offers.setdefault(o["response_id"], {})[key] = {"conn_id": o["conn_id"], "sdp": o["sdp"]}
    return list(_answers.pop(key, {}).values())


def get(response_id: str, room_id: str, with_frame: bool) -> Optional[dict]:
    state = _states.get(response_id)
    if not state or state["room_id"] != room_id:
        return None
    now = time.time()
    return {
        **{k: v for k, v in state.items() if k not in ("seen", "room_id", "frame", "frame_at")},
        "online": now - state["seen"] <= ONLINE_SECONDS,
        "frame": state["frame"] if with_frame else None,
        "frame_ago": int(now - state["frame_at"]) if state["frame_at"] else None,
    }
