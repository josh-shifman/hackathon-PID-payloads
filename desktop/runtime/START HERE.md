# Open the exported project

Extract the whole ZIP before opening files. Keep the assets folder with scene.xml.

**Physics and geometry:** drag scene.xml into the native MuJoCo viewer. The scene contains the robot, sensor and orange target. Standard MJCF contains no AVR instruction engine.

**Run the firmware:** double-click Run simulation.cmd. Windows exports from the packaged library include the MuJoCo runner with its own Python, MuJoCo and Node runtimes. In source-only exports, install Node.js LTS and Python with mujoco (tested with 4.1.0), then run python run_sim.py. Read the console for errors. Press N or F in the simulation window to place the target 10 cm or 47 cm along the current sensor ray. The example sketch requests a different actuator position across 20 cm.

**Headless:** run the same command with --headless --seconds 0.5 to print the sensor reading, duty, actuator command and emulator counters.

**Your own robot:** add a site at the sensor mount pointing local +Z along the measurement direction, using the site name in manifest.json. Use an existing finite-range actuator with the configured name. Include pid_range.xml under the MJCF root or copy its sensor element into the robot scene. Pass --scene path/to/your_scene.xml to the runner. The runner also resolves the pid_range.xml include from the component project. One exported controller drives one actuator. Its duty maps across that actuator’s control range.

Model source revisions and license information are in runtime/SOURCES.md. The manifest lists the exact component files, bindings and firmware digest.
