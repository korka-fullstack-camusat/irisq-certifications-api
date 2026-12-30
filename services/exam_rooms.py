"""Règles d'accès à l'examen selon la salle du candidat."""
from datetime import datetime
from typing import Optional

from database import get_database


def iso_utc(value) -> Optional[str]:
    """Les dates sont stockées en UTC sans fuseau : on le précise pour le navigateur."""
    return value.isoformat() + "Z" if isinstance(value, datetime) else value


async def find_candidate_room(response_ids: list[str], exam_id: str) -> Optional[dict]:
    """Salle du candidat pour cet examen. Une salle ouverte prime, puis prévue, puis fermée."""
    rooms = await get_database()["exam_rooms"].find(
        {"exam_id": exam_id, "response_ids": {"$in": response_ids}}
    ).sort("created_at", -1).to_list(50)
    order = {"open": 0, "planned": 1, "closed": 2}
    return min(rooms, key=lambda r: order.get(r.get("status"), 3), default=None)


def room_info(room: Optional[dict]) -> Optional[dict]:
    if not room:
        return None
    return {"status": room["status"], "scheduled_at": iso_utc(room.get("scheduled_at"))}


def apply_room(exam: dict, room: Optional[dict]) -> dict:
    """Ajoute la salle à l'examen et masque le sujet tant qu'elle n'est pas ouverte."""
    exam = {**exam, "room": room_info(room)}
    if room and room["status"] != "open":
        exam.update(document_url=None, exam_content_html="", parsed_questions=[])
    return exam
