"""
Tests for the REST API and the AI module. MongoDB is replaced by mongomock
and the AI calls are replaced by fakes, so these run without Docker, a database, an AI model, or an API key.

    pytest -q
"""
import json as json_lib
import sys

import mongomock
import pytest

sys.argv = [sys.argv[0]]  # config.py reads the command line
import flask_hoops
import scout_ai

FAKE_RESULT = {
    "soccer_position": "Center-Back",
    "comparison_player": "Virgil van Dijk",
    "similarity_score": 150,  # out of range on purpose: must be clamped to 100
    "attribute_map": [{"nba_skill": "Rim protection",
                       "soccer_skill": "Aerial duels", "rating": 42}],
    "strengths": ["Tall"],
    "challenges": ["Footwork"],
    "training_tips": ["Juggle daily"],
    "summary": "Big presence.",
}

ZERO_ID = "0" * 24


@pytest.fixture
def calls():
    return []


@pytest.fixture
def client(monkeypatch, calls):
    db = mongomock.MongoClient().hoopsdb
    monkeypatch.setattr(flask_hoops, "db", db)
    monkeypatch.setattr(flask_hoops, "collection", db.comparisons)

    def fake_claude(name, inputs, choices):
        # like the real schema enum: the model can only pick an available player
        calls.append((name, inputs, choices))
        return dict(FAKE_RESULT, comparison_player=choices[0],
                    attribute_map=[dict(r) for r in FAKE_RESULT["attribute_map"]])

    monkeypatch.setattr(scout_ai, "ai_mode", lambda: "live")
    monkeypatch.setattr(scout_ai, "_live_report", fake_claude)
    flask_hoops.app.testing = True
    return flask_hoops.app.test_client()


def make(client, name="Joel Embiid", **extra):
    return client.post("/api/comparisons", json={"nba_player": name, **extra})


# ------------------------------------------------------------------ create
def test_create_returns_201_and_normalized_result(client, calls):
    res = make(client, position="c", height="7'0\"", traits="post moves")
    assert res.status_code == 201
    body = res.get_json()
    assert body["id"]
    assert body["nba_player"] == "Joel Embiid"
    assert body["inputs"]["position"] == "C"
    assert body["result"]["similarity_score"] == 100
    assert body["result"]["attribute_map"][0]["rating"] == 10
    assert body["favorite"] is False and body["rating"] is None
    assert body["ai_mode"] == "live"
    assert calls[0][0] == "Joel Embiid"
    assert body["result"]["comparison_player"] == "Gianluigi Buffon"  # first in the pool
    assert body["result"]["comparison_club"] == "Juventus"           # club comes from the pool


def test_squad_players_are_never_repeated(client, calls):
    names = [make(client, n).get_json()["result"]["comparison_player"]
             for n in ("LeBron James", "Kevin Durant", "Stephen Curry")]
    assert len(set(names)) == 3
    assert names[0] not in calls[1][2] and names[1] not in calls[2][2]  # taken names removed


@pytest.mark.parametrize("payload, msg", [
    ({}, "required"),
    ({"nba_player": "   "}, "required"),
    ({"nba_player": "A"}, "at least 2"),
    ({"nba_player": "x" * 61}, "at most 60"),
    ({"nba_player": 123}, "string"),
    ({"nba_player": "LeBron", "position": "QB"}, "position"),
])
def test_create_validation(client, payload, msg):
    res = client.post("/api/comparisons", json=payload)
    assert res.status_code == 400
    assert msg in res.get_json()["error"]


def test_create_non_json_body(client):
    res = client.post("/api/comparisons", data="nope", content_type="text/plain")
    assert res.status_code == 400


def test_ai_failure_returns_502(client, monkeypatch):
    def boom(*_):
        raise scout_ai.AIError("AI down")
    monkeypatch.setattr(scout_ai, "_live_report", boom)
    res = make(client)
    assert res.status_code == 502
    assert res.get_json()["error"] == "AI down"


