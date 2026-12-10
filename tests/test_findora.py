"""Automated tests for FINDORA matching engine, privacy, agentic workflow, and API."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from findora.app import (
    HandoverRequest,
    LoginRequest,
    VerificationAnswerItem,
    VerificationSubmitRequest,
    complete_recovery,
    create_handover,
    get_stats,
    list_items,
    list_matches,
    login,
    on_startup,
    start_verification,
    submit_verification,
)
from findora.auth import decode_access_token
from findora.database import db_session
from findora.matching import classify_score, evaluate_match
from findora.privacy import redact_sensitive_text, sanitize_item_for_viewer


class TestPrivacyRedaction(unittest.TestCase):
    def test_redacts_ids_serials_emails_and_phones(self) -> None:
        raw = "Found wallet with ID STU-2026-4821, Serial SN-994821, email bob@uni.edu, phone 555-123-4567."
        masked = redact_sensitive_text(raw)
        self.assertNotIn("STU-2026-4821", masked)
        self.assertNotIn("SN-994821", masked)
        self.assertNotIn("bob@uni.edu", masked)
        self.assertNotIn("555-123-4567", masked)

    def test_sanitize_item_hides_private_details_from_public(self) -> None:
        item = {
            "id": 1,
            "user_id": 10,
            "item_name": "Wallet",
            "description": "Brown wallet with ID-994821",
            "distinctive_characteristics": "Scratch on corner",
            "private_details": "Contains $40 and Visa ending 4421",
        }
        pub = sanitize_item_for_viewer(item, None)
        self.assertEqual(pub["private_details"], "")
        self.assertTrue(pub["has_private_details"])
        self.assertNotIn("ID-994821", pub["description"])

        owner_view = sanitize_item_for_viewer(item, {"id": 10, "role": "user"})
        self.assertEqual(owner_view["private_details"], "Contains $40 and Visa ending 4421")
        self.assertIn("ID-994821", owner_view["description"])


class TestMatchingEngine(unittest.TestCase):
    def test_strong_match_with_images_and_normalization_without_images(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img_a = Path(tmp) / "a.png"
            img_b = Path(tmp) / "b.png"
            for p in (img_a, img_b):
                im = Image.new("RGB", (100, 100), (20, 25, 35))
                ImageDraw.Draw(im).rectangle([25, 25, 75, 75], fill=(200, 200, 210))
                im.save(p)

            lost = {
                "item_name": "Sony WH-1000XM5 Headphones",
                "category": "Electronics",
                "description": "Matte black Sony wireless headphones left in library",
                "distinctive_characteristics": "Silver scratch on left hinge",
                "location": "Main Library 2nd Floor",
                "event_time": "2026-12-10T10:00:00",
                "image_path": str(img_a),
            }
            found = {
                "item_name": "Black Sony Over-Ear Headphones",
                "category": "Electronics",
                "description": "Found matte black Sony wireless headphones in reading room",
                "distinctive_characteristics": "Silver scratch on left hinge",
                "location": "Main Library Reading Room",
                "event_time": "2026-12-10T11:30:00",
                "image_path": str(img_b),
            }

            res_with_img = evaluate_match(lost, found)
            self.assertGreaterEqual(res_with_img["total_score"], 85.0)
            self.assertEqual(res_with_img["classification"], "Strong Match")
            self.assertEqual(res_with_img["normalized_over_pct"], 100.0)

            # Remove lost image -> should normalize over 75% instead of penalizing
            lost_no_img = {**lost, "image_path": ""}
            res_no_img = evaluate_match(lost_no_img, found)
            self.assertFalse(res_no_img["score_breakdown"]["image"]["available"])
            self.assertEqual(res_no_img["normalized_over_pct"], 75.0)
            self.assertGreaterEqual(res_no_img["total_score"], 75.0)

    def test_classification_thresholds(self) -> None:
        self.assertEqual(classify_score(90.0), "Strong Match")
        self.assertEqual(classify_score(85.0), "Strong Match")
        self.assertEqual(classify_score(72.0), "Potential Match")
        self.assertEqual(classify_score(65.0), "Potential Match")
        self.assertEqual(classify_score(64.9), "Low Confidence")


class TestEndToEndAgenticWorkflow(unittest.TestCase):
    def test_full_agentic_recovery_flow(self) -> None:
        on_startup()
        stats = get_stats()
        self.assertGreaterEqual(stats["total_lost"], 1)

        # Public feed redacts sensitive ID from seeded wallet
        all_items = list_items(viewer=None)["items"]
        wallet_found = next(i for i in all_items if "Fossil" in i["item_name"] and i["report_type"] == "found")
        self.assertNotIn("STU-2026-4821", wallet_found["description"])
        self.assertEqual(wallet_found["private_details"], "")

        # Login as Alex (owner of lost Sony headphones)
        auth = login(LoginRequest(email="alex@findora.edu", password="demo123"))
        payload = decode_access_token(auth["token"])
        self.assertEqual(payload["sub"], auth["user"]["id"])
        user = auth["user"]

        matches = list_matches(user=user)["matches"]
        self.assertGreaterEqual(len(matches), 1)
        top_match = next(m for m in matches if m["status"] == "pending")

        # Start ownership verification
        start_v = start_verification(top_match["id"], user=user)
        questions = start_v["questions"]
        self.assertGreaterEqual(len(questions), 2)

        # Submit matching answers
        answers = [
            VerificationAnswerItem(
                id=q["id"],
                answer="Serial SN-SONY992841 silver scratch on left hinge Main Library",
            )
            for q in questions
        ]
        sub_v = submit_verification(
            top_match["id"],
            VerificationSubmitRequest(answers=answers),
            user=user,
        )
        self.assertTrue(sub_v["auto_verified"])

        # Schedule handover
        ho = create_handover(
            top_match["id"],
            HandoverRequest(location="Security Desk", handover_time="Today 5 PM", notes="ID ready"),
            user=user,
        )
        self.assertTrue(ho["handover_details"]["pickup_code"].startswith("FND-"))

        # Confirm recovery
        rec = complete_recovery(top_match["id"], user=user)
        self.assertEqual(rec["status"], "recovered")

        # Reset seeded state for clean demo
        with db_session() as conn:
            conn.execute("DELETE FROM matches WHERE id = ?", (top_match["id"],))
            conn.execute(
                "UPDATE items SET status = 'active' WHERE id IN (?, ?)",
                (top_match["lost_item_id"], top_match["found_item_id"]),
            )
        from findora.agent import run_matching_for_item
        run_matching_for_item(top_match["lost_item_id"])


if __name__ == "__main__":
    unittest.main()
