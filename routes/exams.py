from fastapi import APIRouter, HTTPException, Body, Depends, BackgroundTasks
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from typing import List, Optional
from pydantic import BaseModel
from database import get_database, get_fs
from models.exam import ExamCreate
from models.user import UserOut
from dependencies.auth import require_role
from bson import ObjectId
from datetime import datetime
from email_service import notify_candidate_exam_link, FRONTEND_URL
import os
import secrets
import urllib.parse
import traceback
from services.exam_rooms import (
    active_room_ids, check_new_room, create_room, load_surveillants, send_candidate_emails, send_surveillant_emails,
)
from services.parser_service import parse_exam_document, document_to_html

router = APIRouter()

def serialize_doc(doc):
    """Recursively convert ObjectId and datetime for JSON serialization."""
    if isinstance(doc, dict):
        result = {}
        for key, value in doc.items():
            if isinstance(value, ObjectId):
                result[key] = str(value)
            elif isinstance(value, datetime):
                result[key] = value.isoformat()
            elif isinstance(value, list):
                result[key] = [serialize_doc(item) for item in value]
            elif isinstance(value, dict):
                result[key] = serialize_doc(value)
            else:
                result[key] = value
        return result
    elif isinstance(doc, ObjectId):
        return str(doc)
    elif isinstance(doc, datetime):
        return doc.isoformat()
    return doc