# -------------------------------------------------------------------- read
def test_list_search_and_favorite_filter(client):
    a = make(client, "Stephen Curry").get_json()
    make(client, "Giannis Antetokounmpo")
    client.patch(f"/api/comparisons/{a['id']}", json={"favorite": True})

    all_items = client.get("/api/comparisons").get_json()
    assert all_items["count"] == 2
    assert all_items["items"][0]["nba_player"] == "Giannis Antetokounmpo"  # newest first

    found = client.get("/api/comparisons?q=curry").get_json()
    assert [i["nba_player"] for i in found["items"]] == ["Stephen Curry"]

    favs = client.get("/api/comparisons?favorite=true").get_json()
    assert [i["id"] for i in favs["items"]] == [a["id"]]


def test_search_escapes_regex(client):
    make(client, "Stephen Curry")
    assert client.get("/api/comparisons?q=.*").get_json()["count"] == 0


def test_get_one_and_404s(client):
    created = make(client).get_json()
    assert client.get(f"/api/comparisons/{created['id']}").get_json()["id"] == created["id"]
    assert client.get("/api/comparisons/not-an-id").status_code == 404
    assert client.get("/api/comparisons/" + ZERO_ID).status_code == 404


# ------------------------------------------------------------------ update
def test_patch_fields(client):
    created = make(client).get_json()
    res = client.patch(f"/api/comparisons/{created['id']}",
                       json={"notes": " great ", "favorite": True, "rating": 4})
    assert res.status_code == 200
    body = res.get_json()
    assert (body["notes"], body["favorite"], body["rating"]) == ("great", True, 4)


@pytest.mark.parametrize("payload", [{}, {"rating": 6}, {"rating": "5"}, {"rating": True},
                                     {"favorite": "yes"}, {"hacker": 1}])
def test_patch_validation(client, payload):
    created = make(client).get_json()
    assert client.patch(f"/api/comparisons/{created['id']}", json=payload).status_code == 400


def test_patch_missing(client):
    assert client.patch("/api/comparisons/" + ZERO_ID, json={"notes": "x"}).status_code == 404


def test_regenerate(client, calls):
    created = make(client, traits="shooter").get_json()
    res = client.post(f"/api/comparisons/{created['id']}/regenerate")
    assert res.status_code == 200
    assert len(calls) == 2 and calls[1][1]["traits"] == "shooter"
    # second opinion must be a different soccer player than before
    assert res.get_json()["result"]["comparison_player"] != created["result"]["comparison_player"]
    assert client.post("/api/comparisons/" + ZERO_ID + "/regenerate").status_code == 404


# ------------------------------------------------------------------ delete
def test_delete(client):
    created = make(client).get_json()
    assert client.delete(f"/api/comparisons/{created['id']}").status_code == 204
    assert client.get(f"/api/comparisons/{created['id']}").status_code == 404
    assert client.delete(f"/api/comparisons/{created['id']}").status_code == 404


# ------------------------------------------------------------------- other
def test_health(client):
    body = client.get("/api/health").get_json()
    assert body["database"] is True and body["ai_mode"] == "live"


def test_mock_mode(monkeypatch):
    scout_ai.configure(provider="mock")
    out = scout_ai.compare_player("Kevin Durant", {"position": "SF"})
    assert out["ai_mode"] == "mock"
    assert out["result"]["soccer_position"] == "Box-to-Box Midfielder"
    assert scout_ai.compare_player("Kevin Durant", {"position": "SF"}) == out  # deterministic
    first = out["result"]["comparison_player"]
    again = scout_ai.compare_player("Kevin Durant", {"position": "SF"}, taken=[first])
    assert again["result"]["comparison_player"] != first  # demo mode respects the squad too
    scout_ai.configure()


