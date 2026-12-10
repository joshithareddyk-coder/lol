"""FastAPI application and REST API for FINDORA."""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent import (
    confirm_recovery,
    initiate_verification,
    run_matching_for_item,
    schedule_handover,
    submit_verification_answers,
)
from .auth import (
    create_access_token,
    get_current_user,
    get_optional_user,
    hash_password,
    require_admin,
    verify_password,
)
from .config import CATEGORIES, STATIC_DIR, UPLOAD_DIR
from .database import db_session, init_db
from .privacy import sanitize_item_for_viewer
from .seed import seed_demo_data

app = FastAPI(title="FINDORA – AI-Powered Lost & Found Platform", version="1.0.0")


@app.on_event("startup")
def on_startup() -> None:
    init_db()
    seed_demo_data()


# ---------- Pydantic Schemas ----------

class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    email: str = Field(..., min_length=5, max_length=120)
    password: str = Field(..., min_length=6, max_length=128)
    contact_info: str = Field(default="", max_length=160)


class LoginRequest(BaseModel):
    email: str
    password: str


class ProfileUpdateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    contact_info: str = Field(default="", max_length=160)


class StatusUpdateRequest(BaseModel):
    status: str = Field(..., pattern="^(active|matched|resolved|closed)$")


class VerificationAnswerItem(BaseModel):
    id: str
    answer: str = Field(..., min_length=1, max_length=500)


class VerificationSubmitRequest(BaseModel):
    answers: list[VerificationAnswerItem]


class HandoverRequest(BaseModel):
    location: str = Field(..., min_length=2, max_length=160)
    handover_time: str = Field(..., min_length=2, max_length=80)
    notes: str = Field(default="", max_length=400)


# ---------- Helpers ----------

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _image_url(image_path: str) -> str:
    if not image_path:
        return ""
    return f"/uploads/{Path(image_path).name}"


def _format_item(row: Any, viewer: dict[str, Any] | None) -> dict[str, Any]:
    item = sanitize_item_for_viewer(dict(row), viewer)
    item["image_url"] = _image_url(item.get("image_path", ""))
    item.pop("image_path", None)
    return item


def _format_match(row: Any, conn: Any, viewer: dict[str, Any]) -> dict[str, Any]:
    m = dict(row)
    lost_row = conn.execute("SELECT * FROM items WHERE id = ?", (m["lost_item_id"],)).fetchone()
    found_row = conn.execute("SELECT * FROM items WHERE id = ?", (m["found_item_id"],)).fetchone()
    return {
        "id": m["id"],
        "lost_item_id": m["lost_item_id"],
        "found_item_id": m["found_item_id"],
        "total_score": m["total_score"],
        "classification": m["classification"],
        "score_breakdown": json.loads(m["score_breakdown_json"]),
        "explanation": json.loads(m["explanation_json"]),
        "status": m["status"],
        "verification_questions": json.loads(m["verification_questions_json"]),
        "verification_answers": json.loads(m["verification_answers_json"])
        if (viewer["role"] == "admin" or (found_row and viewer["id"] == found_row["user_id"]) or (lost_row and viewer["id"] == lost_row["user_id"]))
        else [],
        "verification_score": m["verification_score"],
        "handover_details": json.loads(m["handover_details_json"]),
        "created_at": m["created_at"],
        "updated_at": m["updated_at"],
        "lost_item": _format_item(lost_row, viewer) if lost_row else None,
        "found_item": _format_item(found_row, viewer) if found_row else None,
    }


