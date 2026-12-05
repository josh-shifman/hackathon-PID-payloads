# Sensors
These are the physical sensors we have with us for physical demo/prototype purposes.

## Ultrasonic Sensor: HY-SRF05
- Supply: 5 V DC, 10 to 40 mA active, under 2 mA idle
- Frequency: 40 kHz
- Range: 2 cm to 450 cm, resolution 0.3 cm
- Beam angle: up to 15 degrees (conical)
- Measurement rate: 40 Hz
- Trigger: 10 us TTL pulse. Echo: TTL pulse width proportional to distance (distance in cm = echo time in us / 58)
- Pins: VCC, TRIG, ECHO, OUT, GND. Leaving the mode pin unconnected gives separate trigger and echo pins
- Size: 45 x 20 x 15 mm. Operating temperature -20 to 70 C
- Echo is a 5 V signal, so use a level shifter or divider with 3.3 V boards
- MuJoCo notes: use a `rangefinder` sensor on a site. It casts one ray and returns -1 when nothing is hit. It does not model the 15 degree cone, so cast several rays across the cone and take the minimum if needed. Apply the 2 cm minimum, 450 cm maximum and 0.3 cm quantisation in your own code.

## Accelerometer: HW-123
- Check: retailer listings describe the HW-123 as an MPU-6050 module (accelerometer + gyroscope). Confirm the chip marking.
- Interface: I2C, up to 400 kHz. Address 0x68 (AD0 low) or 0x69 (AD0 high)
- Accelerometer range: +/-2, 4, 8, 16 g. Sensitivity 16384, 8192, 4096, 2048 LSB/g
- Gyroscope range: +/-250, 500, 1000, 2000 deg/s. Sensitivity 131, 65.5, 32.8, 16.4 LSB per deg/s
- ADC: 16-bit. Output data rate up to 1 kHz. Digital low-pass filter 5 to 260 Hz
- Noise density: accelerometer 400 ug/sqrt(Hz), gyroscope 0.005 deg/s/sqrt(Hz)
- Derived SI noise density: accelerometer about 3.9e-3 m/s^2/sqrt(Hz), gyroscope about 8.7e-5 rad/s/sqrt(Hz)
- Zero-g offset tolerance: +/-50 mg (X, Y), +/-80 mg (Z). Gyro zero-rate tolerance +/-20 deg/s
- Sensitivity error: accelerometer +/-3%, gyroscope +/-2%
- Current: 3.8 mA with gyro and accelerometer running
- Powers up in sleep mode, so firmware must clear the sleep bit in PWR_MGMT_1 (0x6B)
- MuJoCo notes: use `accelerometer` and `gyro` sensors on the same site. The `noise` attribute is a standard deviation per sample, so use sigma = noise density x sqrt(bandwidth). MuJoCo's accelerometer includes gravity, like the real part.

## Magnetometer (compass): GY-271
- Not an accelerometer. Sensor chip is HMC5883L, QMC5883L or QMC5883P depending on the batch. Check the chip marking, because the I2C address and registers differ.
- Interface: I2C. Address 0x1E (HMC5883L), 0x0D (QMC5883L)
- Range: +/-1.3 to 8 gauss (HMC5883L). QMC5883L: +/-2 or +/-8 gauss, 16-bit ADC, 2 milligauss resolution
- Heading accuracy: about 1 to 2 degrees
- Supply: 3 to 5 V on the board (onboard regulator), about 100 uA
- Jaycar XC4496 and Altronics Z6391 are listed as functionally identical GY-271 clones
- MuJoCo notes: use a `magnetometer` sensor on a site. It reads the field set by `magnetic` in `<option>`, rotated into the site frame. 1 gauss = 100 uT, so +/-8 gauss = +/-800 uT. Clip to the range you configure.

