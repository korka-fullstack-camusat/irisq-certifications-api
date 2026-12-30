"""Surveillants : comptes, salles d'examen et suivi en direct."""
from datetime import datetime, timezone
from typing import List, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, EmailStr, Field

from database import get_database
from dependencies.auth import _invalidate_user_cache, require_role
from email_service import notify_surveillant_account, notify_surveillant_assignment
from models.user import UserInDB, UserOut
from services import live_monitor
from services.exam_rooms import iso_utc
from utils.audit import log_action
from utils.security import get_password_hash

router = APIRouter()

EVALUATEUR_ONLY = require_role(["EVALUATEUR"])
ROOM_ROLES = require_role(["EVALUATEUR", "SURVEILLANT"])


def _oid(value: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise HTTPException(status_code=400, detail="ID invalide")
    return ObjectId(value)


# ─── Comptes surveillants ─────────────────────────────────────────────────────

class SurveillantCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=72)
    full_name: Optional[str] = None


def _serialize_user(user: dict) -> dict:
    return {
        "id": str(user["_id"]),
        "email": user["email"],
        "full_name": user.get("full_name"),
        "role": user["role"],
        "is_active": user.get("is_active", True),
        "created_at": iso_utc(user.get("created_at")),
    }


async def _get_surveillant(user_id: str) -> dict:
    user = await get_database()["users"].find_one({"_id": _oid(user_id), "role": "SURVEILLANT"})
    if not user:
        raise HTTPException(status_code=404, detail="Surveillant introuvable")
    return user


@router.get("/surveillants")
async def list_surveillants(current_user: UserOut = Depends(ROOM_ROLES)):
    users = await get_database()["users"].find({"role": "SURVEILLANT"}).sort("created_at", -1).to_list(500)
    return [_serialize_user(u) for u in users]


