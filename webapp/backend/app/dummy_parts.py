"""DUMMY DATA for building the website. Specs are typical values, prices are made up,
and vendor links are store searches, not specific listings. Replace with real,
checked parts before the demo."""

DUMMY = "Dummy data for website development. Specs are typical, prices are examples."


def shops(term: str, amazon: float, aliexpress: float, core: float) -> list[dict]:
    """Three example vendors, each linking to a store search for `term`."""
    q = term.replace(" ", "+")
    return [
        {"name": "Core Electronics", "url": f"https://core-electronics.com.au/catalogsearch/result/?q={q}", "price": core, "currency": "AUD"},
        {"name": "Amazon AU", "url": f"https://www.amazon.com.au/s?k={q}", "price": amazon, "currency": "AUD"},
        {"name": "AliExpress", "url": f"https://www.aliexpress.com/w/wholesale-{term.replace(' ', '-')}.html", "price": aliexpress, "currency": "AUD"},
    ]


def product(name: str, url: str) -> dict:
    """A real product page (checked by hand). Its picture is fetched from the shop; no price yet."""
    return {"name": name, "url": url}


DUMMY_PARTS = [
    {
        "id": "tcrt5000",
        "kind": "sensor",
        "name": "TCRT5000 module",
        "subtitle": "IR line-following sensor",
        "description": "Reflective infrared sensor that tells a light floor from a dark line. Common on line-following robots.",
        "specs": {"Detection range": "0.2–15 mm", "Outputs": "Digital (DO) · Analog (AO)", "Supply": "3.3–5 V", "Size": "32 × 14 mm"},
        "behavior": {"range_max_m": 0.015, "noise_std": 0.02, "digital_threshold": 0.5},
        "vendors": shops("TCRT5000", amazon=8.95, aliexpress=1.20, core=4.50),
        "provenance": DUMMY,
        "model_file": "tcrt5000.xml",
        "model_content": """<mujoco model="tcrt5000">
  <compiler angle="radian"/>
  <worldbody>
    <body name="tcrt5000">
      <geom type="box" size="0.016 0.007 0.004" mass="0.003"/>
      <site name="eye" pos="0 0 -0.004" zaxis="0 0 -1"/>
    </body>
  </worldbody>
  <sensor>
    <rangefinder name="floor_distance" site="eye"/>
  </sensor>
</mujoco>
""",
    },
    {
        "id": "mpu-6050",
        "kind": "sensor",
        "name": "MPU-6050",
        "subtitle": "6-axis IMU (accelerometer + gyroscope)",
        "description": "Measures acceleration and rotation rate. Talks to the microcontroller over I²C.",
        "specs": {"Accelerometer": "±2 to ±16 g", "Gyroscope": "±250 to ±2000 °/s", "Interface": "I²C", "Supply": "3.3–5 V (module)"},
        "behavior": {"accel_noise_std_mps2": 0.04, "gyro_noise_std_rad_s": 0.005, "gyro_bias_rad_s": 0.01},
        "vendors": shops("MPU-6050", amazon=12.99, aliexpress=2.10, core=9.95)
        + [product("Adafruit", "https://www.adafruit.com/product/3886")],
        "provenance": DUMMY,
    },
    {
        "id": "tt-motor",
        "kind": "motor",
        "name": "TT gear motor 1:48",
        "subtitle": "Yellow hobby DC gearmotor",
        "description": "Cheap brushed DC motor with a plastic 1:48 gearbox. The standard motor for small robot cars.",
        "specs": {"Voltage": "3–6 V", "No-load speed": "≈200 rpm at 6 V", "Stall torque": "≈0.078 N·m at 6 V", "Gear ratio": "1:48"},
        "behavior": {"stall_torque_nm": 0.078, "no_load_speed_rpm": 200, "rated_voltage_v": 6.0},
        "vendors": shops("TT gear motor", amazon=9.99, aliexpress=1.80, core=5.95),
        "provenance": DUMMY,
        "model_file": "tt-motor.xml",
        "model_content": """<mujoco model="tt-motor">
  <compiler angle="radian"/>
  <worldbody>
    <body name="tt_motor">
      <geom type="box" size="0.035 0.0115 0.0095" mass="0.03"/>
      <body name="shaft" pos="0 0.0125 0">
        <joint name="axle" type="hinge" axis="0 1 0" damping="0.00373"/>
        <geom type="cylinder" size="0.003 0.004" zaxis="0 1 0" mass="0.001"/>
      </body>
    </body>
  </worldbody>
  <actuator>
    <motor name="drive" joint="axle" gear="0.078" ctrlrange="-1 1"/>
  </actuator>
</mujoco>
""",
    },
    {
        "id": "wheel-65mm",
        "kind": "wheel",
        "name": "65 mm rubber wheel",
        "subtitle": "Wheel for TT gear motors",
        "description": "Plastic hub with a rubber tyre. Press-fits onto a TT motor shaft.",
        "specs": {"Diameter": "65 mm", "Width": "26 mm", "Mass": "≈30 g", "Tyre": "Rubber"},
        "behavior": {"friction_sliding": 0.9, "friction_rolling": 0.002},
        "vendors": shops("65mm wheel TT motor", amazon=7.50, aliexpress=1.00, core=3.95),
        "provenance": DUMMY,
        "model_file": "wheel-65mm.xml",
        "model_content": """<mujoco model="wheel-65mm">
  <compiler angle="radian"/>
  <worldbody>
    <body name="wheel">
      <geom type="cylinder" size="0.0325 0.013" zaxis="0 1 0" mass="0.03" friction="0.9 0.005 0.002"/>
    </body>
  </worldbody>
</mujoco>
""",
    },
    {
        "id": "l298n",
        "kind": "driver",
        "name": "L298N motor driver",
        "subtitle": "Dual H-bridge for two DC motors",
        "description": "Lets a microcontroller drive two DC motors forwards and backwards with PWM speed control.",
        "specs": {"Channels": "2", "Motor voltage": "5–35 V", "Current": "2 A per channel", "Logic": "5 V"},
        "behavior": {"voltage_drop_v": 2.0},
        "vendors": shops("L298N", amazon=10.99, aliexpress=2.50, core=7.95),
        "provenance": DUMMY,
    },
    {
        "id": "esp32-devkit",
        "kind": "board",
        "name": "ESP32 DevKit V1",
        "subtitle": "Wi-Fi + Bluetooth microcontroller",
        "description": "Dual-core 32-bit board with Wi-Fi and Bluetooth. Not yet supported by the simulator.",
        "specs": {"Processor": "Xtensa LX6 dual-core", "Clock": "240 MHz", "Memory": "520 KB SRAM · 4 MB flash", "Logic level": "3.3 V"},
        "behavior": {},
        "vendors": shops("ESP32 DevKit", amazon=15.99, aliexpress=4.50, core=14.95),
        "provenance": DUMMY,
    },
    {
        "id": "pla-filament",
        "kind": "material",
        "name": "PLA (3D printed)",
        "subtitle": "Material properties for printed parts",
        "description": "Physical properties for 3D-printed PLA parts, for chassis and brackets.",
        "specs": {"Density (solid)": "1240 kg/m³", "Typical infill": "20 %", "Friction on wood": "≈0.4"},
        "behavior": {"density_kg_m3": 1240, "friction_sliding": 0.4},
        "vendors": shops("PLA filament 1.75mm", amazon=29.99, aliexpress=18.00, core=32.95),
        "provenance": DUMMY,
    },
    {
        "id": "m3-screw-kit",
        "kind": "hardware",
        "name": "M3 screw and nut kit",
        "subtitle": "Standard hardware",
        "description": "Assorted M3 screws, nuts and standoffs for mounting boards and sensors.",
        "specs": {"Thread": "M3", "Lengths": "6–20 mm", "Material": "Steel / nylon"},
        "behavior": {},
        "vendors": shops("M3 screw kit", amazon=19.99, aliexpress=6.00, core=12.95),
        "provenance": DUMMY,
    },
]

