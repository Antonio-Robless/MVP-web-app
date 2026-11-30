"""AI scouting engine: NBA player -> soccer comparison.

AI_PROVIDER in credentials.ini picks who answers:
  ollama     (default, free) a local open-source model (Llama 3.2) running in
             the `ollama` container, called over its REST API
  anthropic  the Claude API (needs a paid ANTHROPIC_API_KEY)
  mock       a deterministic fake report ("Demo mode"), no AI at all
Both real providers use structured outputs: the model must answer with JSON
matching the `ScoutReport` schema below, which pydantic then validates.

The comparison player must come from STAR_POOL, minus players already in the
user's squad. That list is put into the JSON schema as an `enum`, so the model
cannot repeat a player or invent one, and the club always comes from the pool.
"""
import hashlib
import os
import re
from typing import Literal

import requests
from pydantic import BaseModel, ValidationError, create_model

DEFAULT_PROVIDER = "ollama"
DEFAULT_OLLAMA_URL = "http://ollama:11434"
DEFAULT_OLLAMA_MODEL = "llama3.2:3b"
DEFAULT_MODEL = "claude-opus-5-5"

SYSTEM_PROMPT = """You are an elite cross-sport scout who has worked in both the NBA and top European soccer academies.
Given an NBA player (plus optional extra traits), imagine that athlete switching to professional soccer (association football).

Decide:
- The single best soccer position for them (e.g. Goalkeeper, Center-Back, Full-Back, Defensive Midfielder, Box-to-Box Midfielder, Attacking Midfielder, Winger, Striker).
- The closest soccer player comparison, chosen ONLY from the list of available players in the user message. Pick the one whose position and playing style fit best.
- A similarity score from 0 to 100 for how well the athletic/playing profile matches that soccer player.
- 4 to 6 attribute mappings: an NBA skill the player is known for, the soccer skill it translates to, and a 1-10 rating of how well it transfers.
- 3 strengths, 3 challenges, and 4 concrete training tips for the transition.
- A punchy 2-3 sentence scouting summary.

Base the analysis on the player's real, well-known physical profile and playing style. If you do not recognize the name,
treat it as an unknown prospect and rely on the extra traits provided, and say so in the summary. Keep every list item under 20 words."""


class AttributeMap(BaseModel):
    nba_skill: str
    soccer_skill: str
    rating: int


class ScoutReport(BaseModel):
    soccer_position: str
    comparison_player: str
    similarity_score: int
    attribute_map: list[AttributeMap]
    strengths: list[str]
    challenges: list[str]
    training_tips: list[str]
    summary: str


class AIError(RuntimeError):
    """Raised when the AI provider fails; routes turn this into HTTP 502."""


_settings = {
    "provider": DEFAULT_PROVIDER,
    "api_key": "",
    "model": DEFAULT_MODEL,
    "ollama_url": DEFAULT_OLLAMA_URL,
    "ollama_model": DEFAULT_OLLAMA_MODEL,
}


def _clean(value, default=""):
    return str(value or "").strip() or default


def configure(provider=None, api_key=None, model=None,
              ollama_url=None, ollama_model=None) -> None:
    """Called once by flask_hoops.py with values from credentials.ini."""
    _settings["provider"] = _clean(provider, DEFAULT_PROVIDER).lower()
    _settings["api_key"] = _clean(api_key)
    _settings["model"] = _clean(model, DEFAULT_MODEL)
    _settings["ollama_url"] = _clean(ollama_url, DEFAULT_OLLAMA_URL).rstrip("/")
    _settings["ollama_model"] = _clean(ollama_model, DEFAULT_OLLAMA_MODEL)


def provider() -> str:
    return _settings["provider"]


def _api_key() -> str:
    # credentials.ini wins; the ANTHROPIC_API_KEY env var is a fallback
    return _settings["api_key"] or os.getenv("ANTHROPIC_API_KEY", "").strip()


