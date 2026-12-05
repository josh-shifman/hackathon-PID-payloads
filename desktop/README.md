# PID Payloads robotics workspace

From this checkout, double-click **Launch Component Library.cmd**. The desktop has **Simulation**, **Component library**, **VS Code** and **Alloy Run Review** tabs. On first launch the simulation opens a stock TurtleBot3 Burger with no library hardware attached.

## Test the selected robot and get Alloy feedback

1. Open a robot in **Simulation**. To exercise the entire firmware loop, choose **Open an example… → Sensor bench demo**. For a custom assembly, apply the rangefinder mount, add the range test target, attach the Uno's compiled HEX and save its wiring. The review runs the attached binary, including when a different sketch is open in VS Code.
2. In **Alloy Run Review**, edit the thresholds and choose **Run selected robot**. The app selects checks from the assembled model and remembers the limits for that robot and sensor configuration. The example thresholds are editable project defaults. The run starts from the model's initial state and has its own simulation clock.
3. Inspect **Measurements** and **Sample log**. Click a point on the chart to open the corresponding log page. Runs retain their original thresholds in the local workspace. Switching robots or changing a threshold for the next run preserves earlier measurements.
4. In **Alloy feedback**, enter the MCP URL from your organisation's Alloy settings and choose **Connect Alloy**. Sign in in your browser. The app discovers the tools enabled for your organisation and keeps OAuth credentials in your OS credential store. **Sign out** clears those local credentials. The Australian endpoint is `https://aus.usealloy.ai/mcp`. [Alloy MCP setup](https://docs.usealloy.ai/docs/integrations/coding-agents)
5. Select a recorded run and choose **Get feedback for selected run**. The investigation automatically includes the recorded robot, selected sensor, model sensors and cameras, and each test's purpose, threshold and result. Use **Show robot, tests and sensor readings sent for investigation** to see the expectations beside timestamped readings. The range bench includes the commanded distance alongside the measured distance. Controller PWM appears separately in the run samples. Responses are saved against the originating run. To investigate an uploaded recording, choose **Export run as MCAP…**, upload it in Alloy, and enter its mission ID. Organisations exposing only report or mission reads can retrieve an existing result by its ID. If Alloy returns a job ID and advertises a status tool, that tool can retrieve its result. [Alloy recording uploads](https://docs.usealloy.ai/docs/storage/getting-started)

The source app uses the project virtual environment when available. On a fresh Windows checkout, install the optional MCP and MCAP dependencies there from the repository root:

```powershell
.\.venv\Scripts\python.exe -m pip install -r desktop/requirements-alloy.txt
```

**What gets scored.** Every run counts physics warnings. Articulated models also measure peak body displacement from the initial pose. Sensors add finite-data coverage, scalar rangefinders add return coverage, and cameras add final-frame brightness contrast. A site-bound HC-SR04 with a movable test target adds error against the 47 cm, 10 cm, 47 cm sequence. A wired Uno with compiled firmware adds near response and steady-state PWM checks. Response time is measured from the near command to the first of three consecutive samples at or below the near-duty threshold, following an active far output. Steady-state means use the final 100 ms of each phase. A missing return or missing response fails its corresponding measurement.

## Build a robot assembly

1. In **Simulation**, choose **Import robot…**. For the supplied TurtleBot3 example, extract the entire stock archive, keep its XML files and `assets` folder together and choose `scene_turtlebot3_burger.xml`. Or choose **Open an example… → Clean TurtleBot3**. MJCF and URDF imports can include a mechanism and its assets. A standalone STL or OBJ becomes a fixed body named `chassis`. Its coordinates are interpreted in metres.
2. Choose **+ Add component → HC-SR04 → Add to simulation**. Click the mounting point on the robot or select a **Parent body** and enter X, Y and Z in metres. Yaw rotates about the parent’s vertical axis. Zero yaw and pitch aim along its +X axis. Click **Apply mount**. For a repeatable TurtleBot front mount use `base`, position `0.09, 0, 0.10`, yaw `0` and pitch `0`.
3. Choose **Add range test target**. The range readout appears below the viewport. Pick **Near** and **Far** to move the target to 10 or 47 cm along the current sensor ray. Another obstacle can return a closer measurement.
4. Optionally add an **Inspection camera** through the library, position it on a link and apply its mount. Click **Camera** to cycle through available views. The camera follows that body as it moves.
5. For firmware, select **Arduino Uno R3** in the library. Choose **Use example firmware** or attach your sketch and its compiled Uno application HEX. In Arduino IDE choose **Arduino Uno → Sketch → Export Compiled Binary**. Attach the .ino first and then the HEX without the bootloader. Replacing a sketch clears the previous binary.
6. Choose **Add to simulation** on the Uno. In **Controller wiring**, select a named actuator with a finite control range and set the trigger, echo and PWM pins. The example uses D7, D8 and D9. Choose **Save wiring → Run firmware**. The Uno is an emulated controller, so it needs wiring only. Its single PWM output maps from 0–100% across the actuator’s full control range. On the stock TurtleBot either wheel may be bound. Independent two-wheel firmware control needs a second output adapter.

