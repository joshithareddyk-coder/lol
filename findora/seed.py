"""Demo seed data with generated item images for FINDORA."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageDraw

from .agent import run_matching_for_item
from .auth import hash_password
from .config import UPLOAD_DIR
from .database import db_session


def _create_sample_image(filename: str, bg: tuple[int, int, int], fg: tuple[int, int, int], shape: str) -> str:
    """Generate a crisp item thumbnail PNG so image similarity works out-of-the-box."""
    path = UPLOAD_DIR / filename
    if path.exists():
        return str(path)
    img = Image.new("RGB", (320, 240), bg)
    draw = ImageDraw.Draw(img)
    if shape == "headphones":
        draw.arc([85, 35, 235, 185], start=180, end=360, fill=fg, width=16)
        draw.rounded_rectangle([65, 110, 105, 185], radius=16, fill=fg)
        draw.rounded_rectangle([215, 110, 255, 185], radius=16, fill=fg)
        draw.line([78, 128, 92, 134], fill=(200, 210, 220), width=4)
    elif shape == "wallet":
        draw.rounded_rectangle([60, 65, 260, 185], radius=14, fill=fg, outline=(220, 190, 150), width=3)
        draw.line([60, 105, 260, 105], fill=(90, 55, 30), width=3)
        draw.rectangle([195, 118, 245, 148], fill=(220, 185, 120))
    elif shape == "charger":
        draw.rounded_rectangle([95, 55, 225, 165], radius=18, fill=fg, outline=(180, 185, 195), width=3)
        draw.line([160, 165, 160, 220], fill=(210, 215, 225), width=8)
        draw.rectangle([140, 35, 152, 55], fill=(200, 205, 215))
        draw.rectangle([168, 35, 180, 55], fill=(200, 205, 215))
    elif shape == "bottle":
        draw.rounded_rectangle([120, 55, 200, 210], radius=18, fill=fg)
        draw.rectangle([135, 32, 185, 58], fill=(40, 45, 55))
    elif shape == "book":
        draw.rounded_rectangle([85, 40, 235, 205], radius=8, fill=fg)
        draw.rectangle([85, 40, 105, 205], fill=(30, 50, 90))
        draw.rectangle([125, 75, 210, 110], fill=(240, 242, 248))
    img.save(path, format="PNG")
    return str(path)


def seed_demo_data() -> None:
    """Populate database with demo users, items, and initial AI matches if empty."""
    with db_session() as conn:
        user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if user_count > 0:
            return

        now = datetime.now(timezone.utc)
        now_iso = now.isoformat(timespec="seconds")

        conn.execute(
            """
            INSERT INTO users (name, email, contact_info, password_hash, role, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            ("Admin Coordinator", "admin@findora.edu", "Campus Security Desk #101", hash_password("admin123"), "admin", now_iso),
        )
        cur_alex = conn.execute(
            """
            INSERT INTO users (name, email, contact_info, password_hash, role, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            ("Alex Rivera", "alex@findora.edu", "+1-555-0142 | @alex_r", hash_password("demo123"), "user", now_iso),
        )
        alex_id = cur_alex.lastrowid

        cur_maya = conn.execute(
            """
            INSERT INTO users (name, email, contact_info, password_hash, role, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            ("Maya Lin", "maya@findora.edu", "+1-555-0198 | @maya_l", hash_password("demo123"), "user", now_iso),
        )
        maya_id = cur_maya.lastrowid

        img_hp_lost = _create_sample_image("seed_hp_lost.png", (30, 35, 48), (22, 24, 30), "headphones")
        img_hp_found = _create_sample_image("seed_hp_found.png", (36, 40, 54), (24, 26, 32), "headphones")
        img_wallet_lost = _create_sample_image("seed_wallet_lost.png", (42, 34, 30), (130, 78, 42), "wallet")
        img_wallet_found = _create_sample_image("seed_wallet_found.png", (46, 38, 32), (138, 82, 46), "wallet")
        img_charger_found = _create_sample_image("seed_charger_found.png", (40, 44, 52), (235, 238, 245), "charger")
        img_bottle = _create_sample_image("seed_bottle.png", (28, 42, 56), (56, 152, 218), "bottle")
        img_book = _create_sample_image("seed_book.png", (35, 38, 48), (68, 108, 175), "book")

        items_to_insert = [
            # 1. Lost Headphones (Alex)
            (
                alex_id,
                "lost",
                "Sony WH-1000XM5 Wireless Headphones",
                "Electronics",
                "Matte black Sony over-ear wireless noise-canceling headphones left on a study desk.",
                "Main Library 2nd Floor",
                (now - timedelta(hours=6)).isoformat(timespec="seconds"),
                "Small silver scratch on the left earcup hinge, matte black finish",
                "Serial SN-SONY992841, paired device name Alex-XM5",
                img_hp_lost,
                "active",
                now_iso,
            ),
            # 2. Found Headphones (Maya) -> Strong Match
            (
                maya_id,
                "found",
                "Black Sony Over-Ear Headphones",
                "Electronics",
                "Found matte black Sony wireless headphones on a reading table. Serial SN-SONY992841.",
                "Main Library Reading Room",
                (now - timedelta(hours=4)).isoformat(timespec="seconds"),
                "Silver scratch near left hinge, black earpads",
                "Serial SN-SONY992841, inside black zip case",
                img_hp_found,
                "active",
                now_iso,
            ),
            # 3. Lost Wallet (Alex)
            (
                alex_id,
                "lost",
                "Brown Leather Fossil Wallet",
                "Wallets",
                "Brown genuine leather bifold wallet by Fossil. Dropped during lunch rush.",
                "Student Union Cafeteria",
                (now - timedelta(hours=14)).isoformat(timespec="seconds"),
                "Worn corner stitching, brass Fossil emblem on front",
                "Student ID STU-2026-4821 and green metro card inside",
                img_wallet_lost,
                "active",
                now_iso,
            ),
            # 4. Found Wallet (Maya) -> Strong/Potential Match + demonstrates privacy redaction
            (
                maya_id,
                "found",
                "Brown Fossil Leather Wallet",
                "Wallets",
                "Found brown leather wallet near canteen tables with ID STU-2026-4821 and transit card.",
                "Cafeteria Seating Area",
                (now - timedelta(hours=10)).isoformat(timespec="seconds"),
                "Fossil brass logo, slightly worn bottom corner",
                "Student ID STU-2026-4821, green metro card, $15 cash",
                img_wallet_found,
                "active",
                now_iso,
            ),
            # 5. Lost MacBook Charger WITHOUT image (Alex) -> Demonstrates missing-signal normalization
            (
                alex_id,
                "lost",
                "Apple MacBook 67W USB-C Charger",
                "Electronics",
                "White Apple 67W USB-C power adapter with braided white charging cable.",
                "Science Building Lab 302",
                (now - timedelta(hours=20)).isoformat(timespec="seconds"),
                "Blue tape wrap near the USB-C connector tip",
                "Small initials AR written in fine marker on plug",
                "",
                "active",
                now_iso,
            ),
            # 6. Found Charger WITH image (Maya)
            (
                maya_id,
                "found",
                "Apple 67W USB-C Power Adapter",
                "Electronics",
                "White Apple laptop charger with braided USB-C cable plugged under bench.",
                "Science Building Room 304",
                (now - timedelta(hours=16)).isoformat(timespec="seconds"),
                "Blue tape wrapped near connector end",
                "Initials AR on the side of adapter",
                img_charger_found,
                "active",
                now_iso,
            ),
            # 7. Unmatched Lost HydroFlask
            (
                maya_id,
                "lost",
                "Blue HydroFlask 32oz Bottle",
                "Accessories",
                "Bright blue insulated stainless steel water bottle with black screw cap.",
                "University Gymnasium",
                (now - timedelta(days=2)).isoformat(timespec="seconds"),
                "Mountain sticker on the lower side, slight dent on base",
                "",
                img_bottle,
                "active",
                now_iso,
            ),
            # 8. Unmatched Found Textbook
            (
                alex_id,
                "found",
                "Linear Algebra Hardcover Textbook",
                "Books",
                "Blue hardcover mathematics textbook left in lecture hall row C.",
                "Engineering Auditorium",
                (now - timedelta(days=1)).isoformat(timespec="seconds"),
                "Yellow sticky notes on chapters 4 and 5",
                "Name written inside front cover",
                img_book,
                "active",
                now_iso,
            ),
        ]

        inserted_ids: list[int] = []
        for row in items_to_insert:
            cur = conn.execute(
                """
                INSERT INTO items (
                    user_id, report_type, item_name, category, description,
                    location, event_time, distinctive_characteristics,
                    private_details, image_path, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                row,
            )
            inserted_ids.append(cur.lastrowid)

    # Run the AI Matching Agent on the found items to populate initial matches & notifications
    for item_id in inserted_ids:
        run_matching_for_item(item_id)
