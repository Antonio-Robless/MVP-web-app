

# MVP Project: Hoops → Pitch, an AI NBA-to-soccer scout

**Author:** Antonio Robles — bryan77robles@gmail.com
**Repo (Bitbucket):** <https://github.com/Antonio-Robless/MVP-web-app>
**Video demo (Canvas):** <https://github.com/user-attachments/assets/238f4417-41a4-4d0d-bdab-05553310c9f6>

Type in an NBA player and an AI model scouts them and gives a soccer player comparison.

| Piece      | What                                                     | Version                 |
|------------|----------------------------------------------------------|-------------------------|
| Containers | Docker + Docker Compose (`hoops`, `db`, `ollama`)        | Compose v2              |
| Backend    | Python + Flask                                           | Python 3.12, Flask 3.1.3 |
| Database   | MongoDB (official `mongo` image) via PyMongo             | MongoDB 7.0, PyMongo 4.20.0 |
| AI         | Ollama (`ollama/ollama` image) serving Llama 3.2 3B, called over its REST API with `requests` | model `llama3.2:3b` |
| AI (optional) | Claude API through the `anthropic` Python SDK (needs a paid key) | anthropic 2.14.0, `claude-opus-5-5` |
| Frontend   | HTML, CSS, vanilla JavaScript (`fetch` for AJAX)         | no JS libraries         |
| Fonts      | Barlow + Barlow Condensed (SIL Open Font License), bundled locally | Barlow 1.408   |
| Tests      | pytest + mongomock                                       | pytest 8, mongomock 4.3.0 |

## Running

```bash
cd DockerMVP
docker compose up --build
# open http://localhost:5000
```

| Service  | URL                     | What it is                                  |
|----------|-------------------------|---------------------------------------------|
| `hoops`  | <http://localhost:5000> | Flask app: web page + REST API (`/api/...`) |
| `db`     | internal (27017)        | MongoDB (`hoopsdb.comparisons`)             |
| `ollama` | internal (11434)        | Local AI model server (Llama 3.2 3B)        |

**First run:** the `ollama` container downloads the model (~2 GB, a few
minutes). Watch it with `docker compose logs -f ollama` until it prints
`Model llama3.2:3b ready`. The model is kept in a Docker volume, so later
runs start right away. Each scouting report takes about 20–40 seconds,
because the model runs on your CPU.

Stop with `docker compose down`. Add `-v` to also delete the saved reports
and the downloaded model.

### Settings (optional)

No setup is needed. To change settings, copy the sample file and edit the copy:

```bash
cp hoops/credentials-skel.ini hoops/credentials.ini
```

| Setting             | Default                | Meaning                                  |
|---------------------|------------------------|------------------------------------------|
| `AI_PROVIDER`       | `ollama`               | `ollama` (free, local), `anthropic` (Claude API, paid key), or `mock` (sample data, no AI) |
| `OLLAMA_MODEL`      | `llama3.2:3b`          | Ollama model (also change it in `docker-compose.yml`) |

