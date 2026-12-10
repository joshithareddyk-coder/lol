"""Intelligent multi-signal AI Matching Engine for FINDORA."""
from __future__ import annotations

import math
import re
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from .config import (
    MATCH_WEIGHTS,
    POTENTIAL_MATCH_THRESHOLD,
    STRONG_MATCH_THRESHOLD,
)

_STOPWORDS = {
    "a", "an", "the", "is", "it", "in", "on", "at", "to", "for", "of", "with",
    "and", "or", "my", "i", "was", "were", "has", "have", "had", "this", "that",
    "near", "around", "inside", "outside", "lost", "found", "item", "very", "some",
    "small", "large", "medium", "color", "colored", "looks", "like", "left",
}

_COLORS = {
    "black", "white", "silver", "gray", "grey", "blue", "navy", "red", "crimson",
    "maroon", "green", "olive", "yellow", "gold", "golden", "rose", "pink",
    "purple", "violet", "brown", "tan", "beige", "orange", "teal", "cyan",
    "matte", "glossy", "transparent", "clear", "dark", "light",
}

_BRANDS = {
    "apple", "iphone", "ipad", "macbook", "airpods", "samsung", "galaxy", "sony",
    "dell", "hp", "lenovo", "asus", "acer", "nike", "adidas", "puma", "fossil",
    "gucci", "coach", "rayban", "ray-ban", "hydroflask", "yeti", "logitech",
    "anker", "jbl", "bose", "canon", "nikon", "casio", "seiko", "rolex",
    "herschel", "jansport", "northface", "bellroy", "ridge", "kindle", "garmin",
}

_MATERIALS = {
    "leather", "faux", "metal", "metallic", "aluminum", "aluminium", "steel",
    "stainless", "plastic", "canvas", "denim", "fabric", "cotton", "wool",
    "glass", "silicone", "rubber", "wood", "wooden", "nylon", "mesh", "velvet",
    "hardcover", "paperback", "cardboard",
}

_LOCATION_SYNONYMS: list[set[str]] = [
    {"library", "reading", "study", "archive", "bookstack"},
    {"cafeteria", "canteen", "dining", "food", "cafe", "coffee", "bistro"},
    {"gym", "gymnasium", "fitness", "sports", "athletic", "stadium"},
    {"parking", "garage", "lot", "carpark"},
    {"auditorium", "lecture", "hall", "theater", "theatre", "seminar"},
    {"lab", "laboratory", "workshop", "makerspace"},
    {"dorm", "dormitory", "hostel", "residence"},
    {"union", "student", "center", "centre", "commons", "lobby", "atrium"},
]

_LOCATION_ABBREVS = {
    "bldg": "building",
    "lib": "library",
    "caf": "cafeteria",
    "fl": "floor",
    "flr": "floor",
    "rm": "room",
    "dept": "department",
    "ctr": "center",
    "st": "street",
    "ave": "avenue",
    "lvl": "level",
}

_RELATED_CATEGORIES: dict[str, set[str]] = {
    "Wallets": {"Accessories", "ID Cards"},
    "ID Cards": {"Wallets", "Accessories"},
    "Accessories": {"Wallets", "Electronics", "Clothing", "ID Cards"},
    "Electronics": {"Accessories"},
    "Clothing": {"Accessories"},
    "Books": {"Others"},
    "Others": {"Books", "Accessories"},
}


def _stem_token(token: str) -> str:
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 4 and token.endswith("ing"):
        return token[:-3]
    if len(token) > 3 and token.endswith("ed"):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _tokenize(text: str) -> list[str]:
    raw_tokens = re.findall(r"[a-z0-9-]+", (text or "").lower())
    tokens: list[str] = []
    for tok in raw_tokens:
        tok = tok.strip("-")
        if len(tok) < 2 or tok in _STOPWORDS:
            continue
        tokens.append(_stem_token(tok))
    return tokens