@router.post("/surveillants", status_code=status.HTTP_201_CREATED)
async def create_surveillant(payload: SurveillantCreate, current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    db = get_database()
    email = payload.email.lower().strip()
    if await db["users"].find_one({"email": email}):
        raise HTTPException(status_code=400, detail="Cet email est déjà utilisé")

    full_name = (payload.full_name or "").strip() or None
    new_user = UserInDB(
        email=email,
        hashed_password=get_password_hash(payload.password),
        role="SURVEILLANT",
        full_name=full_name,
        created_at=datetime.utcnow(),
        is_active=True,
    )
    doc = new_user.model_dump()
    result = await db["users"].insert_one(doc)
    email_sent = await run_in_threadpool(
        notify_surveillant_account, email, full_name or email, payload.password
    )
    return {**_serialize_user({**doc, "_id": result.inserted_id}), "email_sent": email_sent}


@router.patch("/surveillants/{user_id}/toggle")
async def toggle_surveillant(user_id: str, current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    user = await _get_surveillant(user_id)
    new_status = not user.get("is_active", True)
    await get_database()["users"].update_one({"_id": user["_id"]}, {"$set": {"is_active": new_status}})
    _invalidate_user_cache(user["email"])
    return {"id": user_id, "is_active": new_status}


@router.delete("/surveillants/{user_id}")
async def delete_surveillant(user_id: str, current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    db = get_database()
    user = await _get_surveillant(user_id)
    if user.get("is_active", True):
        raise HTTPException(status_code=400, detail="Désactivez le compte avant de le supprimer")
    if await db["exam_rooms"].find_one(
        {"surveillant_email": user["email"], "status": {"$in": ["planned", "open"]}}
    ):
        raise HTTPException(
            status_code=409,
            detail="Ce surveillant a encore une salle d'examen. Confiez-la à une autre personne d'abord.",
        )
    await db["users"].delete_one({"_id": user["_id"]})
    _invalidate_user_cache(user["email"])
    return {"id": user_id, "deleted": True}


# ─── Salles d'examen ──────────────────────────────────────────────────────────

class RoomCreate(BaseModel):
    exam_id: str
    surveillant_email: str
    scheduled_at: datetime
    response_ids: List[str] = Field(min_length=1, max_length=500)


class RoomUpdate(BaseModel):
    surveillant_email: Optional[str] = None
    scheduled_at: Optional[datetime] = None


def _naive_utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def _candidate_name(doc: dict) -> str:
    answers = doc.get("answers") or {}
    return doc.get("name") or f"{answers.get('Prénom', '')} {answers.get('Nom', '')}".strip() or "Candidat"


def _serialize_room(room: dict, names: dict) -> dict:
    email = room["surveillant_email"]
    return {
        "id": str(room["_id"]),
        "exam_id": room["exam_id"],
        "exam_title": room.get("exam_title"),
        "certification": room.get("certification"),
        "surveillant_email": email,
        "surveillant_name": names.get(email) or email,
        "scheduled_at": iso_utc(room.get("scheduled_at")),
        "status": room["status"],
        "candidate_count": len(room["response_ids"]),
        "opened_at": iso_utc(room.get("opened_at")),
        "closed_at": iso_utc(room.get("closed_at")),
    }


async def _names() -> dict:
    users = await get_database()["users"].find({"role": "SURVEILLANT"}).to_list(500)
    return {u["email"]: u.get("full_name") for u in users}


async def _get_room(room_id: str) -> dict:
    room = await get_database()["exam_rooms"].find_one({"_id": _oid(room_id)})
    if not room:
        raise HTTPException(status_code=404, detail="Salle introuvable")
    return room


async def _active_surveillant(email: str) -> dict:
    user = await get_database()["users"].find_one({"email": email.lower().strip(), "role": "SURVEILLANT"})
    if not user:
        raise HTTPException(status_code=404, detail="Surveillant introuvable")
    if not user.get("is_active", True):
        raise HTTPException(status_code=400, detail="Ce surveillant est désactivé")
    return user


async def _taken_ids(exam_id: str, exclude: Optional[ObjectId] = None) -> set:
    """Candidats déjà placés dans une salle prévue ou ouverte pour cet examen."""
    query: dict = {"exam_id": exam_id, "status": {"$in": ["planned", "open"]}}
    if exclude:
        query["_id"] = {"$ne": exclude}
    rooms = await get_database()["exam_rooms"].find(query).to_list(500)
    return {rid for r in rooms for rid in r["response_ids"]}


async def _send_assignment(room: dict, surveillant: dict) -> bool:
    return await run_in_threadpool(
        notify_surveillant_assignment,
        surveillant["email"],
        surveillant.get("full_name") or surveillant["email"],
        room.get("exam_title") or "",
        room.get("certification") or "",
        room["scheduled_at"],
        len(room["response_ids"]),
    )


async def _log_room(action: str, room: dict, user: UserOut) -> None:
    await log_action(
        action=action,
        resource_type="exam_room",
        resource_id=str(room["_id"]),
        user_email=user.email,
        user_role=user.role,
        user_name=user.full_name,
        resource_label=room.get("exam_title"),
        details={"certification": room.get("certification"), "surveillant": room["surveillant_email"]},
    )


def _eligible_query(certification: str) -> dict:
    return {
        "status": "approved",
        "exam_status": {"$nin": ["submitted", "graded"]},
        "$or": [
            {"answers.Certification souhaitée": certification},
            {"answers.Certification souhaitee": certification},
        ],
    }


@router.get("/exam-rooms/candidates")
async def room_candidates(exam_id: str, current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    """Candidats validés, qui n'ont pas encore composé et ne sont dans aucune salle."""
    db = get_database()
    exam = await db["exams"].find_one({"_id": _oid(exam_id)})
    if not exam:
        raise HTTPException(status_code=404, detail="Examen introuvable")
    taken = await _taken_ids(exam_id)
    docs = await db["responses"].find(_eligible_query(exam.get("certification"))).to_list(1000)
    return [
        {
            "id": str(d["_id"]),
            "name": _candidate_name(d),
            "public_id": d.get("public_id"),
            "exam_mode": d.get("exam_mode"),
            "convoked": bool(d.get("exam_convoked")),
        }
        for d in docs
        if str(d["_id"]) not in taken
    ]


@router.get("/exam-rooms")
async def list_rooms(current_user: UserOut = Depends(ROOM_ROLES)):
    rooms = await get_database()["exam_rooms"].find({}).sort("scheduled_at", -1).to_list(500)
    names = await _names()
    return [_serialize_room(r, names) for r in rooms]


@router.post("/exam-rooms", status_code=status.HTTP_201_CREATED)
async def create_room(payload: RoomCreate, current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    db = get_database()
    exam = await db["exams"].find_one({"_id": _oid(payload.exam_id)})
    if not exam:
        raise HTTPException(status_code=404, detail="Examen introuvable")
    # Les candidats passent toujours le dernier examen créé pour leur certification.
    latest = await db["exams"].find_one(
        {"certification": exam.get("certification")}, sort=[("created_at", -1)]
    )
    if latest["_id"] != exam["_id"]:
        raise HTTPException(
            status_code=409,
            detail="Un examen plus récent existe pour cette certification : choisissez celui-là.",
        )
    surveillant = await _active_surveillant(payload.surveillant_email)

    ids = list(dict.fromkeys(payload.response_ids))
    if set(ids) & await _taken_ids(payload.exam_id):
        raise HTTPException(status_code=409, detail="Un des candidats est déjà dans une autre salle.")
    eligible = await db["responses"].count_documents(
        {**_eligible_query(exam.get("certification")), "_id": {"$in": [_oid(i) for i in ids]}}
    )
    if eligible != len(ids):
        raise HTTPException(status_code=400, detail="Un des candidats ne peut pas passer cet examen.")

    room = {
        "exam_id": payload.exam_id,
        "exam_title": exam.get("title"),
        "certification": exam.get("certification"),
        "surveillant_email": surveillant["email"],
        "scheduled_at": _naive_utc(payload.scheduled_at),
        "response_ids": ids,
        "status": "planned",
        "created_by": current_user.email,
        "created_at": datetime.utcnow(),
    }
    room["_id"] = (await db["exam_rooms"].insert_one(room)).inserted_id
    email_sent = await _send_assignment(room, surveillant)
    return {**_serialize_room(room, await _names()), "email_sent": email_sent}


@router.patch("/exam-rooms/{room_id}")
async def update_room(room_id: str, payload: RoomUpdate, current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    """Changer le surveillant ou la date. Le surveillant concerné reçoit un e-mail."""
    room = await _get_room(room_id)
    if room["status"] == "closed":
        raise HTTPException(status_code=409, detail="Cette salle est terminée.")
    updates = {}
    if payload.surveillant_email:
        updates["surveillant_email"] = (await _active_surveillant(payload.surveillant_email))["email"]
    if payload.scheduled_at:
        updates["scheduled_at"] = _naive_utc(payload.scheduled_at)
    changed = {k: v for k, v in updates.items() if v != room.get(k)}
    email_sent = None
    if changed:
        await get_database()["exam_rooms"].update_one({"_id": room["_id"]}, {"$set": changed})
        room.update(changed)
        email_sent = await _send_assignment(room, await _active_surveillant(room["surveillant_email"]))
    return {**_serialize_room(room, await _names()), "email_sent": email_sent}


@router.delete("/exam-rooms/{room_id}")
async def delete_room(room_id: str, current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    result = await get_database()["exam_rooms"].delete_one({"_id": _oid(room_id), "status": {"$ne": "open"}})
    if result.deleted_count == 0:
        await _get_room(room_id)
        raise HTTPException(status_code=409, detail="Fermez la salle avant de la supprimer.")
    return {"id": room_id, "deleted": True}


def _check_can_manage(room: dict, user: UserOut) -> None:
    if user.role == "SURVEILLANT" and room["surveillant_email"] != user.email:
        raise HTTPException(status_code=403, detail="Cette salle est confiée à un autre surveillant.")


@router.post("/exam-rooms/{room_id}/open")
async def open_room(room_id: str, current_user: UserOut = Depends(ROOM_ROLES)):
    db = get_database()
    room = await _get_room(room_id)
    _check_can_manage(room, current_user)
    # Réouverture : ses candidats ont pu être placés ailleurs entre-temps.
    if set(room["response_ids"]) & await _taken_ids(room["exam_id"], exclude=room["_id"]):
        raise HTTPException(status_code=409, detail="Un des candidats est maintenant dans une autre salle.")
    updates = {"status": "open", "opened_at": datetime.utcnow(), "opened_by": current_user.email, "closed_at": None}
    result = await db["exam_rooms"].update_one({"_id": room["_id"], "status": {"$ne": "open"}}, {"$set": updates})
    if result.modified_count:
        room.update(updates)
        await _log_room("exam_room_opened", room, current_user)
    else:
        room = await _get_room(room_id)
    return _serialize_room(room, await _names())


@router.post("/exam-rooms/{room_id}/close")
async def close_room(room_id: str, current_user: UserOut = Depends(ROOM_ROLES)):
    """Plus personne ne peut commencer ; ceux qui composent terminent normalement."""
    room = await _get_room(room_id)
    _check_can_manage(room, current_user)
    updates = {"status": "closed", "closed_at": datetime.utcnow(), "closed_by": current_user.email}
    result = await get_database()["exam_rooms"].update_one(
        {"_id": room["_id"], "status": "open"}, {"$set": updates}
    )
    if result.modified_count == 0:
        raise HTTPException(status_code=409, detail="Cette salle n'est pas ouverte.")
    room.update(updates)
    await _log_room("exam_room_closed", room, current_user)
    return _serialize_room(room, await _names())


@router.get("/exam-rooms/{room_id}/live")
async def room_live(room_id: str, current_user: UserOut = Depends(ROOM_ROLES)):
    room = await _get_room(room_id)
    live_monitor.mark_watched(room_id)
    docs = await get_database()["responses"].find(
        {"_id": {"$in": [ObjectId(i) for i in room["response_ids"]]}},
        {"name": 1, "answers.Prénom": 1, "answers.Nom": 1, "public_id": 1, "exam_status": 1, "exam_convoked": 1},
    ).to_list(500)
    candidates = []
    for d in docs:
        rid = str(d["_id"])
        submitted = d.get("exam_status") in ("submitted", "graded")
        candidates.append({
            "id": rid,
            "name": _candidate_name(d),
            "public_id": d.get("public_id"),
            "convoked": bool(d.get("exam_convoked")),
            "submitted": submitted,
            "live": None if submitted else live_monitor.get(rid, room_id),
        })
    candidates.sort(key=lambda c: c["name"].lower())
    return {"room": _serialize_room(room, await _names()), "candidates": candidates}