DUMMY_PARTS += [
    {
        "id": "micro-servo-9g",
        "kind": "actuator",
        "name": "9 g micro servo",
        "subtitle": "SG90 / SG92R hobby servo",
        "description": "Small positional servo, about 180° of travel. Common for grippers, sensor pan heads and flaps.",
        "specs": {"Torque": "≈2.5 kg·cm at 4.8 V", "Speed": "≈0.1 s / 60°", "Travel": "≈180°", "Mass": "9 g"},
        "behavior": {"max_torque_nm": 0.245, "speed_rad_s": 10.5, "range_deg": 180, "deadband_us": 10},
        "vendors": shops("SG90 servo", amazon=11.99, aliexpress=1.60, core=6.50)
        + [product("Adafruit", "https://www.adafruit.com/product/169"),
           product("SparkFun", "https://www.sparkfun.com/products/9065")],
        "provenance": DUMMY,
    },
    {
        "id": "standard-servo",
        "kind": "actuator",
        "name": "Standard servo (SG-5010)",
        "subtitle": "Full-size hobby servo",
        "description": "Stronger, full-size positional servo for arms and steering.",
        "specs": {"Torque": "≈5.5 kg·cm at 4.8 V", "Speed": "≈0.2 s / 60°", "Mass": "≈38 g"},
        "behavior": {"max_torque_nm": 0.54, "speed_rad_s": 5.2, "range_deg": 180},
        "vendors": shops("SG-5010 servo", amazon=18.99, aliexpress=5.20, core=16.95)
        + [product("Adafruit", "https://www.adafruit.com/product/155")],
        "provenance": DUMMY,
    },
    {
        "id": "nema17-stepper",
        "kind": "motor",
        "name": "NEMA 17 stepper motor",
        "subtitle": "200 steps per revolution",
        "description": "Precise positioning motor used in 3D printers and CNC machines. Needs a stepper driver.",
        "specs": {"Step angle": "1.8°", "Holding torque": "≈0.2–0.4 N·m", "Frame": "42 × 42 mm"},
        "behavior": {"steps_per_rev": 200, "holding_torque_nm": 0.28, "max_step_rate_hz": 1000},
        "vendors": shops("NEMA 17 stepper", amazon=24.99, aliexpress=9.50, core=22.95)
        + [product("Adafruit", "https://www.adafruit.com/product/324"),
           product("SparkFun", "https://www.sparkfun.com/products/9238")],
        "provenance": DUMMY,
    },
    {
        "id": "vl53l0x",
        "kind": "sensor",
        "name": "VL53L0X",
        "subtitle": "Laser time-of-flight distance sensor",
        "description": "Measures distance with an infrared laser pulse. Narrower beam than ultrasonic sensors.",
        "specs": {"Range": "≈30–1000 mm (up to 2 m)", "Interface": "I²C", "Field of view": "25°"},
        "behavior": {"range_min_m": 0.03, "range_max_m": 1.2, "noise_std_m": 0.005, "update_hz": 30},
        "vendors": shops("VL53L0X", amazon=14.99, aliexpress=2.80, core=12.95)
        + [product("Adafruit", "https://www.adafruit.com/product/3317"),
           product("Pololu", "https://www.pololu.com/product/2490")],
        "provenance": DUMMY,
    },
    {
        "id": "hmc5883l",
        "kind": "sensor",
        "name": "GY-271 compass (HMC5883L)",
        "subtitle": "3-axis magnetometer",
        "description": "Senses the Earth's magnetic field to give a compass heading. Sensitive to nearby motors and steel.",
        "specs": {"Range": "±1.3 to ±8 gauss", "Interface": "I²C", "Heading accuracy": "1–2°"},
        "behavior": {"noise_std_gauss": 0.002, "hard_iron_offset_gauss": [0.05, -0.02, 0.01]},
        "vendors": shops("GY-271 HMC5883L", amazon=9.99, aliexpress=1.90, core=8.95)
        + [product("Adafruit", "https://www.adafruit.com/product/1746")],
        "provenance": DUMMY,
    },
    {
        "id": "qre1113",
        "kind": "sensor",
        "name": "QRE1113 line sensor",
        "subtitle": "Analog IR reflectance sensor",
        "description": "Tiny infrared reflectance sensor for line following, mounted a few millimetres above the floor.",
        "specs": {"Optimal distance": "≈3 mm", "Output": "Analog", "Supply": "5 V"},
        "behavior": {"range_max_m": 0.006, "noise_std": 0.03},
        "vendors": shops("QRE1113", amazon=7.99, aliexpress=1.10, core=5.95)
        + [product("SparkFun", "https://www.sparkfun.com/products/9453")],
        "provenance": DUMMY,
    },
    {
        "id": "drv8833",
        "kind": "driver",
        "name": "DRV8833 motor driver",
        "subtitle": "Dual H-bridge, low voltage",
        "description": "Small, efficient driver for two DC motors (or one stepper) at 2.7–10.8 V.",
        "specs": {"Channels": "2", "Motor voltage": "2.7–10.8 V", "Current": "1.2 A per channel"},
        "behavior": {"voltage_drop_v": 0.2},
        "vendors": shops("DRV8833", amazon=9.49, aliexpress=1.40, core=7.95)
        + [product("Adafruit", "https://www.adafruit.com/product/3297"),
           product("Pololu", "https://www.pololu.com/product/2130")],
        "provenance": DUMMY,
    },
    {
        "id": "tb6612fng",
        "kind": "driver",
        "name": "TB6612FNG motor driver",
        "subtitle": "Dual H-bridge, 1.2 A",
        "description": "Popular replacement for the L298N: smaller, cooler, and loses far less voltage.",
        "specs": {"Channels": "2", "Motor voltage": "4.5–13.5 V", "Current": "1.2 A per channel"},
        "behavior": {"voltage_drop_v": 0.5},
        "vendors": shops("TB6612FNG", amazon=11.99, aliexpress=1.80, core=9.95)
        + [product("Adafruit", "https://www.adafruit.com/product/2448"),
           product("SparkFun", "https://www.sparkfun.com/products/14451")],
        "provenance": DUMMY,
    },
    {
        "id": "esp32-feather",
        "kind": "board",
        "name": "ESP32 Feather (HUZZAH32)",
        "subtitle": "Wi-Fi + Bluetooth board with battery charger",
        "description": "ESP32 board in the Feather format. Not yet supported by the simulator.",
        "specs": {"Processor": "ESP32 dual-core", "Clock": "240 MHz", "Logic level": "3.3 V"},
        "behavior": {},
        "vendors": shops("ESP32 Feather", amazon=39.99, aliexpress=12.00, core=34.95)
        + [product("Adafruit", "https://www.adafruit.com/product/3405")],
        "provenance": DUMMY,
    },
    {
        "id": "raspberry-pi-3b",
        "kind": "computer",
        "name": "Raspberry Pi 3 Model B",
        "subtitle": "Single-board computer",
        "description": "Linux computer for vision and higher-level control. Not yet supported by the simulator.",
        "specs": {"Processor": "Quad-core ARMv8, 1.2 GHz", "RAM": "1 GB", "Wireless": "Wi-Fi + Bluetooth"},
        "behavior": {},
        "vendors": shops("Raspberry Pi 3 Model B", amazon=79.00, aliexpress=55.00, core=62.95)
        + [product("Adafruit", "https://www.adafruit.com/product/3055")],
        "provenance": DUMMY,
    },
    {
        "id": "tt-skinny-wheel",
        "kind": "wheel",
        "name": "Skinny wheel for TT motors",
        "subtitle": "Narrow wheel with rubber tyre",
        "description": "Thin wheel that press-fits onto a TT gear motor shaft.",
        "specs": {"Diameter": "≈65 mm", "Width": "≈8 mm", "Tyre": "Rubber"},
        "behavior": {"friction_sliding": 0.85, "friction_rolling": 0.002},
        "vendors": shops("TT motor skinny wheel", amazon=6.99, aliexpress=0.90, core=3.50)
        + [product("Adafruit", "https://www.adafruit.com/product/3757")],
        "provenance": DUMMY,
    },
    {
        "id": "pololu-wheel-60mm",
        "kind": "wheel",
        "name": "Pololu wheel 60 × 8 mm",
        "subtitle": "Pair of wheels for micro metal gearmotors",
        "description": "Silicone-tyre wheels for 3 mm D-shaft motors.",
        "specs": {"Diameter": "60 mm", "Width": "8 mm", "Shaft": "3 mm D"},
        "behavior": {"friction_sliding": 1.0, "friction_rolling": 0.0015},
        "vendors": shops("Pololu wheel 60mm", amazon=12.99, aliexpress=4.00, core=9.95)
        + [product("Pololu", "https://www.pololu.com/product/1420")],
        "provenance": DUMMY,
    },
]

