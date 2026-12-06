# Actuate robotics workspace

## Windows setup

For the source app, install 64-bit Python 3.13 with Tcl/Tk and Node.js LTS with `node` on PATH. From the checkout, run these commands once, and repeat the install command after dependency updates.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r desktop/requirements.txt
```

Double-click **Launch Component Library.cmd** to open **Projects**. In a project, **Alloy Run Review** is the tab immediately after **IDE**. Each Windows user connects their own Alloy account from **Alloy feedback**.

## Test the selected robot and get Alloy feedback

1. Open a robot in **Simulation**. To exercise the entire firmware loop, choose **Open an example… → Sensor bench demo**. For a custom assembly, apply the rangefinder mount, add the range test target, attach the Uno's compiled HEX and save its wiring. The review runs the attached binary, including when a different sketch is open in VS Code.
2. In **Alloy Run Review**, edit the thresholds and choose **Run tests**. The app selects checks from the assembled model and remembers the limits for that robot and sensor configuration. The example thresholds are editable project defaults. The run starts from the model's initial state and has its own simulation clock.
3. Inspect **Measurements** and **Sample log**. Click a point on the chart to open the corresponding log page. Runs retain their original thresholds in the local workspace. Switching robots or changing a threshold for the next run preserves earlier measurements.
4. In **Alloy feedback**, enter the MCP URL from your organisation's Alloy settings and choose **Connect Alloy**. Sign in in your browser. The app discovers the tools enabled for your organisation and keeps OAuth credentials in your OS credential store. **Sign out** clears those local credentials. The Australian endpoint is `https://aus.usealloy.ai/mcp`. [Alloy MCP setup](https://docs.usealloy.ai/docs/integrations/coding-agents)
5. Select a recorded run and choose **Get feedback for selected run**. The investigation automatically includes the recorded robot, selected sensor, model sensors and cameras, and each test's purpose, threshold and result. Use **Show robot, tests and sensor readings sent for investigation** to see the expectations beside timestamped readings. The range bench includes the commanded distance alongside the measured distance. Controller PWM appears separately in the run samples. Responses are saved against the originating run. To investigate an uploaded recording, choose **Export run as MCAP…**, upload it in Alloy, and enter its mission ID. Organisations exposing only report or mission reads can retrieve an existing result by its ID. If Alloy returns a job ID and advertises a status tool, that tool can retrieve its result. [Alloy recording uploads](https://docs.usealloy.ai/docs/storage/getting-started)

**What gets scored.** Every run counts physics warnings. Articulated models also measure peak body displacement from the initial pose. Sensors add finite-data coverage, scalar rangefinders add return coverage, and cameras add final-frame brightness contrast. A site-bound HC-SR04 with a movable test target adds error against the 47 cm, 10 cm, 47 cm sequence. A wired Uno with compiled firmware adds near response and steady-state PWM checks. Response time is measured from the near command to the first of three consecutive samples at or below the near-duty threshold, following an active far output. Steady-state means use the final 100 ms of each phase. A missing return or missing response fails its corresponding measurement.

## Projects

The app opens on a **Projects** home screen, like KiCad. **New project…** creates a folder with a `.pidproj` project file; **Open project…** opens an existing one; **Start from an example** creates a new project from the SO-101 firmware demo, the sensor bench or a clean TurtleBot3. Recent projects are listed for one-click opening.

Each project folder keeps its own robot, mounts, parts, wiring and firmware (`workspace.sqlite3`) and its sketches (`sketches/<board>/`). Each project opens on **Workflow**, with links to import a robot, choose and place parts, assign pins, edit firmware and simulate. Drop an MJCF, URDF, STL or OBJ onto the import box or choose **Browse files…**. A successful import opens **Simulation**. Use **Back to Workflow** in the project toolbar to return to the guide. **← Projects** closes the project and returns home. `python desktop/app.py --project path/to/project` opens a project directly; `--scene` still opens a robot in the single shared workspace.

## Build a robot assembly

Sensor and camera placement snaps the back of the component to the robot surface under the pointer. The arrow follows the outward surface normal as you drag across faces. The popup reports the sensing or camera origin relative to the selected link, including the housing depth. Release to hold that pose, then choose **Apply mount** to attach it.

