"""
Hoops to Pitch: AI cross-sport scout.

Type in an NBA player; an AI model (a local Llama model through Ollama by
default, or Claude) decides what soccer position they would play,
which pro soccer player they most resemble, and how their skills carry over.
Reports are stored in MongoDB and exposed through a REST API (CRUD) that the
page calls with AJAX (fetch).
"""

import logging
import re
from datetime import datetime, timezone

import flask
from bson import ObjectId
from bson.errors import InvalidId
from flask import request
from pymongo import DESCENDING, MongoClient, ReturnDocument

import config
import scout_ai
from validation import ValidationError, validate_create, validate_patch

###
# Globals
###
app = flask.Flask(__name__)
CONFIG = config.configuration()
app.secret_key = CONFIG.SECRET_KEY
scout_ai.configure(provider=getattr(CONFIG, "AI_PROVIDER", ""),
                   api_key=getattr(CONFIG, "ANTHROPIC_API_KEY", ""),
                   model=getattr(CONFIG, "AI_MODEL", ""),
                   ollama_url=getattr(CONFIG, "OLLAMA_URL", ""),
                   ollama_model=getattr(CONFIG, "OLLAMA_MODEL", ""))

client = MongoClient("db", 27017, serverSelectionTimeoutMS=3000)
db = client.hoopsdb
collection = db.comparisons


###
# Pages
###
@app.route("/")
@app.route("/index")
def index():
    app.logger.debug("Main page entry")
    return flask.render_template("index.html")


@app.errorhandler(404)
def page_not_found(error):
    if request.path.startswith("/api/"):
        return flask.jsonify(error="Not found"), 404
    return flask.render_template("404.html"), 404


@app.errorhandler(405)
def method_not_allowed(error):
    return flask.jsonify(error="Method not allowed"), 405


###
# Helpers
###
def _now():
    return datetime.now(timezone.utc)


def _serialize(doc):
    """Mongo document -> JSON-safe dict (ObjectId and dates to strings)."""
    doc = dict(doc)
    doc["id"] = str(doc.pop("_id"))
    for key in ("created_at", "updated_at"):
        if isinstance(doc.get(key), datetime):
            doc[key] = doc[key].replace(tzinfo=timezone.utc).isoformat()
    return doc


def _oid(id_):
    try:
        return ObjectId(id_)
    except (InvalidId, TypeError):
        return None


def _error(message, status):
    return flask.jsonify(error=message), status


def _taken_players():
    """Soccer players already used in the squad, so the AI can't pick them again."""
    return [n for n in collection.distinct("result.comparison_player") if n]


@app.errorhandler(ValidationError)
def handle_validation(e):
    return _error(str(e), 400)


@app.errorhandler(scout_ai.AIError)
def handle_ai(e):
    return _error(str(e), 502)


###############
#
# REST API
#   All endpoints return JSON. Errors are {"error": "message"}.
#
###############
@app.route("/api/health")
def health():
    """Database status and AI mode (live / mock)."""
    try:
        db.command("ping")
        db_ok = True
    except Exception:
        db_ok = False
    mode = scout_ai.ai_mode()
    return flask.jsonify(status="ok" if db_ok else "degraded", database=db_ok,
                         ai_mode=mode, provider=scout_ai.provider(),
                         model=scout_ai.model_name() if mode == "live" else "mock"), \
        (200 if db_ok else 503)


@app.route("/api/comparisons", methods=["POST"])
def create_comparison():
    """Create: run the AI scout on an NBA player and store the report."""
    data = validate_create(request.get_json(silent=True))
    generated = scout_ai.compare_player(data["nba_player"], data["inputs"],
                                        taken=_taken_players())
    now = _now()
    doc = {**data, **generated, "notes": "", "favorite": False, "rating": None,
           "created_at": now, "updated_at": now}
    doc["_id"] = collection.insert_one(doc).inserted_id
    return flask.jsonify(_serialize(doc)), 201


@app.route("/api/comparisons", methods=["GET"])
def list_comparisons():
    """Read all: newest first, optional ?q=name&favorite=true&limit=50."""
    query = {}
    q = request.args.get("q", "").strip()
    if q:
        query["nba_player"] = {"$regex": re.escape(q[:60]), "$options": "i"}
    if request.args.get("favorite", "").lower() == "true":
        query["favorite"] = True
    try:
        limit = max(1, min(100, int(request.args.get("limit", 50))))
    except ValueError:
        return _error("'limit' must be an integer.", 400)
    docs = collection.find(query).sort(
        [("created_at", DESCENDING), ("_id", DESCENDING)]).limit(limit)
    items = [_serialize(d) for d in docs]
    return flask.jsonify(items=items, count=len(items))


@app.route("/api/comparisons/<id_>", methods=["GET"])
def get_comparison(id_):
    """Read one."""
    oid = _oid(id_)
    doc = collection.find_one({"_id": oid}) if oid else None
    if not doc:
        return _error("Comparison not found.", 404)
    return flask.jsonify(_serialize(doc))


@app.route("/api/comparisons/<id_>", methods=["PATCH"])
def update_comparison(id_):
    """Update notes / favorite / rating."""
    oid = _oid(id_)
    if not oid:
        return _error("Comparison not found.", 404)
    changes = validate_patch(request.get_json(silent=True))
    changes["updated_at"] = _now()
    doc = collection.find_one_and_update(
        {"_id": oid}, {"$set": changes}, return_document=ReturnDocument.AFTER)
    if not doc:
        return _error("Comparison not found.", 404)
    return flask.jsonify(_serialize(doc))


@app.route("/api/comparisons/<id_>/regenerate", methods=["POST"])
def regenerate_comparison(id_):
    """Run the AI again for the same player and inputs."""
    oid = _oid(id_)
    existing = collection.find_one({"_id": oid}) if oid else None
    if not existing:
        return _error("Comparison not found.", 404)
    # "Second opinion": exclude every squad player, including this report's
    # current one, so the new answer is always a different soccer player
    generated = scout_ai.compare_player(existing["nba_player"],
                                        existing.get("inputs", {}),
                                        taken=_taken_players())
    doc = collection.find_one_and_update(
        {"_id": oid}, {"$set": {**generated, "updated_at": _now()}},
        return_document=ReturnDocument.AFTER)
    return flask.jsonify(_serialize(doc))


@app.route("/api/comparisons/<id_>", methods=["DELETE"])
def delete_comparison(id_):
    """Delete."""
    oid = _oid(id_)
    result = collection.delete_one({"_id": oid}) if oid else None
    if not result or result.deleted_count == 0:
        return _error("Comparison not found.", 404)
    return "", 204


#############

app.debug = CONFIG.DEBUG
if app.debug:
    app.logger.setLevel(logging.DEBUG)

if __name__ == "__main__":
    try:
        collection.create_index("nba_player")
        collection.create_index([("created_at", DESCENDING)])
    except Exception:
        app.logger.warning("Could not create MongoDB indexes at startup")
    print("AI: {} ({}, {})".format(scout_ai.provider(), scout_ai.ai_mode(), scout_ai.model_name()))
    print("Opening for global access on port {}".format(CONFIG.PORT))
    app.run(port=CONFIG.PORT, host="0.0.0.0", threaded=True)
