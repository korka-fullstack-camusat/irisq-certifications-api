"""Surveillants et sessions d'examen.

Les surveillants n'ont pas de compte de connexion : pour chaque examen, ils reçoivent
par e-mail un lien personnel qui ouvre directement la session (routes /surveillance).
"""
from datetime import datetime, timedelta
from typing import List, Optional

from bson import ObjectId
from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, EmailStr, Field

from database import get_database
from dependencies.auth import require_role
from email_service import notify_surveillant_account
from models.user import UserOut
from services import live_monitor
from services.exam_rooms import (
    ACTIVE, active_room_ids, candidate_name, iso_utc, load_surveillants, naive_utc,
    room_surveillant, send_candidate_emails, send_surveillant_emails,
)
from utils.audit import log_action

router = APIRouter()

EVALUATEUR_ONLY = require_role(["EVALUATEUR"])
LINK_HOURS_AFTER_CLOSE = 6


def _oid(value: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise HTTPException(status_code=400, detail="ID invalide")
    return ObjectId(value)


# ─── Surveillants ─────────────────────────────────────────────────────────────

class SurveillantCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)


def _serialize_surveillant(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "email": doc["email"],
        "full_name": doc.get("full_name"),
        "is_active": doc.get("is_active", True),
    }


async def _get_surveillant(surveillant_id: str) -> dict:
    doc = await get_database()["surveillants"].find_one({"_id": _oid(surveillant_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Surveillant introuvable")
    return doc


@router.get("/surveillants")
async def list_surveillants(current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    docs = await get_database()["surveillants"].find({}).sort("created_at", -1).to_list(500)
    return [_serialize_surveillant(d) for d in docs]


@router.post("/surveillants", status_code=status.HTTP_201_CREATED)
async def create_surveillant(payload: SurveillantCreate, current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    db = get_database()
    email = payload.email.lower().strip()
    if await db["surveillants"].find_one({"email": email}):
        raise HTTPException(status_code=400, detail="Un surveillant a déjà cet email")
    doc = {
        "email": email,
        "full_name": payload.full_name.strip() or email,
        "is_active": True,
        "created_by": current_user.email,
        "created_at": datetime.utcnow(),
    }
    doc["_id"] = (await db["surveillants"].insert_one(doc)).inserted_id
    email_sent = await run_in_threadpool(notify_surveillant_account, email, doc["full_name"])
    return {**_serialize_surveillant(doc), "email_sent": email_sent}


@router.patch("/surveillants/{surveillant_id}/toggle")
async def toggle_surveillant(surveillant_id: str, current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    """Désactiver un surveillant coupe aussi ses liens."""
    doc = await _get_surveillant(surveillant_id)
    is_active = not doc.get("is_active", True)
    await get_database()["surveillants"].update_one({"_id": doc["_id"]}, {"$set": {"is_active": is_active}})
    return {"id": surveillant_id, "is_active": is_active}


@router.delete("/surveillants/{surveillant_id}")
async def delete_surveillant(surveillant_id: str, current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    db = get_database()
    doc = await _get_surveillant(surveillant_id)
    if doc.get("is_active", True):
        raise HTTPException(status_code=400, detail="Désactivez le compte avant de le supprimer")
    if await db["exam_rooms"].find_one({"surveillants.id": surveillant_id, "status": {"$in": ACTIVE}}):
        raise HTTPException(
            status_code=409,
            detail="Ce surveillant est encore prévu pour un examen. Retirez-le de la session d'abord.",
        )
    await db["surveillants"].delete_one({"_id": doc["_id"]})
    return {"id": surveillant_id, "deleted": True}


# ─── Opérations communes sur une session ──────────────────────────────────────

class OfferIn(BaseModel):
    response_id: str = Field(max_length=40)
    conn_id: str = Field(max_length=64)
    sdp: str = Field(max_length=40_000)


class ViewerIn(BaseModel):
    viewer_id: str = Field(min_length=8, max_length=64)
    connected: List[str] = Field(default_factory=list, max_length=500)
    offers: List[OfferIn] = Field(default_factory=list, max_length=500)


def _serialize_room(room: dict) -> dict:
    """Ne contient jamais les liens personnels."""
    return {
        "id": str(room["_id"]),
        "exam_id": room["exam_id"],
        "exam_title": room.get("exam_title"),
        "certification": room.get("certification"),
        "surveillants": [{"id": s["id"], "name": s["name"]} for s in room["surveillants"]],
        "scheduled_at": iso_utc(room.get("scheduled_at")),
        "status": room["status"],
        "candidate_count": len(room["response_ids"]),
    }


async def _get_room(room_id: str) -> dict:
    room = await get_database()["exam_rooms"].find_one({"_id": _oid(room_id)})
    if not room:
        raise HTTPException(status_code=404, detail="Session introuvable")
    return room


async def _room_responses(room: dict) -> list[dict]:
    return await get_database()["responses"].find(
        {"_id": {"$in": [ObjectId(i) for i in room["response_ids"]]}},
        {"name": 1, "answers.Prénom": 1, "answers.Nom": 1, "email": 1, "public_id": 1, "exam_status": 1},
    ).to_list(500)


async def _set_status(room: dict, new_status: str, actor: dict) -> dict:
    db = get_database()
    if new_status == "open":
        # Réouverture : ses candidats ont pu être placés ailleurs entre-temps.
        if set(room["response_ids"]) & await active_room_ids(room["exam_id"], exclude=room["_id"]):
            raise HTTPException(status_code=409, detail="Un des candidats est maintenant dans une autre session.")
        updates = {"status": "open", "opened_at": datetime.utcnow(), "closed_at": None}
        query = {"_id": room["_id"], "status": {"$ne": "open"}}
    else:
        updates = {"status": "closed", "closed_at": datetime.utcnow()}
        query = {"_id": room["_id"], "status": "open"}
    result = await db["exam_rooms"].update_one(query, {"$set": updates})
    if result.modified_count:
        await log_action(
            action="exam_room_opened" if new_status == "open" else "exam_room_closed",
            resource_type="exam_room",
            resource_id=str(room["_id"]),
            resource_label=room.get("exam_title"),
            details={"certification": room.get("certification")},
            **actor,
        )
    return _serialize_room(await _get_room(str(room["_id"])))


async def _live(room: dict, payload: ViewerIn) -> dict:
    room_id = str(room["_id"])
    ids = set(room["response_ids"])
    connected = ids & set(payload.connected)
    offers = [o.model_dump() for o in payload.offers if o.response_id in ids]
    answers = live_monitor.viewer_poll(room_id, payload.viewer_id, connected, offers)
    candidates = []
    for d in await _room_responses(room):
        rid = str(d["_id"])
        submitted = d.get("exam_status") in ("submitted", "graded")
        candidates.append({
            "id": rid,
            "name": candidate_name(d),
            "public_id": d.get("public_id"),
            "submitted": submitted,
            "live": None if submitted else live_monitor.get(rid, room_id, with_frame=rid not in connected),
        })
    candidates.sort(key=lambda c: c["name"].lower())
    return {"room": _serialize_room(room), "candidates": candidates, "answers": answers}


# ─── Sessions côté évaluateur ─────────────────────────────────────────────────

class RoomUpdate(BaseModel):
    surveillant_ids: List[str] = Field(min_length=1, max_length=20)
    scheduled_at: datetime


def _actor(user: UserOut) -> dict:
    return {"user_email": user.email, "user_role": user.role, "user_name": user.full_name}


@router.get("/exam-rooms")
async def list_rooms(current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    rooms = await get_database()["exam_rooms"].find({}).sort("scheduled_at", -1).to_list(500)
    return [_serialize_room(r) for r in rooms]


@router.patch("/exam-rooms/{room_id}")
async def update_room(room_id: str, payload: RoomUpdate, background_tasks: BackgroundTasks, current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    """Changer les surveillants ou la date. Les nouveaux surveillants sont prévenus ; une nouvelle date prévient tout le monde."""
    room = await _get_room(room_id)
    if room["status"] == "closed":
        raise HTTPException(status_code=409, detail="Cette session est terminée.")
    current = {s["id"]: s for s in room["surveillants"]}
    added = [i for i in dict.fromkeys(payload.surveillant_ids) if i not in current]
    new = [room_surveillant(d) for d in await load_surveillants(added)] if added else []
    surveillants = [current[i] for i in dict.fromkeys(payload.surveillant_ids) if i in current] + new
    scheduled_at = naive_utc(payload.scheduled_at)
    moved = scheduled_at != room["scheduled_at"]
    await get_database()["exam_rooms"].update_one(
        {"_id": room["_id"]}, {"$set": {"surveillants": surveillants, "scheduled_at": scheduled_at}}
    )
    room.update(surveillants=surveillants, scheduled_at=scheduled_at)
    background_tasks.add_task(send_surveillant_emails, room, surveillants if moved else new)
    if moved:
        background_tasks.add_task(send_candidate_emails, room, await _room_responses(room))
    return _serialize_room(room)


@router.post("/exam-rooms/{room_id}/notify")
async def resend_emails(room_id: str, background_tasks: BackgroundTasks, current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    room = await _get_room(room_id)
    if room["status"] == "closed":
        raise HTTPException(status_code=409, detail="Cette session est terminée.")
    background_tasks.add_task(send_surveillant_emails, room, room["surveillants"])
    background_tasks.add_task(send_candidate_emails, room, await _room_responses(room))
    return {"ok": True}


@router.delete("/exam-rooms/{room_id}")
async def delete_room(room_id: str, current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    """Annule la session. Ses candidats qui n'ont pas composé ne sont plus convoqués."""
    db = get_database()
    room = await _get_room(room_id)
    result = await db["exam_rooms"].delete_one({"_id": room["_id"], "status": {"$ne": "open"}})
    if result.deleted_count == 0:
        raise HTTPException(status_code=409, detail="Fermez la session avant de la supprimer.")
    elsewhere = await active_room_ids(room["exam_id"])
    await db["responses"].update_many(
        {
            "_id": {"$in": [ObjectId(i) for i in room["response_ids"] if i not in elsewhere]},
            "exam_status": {"$nin": ["submitted", "graded"]},
        },
        {"$set": {"exam_convoked": False}},
    )
    return {"id": room_id, "deleted": True}


@router.post("/exam-rooms/{room_id}/open")
async def open_room(room_id: str, current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    return await _set_status(await _get_room(room_id), "open", _actor(current_user))


@router.post("/exam-rooms/{room_id}/close")
async def close_room(room_id: str, current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    """Plus personne ne peut commencer ; ceux qui composent terminent normalement."""
    return await _set_status(await _get_room(room_id), "closed", _actor(current_user))


@router.post("/exam-rooms/{room_id}/live")
async def room_live(room_id: str, payload: ViewerIn = Body(...), current_user: UserOut = Depends(EVALUATEUR_ONLY)):
    return await _live(await _get_room(room_id), payload)


# ─── Session côté surveillant (lien personnel, sans connexion) ────────────────

async def _link_room(token: str) -> dict:
    """Session du lien. `me` = le surveillant à qui ce lien appartient."""
    db = get_database()
    room = await db["exam_rooms"].find_one({"surveillants.token": token})
    me = next((s for s in room["surveillants"] if s["token"] == token), None) if room else None
    if not me or not await db["surveillants"].find_one({"_id": ObjectId(me["id"]), "is_active": True}):
        raise HTTPException(status_code=404, detail="Ce lien n'est plus valable. Contactez l'évaluateur.")
    if room["status"] == "closed" and datetime.utcnow() - room["closed_at"] > timedelta(hours=LINK_HOURS_AFTER_CLOSE):
        raise HTTPException(status_code=410, detail="Cette session d'examen est terminée.")
    return {**room, "me": me}


def _link_actor(room: dict) -> dict:
    return {"user_email": room["me"]["email"], "user_role": "SURVEILLANT", "user_name": room["me"]["name"]}


@router.post("/surveillance/{token}/live")
async def link_live(token: str, payload: ViewerIn = Body(...)):
    room = await _link_room(token)
    return {**await _live(room, payload), "me": room["me"]["name"]}


@router.post("/surveillance/{token}/open")
async def link_open(token: str):
    room = await _link_room(token)
    return await _set_status(room, "open", _link_actor(room))


@router.post("/surveillance/{token}/close")
async def link_close(token: str):
    room = await _link_room(token)
    return await _set_status(room, "closed", _link_actor(room))
