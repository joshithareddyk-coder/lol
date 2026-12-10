"""Semi-autonomous FINDORA Recovery Agent workflow."""
from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Any

from .config import MIN_PERSIST_SCORE, POTENTIAL_MATCH_THRESHOLD
from .database import db_session
from .matching import evaluate_match


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _log_agent(
    conn: Any,
    actor: str,
    action: str,
    summary: str,
    match_id: int | None = None,
    item_id: int | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO agent_logs (match_id, item_id, actor, action, summary, details_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            match_id,
            item_id,
            actor,
            action,
            summary,
            json.dumps(details or {}),
            _now_iso(),
        ),
    )


def _create_notification(
    conn: Any,
    user_id: int,
    title: str,
    message: str,
    level: str = "info",
    match_id: int | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO notifications (user_id, match_id, title, message, level, is_read, created_at)
        VALUES (?, ?, ?, ?, ?, 0, ?)
        """,
        (user_id, match_id, title, message, level, _now_iso()),
    )


def run_matching_for_item(item_id: int) -> list[dict[str, Any]]:
    """Scan opposite-type active/matched items and persist AI matches."""
    created_or_updated: list[dict[str, Any]] = []
    with db_session() as conn:
        target_row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not target_row:
            return []
        target = dict(target_row)
        if target["status"] in ("resolved", "closed"):
            return []

        opposite_type = "found" if target["report_type"] == "lost" else "lost"
        candidates = conn.execute(
            """
            SELECT * FROM items
            WHERE report_type = ? AND status IN ('active', 'matched')
            """,
            (opposite_type,),
        ).fetchall()

        now = _now_iso()
        for cand_row in candidates:
            cand = dict(cand_row)
            lost_item = target if target["report_type"] == "lost" else cand
            found_item = cand if target["report_type"] == "lost" else target

            result = evaluate_match(lost_item, found_item)
            if result["total_score"] < MIN_PERSIST_SCORE:
                continue

            existing = conn.execute(
                "SELECT id, status FROM matches WHERE lost_item_id = ? AND found_item_id = ?",
                (lost_item["id"], found_item["id"]),
            ).fetchone()

            if existing:
                match_id = existing["id"]
                conn.execute(
                    """
                    UPDATE matches
                    SET total_score = ?, classification = ?, score_breakdown_json = ?,
                        explanation_json = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        result["total_score"],
                        result["classification"],
                        json.dumps(result["score_breakdown"]),
                        json.dumps(result["explanation"]),
                        now,
                        match_id,
                    ),
                )
                is_new_high_match = False
            else:
                cur = conn.execute(
                    """
                    INSERT INTO matches (
                        lost_item_id, found_item_id, total_score, classification,
                        score_breakdown_json, explanation_json, status, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                    """,
                    (
                        lost_item["id"],
                        found_item["id"],
                        result["total_score"],
                        result["classification"],
                        json.dumps(result["score_breakdown"]),
                        json.dumps(result["explanation"]),
                        now,
                        now,
                    ),
                )
                match_id = cur.lastrowid
                is_new_high_match = result["total_score"] >= POTENTIAL_MATCH_THRESHOLD

            if result["total_score"] >= POTENTIAL_MATCH_THRESHOLD:
                conn.execute(
                    "UPDATE items SET status = 'matched' WHERE id IN (?, ?) AND status = 'active'",
                    (lost_item["id"], found_item["id"]),
                )

            if is_new_high_match:
                _log_agent(
                    conn,
                    actor="FINDORA_AGENT",
                    action="MATCH_DETECTED",
                    summary=(
                        f"{result['classification']} ({result['total_score']}%) detected between "
                        f"Lost #{lost_item['id']} and Found #{found_item['id']}."
                    ),
                    match_id=match_id,
                    item_id=item_id,
                    details={"score": result["total_score"], "classification": result["classification"]},
                )
                # Privacy-safe notifications to both parties
                _create_notification(
                    conn,
                    user_id=lost_item["user_id"],
                    match_id=match_id,
                    title=f"{result['classification']} Found ({result['total_score']}%)",
                    message=(
                        f"FINDORA AI found a {result['classification'].lower()} for your lost "
                        f"'{lost_item['item_name']}' near {found_item['location']}. "
                        "Verify ownership to begin recovery."
                    ),
                    level="match",
                )
                if found_item["user_id"] != lost_item["user_id"]:
                    _create_notification(
                        conn,
                        user_id=found_item["user_id"],
                        match_id=match_id,
                        title=f"Potential Owner Matched ({result['total_score']}%)",
                        message=(
                            f"A lost-item report matches your found '{found_item['item_name']}' "
                            f"({result['classification']}). Awaiting owner verification."
                        ),
                        level="match",
                    )

            created_or_updated.append({"match_id": match_id, **result})

    created_or_updated.sort(key=lambda m: m["total_score"], reverse=True)
    return created_or_updated