# Example reviews so ratings and comments show on the website. Not real people.
DUMMY_REVIEWS = [
    {"part_id": "tt-motor", "author": "Example user A", "rating": 4, "comment": "Matches the sim well at 6 V. Speed drops a lot at 3.7 V."},
    {"part_id": "tt-motor", "author": "Example user B", "rating": 3, "comment": "Gearbox backlash isn't modelled yet."},
    {"part_id": "hc-sr04", "author": "Example user A", "rating": 5, "comment": "Distance readings line up with my bench test within a centimetre."},
    {"part_id": "hc-sr04", "author": "Example user C", "rating": 4, "comment": "Would love a noise profile for soft surfaces."},
    {"part_id": "uno-r3", "author": "Example user B", "rating": 5, "comment": "Ran my sketch unchanged in the emulator."},
    {"part_id": "tcrt5000", "author": "Example user C", "rating": 4, "comment": "Threshold needed tuning for black tape."},
    {"part_id": "wheel-65mm", "author": "Example user A", "rating": 3, "comment": "Friction seems high on smooth floors."},
    {"part_id": "micro-servo-9g", "author": "Example user B", "rating": 4, "comment": "Torque matches, but the real one jitters at rest."},
    {"part_id": "vl53l0x", "author": "Example user C", "rating": 5, "comment": "Much tighter beam than the HC-SR04 in sim and real life."},
    {"part_id": "tb6612fng", "author": "Example user A", "rating": 5, "comment": "Swapped from the L298N, robot got noticeably faster."},
    {"part_id": "hmc5883l", "author": "Example user C", "rating": 3, "comment": "Needs calibration near the motors."},
]