def test_provider_modes(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    scout_ai.configure()  # default: free local Ollama model
    assert (scout_ai.provider(), scout_ai.ai_mode(), scout_ai.model_name()) == \
        ("ollama", "live", "llama3.2:3b")
    scout_ai.configure(provider="anthropic", api_key="your-anthropic-api-key-here")
    assert scout_ai.ai_mode() == "mock"  # placeholder key -> demo mode
    scout_ai.configure(provider="anthropic", api_key="sk-real-looking")
    assert scout_ai.ai_mode() == "live"
    scout_ai.configure()


class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self._body = status, body
        self.ok = status < 400

    def json(self):
        return self._body


def test_ollama_report_parses_structured_json(monkeypatch):
    scout_ai.configure()
    sent = {}

    def fake_post(url, json=None, timeout=None):
        sent.update(url=url, body=json)
        return FakeResponse(200, {"message": {"content": json_lib.dumps(FAKE_RESULT)}})

    monkeypatch.setattr(scout_ai.requests, "post", fake_post)
    out = scout_ai.compare_player("Joel Embiid", {"position": "C"}, taken=["Paolo Maldini"])
    assert sent["url"] == "http://ollama:11434/api/chat"
    assert sent["body"]["model"] == "llama3.2:3b"
    schema = sent["body"]["format"]
    assert schema["title"] == "ScoutReport"  # JSON schema sent
    allowed = schema["properties"]["comparison_player"]["enum"]
    assert "Virgil van Dijk" in allowed and "Paolo Maldini" not in allowed  # taken player excluded
    assert "comparison_club" not in schema["properties"]  # club comes from our pool instead
    prompt = sent["body"]["messages"][1]["content"]
    assert "NBA position: C" in prompt and "Centre-back:" in prompt and "Paolo Maldini" not in prompt
    assert out["ai_mode"] == "live" and out["result"]["similarity_score"] == 100
    assert out["result"]["comparison_club"] == "Liverpool"


def test_normalize_strips_club_from_player_name():
    out = scout_ai._normalize(dict(FAKE_RESULT, comparison_player="Lionel Messi (FC Barcelona)",
                                   attribute_map=[]))
    assert out["comparison_player"] == "Lionel Messi"


@pytest.mark.parametrize("player, expected", [
    ("Cristiano Ronaldo", "Real Madrid"),
    ("lionel messi", "FC Barcelona"),  # case-insensitive
    ("Kaká", "AC Milan"),
])
def test_club_comes_from_pool(player, expected):
    out = scout_ai._normalize(dict(FAKE_RESULT, comparison_player=player,
                                   comparison_club="Wrong FC", attribute_map=[]))
    assert out["comparison_club"] == expected


def test_pool_is_unique_and_falls_back_when_exhausted():
    assert len({n.lower() for n in scout_ai.ALL_STARS}) == len(scout_ai.ALL_STARS)
    assert scout_ai.available_players(["Cristiano Ronaldo"]).count("Cristiano Ronaldo") == 0
    legacy = scout_ai.available_players(["N'Golo Kanté, Chelsea FC", "Lionel Messi (FC Barcelona)"])
    assert "N'Golo Kanté" not in legacy and "Lionel Messi" not in legacy
    assert scout_ai.available_players(scout_ai.ALL_STARS) == scout_ai.ALL_STARS  # all used: allow repeats


@pytest.mark.parametrize("response, msg", [
    (FakeResponse(404, {}), "still downloading"),
    (FakeResponse(500, {}), r"error \(500\)"),
    (FakeResponse(200, {"message": {"content": "{not json"}}), "incomplete"),
    (FakeResponse(200, {"message": {"content": "{}"}}), "incomplete"),
    (FakeResponse(200, {"message": {"content": json_lib.dumps(
        dict(FAKE_RESULT, comparison_player="Made Up Player"))}}), "incomplete"),  # not in pool
])
def test_ollama_errors(monkeypatch, response, msg):
    scout_ai.configure()
    monkeypatch.setattr(scout_ai.requests, "post", lambda *a, **k: response)
    with pytest.raises(scout_ai.AIError, match=msg):
        scout_ai.compare_player("Joel Embiid", {})


def test_ollama_not_running(monkeypatch):
    scout_ai.configure()

    def refuse(*a, **k):
        raise scout_ai.requests.ConnectionError()
    monkeypatch.setattr(scout_ai.requests, "post", refuse)
    with pytest.raises(scout_ai.AIError, match="isn't running"):
        scout_ai.compare_player("Joel Embiid", {})


def test_pages(client):
    res = client.get("/")
    assert res.status_code == 200 and b"Hoops" in res.data
    assert client.get("/static/js/app.js").status_code == 200
    assert client.get("/nope").status_code == 404
    assert client.get("/api/nope").get_json() == {"error": "Not found"}
