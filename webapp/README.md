# Parts catalogue (web backend)

> **Status: early draft.** The plan below is tentative and will change as the team decides.

## What this is

The website side of PID Payloads: a Thingiverse-style catalogue of robot parts
(boards, sensors, motors, ...) that are ready to use in MuJoCo.

- **People** browse parts, see specs and where to buy them, and upload new parts.
- **Programs** (the desktop app in `desktop/`, or an AI agent) fetch the same parts
  through this API, for example `GET /api/parts/hc-sr04`.

MuJoCo itself has no API; it is a library that runs on the user's computer. This
backend is the API, and it serves the files that get loaded into MuJoCo.

## Run it

Needs [uv](https://docs.astral.sh/uv/). From `webapp/backend`:

```bash
uv sync
uv run uvicorn app.main:app --reload
```

Open <http://localhost:8000> for the catalogue website, or <http://localhost:8000/docs>
to try every API endpoint in the browser.
Run the tests with `uv run pytest -q`.

On first start the database (`backend/data/catalogue.db`, not committed) is filled
from `desktop/catalog.json` plus **dummy parts** (`backend/app/dummy_parts.py`, made-up
prices, labelled "Example data" on the site). Delete the file to reset it.

The website is plain HTML/CSS/JS in `frontend/` (no build step); the backend serves it.
Pages: home (`#/`), catalogue (`#/parts`), part page (`#/part/<id>`).

The preview images in `frontend/img/` are rendered with MuJoCo. The robot car is
assembled from the catalogue's own part models. To re-render them:
`uv run python ../scripts/render_previews.py` (from `webapp/backend`).

## API (v0)

| Endpoint | What it does |
| --- | --- |
| `GET /api/health` | Server status and MuJoCo version |
| `GET /api/parts?kind=&q=` | Approved parts; filter by kind or search |
| `GET /api/parts/{id}` | One part: specs, behaviour, vendors |
| `GET /api/parts/{id}/model` | Download the part's simulation model file |
| `POST /api/parts` | Upload a part; it waits for review |
| `GET /api/review` | Parts waiting for review |
| `POST /api/parts/{id}/approve` | Approve a part so it appears in the catalogue |
| `GET /api/parts/{id}/reviews` | Ratings and comments for a part |
| `POST /api/parts/{id}/reviews` | Rate a part 1–5 and leave a comment |
| `POST /api/parts/{id}/images/from-vendors` | Download product photos from the vendor links |
| `GET /api/parts/{id}/image?w=` | A part's picture as a PNG (for the desktop app) |

## Pictures from shop links

On a part page, **Get pictures from shop links** downloads the product photo from each vendor
link (`POST /api/parts/{id}/images/from-vendors`). It reads the page's standard `og:image` tag
(Amazon: its main product image). It works for **product pages**, not store search pages, and
some shops (Amazon especially) sometimes block it. Pictures are saved under
`backend/data/media/` (not committed). On startup the server also fetches missing shop
pictures in the background, so a fresh checkout fills them in by itself within a minute
(turn off with `CATALOGUE_FETCH_PICTURES=0`).
`GET /api/parts/{id}/image?w=300` returns any picture as a PNG; the desktop app uses it.

Shop photos belong to the shops. Fine for a hackathon demo; check terms before a public launch.

## Part format

Same fields as `desktop/catalog.json`, so the desktop app and the website share one
format. The website adds `vendors` and `approved`:

```json
{
  "id": "hc-sr04",
  "kind": "sensor",
  "name": "HC-SR04",
  "subtitle": "Ultrasonic range sensor",
  "specs": { "Model range": "0.02–4.00 m" },
  "behavior": { "min_m": 0.02, "max_m": 4.0 },
  "vendors": [{ "name": "SparkFun", "url": "https://www.sparkfun.com/products/15569", "price": null, "currency": null }],
  "model_content": "<mujoco>...</mujoco>"
}
```

## Tentative plan

**Overall aim:** make it easy to go from no robot to a simulated robot you can trust.
Parts come with accurate physical properties and sensor behaviour, so neither people
nor AI agents have to guess them.

Three pieces sharing one part format:

1. **Website / catalogue (this folder):** browse, upload and download parts, vendor
   links and prices, review before publishing, About page and an agent setup prompt.
2. **Local software (`desktop/`):** puts parts on a robot in MuJoCo, runs real Arduino
   firmware in an emulator (AVR8js), shows a viewer or runs headless, logs each run.
3. **Agent interface (planned):** an MCP server so an AI agent can search parts,
   assemble a robot, run firmware and read the log. The user's agent can also use
   Alloy's MCP server to analyse the logs.

**Review rule:** uploaded part data waits for approval. Simulation code is never
uploaded through the website; it only changes through reviewed GitHub pull requests.

### Next steps (proposed)

- [x] Catalogue website: browse, search, filter, part pages with vendors and prices
- [x] Price ranges, pictures, ratings and comments
- [ ] Replace dummy parts with real, checked ones
- [ ] Check uploaded MuJoCo models actually load before approval
- [ ] Logins, so only reviewers can approve
- [ ] STEP file uploads and sensor profile editing
- [x] Desktop app shows this catalogue (Component library → Browse shared catalogue…)
- [ ] Agent fetches parts from this API
- [ ] Confirm Alloy's log format with the Alloy team

## Open questions

- Where should visual setup live: the website, the local app, or both?
- Which MCU emulators beyond Arduino Uno / AVR8js can we support?
- What log format does Alloy accept?