`credentials.ini` is **not committed** (it's in `.gitignore`).
`credentials-skel.ini` only holds placeholders.

## Look and feel

The page is inspired by UEFA Champions League. However, it's an
original design: no league logos or names.

- **Visuals:** an electric-blue background, a starry hero, deep navy glass
  panels, cyan highlights, and a white pill "Kick off scouting" button.
- **Report card:** a "Match report" card with a mini pitch that shows a
  glowing star at the player's soccer position. A burst of stars plays when
  a report arrives.
- **Fonts:** Barlow for text and Barlow Condensed bold italic for
  headlines. Both are free under the SIL Open Font License and bundled in
  `hoops/static/fonts/`, so nothing loads from the internet.
- **Matchday wording:** "Your squad", "Starting XI" for favorites, "Second
  opinion" to regenerate, "Release" to delete, and an "Offside!" 404 page.
- **Accessibility:** animations turn off when the system has *reduce
  motion* enabled.

## Using the app

1. Type an NBA player's name (required). You can also open **Scouting
   notes** and add height, NBA position, and play style to sharpen the match.
2. Click **Kick off scouting**. The button spins, the form locks, and a
   "Scouting…" placeholder shows up with a note that the local model can
   take up to a minute.
3. The match report shows the soccer position (also on the mini pitch), the
   comparison player and the club they're best known at, a similarity meter
   (0–100), a skill-translation table (1–10 per skill), strengths,
   challenges, and a training plan.
4. Every report shows up in **Your squad** on the right. **Every squad
   member gets a different soccer player**: nobody can be compared to a
   player who's already taken. From the squad you can:
   - search by name
   - show the **Starting XI** only, and ★ add players to it
   - rate 1–5 stars and add notes
   - **Second opinion**: ask the AI again, which always gives a different
     player
   - **Release**: delete, after a confirm dialog

   Success and error messages pop up as toasts.

### Error cases

- Empty name, a name under 2 or over 60 characters, or an unknown NBA
  position: rejected in the browser and again on the server (400)
- Rating not 1–5, `favorite` not true/false, or unknown fields in an update: 400
- Unknown or malformed report id: 404
- AI problems (model still downloading, Ollama not running, a malformed
  answer, or a bad Claude key): 502 with a readable message, shown as a toast
- Database unreachable: `/api/health` returns 503 and the page warns

## REST API

Base URL `http://localhost:5000/api`. Everything is JSON; errors are
`{"error": "message"}`.

| Method   | Endpoint                         | Does                                          | Returns |
|----------|----------------------------------|-----------------------------------------------|---------|
| `POST`   | `/comparisons`                   | Create: run the AI scout and save the report  | 201     |
| `GET`    | `/comparisons`                   | List, newest first (`?q=name&favorite=true&limit=50`) | 200 |
| `GET`    | `/comparisons/<id>`              | Get one                                       | 200     |
| `PATCH`  | `/comparisons/<id>`              | Update `notes`, `favorite`, `rating`          | 200     |
| `POST`   | `/comparisons/<id>/regenerate`   | Ask the AI again, keeping the same inputs     | 200     |
| `DELETE` | `/comparisons/<id>`              | Delete                                        | 204     |
| `GET`    | `/health`                        | Database status, AI provider, mode, model     | 200/503 |

```bash
curl -X POST localhost:5000/api/comparisons -H 'Content-Type: application/json' \
     -d '{"nba_player": "Stephen Curry", "position": "PG", "traits": "elite shooter"}'
curl -X PATCH localhost:5000/api/comparisons/<id> -H 'Content-Type: application/json' \
     -d '{"favorite": true, "rating": 5, "notes": "would be a great winger"}'
```

### Stored document

```json
{"_id": "ObjectId", "nba_player": "Stephen Curry",
 "inputs": {"height": "", "position": "PG", "traits": "elite shooter"},
 "result": {"soccer_position": "Attacking Midfielder", "comparison_player": "Lionel Messi",
            "comparison_club": "FC Barcelona", "similarity_score": 85, "summary": "...",
            "attribute_map": [{"nba_skill": "...", "soccer_skill": "...", "rating": 8}],
            "strengths": [], "challenges": [], "training_tips": []},
 "notes": "", "favorite": false, "rating": null,
 "ai_mode": "live", "model": "llama3.2:3b",
 "created_at": "ISODate", "updated_at": "ISODate"}
```

## Layout

```
DockerMVP/
  docker-compose.yml       hoops + db (MongoDB) + ollama (local AI)
  hoops/
    flask_hoops.py         Flask app: pages + REST API + MongoDB
    scout_ai.py            AI call (Ollama or Claude, structured output) + demo mode
    validation.py          input checks for create / update
    config.py              reads credentials-skel.ini, then credentials.ini
    credentials-skel.ini   placeholder settings (committed)
    templates/             index.html, 404.html
    static/css/style.css
    static/fonts/          Barlow + Barlow Condensed (OFL)
    static/js/app.js       AJAX + rendering
    test_api.py            39 tests
    Dockerfile, requirements.txt
```

## Tests

```bash
cd DockerMVP
docker compose run --rm --no-deps hoops -m pytest -q
```

or without Docker:

```bash
cd DockerMVP/hoops && pip install -r requirements.txt && pytest -q
```

The tests use `mongomock` and fake AI responses, so they don't need a
database, a running model, an API key, or a network. They cover every
endpoint, validation errors (400), not found (404), AI failures (502), the
request sent to Ollama (model, JSON schema, prompt), Ollama error handling,
clamping out-of-range AI scores, regex-safe search, the provider modes, and
the pages.

---

## Questions

### What is cool about your project?

It answers a "what if" sports fans actually argue about. Such as  what would Giannis
or Steph look like on a soccer pitch? Instead of a chatbot paragraph, the AI
returns a **structured scouting report**. A specific position, a real pro
comparison and their club, a 0–100 similarity score, a table mapping each
NBA skill to its soccer version with a 1–10 transfer rating, and a concrete
training plan. It also helps out people who want to learn more about soccer. To know 
which of their favorite NBA players resemble professional soccer players.

### What AI tool(s) did you use, and for what specific tasks?

1. **Ollama + Meta Llama 3.2 (3B), local model inference at runtime.** This
   is the app's main feature.
   - Endpoint: Ollama's REST API, `POST http://ollama:11434/api/chat`
     (inside the Compose network), called from `hoops/scout_ai.py` with
     `requests`.
   - Model: `llama3.2:3b`, `temperature` 0.6, `stream: false`.
   - Structured output: the request's `format` field is the JSON schema of
     the Pydantic model `ScoutReport`, so the model has to answer with JSON in
     exactly that shape. Pydantic then validates it, and a bad answer becomes
     a friendly "try again" error instead of a crash.
   - No repeated players: for each request, the schema's `comparison_player`
     field is an `enum` of the curated star pool (`STAR_POOL` in
     `scout_ai.py`, 65 players grouped by position) **minus the players
     already in the squad**. The model can't pick a taken or made-up player,
     and the club comes from the pool, not the model.
   - Exact system prompt:
     ```
     You are an elite cross-sport scout who has worked in both the NBA and top European soccer academies.
     Given an NBA player (plus optional extra traits), imagine that athlete switching to professional soccer (association football).

     Decide:
     - The single best soccer position for them (e.g. Goalkeeper, Center-Back, Full-Back, Defensive Midfielder, Box-to-Box Midfielder, Attacking Midfielder, Winger, Striker).
     - The closest soccer player comparison, chosen ONLY from the list of available players in the user message. Pick the one whose position and playing style fit best.
     - A similarity score from 0 to 100 for how well the athletic/playing profile matches that soccer player.
     - 4 to 6 attribute mappings: an NBA skill the player is known for, the soccer skill it translates to, and a 1-10 rating of how well it transfers.
     - 3 strengths, 3 challenges, and 4 concrete training tips for the transition.
     - A punchy 2-3 sentence scouting summary.

     Base the analysis on the player's real, well-known physical profile and playing style. If you do not recognize the name,
     treat it as an unknown prospect and rely on the extra traits provided, and say so in the summary. Keep every list item under 20 words.
     ```
   - User message template (lines show up only when filled in):
     ```
     NBA player: {name}
     Height: {height}
     NBA position: {position}
     Extra traits from the user: {traits}

     Available comparison players (choose exactly one, spelled exactly as shown):
     Goalkeeper: Gianluigi Buffon, Manuel Neuer, ...
     Centre-back: Virgil van Dijk, Paolo Maldini, ...
     ... (one line per position, taken players removed)

     Produce the scouting report.
     ```
   - The same prompt and schema also work with the **Claude API**
     (`client.messages.parse(...)`, model `claude-opus-5-5`) if
     `AI_PROVIDER = anthropic` and a paid key is set. I built that first, but
     switched the default to Ollama because the Claude API needs paid credits.
2. **Claude Code (Anthropic's coding assistant), development.** I used it to
   plan the architecture of the project. I then reviewed it and integrated it.

### What did you learn by applying the code / building the project?

- Docker Compose with three services: reaching MongoDB and Ollama by service
  name (`db`, `ollama`), using a healthcheck plus `depends_on: condition:
  service_healthy` so Flask doesn't start before Mongo is ready and named
  volumes so the data and the 2 GB model survive restarts.
- Running an open-source LLM locally and the tradeoff that comes with it. Such
  as free and private, but slower (CPU) and less accurate than a large hosted
  model.
- Designing a REST API with meaningful status codes (201, 204, 400, 404,
  502, 503) and one consistent JSON error shape.
- Getting reliable data out of an LLM. Structured outputs with a JSON
  schema beat asking for JSON in the prompt and hoping.
- Building a responsive AJAX UI without a framework: `fetch` +
  async/await, loading and disabled states, debounced search, and building
  the DOM with `textContent` so AI or user text can't inject HTML.
- Testing a database + AI app cheaply. Mongomock for the database and
  faked AI responses so the tests are fast and free.

### What were the main technical challenges? How did you solve them?

1. **Paid API credits.** The Claude API needs paid credits. *Fix:* added an
   `ollama` container that runs Llama 3.2 locally for free and made it the
   default provider, keeping Claude as an option behind one setting.
2. **Inconsistent AI output.** Free-text answers changed format between
   calls and broke the page. *Fix:* structured outputs (a JSON schema from a
   Pydantic model), Pydantic validation, and server-side clamping of scores
   (0–100, 1–10) as a second check.
3. **The small local model's player picks.** Three problems with the
   comparison player:
   - **Repeats:** three different NBA players all got Cristiano Ronaldo during intial testing.
   - **Made-up or obscure names:** sometimes the player didn't exist or
     wasn't well known.
   - **Wrong clubs:** "Ronaldo, Juventus" instead of Real Madrid. "Messi,
     FC Barcelona" also looked wrong since he plays for Inter Miami now and
     the model's knowledge stops at its training cutoff.

   *Fix:* a curated pool of 65 famous players grouped by position, each with
   the club they're **best known for**. For every request, the JSON schema
   gives `comparison_player` an `enum` of the pool minus the players already
   in the squad. The model physically can't repeat a player or invent one.
   The club comes from the pool, and the page labels it "Best known at …".
   **Second opinion** also excludes the report's current player, so it
   always gives a new one. (Older reports that stored "Name, Club" in one
   field are matched by the name part.)
4. **The first run has to download a 2 GB model, and every answer takes
   20–40 seconds on CPU.** *Fix:* the `ollama` container pulls the model
   automatically into a volume, the API returns "model is still downloading,
   try again" instead of failing silently and the UI shows a skeleton
   card, rotating status text, and a "this can take up to a minute" note.
5. **`ObjectId` and `datetime` aren't JSON-serializable.** *Fix:* a
   `_serialize()` helper turns `_id` into a string `id` and dates into
   ISO-8601 strings; bad ids return 404 instead of crashing.
6. **History came back in random order when two reports were saved in the
   same millisecond** (a failing test caught it). *Fix:* sort by
   `created_at` and then by `_id` as a tie-breaker.
7. **Search input goes into a MongoDB `$regex`.** *Fix:* `re.escape()` it,
   so input like `.*` is treated as plain text (there's a test for it).