def ai_mode() -> str:
    """'live' when a real model will answer, 'mock' for demo data."""
    if provider() == "ollama":
        return "live"
    if provider() == "anthropic":
        key = _api_key()
        return "live" if key and not key.startswith("your-") else "mock"
    return "mock"


def model_name() -> str:
    return _settings["ollama_model"] if provider() == "ollama" else _settings["model"]


def build_user_prompt(name: str, inputs: dict, choices=None) -> str:
    lines = [f"NBA player: {name}"]
    if inputs.get("height"):
        lines.append(f"Height: {inputs['height']}")
    if inputs.get("position"):
        lines.append(f"NBA position: {inputs['position']}")
    if inputs.get("traits"):
        lines.append(f"Extra traits from the user: {inputs['traits']}")
    if choices:
        allowed = {c.lower() for c in choices}
        lines.append("")
        lines.append("Available comparison players (choose exactly one, spelled exactly as shown):")
        for group, players in STAR_POOL:
            names = [n for n, _club in players if n.lower() in allowed]
            if names:
                lines.append(f"{group}: {', '.join(names)}")
        lines.append("")
    lines.append("Produce the scouting report.")
    return "\n".join(lines)


def _clamp(n, lo, hi) -> int:
    try:
        n = int(n)
    except (TypeError, ValueError):
        n = lo
    return max(lo, min(hi, n))


# Curated comparison pool: (position group, [(player, club best known for)]).
# The model may only pick from here, and never a player already in the squad,
# so three NBA players can't all become Cristiano Ronaldo.
STAR_POOL = [
    ("Goalkeeper", [
        ("Gianluigi Buffon", "Juventus"), ("Manuel Neuer", "Bayern Munich"),
        ("Iker Casillas", "Real Madrid"), ("Petr Čech", "Chelsea"),
        ("Alisson Becker", "Liverpool"), ("Thibaut Courtois", "Real Madrid"),
        ("Peter Schmeichel", "Manchester United"), ("Oliver Kahn", "Bayern Munich"),
    ]),
    ("Centre-back", [
        ("Virgil van Dijk", "Liverpool"), ("Paolo Maldini", "AC Milan"),
        ("Sergio Ramos", "Real Madrid"), ("Franz Beckenbauer", "Bayern Munich"),
        ("Rio Ferdinand", "Manchester United"), ("John Terry", "Chelsea"),
        ("Carles Puyol", "FC Barcelona"), ("Rúben Dias", "Manchester City"),
    ]),
    ("Full-back", [
        ("Roberto Carlos", "Real Madrid"), ("Cafu", "AC Milan"),
        ("Dani Alves", "FC Barcelona"), ("Philipp Lahm", "Bayern Munich"),
        ("Marcelo", "Real Madrid"), ("Trent Alexander-Arnold", "Liverpool"),
        ("Ashley Cole", "Chelsea"), ("Alphonso Davies", "Bayern Munich"),
    ]),
    ("Defensive midfield", [
        ("N'Golo Kanté", "Chelsea"), ("Claude Makélélé", "Chelsea"),
        ("Sergio Busquets", "FC Barcelona"), ("Casemiro", "Real Madrid"),
        ("Rodri", "Manchester City"), ("Patrick Vieira", "Arsenal"),
        ("Roy Keane", "Manchester United"), ("Declan Rice", "Arsenal"),
    ]),
    ("Central midfield", [
        ("Luka Modrić", "Real Madrid"), ("Xavi", "FC Barcelona"),
        ("Andrés Iniesta", "FC Barcelona"), ("Steven Gerrard", "Liverpool"),
        ("Frank Lampard", "Chelsea"), ("Andrea Pirlo", "AC Milan"),
        ("Jude Bellingham", "Real Madrid"), ("Toni Kroos", "Real Madrid"),
    ]),
    ("Attacking midfield", [
        ("Kevin De Bruyne", "Manchester City"), ("Zinedine Zidane", "Real Madrid"),
        ("Kaká", "AC Milan"), ("Ronaldinho", "FC Barcelona"),
        ("Mesut Özil", "Arsenal"), ("Bruno Fernandes", "Manchester United"),
        ("Martin Ødegaard", "Arsenal"), ("Diego Maradona", "Napoli"),
    ]),
    ("Winger", [
        ("Lionel Messi", "FC Barcelona"), ("Cristiano Ronaldo", "Real Madrid"),
        ("Mohamed Salah", "Liverpool"), ("Neymar", "FC Barcelona"),
        ("Arjen Robben", "Bayern Munich"), ("Vinícius Júnior", "Real Madrid"),
        ("Kylian Mbappé", "Paris Saint-Germain"), ("Ryan Giggs", "Manchester United"),
        ("Bukayo Saka", "Arsenal"),
    ]),
    ("Striker", [
        ("Erling Haaland", "Manchester City"), ("Robert Lewandowski", "Bayern Munich"),
        ("Thierry Henry", "Arsenal"), ("Didier Drogba", "Chelsea"),
        ("Karim Benzema", "Real Madrid"), ("Harry Kane", "Tottenham Hotspur"),
        ("Wayne Rooney", "Manchester United"), ("Sergio Agüero", "Manchester City"),
    ]),
]
ALL_STARS = [n for _group, players in STAR_POOL for n, _club in players]
_CLUB_OF = {n.lower(): club for _group, players in STAR_POOL for n, club in players}