## Infrared: HW-511
- TCRT5000 reflective IR line-tracking module, 3 pins (S, V+, G)
- Output: digital, from an onboard comparator. Sensitivity set by a potentiometer. Output is usually low and goes high over a dark line (per one vendor)
- Supply: 3.3 to 5 V
- Emitter wavelength: 950 nm
- Detection distance: sources disagree. Module listings say 1 to 8 mm or 1 to 25 mm, and the bare Vishay part lists 15 mm with a 2.5 mm peak. Measure it on the bench before trusting any number.
- Reflectivity matters: dark or matte surfaces return little light
- MuJoCo notes: no reflectance model exists. Approximate with a short `rangefinder` and a threshold, or read the geom colour or a `touch` sensor under the robot. Treat the threshold as a tuned parameter.

## Camera: OV7670
- Sensor: 0.3 MP CMOS, VGA 640 x 480, optical size 1/6 inch
- Frame rate: up to 30 fps at VGA
- Output formats: RGB, YUV, raw, 8-bit parallel bus (D0 to D7) with VSYNC, HREF, PCLK
- Control: SCCB (I2C-like). Needs an external clock on XCLK from the MCU
- Supply: single 3.3 V (onboard regulator). About 60 mW
- Chip rails: analog 2.45 to 3.0 V, digital core 1.62 to 1.98 V
- Lens: F1.8, 6 mm (Arducam module). One vendor lists a 67 degree angle of view without saying which axis
- Operating temperature: -30 to 70 C
- Memory: a 640 x 480 frame is 307,200 pixels, far more than the Arduino Uno's 2 KB SRAM. Other projects used 320 x 240 with an external frame buffer.
- MuJoCo notes: add a `camera` with `resolution="640 480"` and set `fovy` from the measured lens. Rendering needs offscreen width and height set in `<visual><global>`. Colour output, noise, exposure and distortion are not modelled.

# Modules
Other physical items we have

## Wireless: NRF24L01
- 2.4 GHz ISM band (2.400 to 2.4835 GHz), 126 channels, GFSK modulation
- Data rates: 250 kbps, 1 Mbps, 2 Mbps (the + version). Original nRF24L01 tops out at 2 Mbps
- Chip supply: 1.9 to 3.6 V. Use 3.3 V
- Current: TX 11.3 mA at 0 dBm, RX 12.3 mA (original) or 13.5 mA (+) at 2 Mbps, standby about 22 to 26 uA, power down 900 nA
- Sensitivity: about -85 dBm at 1 Mbps, -82 dBm at 2 Mbps, -95 dBm at 250 kbps
- Interface: SPI. Enhanced ShockBurst packet handling, 6 data pipes
- Check: whether this is the plain module or the PA+LNA version. Range depends on it.
- MuJoCo notes: no radio model. Simulate the link in code as latency, packet loss and a data rate limit.

## Generic LCD with I2C Display
- Assumed 16x2 character LCD (HD44780 controller) with a PCF8574 I2C backpack
- I2C address: 0x27 (PCF8574T) or 0x3F (PCF8574AT). Backpack address pads A0 to A2 can move it within 0x20 to 0x27
- Supply: 5 V. 4 pins: GND, VCC, SDA, SCL
- Contrast set by potentiometer, backlight by jumper
- Check: some "generic" LCDs are 20x4. The same backpack supports both.
- MuJoCo notes: no dynamics. Model as a visual box only, or leave out.

## Generic LED Matrix
- Assumed 8x8 matrix on a MAX7219 driver (64 LEDs, common cathode)
- Interface: 3-wire serial (DIN, CLK, CS/LOAD), up to 10 MHz, DOUT for daisy-chaining
- Supply: 5 V. Driver operating range 4.0 to 5.5 V
- Driver limits: 40 mA per segment, 320 mA per digit
- Module size: about 50 x 32 x 15 mm (single module). 4-in-1 modules are about 128 x 32 x 15 mm
- Check: confirm the driver chip and whether it is a single or 4-in-1 module.
- MuJoCo notes: no dynamics. Visual only.

