# Actuate

Built for the **Alloy Physical AI Hackathon**, where Actuate placed in the **top 10**.

## About

Actuate is a desktop workspace for building and testing robots in MuJoCo. Import a robot model, save parts from the shared catalogue, mount and wire supported components, then edit and run Arduino Uno firmware against the simulated robot.

## Purpose

Robot builders often choose and buy components before they can test how the parts, wiring, and firmware will work together. Actuate keeps those decisions in one project. You can compare vendors, build a parts list, and check how supported components respond in simulation before committing to a physical build.

## Run locally

From the repository root, start the catalogue backend in its own terminal. It serves the website and creates the local SQLite database on first run.

```sh
cd webapp/backend
uv sync
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open [the catalogue](http://localhost:8000) in your browser. See the [local catalogue guide](webapp/README.md#run-the-catalogue-locally) for requirements, health checks, and where the database, images, and uploads are stored.

Start the desktop in a second terminal or use **Launch Component Library.cmd** on Windows. See the [desktop setup guide](desktop/README.md) for source launch instructions and how to connect to the catalogue.
