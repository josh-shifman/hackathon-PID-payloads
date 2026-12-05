# PID Payloads component library

A native Windows workspace for selecting robot hardware, keeping model files with the right part, and packaging a reproducible assembly for a local simulation runner.

## Try the bench in a minute

Double-click **Launch Component Library.cmd** at the repository root with Python 3.10+ and Tk installed, or open the packaged **PID Component Library.exe**. Choose **Load bench example**, confirm, then **Export simulation bundle**. The example includes a real Uno application image built from the supplied Arduino sketch. The sample MJCF scene is `desktop/examples/bench.xml` in the checkout. Only hardware documentation links open a browser.

## Assemble your own robot configuration

1. Select **Arduino Uno R3** in the library and choose **Add to assembly**. Repeat for **HC-SR04**. The overview gives the component revision, interface, electrical and timing specifications, source, and modelling assumptions.
2. Open **Models & firmware** on the board. Attach your optional single-file `.ino` sketch first. Select **Arduino Uno** and **Arduino AVR Boards** in Arduino IDE, then **Sketch → Export Compiled Binary**. Attach the application `.hex` from the build output. Choose the file without `with_bootloader` in its name. Multi-file sketches and libraries can be compiled externally and the linked HEX attached directly. An Intel HEX file has no reliable board identity field. Select the Uno target when building.
3. The workspace copies files into SQLite, so moving your originals is fine. Changing the attached source clears its previous binary. Export requires a binary. The app cannot establish that an externally built HEX came from the attached source.
4. Open **Robot bindings**. Set the MJCF **site** and **actuator** names exactly as written in your teammate’s robot. The trigger, echo and command pins must match the sketch. The example uses D7, D8 and D9. For the supplied bench use `library_range_site` and `probe_target`. Save the bindings.
5. Export the ZIP. The robot model stays with the simulation project. The bundle contains a versioned manifest, board profile, configured sensor fragment, compiled image and any attached source. Asset paths are relative to the ZIP root and include SHA-256 hashes.

The desktop workspace is at `%LOCALAPPDATA%\PID Payloads\library.sqlite3`. Component defaults live in `desktop/catalog.json` and `desktop/models/`. The database teammate can replace the Workspace implementation while retaining the exported schema.

## Where the models and tools come from

| Part | Included locally | Upstream resource |
|---|---|---|
| Uno R3 | `models/uno.json` declares the ATmega328P, 16 MHz clock, flash size and build target. Import a compatible JSON profile under the board’s **Models & firmware** tab. | [Arduino board specs and pinout](https://docs.arduino.cc/hardware/uno-rev3/). For the CPU runtime, the integration teammate can install `npm install avr8js` in their Node adapter project. [AVR8js](https://github.com/wokwi/avr8js) |
| HC-SR04 | `models/rangefinder.xml` is the supplied MJCF simulation fragment. It needs no download. A custom fragment can be imported on the sensor’s tab. See the bundled XML for the supported shape. | [Wokwi trigger and echo timing](https://docs.wokwi.com/parts/wokwi-hc-sr04) and [MuJoCo rangefinder reference](https://mujoco.readthedocs.io/en/stable/XMLreference.html#sensor-rangefinder). Wokwi’s page documents the device behaviour. |
| Firmware | `examples/RangeControl/` contains matching source and a compiled HEX. The example changes a position command when range crosses 20 cm or the sensor times out. | [Arduino IDE download](https://www.arduino.cc/en/software/) and [Arduino CLI compile flags](https://docs.arduino.cc/arduino-cli/commands/arduino-cli_compile/). Rebuild with `arduino-cli compile --fqbn arduino:avr:uno --output-dir build desktop/examples/RangeControl` from the checkout after installing the AVR core. Bundled HEX built with Arduino AVR Boards 1.8.8 and AVR GCC 16.2. [Arduino core source and licensing](https://github.com/arduino/ArduinoCore-avr) |

## MuJoCo handoff

Install `mujoco` in the simulation team's Python environment. From the checkout run:

```powershell
python desktop/bridge.py path/to/assembly.zip desktop/examples/bench.xml
```

The supplied bench with the default example bindings should report **0.4700 m**. To use the SO-101, add a named site to the desired robot body, point its local +Z axis towards the target, and put `<include file="pid_range.xml"/>` under the scene’s `<mujoco>` root. The bridge supplies those XML bytes from the exported bundle using MuJoCo’s virtual file system. Choose one existing finite-range actuator by name. This example maps one PWM channel to its control range. On a position actuator the endpoints are positions. Duty zero requests the lower endpoint; it does not release the joint or stop its motor. Check the joint limits, actuator semantics and units when you choose the real mapping.

`bridge.py` provides the physics half and a `FirmwareRuntime.advance(seconds, echo_width_us)` protocol. To wire the CPU half:

1. Call `read_bundle()`. Initialise AVR8js with the board profile, decode Intel HEX records into AVR program memory, and configure GPIO and timers. Pass the manifest’s trigger, echo and PWM pins to the runtime. AVR8js can run locally in Node. A persistent Node process can talk to Python through pipes.
2. Construct `RobotBridge(scene, manifest, assets)`. Each `step(runtime)` samples the range along the mounted ray. A valid 47 cm measurement supplies a 2,726 µs echo width. Outside the supported range, it supplies no echo.
3. In the runtime, detect a valid TRIG pulse, schedule the ECHO edges on the emulator clock, and run the AVR instructions and timers for the physics interval. Carry pending edges and fractional cycle budget across calls. Keep the last completed PWM measurement between ticks. At a 2 ms step and 16 MHz, the budget is 32,000 cycles. Events shorter than 2 ms must still occur inside the emulator.
4. Return PWM duty in [0, 1]. The bridge maps this to the actuator’s configured control range, writes the control, and calls `mj_step`. The next measurement reflects the resulting robot motion. [MuJoCo simulation loop](https://mujoco.readthedocs.io/en/stable/programming/simulation.html)

The check command compiles the scene, checks bindings, verifies asset hashes and reads the sensor. The physics regression test injects a test duty and verifies joint motion. Running uploaded firmware in closed loop requires the emulator host above. The sensor profile is an ideal single-ray timing approximation. No physical HC-SR04 calibration or SO-101 scene validation was performed.

## Extension points and checks

- **Catalogue** — Add hardware metadata, version, specs, references and a default model in the catalogue. The UI generates the list and spec table. A different MCU family or sensor protocol also needs an appropriate validator, model and runtime mapping.
- **Storage** — The UI calls Workspace methods for selections, assets, bindings and export. Keep file associations keyed by component and role. Add a schema version for incompatible bundle changes.
- **Simulation** — The desktop code has no MuJoCo dependency. The physics adapter and MCU runtime can be developed and tested independently with the bench scene.
- **Verification** — Run `python -m unittest discover -s desktop -v` from the repository root. Tk needs a desktop session. Installing MuJoCo enables the physics test. Tests create temporary workspaces.