## Generic Seven Segment Display
- Assumed single digit, 0.56 inch (14.2 mm) digit height, 10-pin DIP, 7 segments plus decimal point
- Forward voltage: about 2 V per segment at 20 mA for red. Blue and white parts are about 3.8 V
- Continuous current: about 20 to 30 mA per segment, depending on part
- Common cathode or common anode: check the part
- Package size: about 12.6 x 19 x 8 mm
- Derived: at 5 V and 2 V forward drop, a resistor of about 150 ohm gives 20 mA. Use more for dimmer output.
- MuJoCo notes: no dynamics. Visual only.

# Actuators
## Generic 9G Servo
- Assumed SG90-type micro servo
- Weight: 9 g. Size: about 22.2 x 11.8 x 31 mm
- Supply: 4.8 to 6 V
- Stall torque: 1.8 kg.cm at 4.8 V (1.6 kg.cm at 4.8 V and 1.8 at 6 V on one vendor sheet)
- Speed: 0.1 s per 60 degrees at 4.8 V (about 0.09 s at 6 V)
- Range: about 180 degrees. Control: 50 Hz PWM (20 ms period), pulse width about 500 to 2400 us. Centre about 1.5 ms
- Gears: plastic/nylon
- Derived SI: stall torque about 0.177 N.m, no-load speed about 10.5 rad/s
- MuJoCo notes: use a `position` actuator on a hinge joint with `ctrlrange` of about -1.57 to 1.57 rad and `forcerange` of -0.177 to 0.177 N.m. Set joint `damping` to stall torque / no-load speed, about 0.017 N.m.s/rad, to match the speed limit. Tune `kp` to the response you see on the bench.

## Generic DC Motor
- Assumed 130-size brushed hobby motor
- Recommended voltage: 3 to 12 V
- At 6 V (Pololu 130-size): no-load 11,500 rpm, no-load current 70 mA, stall current 800 mA
- Size: 25 x 15 x 20 mm, 18 g, 2 mm shaft
- Other generic 130 motors vary: one lists 9100 +/-1800 rpm no-load, 70 mA max no-load, 500 mA stall, 2.0 V starting voltage. Check your motor's label.
- Derived at 6 V: terminal resistance about 7.5 ohm (6 V / 0.8 A), Ke about 5.0e-3 V.s/rad, Kt roughly equal to Ke, stall torque about 4 mN.m
- MuJoCo notes: use a `motor` actuator with `ctrlrange` of 0 to 1 scaled by `gear` (stall torque), or a `general` actuator. Model back-EMF as joint `damping` = Kt x Ke / R, about 3.3e-6 N.m.s/rad. Add rotor inertia, since it dominates spin-up time.

## Generic Vaccum DC Motor
- Check: not enough information to pin down. This could be a mini diaphragm vacuum pump or a vacuum-cleaner motor. Read the label.
- Typical mini DC diaphragm vacuum pumps found while searching:
  - KNF UNMP 015 (6 V): about 1.5 L/min, ultimate vacuum about 400 mbar absolute, up to 0.32 A
  - 12 V hobby pumps: about 5 L/min, about -65 kPa, 500 mA, 6 W
  - 12 V hobby pumps: about 8 L/min, 1 A, about 10 W
  - 12 V hobby pump: about 10 L/min, about -81 kPa
- MuJoCo notes: for suction on a gripper, use an `adhesion` actuator on the contact geom, with `gain` set from vacuum pressure x cup area. For the motor itself, treat it as a DC motor as above.

## Generic Stepper Motor
- Assumed 28BYJ-48 geared unipolar stepper with ULN2003 driver board
- Voltage: 5 V DC, 4 phases, 5 wires, about 240 mA typical
- Gear ratio: 1/64. Stride angle 5.625 degrees / 64
- Steps per output revolution: 2048 full steps (about 0.176 degrees per step) or 4096 half steps (about 0.088 degrees)
- Rated frequency: 100 Hz. Practical maximum speed is about 15 to 17 rpm
- Torque: pull-in about 300 gf.cm (about 0.029 N.m), in-traction and self-positioning above 34.3 mN.m
- ULN2003 driver: 5 to 12 V, 500 mA per channel, 4 channels
- Check: if your stepper is a NEMA 17 or similar, none of this applies.
- MuJoCo notes: MuJoCo has no stepper element. Use a `position` actuator with a target that moves in 0.176 degree increments at a capped step rate, and set `forcerange` to the pull-in torque. Model missed steps by limiting the step rate.