1. In **Simulation**, choose **Import robot…**. For the supplied TurtleBot3 example, extract the entire stock archive, keep its XML files and `assets` folder together and choose `scene_turtlebot3_burger.xml`. Or choose **Open an example… → Clean TurtleBot3**. MJCF and URDF imports can include a mechanism and its assets. A standalone STL or OBJ becomes a fixed body named `chassis`. Its coordinates are interpreted in metres.
2. In **Component library**, select **HC-SR04** and click **Add to cart**. In **Simulation → Shopping cart**, click **Add to simulation** for the sensor. Drag the translucent green sensor along a robot surface. Its arrow shows the sensing direction. The popup shows the parent body, X/Y/Z in millimetres from that body’s origin, and yaw/pitch in degrees. Release to hold the preview. Fine-tune the position in metres or adjust the angles in the sidebar, then choose **Apply mount** or **Cancel placement**. Right-drag to orbit during placement. For a TurtleBot front mount, choose `base`, enter `0.09, 0, 0.10` metres and set yaw and pitch to zero to aim along the body’s +X axis.
3. Choose **Add range test target**. The range readout appears below the viewport. Pick **Near** and **Far** to move the target to 10 or 47 cm along the current sensor ray. Another obstacle can return a closer measurement.
4. Optionally add an **Inspection camera** through the library, position it on a link and apply its mount. Click **Camera** to cycle through available views. The camera follows that body as it moves.
5. For firmware, select **Arduino Uno R3** in the library. Choose **Use example firmware** or attach your sketch and its compiled Uno application HEX. In Arduino IDE choose **Arduino Uno → Sketch → Export Compiled Binary**. Attach the .ino first and then the HEX without the bootloader. Replacing a sketch clears the previous binary.
6. Add the Uno to the cart in **Component library**, then choose **Add to simulation** for the Uno in **Simulation → Shopping cart**. In **Controller wiring**, select a named actuator with a finite control range and set the trigger, echo and PWM pins. The example uses D7, D8 and D9. Choose **Save wiring**, then **Start firmware** above the viewport. During a run, **Change firmware…** lets you select a compiled Uno HEX file. After attaching a different HEX, choose **Run new firmware**. The Uno is an emulated controller, so it needs wiring only. Its single PWM output maps from 0–100% across the actuator’s full control range. On the stock TurtleBot either wheel may be bound. Independent two-wheel firmware control needs a second output adapter.

## Edit and test a sketch

On Windows, the IDE opens the board’s sketch folder in embedded VS Code. If you open **Workspace Trust**, choose **Return to sketch** in the app toolbar to go back to `Robot.ino`, then press **Ctrl+S** to save. You can edit the sketch in Restricted Mode. VS Code stores your trust choice in the app’s local editor profile.

Put Arduino CLI on PATH. Install Visual Studio Code if you use Windows or Linux. Run `arduino-cli core install arduino:avr` once. Add an Uno, then choose **Controller wiring → Edit sketch in IDE** or open the **IDE** tab. Windows embeds the editor in the tab. On macOS, select a file in the microcontroller tree and edit it directly. Save with **⌘S** or **Save sketch**. Use **A−** and **A+** or **⌘−** and **⌘=** to change the editor text size. **Run in Simulation** also saves pending edits before compiling. On Linux, VS Code opens in its own window.

Mount the HC-SR04 and configure the controller wiring, or open the SO-101 firmware demo. Save your sketch, then click **Run in Simulation**. In a project, this compiles and attaches the sketch and firmware and runs them in the **Simulation** tab. In the single shared workspace opened with `--scene` or `--controls`, a separate viewer runs a snapshot of the robot, mounts and wiring captured at build start.

Project sketches live under `sketches/<board>/` in the project folder. The single shared workspace keeps sketches under `PID Payloads/sketches` in the app data directory. To include an updated shared-workspace sketch in a portable export, attach the new source and compiled firmware in **Component library**.

### Try a multi-file sketch

From **Projects**, start a fresh **SO-101 firmware demo**. Copy all three files from [MultiFileFirmware](examples/MultiFileFirmware) into the new project's `sketches/uno-r3/` folder. If the IDE already created a `Robot.ino`, use the example copy in this test project. Open **IDE**, then choose **Run in Simulation**. In the simulation, **Far** drives the gripper and **Near** stops it. Edit `RangeDecision.cpp` and run again to test a change to the distance threshold or motor output.

## Shared parts catalogue

