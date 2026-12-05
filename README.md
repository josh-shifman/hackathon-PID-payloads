# Actuate

Actuate is a desktop robot simulation workspace with a shared parts catalogue.

## Run locally

From the repository root, start the catalogue backend in its own terminal. It serves the website and creates the local SQLite database on first run.

```sh
cd webapp/backend
uv sync
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open [the catalogue](http://localhost:8000) in your browser. See the [local catalogue guide](webapp/README.md#run-the-catalogue-locally) for requirements, health checks, and where the database, images, and uploads are stored.

Start the desktop in a second terminal or use **Launch Component Library.cmd** on Windows. See the [desktop setup guide](desktop/README.md) for source launch instructions and how to connect to the catalogue.