## Edit and test a sketch

On Windows, install Visual Studio Code and make Arduino CLI available on PATH. Run `arduino-cli core install arduino:avr` once. Add the Uno to your assembly, then choose **Controller wiring → Edit sketch in VS Code**, or open the **VS Code** tab. The target board and processor appear above the embedded sketch.

To test your sketch, mount the HC-SR04 and configure the controller wiring, or load the SO-101 firmware demo. Save with **Ctrl+S**, then click **Run in MuJoCo**. The viewer opens in its own window with a snapshot of the current robot, mounts and wiring.

The editor keeps a working sketch for each board under `%LOCALAPPDATA%\PID Payloads\sketches`. The first time you open a board, it starts from the attached sketch or the bundled example. To include a tested change in a portable export, attach the updated sketch and its compiled firmware to the Uno in **Component library**.

## Shared parts catalogue

Start the catalogue service from the checkout with the commands below. It creates or opens the catalogue SQLite database. Both the website and the desktop catalogue read from the same API.

```powershell
cd webapp/backend
uv run uvicorn app.main:app
```

Open **Component library → Browse shared catalogue…** to search parts, filter by type, view specifications, pictures, prices and vendor links, read or post reviews, and download available model files. **Open in library** takes a supported part back to the desktop picker for placement or wiring. The Uno R3 and HC-SR04 have working runtime adapters; for those, **Use this model in my project** replaces the part's model in your project with the catalogue's version (checked like a manual import). **Save part bundle…** saves any part's model, behaviour and profile as one JSON file. Entries marked **Example data** use illustrative specifications and prices.

The service defaults to `http://localhost:8000`. To use a teammate’s running service, set `PID_CATALOGUE_URL` before launching the desktop app. Offline robot editing and firmware simulation use the local workspace. To open just the catalogue window, run `python desktop/catalogue_window.py` from the checkout. See the [catalogue service guide](../webapp/README.md) for database setup and publishing.

## Simulation and export

**Play**, **Step**, **Reset** and the actuator slider operate on the editor preview. Drag to orbit and scroll to zoom. **MuJoCo controls** opens the official MuJoCo viewer in the Simulation tab on Windows, with both native panels, including File, Physics, Rendering, Joint and Control. It starts its own live session from the assembled scene. **Return to editor** resumes the placement workspace. Runtime poses and viewer changes are local to that inspection session.

**Save robot scene…** produces a portable ZIP containing `scene.xml` and its referenced assets, including any mounted rangefinder, camera and test target. It works without firmware. Extract the whole archive to open it in stock MuJoCo.

**Export project…** also includes the selected parts, board profile, firmware, manifest, bridge, emulator and runner. Extract the ZIP and double-click **Run simulation.cmd**. The packaged Windows release includes **MuJoCo Runner.exe**. In its viewer, **N** and **F** reposition the test target where one exists. Open **SO-101 firmware demo** or **Sensor bench demo** to try a pre-wired project.

The local workspace saves the last imported path, confirmed mounts, component attachments and bindings in `%LOCALAPPDATA%\PID Payloads\library.sqlite3`. Keep the source robot and its assets together when reopening the workspace. Saving the scene or exporting the project creates an independent, portable copy.

## Development

* `app.py` and `theme.py` provide the window and catalog. `simulation.py` handles placement and simulation. `native_controls.py` hosts the official viewer.
* `robot_document.py` normalizes MJCF and URDF through MuJoCo, stages referenced assets, and compiles every mount change before saving. Mounts use body-local coordinates.
* `core.py` holds the SQLite library and binding validation. Teammates can replace this layer while preserving the workspace interface. `project_export.py` writes the scene and runtime bundle.
* `bridge.py` binds a MuJoCo rangefinder to the selected actuator. `runtime/mcu.cjs` executes AVR instructions and virtual GPIO through AVR8js. The upstream PICSimLab HC-SR04 implementation runs as WebAssembly against the simulated distance. The distance comes from a single ray. Physical calibration, acoustic reflections and additional MCU peripherals require further modeling.

For source launches use Python with Tk, MuJoCo 4.1 and Node.js on PATH. Run `python -m unittest discover -s desktop -v` from the repository root. An optional `--scene path/to/scene.xml` argument opens a specific robot. Add `--controls` to open it directly in the full MuJoCo pane.

[ROBOTIS TurtleBot3 model](https://github.com/ROBOTIS-GIT/robotis_mujoco_menagerie/tree/d8344c0dbe7a00208d0301111523dde65efc174a/robotis_tb3) · [MuJoCo viewer](https://mujoco.readthedocs.io/en/stable/programming/samples.html#simulate) · [AVR8js](https://github.com/wokwi/avr8js) · [PICSimLab sensor](https://github.com/lcgamboa/picsimlab/blob/cbc638a5f92a3e22282e077288222c6464e6a06f/src/parts/input_hcsr04.cc) · [SO-101 model](https://github.com/google-deepmind/mujoco_menagerie/tree/526cc497b73413ecd990200b926be9357c6e6b26/robotstudio_so101)