def available_players(taken=()) -> list:
    """Pool players not already used in the squad (falls back to all if none left)."""
    # older reports may store "N'Golo Kanté, Chelsea FC" or "Messi (Barcelona)": compare the name part only
    used = {re.split(r"[,(]", str(t))[0].strip().lower() for t in taken if t}
    return [n for n in ALL_STARS if n.lower() not in used] or list(ALL_STARS)


def report_model(choices):
    """ScoutReport whose comparison_player must be one of `choices` (JSON-schema enum)."""
    return create_model("ScoutReport", __base__=ScoutReport,
                        comparison_player=(Literal[tuple(choices)], ...))


def _normalize(report: dict) -> dict:
    # small models sometimes write "Messi (Barcelona)"; the club has its own field
    name = re.sub(r"\s*\([^)]*\)\s*$", "", report.get("comparison_player", "")).strip()
    report["comparison_player"] = name or report.get("comparison_player", "")
    report["comparison_club"] = _CLUB_OF.get(report["comparison_player"].lower(), "")
    report["similarity_score"] = _clamp(report.get("similarity_score"), 0, 100)
    for row in report.get("attribute_map", []):
        row["rating"] = _clamp(row.get("rating"), 1, 10)
    return report


def compare_player(name: str, inputs: dict, taken=()) -> dict:
    """Return {'result': {...}, 'ai_mode': 'live'|'mock', 'model': str}.

    `taken` = comparison players already in the squad; they can't be picked again.
    """
    choices = available_players(taken)
    if ai_mode() == "mock":
        return {"result": _normalize(mock_report(name, inputs, choices)), "ai_mode": "mock", "model": "mock"}
    return {"result": _normalize(_live_report(name, inputs, choices)), "ai_mode": "live", "model": model_name()}


def _live_report(name: str, inputs: dict, choices: list) -> dict:
    if provider() == "anthropic":
        return _claude_report(name, inputs, choices)
    return _ollama_report(name, inputs, choices)


def _ollama_report(name: str, inputs: dict, choices: list) -> dict:
    """Ollama /api/chat with `format` set to our JSON schema (structured output)."""
    url = f"{_settings['ollama_url']}/api/chat"
    model = report_model(choices)
    payload = {
        "model": _settings["ollama_model"],
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(name, inputs, choices)},
        ],
        "format": model.model_json_schema(),
        "stream": False,
        "options": {"temperature": 0.6},
    }
    try:
        res = requests.post(url, json=payload, timeout=300)
    except requests.ConnectionError as e:
        raise AIError("The local AI model isn't running. Start it with `docker compose up`.") from e
    except requests.Timeout as e:
        raise AIError("The local AI model took too long. Try again.") from e
    if res.status_code == 404:
        raise AIError("The AI model is still downloading (first run only). Try again in a minute.")
    if not res.ok:
        raise AIError(f"The local AI model returned an error ({res.status_code}).")
    try:
        content = res.json()["message"]["content"]
        return model.model_validate_json(content).model_dump()
    except (KeyError, ValueError, ValidationError) as e:
        raise AIError("The AI returned an incomplete report. Click Second opinion to try again.") from e


