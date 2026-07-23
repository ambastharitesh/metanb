"""Single-pass structured extraction of shopper-research attributes from a
transcript, using a cheap model (Haiku) with a forced tool call so the output
is always schema-conformant JSON.

Taxonomy was designed from a sample of real 2025 transcripts. Single-valued
classifications land as columns on `app_video_extractions`; multi-valued
mentions land as rows in `app_video_entities` (see models/extraction.py).
"""
from __future__ import annotations

from sqlalchemy import text as sa_text
from sqlalchemy.orm import Session

from app.config import settings

# Bump when the taxonomy/prompt changes materially, so re-runs are distinguishable.
EXTRACT_VERSION = "v1"

# ---- Controlled vocabularies (single-valued) ----
PURCHASE_OUTCOME = ["purchased", "not_purchased", "undecided", "already_owned", "unclear"]
PURCHASE_TYPE = ["planned", "impulse", "partially_planned", "unclear"]
BRAND_LOYALTY = ["loyal", "switching", "open", "first_time", "unclear"]
LABEL_CHOICE = ["private_label", "national_brand", "compared_both", "unclear"]
SENTIMENT = ["positive", "neutral", "negative", "mixed"]
PRICE_SENSITIVITY = ["high", "medium", "low", "unclear"]
HEALTH = ["high", "medium", "low", "none"]
MISSION = ["routine", "stock_up", "immediate_need", "exploration", "special_occasion", "unclear"]
NEW_PRODUCT = ["yes", "no", "unclear"]

# ---- Controlled vocabularies (multi-valued) ----
BRAND_ROLE = ["purchased", "considered", "rejected", "currently_owned", "competitor", "mentioned"]
DRIVERS = [
    "value_deal", "health", "brand_loyalty", "taste_flavor", "convenience", "packaging",
    "recommendation", "availability", "habit", "quality", "promotion", "variety", "ingredients",
]
BARRIERS = [
    "price_too_high", "out_of_stock", "disorganized_display", "wrong_assortment",
    "packaging_issue", "health_concern", "no_price_shown", "confusion", "quality_concern",
]
CRITERIA = ["price", "size_count", "ingredients", "flavor", "brand", "packaging", "nutrition", "value"]
EMOTIONS = [
    "excited", "frustrated", "anxious", "indifferent", "delighted", "confused",
    "satisfied", "disappointed",
]

# Single-valued fields -> (enum, column name). Kept in one place for schema + validation.
_SINGLE_FIELDS: dict[str, list[str]] = {
    "purchase_outcome": PURCHASE_OUTCOME,
    "purchase_type": PURCHASE_TYPE,
    "brand_loyalty": BRAND_LOYALTY,
    "label_choice": LABEL_CHOICE,
    "overall_sentiment": SENTIMENT,
    "price_sensitivity": PRICE_SENSITIVITY,
    "health_consciousness": HEALTH,
    "shopping_mission": MISSION,
    "new_product_interest": NEW_PRODUCT,
}


def _build_tool() -> dict:
    """The extraction tool: its input_schema is the JSON contract the model fills."""
    props: dict = {}
    for field, enum in _SINGLE_FIELDS.items():
        props[field] = {"type": "string", "enum": enum}
    props["store_zone"] = {
        "type": "string",
        "description": "Where in the store/site, if stated: e.g. endcap, shelf, "
        "refrigerator, checkout, or a named section like 'Better For You'. Empty if unknown.",
    }
    props["brands"] = {
        "type": "array",
        "description": "Every brand named. One entry per brand with its role in the decision.",
        "items": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "role": {"type": "string", "enum": BRAND_ROLE},
            },
            "required": ["name", "role"],
        },
    }
    props["products"] = {
        "type": "array",
        "description": "Specific products/variants named (e.g. 'Oral-B iO 4').",
        "items": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "role": {"type": "string", "enum": BRAND_ROLE},
            },
            "required": ["name", "role"],
        },
    }
    props["prices"] = {
        "type": "array",
        "description": "Prices mentioned, kept verbatim (e.g. '$17', '34 euros/kg', '2 for $3.50').",
        "items": {
            "type": "object",
            "properties": {
                "value": {"type": "string"},
                "product": {"type": "string", "description": "What it applies to, if clear."},
            },
            "required": ["value"],
        },
    }
    props["retailers_named"] = {
        "type": "array",
        "description": "Stores/retailers the shopper names aloud (Kroger, Costco, Albert Heijn…).",
        "items": {"type": "string"},
    }
    props["flavors"] = {"type": "array", "items": {"type": "string"}}
    props["promotions"] = {
        "type": "array",
        "description": "Deals/sales/loyalty offers mentioned (e.g. 'sale', '2 for $5', 'rewards').",
        "items": {"type": "string"},
    }
    props["occasions"] = {
        "type": "array",
        "description": "Occasions/usage contexts (Cinco de Mayo, holidays, football game, breakfast…).",
        "items": {"type": "string"},
    }
    props["purchase_drivers"] = {"type": "array", "items": {"type": "string", "enum": DRIVERS}}
    props["purchase_barriers"] = {"type": "array", "items": {"type": "string", "enum": BARRIERS}}
    props["decision_criteria"] = {"type": "array", "items": {"type": "string", "enum": CRITERIA}}
    props["attributes_valued"] = {
        "type": "array",
        "description": "Concrete product attributes the shopper cares about "
        "(resealable, low_calorie, high_protein, paraben_free, leak_proof, organic…).",
        "items": {"type": "string"},
    }
    props["emotions"] = {"type": "array", "items": {"type": "string", "enum": EMOTIONS}}

    return {
        "name": "record_shopper_attributes",
        "description": "Record the structured shopper-research attributes extracted from "
        "one shopper video transcript.",
        "input_schema": {
            "type": "object",
            "properties": props,
            "required": list(_SINGLE_FIELDS.keys()),
        },
    }