Start the [local catalogue backend](../webapp/README.md#run-the-catalogue-locally) in a separate terminal. It creates or reopens its SQLite database and serves both the website and desktop catalogue at `http://localhost:8000`.

Open **Component library → Add from shared catalogue…**. It opens as a **Shared catalogue** tab next to the others, where you can search parts, filter by type, view specifications, pictures, prices and vendor links, read or post reviews, and download available model files. **Open in library** takes a supported part back to the desktop picker for placement or wiring. The Uno R3 and HC-SR04 have working runtime adapters. Save them to the Component library, add them to the cart, then choose **Add to simulation** in the cart to open placement or wiring. **Export part bundle…** saves a part's model, behaviour and profile as one JSON file. Parts such as the 65 mm wheel need a desktop simulation adapter before they can be added as components. Entries marked **Example data** use illustrative specifications and prices.

In the desktop app, open **Component library → Add from shared catalogue**, select a part, and click **Add to Component library**. To save from the website, open Actuate and the destination project, then click **Add to Component library** on the website’s part page. The website confirms the save inline and names the active project. If Actuate is on the Projects screen, open the project you want and try again. The original bundle, including its ID, version, model and profile, is stored in that project’s workspace database. **Component library → Saved from catalogue** shows saved parts, **View prices and vendors** opens their current catalogue listing, and **Add to cart** queues the part for the project. The cart persists when you reopen the project. Compatible items have **Add to simulation** in the Simulation tab.

The browser handoff uses loopback port `8769`. Keep Actuate running when you click the website button. Open the same catalogue that Actuate is configured to use.

The service defaults to `http://localhost:8000`. To use a teammate’s running service, set `PID_CATALOGUE_URL` before launching the desktop app. Offline robot editing and firmware simulation use the local workspace. To open just the catalogue window, run `python desktop/catalogue_window.py` from the checkout. See the [catalogue service guide](../webapp/README.md) for database setup and publishing.

## Simulation and export

**Play**, **Step**, **Reset** and the actuator slider operate on the editor preview. Drag to orbit and scroll to zoom. **MuJoCo controls** opens the official MuJoCo viewer in the Simulation tab on Windows, with both native panels, including File, Physics, Rendering, Joint and Control. It starts its own live session from the assembled scene. **Return to editor** resumes the placement workspace. Runtime poses and viewer changes are local to that inspection session.

**Save robot scene…** produces a portable ZIP containing `scene.xml` and its referenced assets, including any mounted rangefinder, camera and test target. It works without firmware. Extract the whole archive to open it in stock MuJoCo.

**Export project…** also includes the selected parts, board profile, firmware, manifest, bridge, emulator and runner. Extract the ZIP and double-click **Run simulation.cmd**. Windows exports include **MuJoCo Runner.exe** when the optional packaged runner is installed in `desktop/bin/`. Source-only exports use Python with MuJoCo and Node.js. In its viewer, **N** and **F** reposition the test target where one exists. Open **SO-101 firmware demo** or **Sensor bench demo** to try a pre-wired project.

The local workspace saves the last imported path, confirmed mounts, component attachments and bindings in `%LOCALAPPDATA%\PID Payloads\library.sqlite3`. Keep the source robot and its assets together when reopening the workspace. Saving the scene or exporting the project creates an independent, portable copy.

## Development

* `app.py` and `theme.py` provide the window and catalog. `simulation.py` handles placement and simulation. `native_controls.py` hosts the official viewer.
* `robot_document.py` normalizes MJCF and URDF through MuJoCo, stages referenced assets, and compiles every mount change before saving. Mounts use body-local coordinates.
* `core.py` holds the SQLite library and binding validation. Teammates can replace this layer while preserving the workspace interface. `project_export.py` writes the scene and runtime bundle.
* `bridge.py` binds a MuJoCo rangefinder to the selected actuator. `runtime/mcu.cjs` executes AVR instructions and virtual GPIO through AVR8js. The upstream PICSimLab HC-SR04 implementation runs as WebAssembly against the simulated distance. The distance comes from a single ray. Physical calibration, acoustic reflections and additional MCU peripherals require further modeling.

For source launches use Python with Tk and MuJoCo 4.1, with Node.js on PATH for firmware. Install the desktop requirements with `python -m pip install -r desktop/requirements.txt`. The requirements include TkinterDnD2 for native file drops. The file picker is available without TkinterDnD2. Run `python -m unittest discover -s desktop -v` from the repository root. An optional `--scene path/to/scene.xml` argument opens a specific robot. Add `--controls` to open it directly in the full MuJoCo pane.

[ROBOTIS TurtleBot3 model](https://github.com/ROBOTIS-GIT/robotis_mujoco_menagerie/tree/d8344c0dbe7a00208d0301111523dde65efc174a/robotis_tb3) · [MuJoCo viewer](https://mujoco.readthedocs.io/en/stable/programming/samples.html#simulate) · [AVR8js](https://github.com/wokwi/avr8js) · [PICSimLab sensor](https://github.com/lcgamboa/picsimlab/blob/cbc638a5f92a3e22282e077288222c6464e6a06f/src/parts/input_hcsr04.cc) · [SO-101 model](https://github.com/google-deepmind/mujoco_menagerie/tree/526cc497b73413ecd990200b926be9357c6e6b26/robotstudio_so101)