## Large Servo Motor: YM2763
- Jaycar YM2763: standard-size servo, metal gears, dual bearing, horns included
- Nominal voltage: 6 V
- Torque: 13 kg.cm at full load
- Speed: 58 rpm no load
- Current: 170 mA no load, 1.2 A full load
- Operating temperature: 0 to 50 C
- Derived SI: torque about 1.275 N.m, no-load speed about 6.07 rad/s
- MuJoCo notes: same approach as the 9G servo. `position` actuator, `forcerange` of -1.275 to 1.275 N.m, joint `damping` about 0.21 N.m.s/rad (torque / no-load speed). Size and weight were not listed for this model.

# Microcontrollers
## Generic Arduino Uno
- Assumed Uno Rev3
- MCU: ATmega328P, 8-bit AVR, 16 MHz
- Memory: 32 KB flash (0.5 KB bootloader), 2 KB SRAM, 1 KB EEPROM
- Logic and supply: 5 V. Recommended input 7 to 12 V, limits 6 to 20 V
- I/O: 14 digital pins (6 PWM), 6 analog inputs. 20 mA per I/O pin, 50 mA on the 3.3 V pin
- USB-serial: ATmega16U2, USB-B
- Size: 68.6 x 53.4 mm, 25 g
- MuJoCo notes: the board is a control host, not simulated. Use its limits as constraints in the sim loop, such as the control loop rate and available RAM.

## ESP320-WROVER-IE
- Written as ESP32-WROVER-IE. Check the exact variant (flash and PSRAM size) on the module label.
- SoC: ESP32-D0WD-V3, dual core, up to 240 MHz
- Memory options: 4, 8 or 16 MB quad SPI flash, 8 MB PSRAM (an older 2 MB PSRAM variant is discontinued)
- Antenna: external via connector (U.FL/IPEX), no onboard antenna
- Supply: 3.0 to 3.6 V. Operating temperature -40 to 85 C. Supply should handle 500 mA
- Wireless: 2.4 GHz Wi-Fi 802.11 b/g/n up to 150 Mbps, Bluetooth v4.2 BR/EDR and BLE
- Peripherals: SD card, UART, SPI, SDIO, I2C, LED PWM, motor PWM, I2S, IR, pulse counter, touch, ADC, DAC, TWAI (CAN)
- Module size: 18.0 x 31.4 x 3.3 mm, 38 pins
- MuJoCo notes: control host only. Note the 3.3 V logic when connecting 5 V parts like the HY-SRF05 echo pin.

## ESP-32D
- Assumed ESP32-WROOM-32D module (ESP32-D0WD, dual core, up to 240 MHz). Check the label.
- Flash: 4 MB typical (8 and 16 MB on custom order). No PSRAM
- Antenna: onboard PCB antenna (the -32U variant uses an external connector)
- Supply: 3.0 to 3.6 V. Operating temperature -40 to 85 C. 40 MHz crystal
- Wireless: Wi-Fi 802.11 b/g/n up to 150 Mbps, Bluetooth 4.2 and BLE
- Module size: 18 x 25.5 x 3.1 mm. Marked Not Recommended For New Designs by Espressif
- MuJoCo notes: control host only.