EXTRACTION_TOOL = _build_tool()

SYSTEM_PROMPT = (
    "You extract structured market-research attributes from a single shopper video "
    "transcript. Shoppers narrate what they see, consider, and buy in a store, at home, "
    "or reviewing an online ad. Transcripts may be in any language and may be noisy "
    "auto-transcriptions — infer sensibly.\n\n"
    "Rules:\n"
    "- Call the tool exactly once with your extraction. Do not add prose.\n"
    "- Only record what is supported by the transcript. Do NOT invent brands, prices, or reasons.\n"
    "- Distinguish brand roles carefully: purchased (actually chosen), considered (looked at "
    "but not chosen), rejected (explicitly dismissed), currently_owned (already uses at home), "
    "competitor (mentioned as an alternative), mentioned (context only).\n"
    "- Keep brand/product/retailer names canonical and short (e.g. 'Coca-Cola', not "
    "'a coke of 1.25 liters'). Put sizes/flavors in their own fields.\n"
    "- For multi-valued controlled lists, use only the allowed enum values; omit anything "
    "that doesn't fit rather than forcing it.\n"
    "- Use 'unclear'/'none' for single-valued fields when the transcript doesn't say.\n"
    "- Leave arrays empty when nothing applies."
)

_MAX_TRANSCRIPT_CHARS = 16000  # keep prompt bounded; >99% of transcripts are shorter


def build_params(transcript: str, model: str | None = None) -> dict:
    """The Messages API params for one extraction. Shared by the online and batch
    paths so both send an identical request."""
    text = (transcript or "").strip()[:_MAX_TRANSCRIPT_CHARS]
    return {
        "model": model or settings.ANTHROPIC_ROUTER_MODEL,
        "max_tokens": 1500,
        "system": SYSTEM_PROMPT,
        "tools": [EXTRACTION_TOOL],
        "tool_choice": {"type": "tool", "name": EXTRACTION_TOOL["name"]},
        "messages": [{"role": "user", "content": f"Transcript:\n\n{text}"}],
    }


def parse_message(message) -> tuple[dict, dict]:
    """Pull the tool input + token usage out of a completed Message (online or batch)."""
    data: dict = {}
    for block in message.content:
        if block.type == "tool_use" and block.name == EXTRACTION_TOOL["name"]:
            data = dict(block.input)
            break
    u = message.usage
    usage = {
        "in": u.input_tokens,
        "out": u.output_tokens,
        "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
        "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0,
    }
    return data, usage


def extract_one(client, transcript: str, model: str | None = None) -> tuple[dict, dict]:
    """Run one extraction synchronously. Returns (attributes_dict, usage).

    Raises on API failure so the caller can record an error row and continue.
    """
    resp = client.messages.create(**build_params(transcript, model))
    return parse_message(resp)


# ---- Normalization + persistence ----

def _clean_str(v, limit: int = 255) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s[:limit] if s else None


