# PID Payloads component library

Launch **PID Component Library.exe** or double-click **Launch Component Library.cmd** in the checkout (Python 3.10+ with Tk). Choose **Load SO-101 example**, confirm, and click **Export MuJoCo project**. Extract the entire ZIP. **Run simulation.cmd** opens the native MuJoCo viewer and executes the selected Uno firmware. **scene.xml** also opens directly in the stock MuJoCo viewer for geometry and physics inspection.

## What to try

Press **N** in the running firmware viewer to put the orange target 10 cm along the sensor ray. Press **F** for 47 cm. The bundled Arduino sketch measures the virtual HC-SR04 echo and changes its PWM command at 20 cm. On the SO-101 preset, this changes the gripper position. The bench preset uses a linear probe. Targets are placed relative to the ray at the time of the keypress.

## Edit and test a sketch

On Windows, install Visual Studio Code and make Arduino CLI available on PATH. Run `arduino-cli core install arduino:avr` once. Load the SO-101 example and select the **VS Code** tab. The target board and processor appear above the embedded sketch. Edit the sketch, save with **Ctrl+S**, then click **Run in MuJoCo**. The viewer opens in its own window with the assembly and bindings captured when you started the test.

The editor keeps a working sketch for each board under `%LOCALAPPDATA%\PID Payloads\sketches`. The first time you open a board, it starts from the attached sketch or the bundled example. To include a tested change in a portable export, attach the updated source and compiled firmware under **Models & firmware**.

## Online catalogue

Click **Browse online catalogue…** under the search box to open the shared parts catalogue: the same parts, pictures, prices, vendor links, ratings and comments as the website. Parts this app can already simulate (Uno, HC-SR04) are marked **Simulate in this app** and have an **Open in library** button.

The catalogue comes from the website's backend, which must be running: `cd webapp/backend && uv run uvicorn app.main:app`. Set `PID_CATALOGUE_URL` to use a different address. You can also open the catalogue on its own with `python desktop/catalogue_window.py`.

## Bring your own firmware

1. Add an Arduino Uno R3 and HC-SR04 to the assembly. **Models & firmware** shows their included profiles and offers replacement imports. The Uno takes a compatible JSON configuration, and the sensor takes a single site-mounted MJCF rangefinder fragment.
2. Build with **Arduino Uno** selected in Arduino IDE. Choose **Sketch → Export Compiled Binary**. In the desktop app attach optional .ino source first and then the application .hex without the bootloader. Editing the attached source clears its previous binary. Source filenames and checksums travel with the export.
3. Under **Robot bindings**, select **SO-101 arm** or **Sensor bench**. Specify distinct trigger, echo and PWM pins matching your sketch. The starter uses D7, D8 and D9. For the SO-101, choose one of its position actuators. The default drives the gripper. Duty zero commands its lower position limit.
4. Export again after changing a component or firmware. Model files and imported firmware persist in %LOCALAPPDATA%\PID Payloads\library.sqlite3.

## Handoff to the simulator team

Each export includes scene.xml, relative robot meshes where applicable, pid_range.xml, the versioned assembly manifest, board profile, selected firmware, local runner, source revisions and licenses. The Windows binary release also includes a standalone MuJoCo Runner.exe. Double-click Run simulation.cmd or run it with --headless --seconds 0.5 for telemetry. Source-only exports use Python with mujoco and Node.js on PATH. The simulation vendors AVR8js and the compiled sensor, so npm install is unnecessary.

To connect a different robot, create a site whose local +Z points along the measurement direction, add the exported pid_range.xml include, and configure an existing finite-range actuator. Pass --scene PATH to the runner. The default exported scenes already contain the site, hardware mount, rangefinder and actuator. All SO-101 meshes and relative file paths travel with the export.

## Implementation and verification

* core.py stores components and bindings. project_export.py generates scene XML and packages assets. The UI uses these APIs without importing MuJoCo.
* bridge.py samples the mounted rangefinder and advances physics. runtime/run_sim.py keeps the emulator process alive and updates the viewer. runtime/mcu.cjs executes actual AVR instructions, three hardware timers and digital GPIO at the virtual Uno clock rate.
* The sensor is the upstream PICSimLab HC-SR04 Process method compiled to WebAssembly. A host adapter replaces PICSimLab’s distance slider with the MuJoCo measurement. Its source, rebuild script and license ship with the app. The simulation approximates acoustics with one ray and has no physical calibration.
* Only the wired digital sensor and PWM actuator path is supported. Sketches relying on serial, I²C, ADC, extra peripherals or other boards require adapters.

Run python -m unittest discover -s desktop -v from the repository root. The integration test runs the compiled sketch under AVR8js on the bench and the SO-101, changes target distance, and checks PWM, joint movement, echo counts and elapsed MCU cycles. Install Python MuJoCo and Node for those checks.

[AVR8js source](https://github.com/wokwi/avr8js) · [PICSimLab sensor source](https://github.com/lcgamboa/picsimlab/blob/cbc638a5f92a3e22282e077288222c6464e6a06f/src/parts/input_hcsr04.cc) · [SO-101 source model](https://github.com/google-deepmind/mujoco_menagerie/tree/526cc497b73413ecd990200b926be9357c6e6b26/robotstudio_so101) · [Arduino IDE](https://www.arduino.cc/en/software/)