## STM32-G071RB
- Board: NUCLEO-G071RB (STM32 Nucleo-64) with STM32G071RBT6
- Core: Arm Cortex-M0+, up to 64 MHz
- Memory: 128 KB flash, 36 KB RAM
- Supply: 1.7 to 3.6 V. Up to 60 fast I/Os
- Peripherals: 4 USART plus 1 low-power UART, 2 I2C, 2 SPI, one 12-bit ADC with up to 16 channels, DAC, 14 timers
- Clocks: internal 16 MHz RC with PLL option, 4 to 48 MHz crystal oscillator input
- Onboard: ST-LINK/V3 debugger, Arduino and ST morpho headers, user LED LD4 (PA5), user button (PC13)
- MuJoCo notes: control host only. 36 KB RAM and no FPU limit controller complexity.

# Single Board Computers
## Raspberry Pi 3 Model B
- SoC: Broadcom BCM2837, quad-core Arm Cortex-A53 at 1.2 GHz, 64-bit, VideoCore IV GPU
- Memory: 1 GB LPDDR2. Cache 32 KB L1 and 512 KB L2
- Wireless: BCM43438 2.4 GHz 802.11n Wi-Fi and Bluetooth 4.1 with BLE
- Wired: 100 Base Ethernet, 4 USB 2.0 ports
- I/O: 40-pin GPIO, full-size HDMI, CSI camera port, DSI display port, 4-pole stereo and composite video, microSD
- Power: micro USB, supply recommended 2.1 A, up to 2.5 A
- Production: Raspberry Pi lists it in production until at least January 2028
- MuJoCo notes: MuJoCo can run on it, but a Pi 3 is slow for real-time rendering. Better as a host for the control code that talks to a separate simulation machine.

# Sources
- HY-SRF05: datasheetcafe.com/hy-srf05-pdf-23738, manomano listing, eclass-b.uoa.gr SRF05 sheet
- HW-123 / MPU-6050: makerlab.ph HW-123 listing, invensense.tdk.com MPU-6050, ultralibrarian.com MPU6050 datasheet explained, datasheets.com TDK MPU-6050
- GY-271: hackster.io "What is the heading", tinkered.ai/components/gy-271, core-electronics.com.au, siliconchip.com.au (Nov 2018, cheapo modules part 20)
- HW-511: otronic.nl HW-511 listing, shop.pimoroni.com TCRT5000 module, futureelectronics.com Vishay TCRT5000, docs.sunfounder.com line tracking module
- OV7670: OV7670 2006 datasheet, arducam.com, components101.com, docs.cirkitdesigner.com, courses.grainger.illinois.edu ECE445 report
- NRF24L01: Nordic nRF24L01 and nRF24L01+ product specifications, elecrow.com nRF2401 datasheet, thepihut.com TinyShield page
- I2C LCD: docs.sunfounder.com I2C LCD1602, newegg PCF8574 adapter listing
- LED matrix: digikey.com MAX7219 module project, MAX7219/MAX7221 datasheet, berrybase.de, docs.sunfounder.com
- Seven segment: Lite-On LTS-5001AWC, parallax.com 7-segment LED, Luckylight KW1-561
- 9G servo: thepihut.com TowerPro SG90, docs.m5stack.com SG90, kpower.com SG90 guide
- DC motor: pololu.com/product/1117, pishop.us 130 motor, pololu.com/product/1117/faqs
- Vacuum motor: KNF UNMP 015 datasheet, pricecheck.co.za and newegg mini vacuum pump listings
- Stepper: fabacademy.org (Hayashi week10), digikey.de 28BYJ-48 project, tinkered.ai stepper page
- YM2763: jaycar.co.nz and jaycar.com.au YM2763 product pages
- Uno: wevolver.com, shop.pimoroni.com Uno Rev3, mischianti.org
- ESP32-WROVER-IE: documentation.espressif.com WROVER-E/IE datasheet, gridconnect.com, espboards.dev
- ESP-32D: documentation.espressif.com WROOM-32D/32U datasheet
- STM32G071RB: st.com STM32G071RB page, docs.zephyrproject.org, doc.riot-os.org, os.mbed.com
- Raspberry Pi 3 Model B: raspberrypi.com product page, magazine.raspberrypi.com