def _entities_from(data: dict) -> list[dict]:
    """Flatten the multi-valued parts of an extraction into entity rows."""
    out: list[dict] = []
    seen: set[tuple] = set()

    def add(attr_type: str, value, role=None):
        val = _clean_str(value)
        if not val:
            return
        key = (attr_type, val.lower(), (role or "").lower())
        if key in seen:
            return
        seen.add(key)
        out.append({"attr_type": attr_type, "value": val, "role": _clean_str(role, 64)})

    for b in data.get("brands", []) or []:
        if isinstance(b, dict):
            add("brand", b.get("name"), b.get("role"))
    for p in data.get("products", []) or []:
        if isinstance(p, dict):
            add("product", p.get("name"), p.get("role"))
    for pr in data.get("prices", []) or []:
        if isinstance(pr, dict):
            add("price", pr.get("value"), pr.get("product"))
    for r in data.get("retailers_named", []) or []:
        add("retailer", r)
    for f in data.get("flavors", []) or []:
        add("flavor", f)
    for pm in data.get("promotions", []) or []:
        add("promotion", pm)
    for oc in data.get("occasions", []) or []:
        add("occasion", oc)
    for d in data.get("purchase_drivers", []) or []:
        add("purchase_driver", d)
    for ba in data.get("purchase_barriers", []) or []:
        add("purchase_barrier", ba)
    for c in data.get("decision_criteria", []) or []:
        add("decision_criterion", c)
    for a in data.get("attributes_valued", []) or []:
        add("attribute_valued", a)
    for e in data.get("emotions", []) or []:
        add("emotion", e)
    return out


def persist(
    app_db: Session,
    video_id: int,
    data: dict,
    model: str,
    tokens_in: int,
    tokens_out: int,
) -> int:
    """Idempotently write one video's extraction + entities. Returns entity count.

    Uses REPLACE/DELETE so re-running a video overwrites cleanly. Caller commits.
    """
    single = {f: _clean_str(data.get(f), 32) for f in _SINGLE_FIELDS}
    # The model occasionally emits an empty-collection placeholder for the free-text
    # store_zone ("[]"/"{}"/"none"); treat those as "not stated".
    zone = _clean_str(data.get("store_zone"), 96)
    if zone and zone.lower() in ("[]", "{}", "none", "null", "n/a", "-"):
        zone = None
    single["store_zone"] = zone

    # Upsert the extraction row (REPLACE keeps this a single statement).
    app_db.execute(
        sa_text(
            "REPLACE INTO app_video_extractions "
            "(video_id, status, model, version, error, tokens_in, tokens_out, "
            " purchase_outcome, purchase_type, brand_loyalty, label_choice, overall_sentiment, "
            " price_sensitivity, health_consciousness, shopping_mission, store_zone, "
            " new_product_interest, raw, extracted_at) "
            "VALUES (:vid, 'ok', :model, :ver, NULL, :ti, :to, "
            " :purchase_outcome, :purchase_type, :brand_loyalty, :label_choice, :overall_sentiment, "
            " :price_sensitivity, :health_consciousness, :shopping_mission, :store_zone, "
            " :new_product_interest, :raw, NOW())"
        ),
        {
            "vid": video_id,
            "model": model,
            "ver": EXTRACT_VERSION,
            "ti": tokens_in,
            "to": tokens_out,
            "raw": _json_dump(data),
            **single,
        },
    )
    # Replace this video's entities.
    app_db.execute(
        sa_text("DELETE FROM app_video_entities WHERE video_id = :vid"), {"vid": video_id}
    )
    entities = _entities_from(data)
    if entities:
        app_db.execute(
            sa_text(
                "INSERT INTO app_video_entities (video_id, attr_type, value, role) "
                "VALUES (:vid, :attr_type, :value, :role)"
            ),
            [{"vid": video_id, **e} for e in entities],
        )
    return len(entities)


def record_error(app_db: Session, video_id: int, model: str, err: str) -> None:
    """Mark a video as processed-with-error so the backfill won't retry it forever."""
    app_db.execute(
        sa_text(
            "REPLACE INTO app_video_extractions "
            "(video_id, status, model, version, error, tokens_in, tokens_out, extracted_at) "
            "VALUES (:vid, 'error', :model, :ver, :err, 0, 0, NOW())"
        ),
        {"vid": video_id, "model": model, "ver": EXTRACT_VERSION, "err": err[:2000]},
    )


def _json_dump(data: dict) -> str:
    import json

    return json.dumps(data, ensure_ascii=False, default=str)