def _check_match_participant(match_id: int, user: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    with db_session() as conn:
        m = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
        if not m:
            raise HTTPException(status_code=404, detail="Match not found.")
        lost = conn.execute("SELECT * FROM items WHERE id = ?", (m["lost_item_id"],)).fetchone()
        found = conn.execute("SELECT * FROM items WHERE id = ?", (m["found_item_id"],)).fetchone()
        if user["role"] != "admin" and user["id"] not in (lost["user_id"], found["user_id"]):
            raise HTTPException(status_code=403, detail="Not authorized for this match.")
        return dict(m), dict(lost), dict(found)


# ---------- Auth Routes ----------

@app.post("/api/auth/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest) -> dict[str, Any]:
    email = payload.email.strip().lower()
    with db_session() as conn:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            raise HTTPException(status_code=400, detail="Email is already registered.")
        now = _now_iso()
        cur = conn.execute(
            """
            INSERT INTO users (name, email, contact_info, password_hash, role, created_at)
            VALUES (?, ?, ?, ?, 'user', ?)
            """,
            (payload.name.strip(), email, payload.contact_info.strip(), hash_password(payload.password), now),
        )
        user_id = cur.lastrowid
        user = dict(
            conn.execute(
                "SELECT id, name, email, contact_info, role, created_at FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        )
    token = create_access_token(user["id"], user["role"])
    return {"token": token, "user": user}


@app.post("/api/auth/login")
def login(payload: LoginRequest) -> dict[str, Any]:
    email = payload.email.strip().lower()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if not row or not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    user = {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "contact_info": row["contact_info"],
        "role": row["role"],
        "created_at": row["created_at"],
    }
    token = create_access_token(user["id"], user["role"])
    return {"token": token, "user": user}


@app.get("/api/auth/me")
def get_me(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"user": user}


@app.put("/api/auth/me")
def update_me(
    payload: ProfileUpdateRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    with db_session() as conn:
        conn.execute(
            "UPDATE users SET name = ?, contact_info = ? WHERE id = ?",
            (payload.name.strip(), payload.contact_info.strip(), user["id"]),
        )
        updated = dict(
            conn.execute(
                "SELECT id, name, email, contact_info, role, created_at FROM users WHERE id = ?",
                (user["id"],),
            ).fetchone()
        )
    return {"user": updated}


# ---------- Item Routes ----------

@app.get("/api/items")
def list_items(
    report_type: str | None = None,
    category: str | None = None,
    status_filter: str | None = None,
    mine: bool = False,
    q: str | None = None,
    viewer: dict[str, Any] | None = Depends(get_optional_user),
) -> dict[str, Any]:
    query = """
        SELECT items.*, users.name AS reporter_name
        FROM items
        JOIN users ON users.id = items.user_id
        WHERE 1=1
    """
    params: list[Any] = []
    if report_type in ("lost", "found"):
        query += " AND items.report_type = ?"
        params.append(report_type)
    if category and category in CATEGORIES:
        query += " AND items.category = ?"
        params.append(category)
    if status_filter:
        query += " AND items.status = ?"
        params.append(status_filter)
    if mine:
        if not viewer:
            raise HTTPException(status_code=401, detail="Sign in to view your reports.")
        query += " AND items.user_id = ?"
        params.append(viewer["id"])
    if q and q.strip():
        like = f"%{q.strip()}%"
        query += " AND (items.item_name LIKE ? OR items.description LIKE ? OR items.location LIKE ?)"
        params.extend([like, like, like])

    query += " ORDER BY items.created_at DESC, items.id DESC"
    with db_session() as conn:
        rows = conn.execute(query, params).fetchall()

    return {"items": [_format_item(r, viewer) for r in rows]}


@app.post("/api/items", status_code=status.HTTP_201_CREATED)
async def create_item(
    report_type: str = Form(...),
    item_name: str = Form(...),
    category: str = Form(...),
    description: str = Form(...),
    location: str = Form(...),
    event_time: str = Form(...),
    distinctive_characteristics: str = Form(""),
    private_details: str = Form(""),
    image: UploadFile | None = File(default=None),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if report_type not in ("lost", "found"):
        raise HTTPException(status_code=400, detail="report_type must be 'lost' or 'found'.")
    if category not in CATEGORIES:
        raise HTTPException(status_code=400, detail=f"Invalid category. Choose from: {', '.join(CATEGORIES)}")

    saved_image_path = ""
    if image and image.filename:
        ext = Path(image.filename).suffix.lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
            raise HTTPException(status_code=400, detail="Unsupported image format. Use PNG, JPG, WEBP, or GIF.")
        content = await image.read()
        if len(content) > 8 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="Image size must be under 8 MB.")
        filename = f"item_{secrets.token_hex(8)}{ext}"
        dest = UPLOAD_DIR / filename
        dest.write_bytes(content)
        saved_image_path = str(dest)

    now = _now_iso()
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO items (
                user_id, report_type, item_name, category, description,
                location, event_time, distinctive_characteristics,
                private_details, image_path, status, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
            """,
            (
                user["id"],
                report_type,
                item_name.strip(),
                category,
                description.strip(),
                location.strip(),
                event_time.strip(),
                distinctive_characteristics.strip(),
                private_details.strip(),
                saved_image_path,
                now,
            ),
        )
        item_id = cur.lastrowid

    # Trigger autonomous AI matching scan immediately
    matches = run_matching_for_item(item_id)

    with db_session() as conn:
        row = conn.execute(
            "SELECT items.*, users.name AS reporter_name FROM items JOIN users ON users.id = items.user_id WHERE items.id = ?",
            (item_id,),
        ).fetchone()

    return {
        "item": _format_item(row, user),
        "matches_detected": len(matches),
        "top_matches": matches[:5],
    }


@app.patch("/api/items/{item_id}/status")
def update_item_status(
    item_id: int,
    payload: StatusUpdateRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Item not found.")
        if user["role"] != "admin" and row["user_id"] != user["id"]:
            raise HTTPException(status_code=403, detail="Not authorized to update this report.")
        conn.execute("UPDATE items SET status = ? WHERE id = ?", (payload.status, item_id))
        updated = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    return {"item": _format_item(updated, user)}


@app.delete("/api/items/{item_id}")
def delete_item(item_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, str]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Item not found.")
        if user["role"] != "admin" and row["user_id"] != user["id"]:
            raise HTTPException(status_code=403, detail="Not authorized to delete this report.")
        conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
    return {"status": "deleted"}


# ---------- AI Matching & Recovery Agent Routes ----------

@app.get("/api/matches")
def list_matches(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with db_session() as conn:
        if user["role"] == "admin":
            rows = conn.execute(
                "SELECT * FROM matches ORDER BY total_score DESC, updated_at DESC"
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT m.* FROM matches m
                JOIN items l ON l.id = m.lost_item_id
                JOIN items f ON f.id = m.found_item_id
                WHERE l.user_id = ? OR f.user_id = ?
                ORDER BY m.total_score DESC, m.updated_at DESC
                """,
                (user["id"], user["id"]),
            ).fetchall()
        formatted = [_format_match(r, conn, user) for r in rows]
    return {"matches": formatted}


@app.post("/api/matches/scan")
def trigger_full_scan(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with db_session() as conn:
        items = conn.execute(
            "SELECT id FROM items WHERE status IN ('active', 'matched')"
        ).fetchall()
    scanned = 0
    for row in items:
        run_matching_for_item(row["id"])
        scanned += 1
    return {"scanned_items": scanned, "status": "completed"}


@app.post("/api/matches/{match_id}/verify/start")
def start_verification(match_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    _, lost, _ = _check_match_participant(match_id, user)
    if user["role"] != "admin" and user["id"] != lost["user_id"]:
        raise HTTPException(status_code=403, detail="Only the lost-item owner or admin can initiate a claim.")
    return initiate_verification(match_id, user["id"])


@app.post("/api/matches/{match_id}/verify/submit")
def submit_verification(
    match_id: int,
    payload: VerificationSubmitRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    _, lost, _ = _check_match_participant(match_id, user)
    if user["role"] != "admin" and user["id"] != lost["user_id"]:
        raise HTTPException(status_code=403, detail="Only the lost-item owner can submit verification answers.")
    return submit_verification_answers(
        match_id,
        [a.model_dump() for a in payload.answers],
        user["id"],
    )


@app.post("/api/matches/{match_id}/approve")
def approve_match(match_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    _, _, found = _check_match_participant(match_id, user)
    if user["role"] != "admin" and user["id"] != found["user_id"]:
        raise HTTPException(status_code=403, detail="Only the finder or admin can manually approve.")
    with db_session() as conn:
        conn.execute(
            "UPDATE matches SET status = 'verified', updated_at = ? WHERE id = ?",
            (_now_iso(), match_id),
        )
        conn.execute(
            """
            INSERT INTO agent_logs (match_id, actor, action, summary, details_json, created_at)
            VALUES (?, ?, 'MANUAL_APPROVAL', ?, '{}', ?)
            """,
            (match_id, user["role"].upper(), f"Match #{match_id} manually verified by {user['name']}.", _now_iso()),
        )
    return {"match_id": match_id, "status": "verified"}


@app.post("/api/matches/{match_id}/reject")
def reject_match(match_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    _check_match_participant(match_id, user)
    with db_session() as conn:
        conn.execute(
            "UPDATE matches SET status = 'rejected', updated_at = ? WHERE id = ?",
            (_now_iso(), match_id),
        )
    return {"match_id": match_id, "status": "rejected"}


@app.post("/api/matches/{match_id}/handover")
def create_handover(
    match_id: int,
    payload: HandoverRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    _check_match_participant(match_id, user)
    return schedule_handover(match_id, payload.location, payload.handover_time, payload.notes, user["id"])


@app.post("/api/matches/{match_id}/recover")
def complete_recovery(match_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    _check_match_participant(match_id, user)
    return confirm_recovery(match_id, user["id"])


# ---------- Notifications, Agent Logs & Stats ----------

@app.get("/api/notifications")
def get_notifications(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM notifications WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT 40",
            (user["id"],),
        ).fetchall()
    return {"notifications": [dict(r) for r in rows]}


@app.post("/api/notifications/{notif_id}/read")
def mark_notification_read(notif_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, str]:
    with db_session() as conn:
        conn.execute(
            "UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?",
            (notif_id, user["id"]),
        )
    return {"status": "ok"}


@app.post("/api/notifications/read-all")
def mark_all_notifications_read(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, str]:
    with db_session() as conn:
        conn.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (user["id"],))
    return {"status": "ok"}


@app.get("/api/agent-logs")
def get_agent_logs(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with db_session() as conn:
        if user["role"] == "admin":
            rows = conn.execute(
                "SELECT * FROM agent_logs ORDER BY id DESC LIMIT 60"
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT DISTINCT al.* FROM agent_logs al
                LEFT JOIN matches m ON m.id = al.match_id
                LEFT JOIN items l ON l.id = m.lost_item_id
                LEFT JOIN items f ON f.id = m.found_item_id
                LEFT JOIN items i ON i.id = al.item_id
                WHERE l.user_id = ? OR f.user_id = ? OR i.user_id = ?
                ORDER BY al.id DESC LIMIT 40
                """,
                (user["id"], user["id"], user["id"]),
            ).fetchall()
    return {"logs": [dict(r) for r in rows]}


@app.get("/api/stats")
def get_stats() -> dict[str, Any]:
    with db_session() as conn:
        total_lost = conn.execute("SELECT COUNT(*) FROM items WHERE report_type = 'lost'").fetchone()[0]
        total_found = conn.execute("SELECT COUNT(*) FROM items WHERE report_type = 'found'").fetchone()[0]
        strong_matches = conn.execute("SELECT COUNT(*) FROM matches WHERE total_score >= 85 AND status != 'rejected'").fetchone()[0]
        potential_matches = conn.execute("SELECT COUNT(*) FROM matches WHERE total_score >= 65 AND status != 'rejected'").fetchone()[0]
        recovered = conn.execute("SELECT COUNT(*) FROM matches WHERE status = 'recovered'").fetchone()[0]
    return {
        "total_lost": total_lost,
        "total_found": total_found,
        "strong_matches": strong_matches,
        "potential_matches": potential_matches,
        "recovered": recovered,
        "categories": CATEGORIES,
    }


@app.get("/api/admin/overview")
def admin_overview(admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    with db_session() as conn:
        users = [
            dict(r)
            for r in conn.execute(
                "SELECT id, name, email, contact_info, role, created_at FROM users ORDER BY id ASC"
            ).fetchall()
        ]
    return {"users": users, "stats": get_stats()}


# ---------- Static & Upload Serving ----------

app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"))


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
