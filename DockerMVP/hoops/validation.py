"""Small, explicit validators. Each returns (clean_data, error_message)."""

NBA_POSITIONS = {"", "PG", "SG", "SF", "PF", "C"}
MAX_NAME = 60
MAX_TRAITS = 300
MAX_NOTES = 1000
MAX_HEIGHT = 20


class ValidationError(ValueError):
    pass


def _str(value, field, max_len, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValidationError(f"'{field}' must be a string.")
    value = value.strip()
    if required and not value:
        raise ValidationError(f"'{field}' is required.")
    if len(value) > max_len:
        raise ValidationError(f"'{field}' must be at most {max_len} characters.")
    return value


def validate_create(body) -> dict:
    if not isinstance(body, dict):
        raise ValidationError("Request body must be a JSON object.")
    name = _str(body.get("nba_player"), "nba_player", MAX_NAME, required=True)
    if len(name) < 2:
        raise ValidationError("'nba_player' must be at least 2 characters.")
    position = _str(body.get("position"), "position", 2).upper()
    if position not in NBA_POSITIONS:
        raise ValidationError("'position' must be one of PG, SG, SF, PF, C.")
    return {
        "nba_player": name,
        "inputs": {
            "height": _str(body.get("height"), "height", MAX_HEIGHT),
            "position": position,
            "traits": _str(body.get("traits"), "traits", MAX_TRAITS),
        },
    }


def validate_patch(body) -> dict:
    if not isinstance(body, dict) or not body:
        raise ValidationError("Request body must be a non-empty JSON object.")
    allowed = {"notes", "favorite", "rating"}
    unknown = set(body) - allowed
    if unknown:
        raise ValidationError(f"Unknown field(s): {', '.join(sorted(unknown))}. Allowed: notes, favorite, rating.")
    out = {}
    if "notes" in body:
        out["notes"] = _str(body["notes"], "notes", MAX_NOTES)
    if "favorite" in body:
        if not isinstance(body["favorite"], bool):
            raise ValidationError("'favorite' must be true or false.")
        out["favorite"] = body["favorite"]
    if "rating" in body:
        r = body["rating"]
        if r is not None and (isinstance(r, bool) or not isinstance(r, int) or not 1 <= r <= 5):
            raise ValidationError("'rating' must be an integer from 1 to 5 (or null).")
        out["rating"] = r
    return out
