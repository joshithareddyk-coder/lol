"""Configuration and domain constants for FINDORA."""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if os.environ.get("VERCEL"):
    DATA_DIR = Path("/tmp/findora_data")
else:
    DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "findora.db"
STATIC_DIR = BASE_DIR / "static"

DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

SECRET_KEY = os.environ.get("FINDORA_SECRET_KEY", "findora-hackathon-mvp-secret-key-2026")
TOKEN_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days

CATEGORIES = [
    "Electronics",
    "ID Cards",
    "Wallets",
    "Books",
    "Accessories",
    "Clothing",
    "Others",
]

# Matching Engine Weights (must sum to 1.0)
MATCH_WEIGHTS = {
    "description": 0.35,
    "image": 0.25,
    "location": 0.20,
    "time": 0.10,
    "category": 0.10,
}

# Classification thresholds
STRONG_MATCH_THRESHOLD = 85.0
POTENTIAL_MATCH_THRESHOLD = 65.0
MIN_PERSIST_SCORE = 45.0
