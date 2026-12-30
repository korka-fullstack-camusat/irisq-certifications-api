"""Sessions d'examen surveillées : création, e-mails et accès au sujet."""
import secrets
from datetime import datetime, timezone
from typing import Optional

from bson import ObjectId
from fastapi import HTTPException

from database import get_database
from email_service import FRONTEND_URL, notify_exam_session

ACTIVE = ["planned", "open"]


def iso_utc(value) -> Optional[str]:
    """Les dates sont stockées en UTC sans fuseau : on le précise pour le navigateur."""
    return value.isoformat() + "Z" if isinstance(value, datetime) else value


def naive_utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def candidate_name(doc: dict) -> str:
    answers = doc.get("answers") or {}
    return doc.get("name") or f"{answers.get('Prénom', '')} {answers.get('Nom', '')}".strip() or "Candidat"


async def active_room_ids(exam_id: str, exclude: Optional[ObjectId] = None) -> set[str]:
    """Candidats déjà placés dans une session prévue ou ouverte pour cet examen."""
    query: dict = {"exam_id": exam_id, "status": {"$in": ACTIVE}}
    if exclude:
        query["_id"] = {"$ne": exclude}
    rooms = await get_database()["exam_rooms"].find(query, {"response_ids": 1}).to_list(500)
    return {rid for r in rooms for rid in r["response_ids"]}


async def load_surveillants(ids: list[str]) -> list[dict]:
    ids = list(dict.fromkeys(ids))
    oids = [ObjectId(i) for i in ids if ObjectId.is_valid(i)]
    docs = await get_database()["surveillants"].find({"_id": {"$in": oids}, "is_active": True}).to_list(100)
    if not ids or len(docs) != len(ids):
        raise HTTPException(status_code=400, detail="Un des surveillants est introuvable ou désactivé.")
    return docs


def room_surveillant(doc: dict) -> dict:
    """Entrée d'un surveillant dans la session, avec son lien personnel."""
    return {
        "id": str(doc["_id"]), "email": doc["email"], "name": doc.get("full_name") or doc["email"],
        "token": secrets.token_urlsafe(32),
    }


async def check_new_room(exam: dict, responses: list[dict]) -> None:
    """Refuse une session impossible, avant toute modification."""
    # Les candidats passent toujours le dernier examen créé pour leur certification.
    latest = await get_database()["exams"].find_one(
        {"certification": exam.get("certification")}, sort=[("created_at", -1)]
    )
    if latest["_id"] != exam["_id"]:
        raise HTTPException(
            status_code=409, detail="Un examen plus récent existe pour cette certification : lancez celui-là."
        )
    if not responses:
        raise HTTPException(status_code=400, detail="Choisissez au moins un candidat.")
    for r in responses:
        certs = {(r.get("answers") or {}).get(k) for k in ("Certification souhaitée", "Certification souhaitee")}
        if r.get("status") != "approved" or exam.get("certification") not in certs \
                or r.get("exam_status") in ("submitted", "graded"):
            raise HTTPException(status_code=400, detail=f"{candidate_name(r)} ne peut pas passer cet examen.")


async def create_room(exam: dict, responses: list[dict], surveillants: list[dict], scheduled_at: datetime, created_by: str) -> dict:
    ids = [str(r["_id"]) for r in responses]
    room = {
        "exam_id": str(exam["_id"]),
        "exam_title": exam.get("title"),
        "certification": exam.get("certification"),
        "scheduled_at": naive_utc(scheduled_at),
        "surveillants": [room_surveillant(s) for s in surveillants],
        "response_ids": ids,
        "candidate_links": [{"response_id": i, "token": secrets.token_urlsafe(32)} for i in ids],
        "status": "planned",
        "created_by": created_by,
        "created_at": datetime.utcnow(),
    }
    room["_id"] = (await get_database()["exam_rooms"].insert_one(room)).inserted_id
    return room


def send_surveillant_emails(room: dict, surveillants: list[dict]) -> None:
    for s in surveillants:
        notify_exam_session(
            s["email"], s["name"], "Surveillant", room, f"{FRONTEND_URL}/surveillance/{s['token']}",
            candidate_count=len(room["response_ids"]),
        )


def send_candidate_emails(room: dict, responses: list[dict]) -> None:
    tokens = {c["response_id"]: c["token"] for c in room["candidate_links"]}
    for r in responses:
        if r.get("email") and r.get("exam_status") not in ("submitted", "graded"):
            notify_exam_session(
                r["email"], candidate_name(r), "Candidat", room,
                f"{FRONTEND_URL}/epreuve/{tokens[str(r['_id'])]}", public_id=r.get("public_id"),
            )


# ─── Accès du candidat ────────────────────────────────────────────────────────

async def find_candidate_room(response_ids: list[str], exam_id: str) -> Optional[dict]:
    """Session du candidat pour cet examen : ouverte d'abord, puis prévue, puis fermée."""
    rooms = await get_database()["exam_rooms"].find(
        {"exam_id": exam_id, "response_ids": {"$in": response_ids}},
        {"status": 1, "scheduled_at": 1},
    ).sort("created_at", -1).to_list(50)
    order = {"open": 0, "planned": 1, "closed": 2}
    return min(rooms, key=lambda r: order.get(r.get("status"), 3), default=None)


def room_info(room: Optional[dict]) -> Optional[dict]:
    if not room:
        return None
    return {"status": room["status"], "scheduled_at": iso_utc(room.get("scheduled_at"))}


def apply_room(exam: dict, room: Optional[dict]) -> dict:
    """Ajoute la session à l'examen et masque le sujet tant qu'elle n'est pas ouverte."""
    exam = {**exam, "room": room_info(room)}
    if room and room["status"] != "open":
        exam.update(document_url=None, exam_content_html="", parsed_questions=[])
    return exam