def _claude_report(name: str, inputs: dict, choices: list) -> dict:
    import anthropic

    client = anthropic.Anthropic(api_key=_api_key(), timeout=120.0)
    try:
        response = client.messages.parse(
            model=model_name(),
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": build_user_prompt(name, inputs, choices)}],
            output_format=report_model(choices),
        )
    except anthropic.AuthenticationError as e:
        raise AIError("The AI API key was rejected. Check ANTHROPIC_API_KEY in credentials.ini.") from e
    except anthropic.RateLimitError as e:
        raise AIError("The AI service is rate limited right now. Try again in a minute.") from e
    except anthropic.APIConnectionError as e:
        raise AIError("Could not reach the AI service. Check your internet connection.") from e
    except anthropic.APIStatusError as e:
        raise AIError(f"The AI service returned an error ({e.status_code}).") from e

    if response.stop_reason == "refusal":
        raise AIError("The AI declined this request. Try a different player name.")
    if response.parsed_output is None:
        raise AIError("The AI returned an unexpected response. Please try again.")
    return response.parsed_output.model_dump()


# ---------------------------------------------------------------- mock mode
_ARCHETYPES = {  # NBA position -> (soccer position, pool group, NBA skill, soccer skill)
    "C": ("Center-Back", "Centre-back", "rim protection", "aerial duels"),
    "PF": ("Defensive Midfielder", "Defensive midfield", "help defense", "ball recovery"),
    "SF": ("Box-to-Box Midfielder", "Central midfield", "two-way versatility", "box-to-box running"),
    "SG": ("Winger", "Winger", "shot creation", "cutting inside to shoot"),
    "PG": ("Attacking Midfielder", "Attacking midfield", "court vision", "through-ball passing"),
}


def mock_report(name: str, inputs: dict, choices=None) -> dict:
    """Deterministic fake report so the app is usable without any AI."""
    choices = choices or list(ALL_STARS)
    digest = int(hashlib.sha256(name.lower().encode()).hexdigest(), 16)
    position = inputs.get("position") or list(_ARCHETYPES)[digest % 5]
    soccer_pos, group, nba_skill, soccer_skill = _ARCHETYPES[position]
    group_players = [n for g, players in STAR_POOL if g == group for n, _c in players]
    comp = next((n for n in group_players if n in choices), choices[0])
    article = "an" if soccer_pos[0].lower() in "aeiou" else "a"
    return {
        "soccer_position": soccer_pos,
        "comparison_player": comp,
        "similarity_score": 60 + digest % 35,
        "attribute_map": [
            {"nba_skill": nba_skill.title(), "soccer_skill": soccer_skill.title(), "rating": 8},
            {"nba_skill": "Lateral quickness", "soccer_skill": "1v1 defending", "rating": 7},
            {"nba_skill": "Vertical leap", "soccer_skill": "Heading", "rating": 6 + digest % 4},
            {"nba_skill": "Ball handling", "soccer_skill": "First touch", "rating": 3 + digest % 3},
        ],
        "strengths": ["Elite athleticism", "High basketball IQ reads space well", "Used to big-game pressure"],
        "challenges": ["Footwork is brand new", "90-minute aerobic engine", "Offside and positional discipline"],
        "training_tips": [
            "Daily wall-pass drills for first touch",
            "Interval runs to build a 90-minute engine",
            "Watch film of your comparison player",
            "Join small-sided games to learn spacing",
        ],
        "summary": f"(Demo mode: sample data, not real AI.) {name} profiles as {article} {soccer_pos.lower()} "
        f"in the mold of {comp}. Athletic tools translate; technique needs work.",
    }