@router.post("/exams", response_description="Create a new exam", status_code=201)
async def create_exam(exam: ExamCreate = Body(...), current_user: UserOut = Depends(require_role(["RH", "EVALUATEUR"]))):
    db = get_database()
    
    try:
        exam_dict = exam.model_dump()
        exam_dict["created_at"] = datetime.utcnow()
        exam_dict["created_by"] = current_user.email
        
        # ── Parse the uploaded document into interactive questions + HTML content ──
        doc_url = exam_dict.get("document_url", "")
        exam_dict["parsed_questions"] = []
        exam_dict["exam_content_html"] = ""

        if doc_url and "/api/files/" in doc_url:
            try:
                # Extract the File ID from the GridFS URL
                file_id_str = doc_url.split("/api/files/")[-1]
                if ObjectId.is_valid(file_id_str):
                    fs = get_fs()
                    grid_out = await fs.open_download_stream(ObjectId(file_id_str))
                    content = await grid_out.read()

                    # Determine original extension
                    ext = ".pdf"
                    if grid_out.metadata and "original_name" in grid_out.metadata:
                        ext = os.path.splitext(grid_out.metadata["original_name"])[1].lower()

                    import tempfile
                    with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as temp_file:
                        temp_file.write(content)
                        temp_path = temp_file.name

                    try:
                        # 1. Extraction des questions (mode interactif Q&A)
                        questions = parse_exam_document(temp_path)
                        exam_dict["parsed_questions"] = questions

                        # 2. Conversion universelle → HTML fidèle (affiché au candidat)
                        #    Supporte DOCX (avec images), PDF, TXT et tout nouveau format
                        exam_dict["exam_content_html"] = document_to_html(temp_path)

                    except Exception as parse_e:
                        print(f"Failed to parse/convert document: {parse_e}")
                    finally:
                        if os.path.exists(temp_path):
                            os.remove(temp_path)

            except Exception as e:
                print(f"Failed to retrieve and parse exam document from GridFS: {e}")
                
        new_exam = await db["exams"].insert_one(exam_dict)
        created_exam = await db["exams"].find_one({"_id": new_exam.inserted_id})
        return JSONResponse(status_code=201, content=serialize_doc(created_exam))
    except Exception as e:
        print(f"Error creating exam: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=f"Failed to create exam: {str(e)}")

_CERTIFICATIONS = [
    "Junior Implementor ISO/IEC17025:2017",
    "Implementor ISO/IEC17025:2017",
    "Lead Implementor ISO/IEC17025:2017",
    "Junior Implementor ISO 9001:2015",
    "Implementor ISO 9001:2015",
    "Lead Implementor ISO 9001:2015",
    "Junior Implementor ISO 14001:2015",
    "Implementor ISO 14001:2015",
    "Lead Implementor ISO 14001:2015",
    "Junior Implementor ISO 45001:2018",
    "Implementor ISO 45001:2018",
    "Lead Implementor ISO 45001:2018",
]

@router.get("/certifications", response_description="List all supported certifications")
async def list_certifications():
    return {"certifications": _CERTIFICATIONS}

@router.get("/exams", response_description="List all exams")
async def list_exams(certification: Optional[str] = None, session_id: Optional[str] = None):
    db = get_database()
    query: dict = {}
    if certification:
        query["certification"] = certification
    if session_id:
        query["session_id"] = session_id

    exams = await db["exams"].find(query).sort("created_at", -1).to_list(1000)
    return [serialize_doc(e) for e in exams]

@router.post("/exams/{id}/reparse", response_description="Re-parse exam document to regenerate exam_content_html and parsed_questions")
async def reparse_exam(id: str, current_user: UserOut = Depends(require_role(["RH", "EVALUATEUR"]))):
    """Re-télécharge le document GridFS de l'examen et régénère exam_content_html / parsed_questions.
    Utile pour les examens créés avant l'ajout du parseur ou dont la conversion avait échoué.
    """
    db = get_database()
    if not ObjectId.is_valid(id):
        raise HTTPException(status_code=400, detail="Invalid exam ID format")

    exam = await db["exams"].find_one({"_id": ObjectId(id)})
    if not exam:
        raise HTTPException(status_code=404, detail=f"Exam {id} not found")

    doc_url = exam.get("document_url", "")
    if not doc_url or "/api/files/" not in doc_url:
        raise HTTPException(status_code=400, detail="Cet examen n'a pas de document GridFS associé.")

    try:
        # Extraire le file_id de l'URL (peut contenir un query string ?n=...)
        raw_path = doc_url.split("/api/files/")[-1].split("?")[0].strip()
        if not ObjectId.is_valid(raw_path):
            raise HTTPException(status_code=400, detail=f"ID de fichier invalide dans l'URL : {raw_path}")

        fs = get_fs()
        grid_out = await fs.open_download_stream(ObjectId(raw_path))
        content = await grid_out.read()

        ext = ".pdf"
        if grid_out.metadata and "original_name" in grid_out.metadata:
            ext = os.path.splitext(grid_out.metadata["original_name"])[1].lower()

        import tempfile
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
            tmp.write(content)
            temp_path = tmp.name

        try:
            new_html = document_to_html(temp_path)
            new_questions = parse_exam_document(temp_path)
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

        await db["exams"].update_one(
            {"_id": ObjectId(id)},
            {"$set": {"exam_content_html": new_html, "parsed_questions": new_questions}},
        )
        updated = await db["exams"].find_one({"_id": ObjectId(id)})
        return {
            "message": "Document re-parsé avec succès",
            "exam_content_html_length": len(new_html),
            "parsed_questions_count": len(new_questions),
            "exam": serialize_doc(updated),
        }

    except HTTPException:
        raise
    except Exception as e:
        print(f"Error reparsing exam {id}: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=f"Erreur lors du re-parsing : {str(e)}")


@router.delete("/exams/{id}", response_description="Delete an exam")
async def delete_exam(id: str, current_user: UserOut = Depends(require_role(["RH", "EVALUATEUR"]))):
    db = get_database()
    if not ObjectId.is_valid(id):
        raise HTTPException(status_code=400, detail="Invalid exam ID format")
        
    deleted = await db["exams"].delete_one({"_id": ObjectId(id)})
    if deleted.deleted_count == 1:
        await db["exam_rooms"].delete_many({"exam_id": id})
        return {"message": "Exam deleted successfully"}
        
    raise HTTPException(status_code=404, detail=f"Exam {id} not found")

class UpdateExamBody(BaseModel):
    title: Optional[str] = None
    duration_minutes: Optional[int] = None
    deadline: Optional[str] = None  # "YYYY-MM-DD" ; "" ou null => supprime la date limite


@router.patch("/exams/{id}", response_description="Update exam title, duration and/or deadline")
async def update_exam(
    id: str,
    body: UpdateExamBody,
    current_user: UserOut = Depends(require_role(["RH", "EVALUATEUR"])),
):
    db = get_database()
    if not ObjectId.is_valid(id):
        raise HTTPException(status_code=400, detail="Invalid exam ID format")

    fields_set = body.model_fields_set
    update_fields = {}
    unset_fields = {}

    if body.title is not None and body.title.strip():
        update_fields["title"] = body.title.strip()
    if body.duration_minutes is not None:
        update_fields["duration_minutes"] = body.duration_minutes
    if "deadline" in fields_set:
        if body.deadline:
            update_fields["deadline"] = body.deadline
        else:
            unset_fields["deadline"] = ""

    if not update_fields and not unset_fields:
        raise HTTPException(status_code=400, detail="Aucun champ à mettre à jour")

    update_ops = {}
    if update_fields:
        update_ops["$set"] = update_fields
    if unset_fields:
        update_ops["$unset"] = unset_fields

    result = await db["exams"].update_one({"_id": ObjectId(id)}, update_ops)
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail=f"Exam {id} not found")

    updated = await db["exams"].find_one({"_id": ObjectId(id)})
    return {"message": "Exam updated successfully", "exam": serialize_doc(updated)}


class PublishExamBody(BaseModel):
    selected_response_ids: Optional[List[str]] = None  # None = tous les approuvés
    surveillant_ids: List[str] = []         # avec surveillants → session d'examen surveillée
    scheduled_at: Optional[datetime] = None  # date et heure de la session


@router.get("/exams/{id}/candidates", response_description="Candidats validés pour cet examen")
async def get_exam_candidates(
    id: str,
    current_user: UserOut = Depends(require_role(["RH", "EVALUATEUR"])),
):
    """Retourne la liste des candidats approuvés pour la certification de cet examen."""
    db = get_database()
    if not ObjectId.is_valid(id):
        raise HTTPException(status_code=400, detail="Invalid exam ID format")

    exam = await db["exams"].find_one({"_id": ObjectId(id)})
    if not exam:
        raise HTTPException(status_code=404, detail=f"Exam {id} not found")

    certification_name = exam.get("certification")
    if not certification_name:
        raise HTTPException(status_code=400, detail="Exam has no certification type")

    approved = await db["responses"].find({
        "status": "approved",
        "$or": [
            {"answers.Certification souhaitée": certification_name},
            {"answers.Certification souhaitee": certification_name},
        ],
    }).to_list(1000)

    in_session = await active_room_ids(id)
    result = []
    for r in approved:
        first_name = r.get("answers", {}).get("Prénom", "")
        last_name  = r.get("answers", {}).get("Nom", "Candidat")
        full_name  = f"{first_name} {last_name}".strip()
        result.append({
            "response_id": str(r["_id"]),
            "public_id":   r.get("public_id", ""),
            "name":        full_name,
            "email":       r.get("email", ""),
            "submitted":   r.get("exam_status") in ("submitted", "graded"),
            "in_session":  str(r["_id"]) in in_session,
        })

    return result


@router.post("/exams/{id}/publish", response_description="Publish an exam and notify selected candidates")
async def publish_exam(
    id: str,
    background_tasks: BackgroundTasks,
    body: PublishExamBody = Body(default=PublishExamBody()),
    current_user: UserOut = Depends(require_role(["RH", "EVALUATEUR"])),
):
    db = get_database()
    if not ObjectId.is_valid(id):
        raise HTTPException(status_code=400, detail="Invalid exam ID format")

    exam = await db["exams"].find_one({"_id": ObjectId(id)})
    if not exam:
        raise HTTPException(status_code=404, detail=f"Exam {id} not found")

    certification_name = exam.get("certification")
    if not certification_name:
        raise HTTPException(status_code=400, detail="Exam has no certification type")

    selected_ids = body.selected_response_ids

    if selected_ids:
        # L'évaluateur a sélectionné des candidats précis : chercher uniquement par _id
        # (pas de filtre status/certification supplémentaire qui pourrait exclure des docs)
        valid_oids = [ObjectId(i) for i in selected_ids if ObjectId.is_valid(i)]
        approved_responses = await db["responses"].find(
            {"_id": {"$in": valid_oids}}
        ).to_list(1000)
    else:
        # Aucune sélection → tous les candidats approuvés pour cette certification
        approved_responses = await db["responses"].find({
            "status": "approved",
            "$or": [
                {"answers.Certification souhaitée": certification_name},
                {"answers.Certification souhaitee": certification_name},
            ],
        }).to_list(1000)

    # ── Session surveillée : tout vérifier avant de modifier quoi que ce soit ──
    in_session = await active_room_ids(id)
    if any(str(r["_id"]) in in_session for r in approved_responses):
        raise HTTPException(status_code=409, detail="Un des candidats est déjà dans une session de cet examen.")
    surveillants = []
    if body.surveillant_ids:
        if not body.scheduled_at:
            raise HTTPException(status_code=400, detail="Indiquez la date et l'heure de l'examen.")
        surveillants = await load_surveillants(body.surveillant_ids)
        await check_new_room(exam, approved_responses)

    # ── Réinitialiser exam_convoked pour TOUS les candidats de cette certification ──
    # Ceci garantit que si un ancien examen a été supprimé et un nouveau créé,
    # seuls les candidats sélectionnés dans ce nouveau publish voient le bouton.
    cert_filter = {
        "$or": [
            {"answers.Certification souhaitée": certification_name},
            {"answers.Certification souhaitee":  certification_name},
        ]
    }
    # (sauf ceux qui attendent dans une autre session prévue ou ouverte de cet examen)
    cert_filter["_id"] = {"$nin": [ObjectId(i) for i in in_session]}
    await db["responses"].update_many(cert_filter, {"$set": {"exam_convoked": False}})

    notified_count = 0
    frontend_url   = FRONTEND_URL

    for response in approved_responses:
        candidate_email = response.get("email")
        public_id  = response.get("public_id", "N/A")
        first_name = response.get("answers", {}).get("Prénom", "")
        last_name  = response.get("answers", {}).get("Nom", "Candidat")
        full_name  = f"{first_name} {last_name}".strip()

        exam_token = response.get("exam_token")
        if not exam_token:
            exam_token = secrets.token_urlsafe(32)
        # Marquer ce candidat comme convoqué — c'est ce flag qui déverrouille
        # l'accès à l'examen côté frontend (pas exam_token qui est généré dès la candidature)
        await db["responses"].update_one(
            {"_id": response["_id"]},
            {"$set": {"exam_token": exam_token, "exam_convoked": True}}
        )

        candidat_link = f"{frontend_url}/candidat/login"
        deadline      = exam.get("deadline")

        if candidate_email and not surveillants:
            background_tasks.add_task(
                notify_candidate_exam_link,
                to_email       = candidate_email,
                public_id      = public_id,
                candidate_name = full_name,
                certification  = certification_name,
                candidat_link  = candidat_link,
                deadline       = deadline,
            )
        if candidate_email:
            notified_count += 1

    # Une ancienne session fermée ne doit plus bloquer les candidats reconvoqués.
    await db["exam_rooms"].update_many(
        {"exam_id": id, "status": "closed"},
        {"$pullAll": {"response_ids": [str(r["_id"]) for r in approved_responses]}},
    )
    if surveillants:
        room = await create_room(exam, approved_responses, surveillants, body.scheduled_at, current_user.email)
        background_tasks.add_task(send_candidate_emails, room, approved_responses)
        background_tasks.add_task(send_surveillant_emails, room, room["surveillants"])

    return {
        "message": "Exam published successfully",
        "notified_candidates_count": notified_count,
    }