def generate_verification_questions(found_item: dict[str, Any], lost_item: dict[str, Any]) -> list[dict[str, str]]:
    """Generate privacy-preserving ownership verification questions."""
    questions: list[dict[str, str]] = []

    if found_item.get("private_details", "").strip():
        questions.append(
            {
                "id": "private_check",
                "question": (
                    "Provide a confidential detail about this item (e.g., last 4 digits of ID/serial, "
                    "exact wallet contents, or hidden inner marking) that is not visible publicly."
                ),
            }
        )

    if found_item.get("distinctive_characteristics", "").strip():
        questions.append(
            {
                "id": "distinctive_check",
                "question": (
                    "Describe any distinctive marks, stickers, scratches, engravings, or accessories "
                    "that uniquely identify your item."
                ),
            }
        )

    questions.append(
        {
            "id": "context_check",
            "question": (
                f"Confirm the specific area/spot near '{found_item.get('location', 'the location')}' "
                f"where you last had '{lost_item.get('item_name', 'this item')}'."
            ),
        }
    )
    return questions


def initiate_verification(match_id: int, actor_user_id: int) -> dict[str, Any]:
    """Start the ownership verification challenge for a match."""
    with db_session() as conn:
        match_row = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
        if not match_row:
            raise ValueError("Match not found.")
        lost_item = dict(conn.execute("SELECT * FROM items WHERE id = ?", (match_row["lost_item_id"],)).fetchone())
        found_item = dict(conn.execute("SELECT * FROM items WHERE id = ?", (match_row["found_item_id"],)).fetchone())

        questions = generate_verification_questions(found_item, lost_item)
        now = _now_iso()
        conn.execute(
            """
            UPDATE matches
            SET status = 'verification_requested',
                verification_questions_json = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (json.dumps(questions), now, match_id),
        )
        _log_agent(
            conn,
            actor="FINDORA_AGENT",
            action="VERIFICATION_CHALLENGE_ISSUED",
            summary=f"Issued {len(questions)} ownership verification questions for Match #{match_id}.",
            match_id=match_id,
        )
        _create_notification(
            conn,
            user_id=lost_item["user_id"],
            match_id=match_id,
            title="Ownership Verification Required",
            message=f"Answer {len(questions)} verification questions to confirm ownership of '{found_item['item_name']}'.",
            level="action",
        )
        return {"match_id": match_id, "status": "verification_requested", "questions": questions}


def _score_answer_against_truth(answer: str, truth: str) -> float:
    if not answer or not truth:
        return 0.0
    ans_clean = answer.strip().lower()
    truth_clean = truth.strip().lower()
    stop = {"a", "an", "the", "in", "on", "at", "of", "and", "or", "with", "near", "is", "was"}
    ans_tokens = {t for t in re.findall(r"[a-z0-9]+", ans_clean) if t not in stop}
    truth_tokens = {t for t in re.findall(r"[a-z0-9]+", truth_clean) if t not in stop}
    if not ans_tokens or not truth_tokens:
        return 0.0

    common = ans_tokens & truth_tokens
    if not common:
        return 0.0

    recall = len(common) / len(truth_tokens)
    precision = len(common) / len(ans_tokens)
    f1 = (2 * precision * recall) / (precision + recall)
    # Bonus for matching exact 4+ char identifiers (serials, IDs, brands)
    id_hits = sum(1 for tok in common if len(tok) >= 4)
    id_bonus = min(0.30, id_hits * 0.12)
    seq = SequenceMatcher(None, ans_clean, truth_clean).ratio()
    return min(100.0, round(((0.55 * f1) + (0.25 * precision) + (0.20 * seq) + id_bonus) * 100.0, 1))


def submit_verification_answers(
    match_id: int,
    answers: list[dict[str, str]],
    actor_user_id: int,
) -> dict[str, Any]:
    """Evaluate claimant's verification answers and autonomously verify if confident."""
    with db_session() as conn:
        match_row = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
        if not match_row:
            raise ValueError("Match not found.")
        lost_item = dict(conn.execute("SELECT * FROM items WHERE id = ?", (match_row["lost_item_id"],)).fetchone())
        found_item = dict(conn.execute("SELECT * FROM items WHERE id = ?", (match_row["found_item_id"],)).fetchone())

        scores: list[float] = []
        for ans in answers:
            qid = ans.get("id", "")
            text = ans.get("answer", "")
            if qid == "private_check":
                scores.append(_score_answer_against_truth(text, found_item.get("private_details", "")))
            elif qid == "distinctive_check":
                truth = found_item.get("distinctive_characteristics", "") or found_item.get("description", "")
                scores.append(_score_answer_against_truth(text, truth))
            else:
                truth = f"{found_item.get('location', '')} {lost_item.get('location', '')}"
                scores.append(_score_answer_against_truth(text, truth))

        verification_score = round(sum(scores) / len(scores), 1) if scores else 0.0
        auto_verified = verification_score >= 55.0
        new_status = "verified" if auto_verified else "verification_requested"
        now = _now_iso()

        conn.execute(
            """
            UPDATE matches
            SET verification_answers_json = ?,
                verification_score = ?,
                status = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (json.dumps(answers), verification_score, new_status, now, match_id),
        )

        if auto_verified:
            _log_agent(
                conn,
                actor="FINDORA_AGENT",
                action="OWNERSHIP_VERIFIED",
                summary=f"Ownership autonomously verified for Match #{match_id} (confidence {verification_score}%).",
                match_id=match_id,
                details={"verification_score": verification_score},
            )
            _create_notification(
                conn,
                user_id=lost_item["user_id"],
                match_id=match_id,
                title="Ownership Verified!",
                message=f"FINDORA Agent verified your claim ({verification_score}% confidence). Schedule your pickup.",
                level="success",
            )
            if found_item["user_id"] != lost_item["user_id"]:
                _create_notification(
                    conn,
                    user_id=found_item["user_id"],
                    match_id=match_id,
                    title="Owner Verified for Found Item",
                    message=f"Claimant passed verification ({verification_score}%). Ready for handover coordination.",
                    level="success",
                )
        else:
            _log_agent(
                conn,
                actor="FINDORA_AGENT",
                action="VERIFICATION_NEEDS_REVIEW",
                summary=f"Verification score {verification_score}% below auto-approve threshold; queued for finder/admin review.",
                match_id=match_id,
                details={"verification_score": verification_score},
            )
            _create_notification(
                conn,
                user_id=found_item["user_id"],
                match_id=match_id,
                title="Claim Needs Manual Review",
                message=f"A claimant submitted verification ({verification_score}%). Please review in Recovery Center.",
                level="action",
            )

        return {
            "match_id": match_id,
            "verification_score": verification_score,
            "status": new_status,
            "auto_verified": auto_verified,
        }


def schedule_handover(
    match_id: int,
    location: str,
    handover_time: str,
    notes: str,
    actor_user_id: int,
) -> dict[str, Any]:
    """Coordinate safe handover with a generated pickup verification code."""
    pickup_code = f"FND-{secrets.token_hex(2).upper()}"
    details = {
        "location": location,
        "handover_time": handover_time,
        "notes": notes,
        "pickup_code": pickup_code,
    }
    with db_session() as conn:
        match_row = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
        if not match_row:
            raise ValueError("Match not found.")
        lost_item = dict(conn.execute("SELECT * FROM items WHERE id = ?", (match_row["lost_item_id"],)).fetchone())
        found_item = dict(conn.execute("SELECT * FROM items WHERE id = ?", (match_row["found_item_id"],)).fetchone())

        conn.execute(
            """
            UPDATE matches
            SET status = 'handover_scheduled',
                handover_details_json = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (json.dumps(details), _now_iso(), match_id),
        )
        _log_agent(
            conn,
            actor="FINDORA_AGENT",
            action="HANDOVER_SCHEDULED",
            summary=f"Handover scheduled at {location} ({handover_time}) with pickup code {pickup_code}.",
            match_id=match_id,
            details=details,
        )
        for uid in {lost_item["user_id"], found_item["user_id"]}:
            _create_notification(
                conn,
                user_id=uid,
                match_id=match_id,
                title="Recovery Handover Scheduled",
                message=f"Meet at {location} ({handover_time}). Pickup code: {pickup_code}",
                level="info",
            )
    return {"match_id": match_id, "status": "handover_scheduled", "handover_details": details}


def confirm_recovery(match_id: int, actor_user_id: int) -> dict[str, Any]:
    """Mark match as recovered and resolve both lost and found items."""
    with db_session() as conn:
        match_row = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
        if not match_row:
            raise ValueError("Match not found.")
        lost_item = dict(conn.execute("SELECT * FROM items WHERE id = ?", (match_row["lost_item_id"],)).fetchone())
        found_item = dict(conn.execute("SELECT * FROM items WHERE id = ?", (match_row["found_item_id"],)).fetchone())

        now = _now_iso()
        conn.execute(
            "UPDATE matches SET status = 'recovered', updated_at = ? WHERE id = ?",
            (now, match_id),
        )
        conn.execute(
            "UPDATE items SET status = 'resolved' WHERE id IN (?, ?)",
            (lost_item["id"], found_item["id"]),
        )
        _log_agent(
            conn,
            actor="FINDORA_AGENT",
            action="RECOVERY_COMPLETED",
            summary=f"Item recovery completed for Match #{match_id}. Lost #{lost_item['id']} and Found #{found_item['id']} resolved.",
            match_id=match_id,
        )
        for uid in {lost_item["user_id"], found_item["user_id"]}:
            _create_notification(
                conn,
                user_id=uid,
                match_id=match_id,
                title="Item Successfully Recovered!",
                message=f"'{lost_item['item_name']}' has been marked as recovered and both reports are resolved.",
                level="success",
            )
    return {"match_id": match_id, "status": "recovered"}