def _cosine_similarity(vec_a: dict[str, float], vec_b: dict[str, float]) -> float:
    if not vec_a or not vec_b:
        return 0.0
    common = set(vec_a.keys()) & set(vec_b.keys())
    dot = sum(vec_a[k] * vec_b[k] for k in common)
    norm_a = math.sqrt(sum(v * v for v in vec_a.values()))
    norm_b = math.sqrt(sum(v * v for v in vec_b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def compute_description_similarity(lost: dict[str, Any], found: dict[str, Any]) -> dict[str, Any]:
    """Compare item names, descriptions, and distinctive characteristics."""
    lost_text = " ".join([
        lost.get("item_name", ""),
        lost.get("description", ""),
        lost.get("distinctive_characteristics", ""),
    ]).strip()
    found_text = " ".join([
        found.get("item_name", ""),
        found.get("description", ""),
        found.get("distinctive_characteristics", ""),
    ]).strip()

    if not lost_text or not found_text:
        return {"score": 0.0, "available": False, "reason": "Insufficient text to compare."}

    # Build weighted term frequency vectors (name & distinctive traits weighted 1.5x)
    def build_vec(item: dict[str, Any]) -> dict[str, float]:
        vec: dict[str, float] = {}
        for tok in _tokenize(item.get("item_name", "")):
            vec[tok] = vec.get(tok, 0.0) + 1.6
        for tok in _tokenize(item.get("description", "")):
            vec[tok] = vec.get(tok, 0.0) + 1.0
        for tok in _tokenize(item.get("distinctive_characteristics", "")):
            vec[tok] = vec.get(tok, 0.0) + 1.5
        return vec

    vec_lost = build_vec(lost)
    vec_found = build_vec(found)

    cos_sim = _cosine_similarity(vec_lost, vec_found)
    set_lost = set(vec_lost.keys())
    set_found = set(vec_found.keys())
    overlap = sorted(set_lost & set_found)
    jaccard = len(overlap) / max(1, len(set_lost | set_found))

    # Attribute matching (colors, brands, materials)
    raw_lost = set(re.findall(r"[a-z0-9-]+", lost_text.lower()))
    raw_found = set(re.findall(r"[a-z0-9-]+", found_text.lower()))

    matched_colors = sorted((raw_lost & raw_found) & _COLORS)
    matched_brands = sorted((raw_lost & raw_found) & _BRANDS)
    matched_materials = sorted((raw_lost & raw_found) & _MATERIALS)

    # Check color conflict if both specify colors and none match
    lost_colors = raw_lost & _COLORS
    found_colors = raw_found & _COLORS
    color_bonus = 0.0
    if matched_colors:
        color_bonus += 0.12
    elif lost_colors and found_colors and not (lost_colors & found_colors):
        color_bonus -= 0.12

    if matched_brands:
        color_bonus += 0.15
    if matched_materials:
        color_bonus += 0.08

    # Name similarity helps catch short titles
    name_seq = SequenceMatcher(
        None,
        lost.get("item_name", "").lower(),
        found.get("item_name", "").lower(),
    ).ratio()

    combined = (0.55 * cos_sim) + (0.20 * jaccard) + (0.25 * name_seq) + color_bonus
    score = round(max(0.0, min(100.0, combined * 100.0)), 1)

    reasons: list[str] = []
    if overlap:
        reasons.append(f"Shared keywords: {', '.join(overlap[:6])}")
    if matched_brands:
        reasons.append(f"Matching brand: {', '.join(matched_brands)}")
    if matched_colors:
        reasons.append(f"Matching color: {', '.join(matched_colors)}")
    if matched_materials:
        reasons.append(f"Matching material: {', '.join(matched_materials)}")
    if not reasons:
        reasons.append("Low textual overlap between descriptions")

    return {
        "score": score,
        "available": True,
        "matched_keywords": overlap[:10],
        "matched_colors": matched_colors,
        "matched_brands": matched_brands,
        "matched_materials": matched_materials,
        "reason": "; ".join(reasons),
    }


def _image_pixels(img: Image.Image) -> list[Any]:
    if hasattr(img, "get_flattened_data"):
        return list(img.get_flattened_data())
    return list(img.getdata())


def _dhash(img: Image.Image, hash_size: int = 8) -> int:
    gray = ImageOps.exif_transpose(img).convert("L").resize(
        (hash_size + 1, hash_size), Image.Resampling.LANCZOS
    )
    pixels = _image_pixels(gray)
    bits = 0
    for row in range(hash_size):
        row_start = row * (hash_size + 1)
        for col in range(hash_size):
            bits = (bits << 1) | (1 if pixels[row_start + col] > pixels[row_start + col + 1] else 0)
    return bits


def _color_histogram(img: Image.Image, bins_per_channel: int = 4) -> list[float]:
    rgb = ImageOps.exif_transpose(img).convert("RGB").resize((64, 64), Image.Resampling.BILINEAR)
    step = 256 // bins_per_channel
    hist = [0.0] * (bins_per_channel ** 3)
    for r, g, b in _image_pixels(rgb):
        idx = (r // step) * (bins_per_channel ** 2) + (g // step) * bins_per_channel + (b // step)
        hist[idx] += 1.0
    return hist


def _grid_vector(img: Image.Image) -> list[float]:
    rgb = ImageOps.exif_transpose(img).convert("RGB").resize((8, 8), Image.Resampling.BILINEAR)
    vec: list[float] = []
    for r, g, b in _image_pixels(rgb):
        vec.extend([r / 255.0, g / 255.0, b / 255.0])
    return vec


def _vec_cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def compute_image_similarity(
    lost_image_path: str,
    found_image_path: str,
) -> dict[str, Any]:
    """Compare two item images using dHash, color histogram, and spatial grid similarity."""
    if not lost_image_path or not found_image_path:
        return {
            "score": None,
            "available": False,
            "reason": "Image not provided for both reports; score normalized over remaining signals.",
        }

    p_lost = Path(lost_image_path)
    p_found = Path(found_image_path)
    if not p_lost.is_file() or not p_found.is_file():
        return {
            "score": None,
            "available": False,
            "reason": "One or both image files unavailable; score normalized over remaining signals.",
        }

    try:
        with Image.open(p_lost) as img_a, Image.open(p_found) as img_b:
            hash_a = _dhash(img_a)
            hash_b = _dhash(img_b)
            hamming = (hash_a ^ hash_b).bit_count()
            dhash_sim = 1.0 - (hamming / 64.0)

            hist_sim = _vec_cosine(_color_histogram(img_a), _color_histogram(img_b))
            grid_sim = _vec_cosine(_grid_vector(img_a), _grid_vector(img_b))
    except Exception:
        return {
            "score": None,
            "available": False,
            "reason": "Could not decode image for comparison; score normalized.",
        }

    combined = (0.40 * dhash_sim) + (0.35 * hist_sim) + (0.25 * grid_sim)
    score = round(max(0.0, min(100.0, combined * 100.0)), 1)

    return {
        "score": score,
        "available": True,
        "dhash_similarity": round(dhash_sim * 100.0, 1),
        "color_similarity": round(hist_sim * 100.0, 1),
        "structure_similarity": round(grid_sim * 100.0, 1),
        "reason": (
            f"Visual similarity {score}% (color palette {round(hist_sim * 100)}%, "
            f"perceptual structure {round(dhash_sim * 100)}%)"
        ),
    }


def _normalize_location(loc: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", (loc or "").lower())
    return [_LOCATION_ABBREVS.get(t, t) for t in tokens if len(t) >= 2]


def compute_location_similarity(lost_loc: str, found_loc: str) -> dict[str, Any]:
    """Compare lost and found locations using token overlap, zone synonyms, and fuzzy match."""
    if not lost_loc or not found_loc:
        return {"score": None, "available": False, "reason": "Location missing."}

    a_clean = lost_loc.strip().lower()
    b_clean = found_loc.strip().lower()
    if a_clean == b_clean:
        return {"score": 100.0, "available": True, "reason": f"Exact location match ({found_loc})"}

    tokens_a = set(_normalize_location(lost_loc))
    tokens_b = set(_normalize_location(found_loc))
    shared = tokens_a & tokens_b

    # Check zone synonyms (e.g., Cafeteria <-> Canteen)
    synonym_match = False
    for group in _LOCATION_SYNONYMS:
        if (tokens_a & group) and (tokens_b & group):
            synonym_match = True
            break

    jaccard = len(shared) / max(1, len(tokens_a | tokens_b))
    seq_ratio = SequenceMatcher(None, a_clean, b_clean).ratio()

    if a_clean in b_clean or b_clean in a_clean:
        score = max(85.0, seq_ratio * 100.0)
        reason = f"Same primary area ('{lost_loc}' vs '{found_loc}')"
    elif shared:
        base = 55.0 + (jaccard * 40.0) + (10.0 if synonym_match else 0.0)
        score = min(96.0, base)
        reason = f"Nearby/shared location terms: {', '.join(sorted(shared))}"
    elif synonym_match:
        score = 72.0
        reason = f"Related campus/venue zone ('{lost_loc}' ~ '{found_loc}')"
    else:
        score = seq_ratio * 45.0
        reason = f"Different reported locations ('{lost_loc}' vs '{found_loc}')"

    return {"score": round(score, 1), "available": True, "reason": reason}


def _parse_iso_datetime(value: str) -> datetime | None:
    if not value:
        return None
    cleaned = value.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is not None:
            dt = dt.replace(tzinfo=None)
        return dt
    except ValueError:
        return None


def compute_time_similarity(lost_time: str, found_time: str) -> dict[str, Any]:
    """Compare lost and found timestamps with logical ordering and decay."""
    dt_lost = _parse_iso_datetime(lost_time)
    dt_found = _parse_iso_datetime(found_time)
    if not dt_lost or not dt_found:
        return {"score": None, "available": False, "reason": "Timestamp missing or unparseable."}

    delta_hours = (dt_found - dt_lost).total_seconds() / 3600.0

    # Found significantly before lost is logically incompatible
    if delta_hours < -2.0:
        if delta_hours >= -24.0:
            score = 15.0
        else:
            score = 0.0
        return {
            "score": score,
            "available": True,
            "delta_hours": round(delta_hours, 1),
            "reason": f"Found timestamp is {abs(round(delta_hours, 1))}h before reported lost time",
        }

    abs_hours = abs(delta_hours)
    if abs_hours <= 2:
        score = 100.0
    elif abs_hours <= 6:
        score = 92.0
    elif abs_hours <= 24:
        score = 82.0
    elif abs_hours <= 48:
        score = 70.0
    elif abs_hours <= 72:
        score = 58.0
    elif abs_hours <= 168:
        score = 40.0
    elif abs_hours <= 336:
        score = 22.0
    else:
        score = 10.0

    if abs_hours < 1:
        time_label = f"{int(abs_hours * 60)} minutes"
    elif abs_hours < 48:
        time_label = f"{round(abs_hours, 1)} hours"
    else:
        time_label = f"{round(abs_hours / 24.0, 1)} days"

    return {
        "score": score,
        "available": True,
        "delta_hours": round(delta_hours, 1),
        "reason": f"Found {time_label} after reported loss (logically compatible)",
    }


def compute_category_similarity(lost_cat: str, found_cat: str) -> dict[str, Any]:
    """Compare item categories with exact and adjacent-category awareness."""
    if not lost_cat or not found_cat:
        return {"score": None, "available": False, "reason": "Category missing."}

    if lost_cat.strip().lower() == found_cat.strip().lower():
        return {"score": 100.0, "available": True, "reason": f"Exact category match ({lost_cat})"}

    related = _RELATED_CATEGORIES.get(lost_cat, set())
    if found_cat in related:
        return {
            "score": 45.0,
            "available": True,
            "reason": f"Related categories ({lost_cat} / {found_cat})",
        }

    return {
        "score": 0.0,
        "available": True,
        "reason": f"Different categories ({lost_cat} vs {found_cat})",
    }


def classify_score(score: float) -> str:
    """Classify match score into Strong Match, Potential Match, or Low Confidence."""
    if score >= STRONG_MATCH_THRESHOLD:
        return "Strong Match"
    if score >= POTENTIAL_MATCH_THRESHOLD:
        return "Potential Match"
    return "Low Confidence"


def evaluate_match(lost_item: dict[str, Any], found_item: dict[str, Any]) -> dict[str, Any]:
    """Compute the full weighted, normalized AI match score and explanation."""
    signals = {
        "description": compute_description_similarity(lost_item, found_item),
        "image": compute_image_similarity(
            lost_item.get("image_path", ""),
            found_item.get("image_path", ""),
        ),
        "location": compute_location_similarity(
            lost_item.get("location", ""),
            found_item.get("location", ""),
        ),
        "time": compute_time_similarity(
            lost_item.get("event_time", ""),
            found_item.get("event_time", ""),
        ),
        "category": compute_category_similarity(
            lost_item.get("category", ""),
            found_item.get("category", ""),
        ),
    }

    available_weight = sum(
        MATCH_WEIGHTS[name] for name, sig in signals.items() if sig["available"]
    )
    if available_weight <= 0:
        total_score = 0.0
    else:
        weighted_sum = sum(
            (sig["score"] or 0.0) * MATCH_WEIGHTS[name]
            for name, sig in signals.items()
            if sig["available"]
        )
        total_score = round(weighted_sum / available_weight, 1)

    classification = classify_score(total_score)

    breakdown: dict[str, Any] = {}
    reasons: list[str] = []
    for name, sig in signals.items():
        base_w = MATCH_WEIGHTS[name]
        effective_w = round((base_w / available_weight) * 100, 1) if (sig["available"] and available_weight > 0) else 0.0
        breakdown[name] = {
            "score": sig["score"],
            "available": sig["available"],
            "base_weight_pct": round(base_w * 100, 1),
            "effective_weight_pct": effective_w,
            "reason": sig["reason"],
        }
        if sig["available"] and (sig["score"] or 0) >= 60:
            reasons.append(sig["reason"])

    if not signals["image"]["available"]:
        reasons.append("Normalized without image signal (missing photo on one or both reports)")

    return {
        "total_score": total_score,
        "classification": classification,
        "normalized_over_pct": round(available_weight * 100, 1),
        "score_breakdown": breakdown,
        "explanation": {
            "summary": f"{classification} ({total_score}%) based on {round(available_weight * 100)}% available signal weight.",
            "reasons": reasons or ["Partial overlap across available signals."],
            "matched_keywords": signals["description"].get("matched_keywords", []),
            "matched_colors": signals["description"].get("matched_colors", []),
            "matched_brands": signals["description"].get("matched_brands", []),
        },
    }
