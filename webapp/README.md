# Parts catalogue (website + backend)

> **Status: hackathon prototype.** Parts marked "Example data" have placeholder numbers.

## What this is

The website side of Actuate: a Thingiverse-style catalogue of robot parts
(boards, sensors, motors, ...) that are ready to use in MuJoCo.

- **People** browse parts, see specs, prices and where to buy them, upload new parts,
  review uploads, tune sensor profiles with sliders, and inspect parts in 3D.
- **Programs** (the desktop app in `desktop/`, an AI agent via MCP) use the same parts
  through this API, for example `GET /api/parts/hc-sr04/bundle`.

MuJoCo itself has no API; it's a library on the user's computer. This backend is the
API, and it serves the files that get loaded into MuJoCo.

## Run the catalogue locally

Install [uv](https://docs.astral.sh/uv/). The backend requires Python 3.12 or newer. From the repository root, run:

```sh
cd webapp/backend
uv sync
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Keep this terminal open. The same process serves the [website](http://localhost:8000) and [API docs](http://localhost:8000/docs). Check startup at [API health](http://localhost:8000/api/health), which returns `"status": "ok"`. Run `uv run pytest -q` from `webapp/backend` to test the backend.

### Database and local files

SQLite runs inside the backend process. On first start, the backend creates its tables and seeds the catalogue from `desktop/catalog.json` and the example parts. Restarting the backend reopens the same database.

| Path from the repository root | Contents |
| --- | --- |
| `webapp/backend/data/catalogue.db` | Catalogue parts, reviews, profiles, and other backend records |
| `webapp/backend/data/media/` | Uploaded pictures and cached vendor photos |
| `webapp/backend/data/files/` | Uploaded part files, such as STEP models |

Keep these together when moving or backing up a catalogue. To reuse the same catalogue from another checkout, set `CATALOGUE_DATA_DIR` to the absolute path to that existing `data` directory before starting the backend. An empty directory starts a fresh catalogue. The backend fetches vendor photos and prices in the background by default. Set `CATALOGUE_FETCH_PICTURES=0` before launch if you want to use the images already on disk.

## Save a catalogue part to a desktop project

Start Actuate and open the destination project. On any part page, click **Add to Component library**. The page confirms the save and names the project. If no project is open, choose one from the Projects screen and try again. The desktop saves the bundle under **Component library → Saved from catalogue**. From there, add parts to the project shopping cart or open the live vendor listing. The Simulation tab lets you attach compatible items from the cart.

## What you can do on the website

| Page | What it does |
| --- | --- |
| Home `#/` | Intro, rotating MuJoCo renders, catalogue sections, Workflow, About |
| Catalogue `#/parts` | Search, filter, sort by price or rating; pictures, price ranges, stars |
| Part `#/part/<id>` | Vendors (cheapest first, real shop prices marked), specs, behaviour, MuJoCo check, model/STEP/bundle downloads, ratings and comments |
| Upload `#/upload` | Add a part with a photo, MuJoCo model and STEP file. **Fill with example part** loads a complete example (Sharp GP2Y0A21 IR sensor) |
| Review `#/review` | Approve or reject uploads. Each shows its MuJoCo check; a failing model can't be approved |
| Profile `#/part/<id>/profile` | Sliders for range, noise, bias, delay, update rate and dropouts, with a live ideal-vs-realistic chart. Save named profiles |
| Inspect `#/inspect/<id>` or `#/inspect/robot-car` | 3D view computed by MuJoCo: step through sensors (beam cone, where the reading comes from, live reading), joint axes, sliders that move joints/actuators |

The robot car in the inspector is assembled from catalogue parts (TT motors, wheels, IR
sensors, HC-SR04, Uno) with `mujoco.MjSpec.attach`, the same way users and agents will.

## The MuJoCo check

Every uploaded model is checked (`app/modelcheck.py`):

- **Full MJCF model:** must compile, and must mount on a moving test robot (so no floors
  or world-only objects inside a part).
- **Sensor fragment** (like the desktop app's HC-SR04, a `<sensor>` that names a site):
  compiled on a test robot that provides those sites.
- **Board profile** (`.json`, like the Uno): must be a valid JSON object.

Approval is refused if the check fails.

## Reviewer key

Set `CATALOGUE_REVIEWER_KEY=something` before starting the server to require that key
for approving, rejecting and changing published parts. The review page asks for it.
Without it anyone can review, which is fine on your own laptop. (A lightweight stand-in
for logins.)

## Agents (MCP)

`backend/mcp_server.py` gives an AI agent five tools: `search_parts`, `get_part`,
`get_part_bundle`, `list_profiles`, `inspect_part`. The repository's `.mcp.json`
registers it for Claude Code automatically; it needs the catalogue server running.

## API

| Endpoint | What it does |
| --- | --- |
| `GET /api/health` | Status, MuJoCo version, whether a reviewer key is required |
| `GET /api/parts?kind=&q=` | Approved parts |
| `GET /api/parts/{id}` | One part |
| `POST /api/parts` | Upload a part (JSON); it waits for review |
| `POST /api/parts/{id}/files` | Attach `picture`, `model` and/or `step` files (multipart) |
| `GET /api/parts/{id}/model` · `/step` | Download the MuJoCo model · CAD file |
| `GET /api/parts/{id}/check` | Run the MuJoCo check again |
| `GET /api/parts/{id}/bundle` | Model + behaviour + profile in one file (`pid-part/1`), for simulators |
| `GET /api/review` | Parts waiting for review |
| `POST /api/parts/{id}/approve` · `DELETE /api/parts/{id}` | Approve · reject (reviewer) |
| `GET`/`POST /api/parts/{id}/reviews` | Ratings and comments |
| `GET`/`POST /api/parts/{id}/profiles` | Sensor profiles (default + saved) |
| `GET /api/parts/{id}/inspect?qpos=` | Part on a test robot, computed by MuJoCo |
| `GET /api/assemblies/robot-car/inspect?qpos=` | The robot car built from catalogue parts |
| `POST /api/parts/{id}/images/from-vendors` | Fetch shop pictures and real prices |
| `GET /api/parts/{id}/image?w=` | A picture as PNG (for the desktop app) |

## Shop pictures and prices

Product pages (not store searches) give us the main product photo (`og:image`, Amazon's
main image, or structured data) and, where listed, the real price. Real prices are marked
"shop price"; prices in different currencies are shown as separate ranges. Amazon pages
often block automated requests and don't expose prices. Shop photos belong to the shops:
fine for a hackathon demo, check terms before a public launch.

## Example upload files

`frontend/examples/` has a complete example part: `gp2y0a21.json` (details),
`gp2y0a21.xml` (MuJoCo model), `gp2y0a21.png` (photo, rendered with MuJoCo) and
`gp2y0a21.step` (a simplified box body, made by `scripts/make_example_step.py`).

## Still to do

- [ ] Real data: real prices for the store-search vendors, product links for the parts
      without photos (L298N, ESP32 DevKit, TCRT5000, PLA, M3 kit), calibrated noise values
- [ ] Logins with real accounts (the reviewer key is a stand-in)
- [ ] Hosting, so the whole team shares one catalogue, and a hosted database (e.g. Supabase)
- [ ] Desktop simulation of parts beyond the Uno + HC-SR04 (simulation side)
- [ ] Confirm Alloy's log format with the Alloy team
