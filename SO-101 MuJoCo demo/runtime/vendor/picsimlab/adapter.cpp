// SPDX-License-Identifier: GPL-2.0-or-later
// Headless adapter to PICSimLab's unmodified cpart_hcsr04::Process.
// Replace the GUI slider with continuous centimetres from a MuJoCo rangefinder.
struct picpin { bool value; };
struct PinBus {
    picpin levels[2]{};
    picpin* GetPinsValues() { return levels; }
    void SetPin(unsigned index, bool value) { levels[index - 1].value = value; }
} SpareParts;

struct Clock {
    unsigned hz;
    unsigned MGetInstClockFreq() const { return hz; }
} clockSource;

struct cpart_hcsr04 {
    unsigned pins[2]{1, 2};
    double value{};
    bool old_value{};
    unsigned count{}, delay{};
    Clock* pboard = &clockSource;
    void Process();
} sensor;

// build_sensor.py inserts the upstream Process() definition at this marker.
// UPSTREAM_PROCESS

extern "C" unsigned trigger(double distance_cm, unsigned hz) {
    clockSource.hz = hz;
    sensor.value = 200.0 - distance_cm / 2.0;
    sensor.old_value = true;
    SpareParts.levels[0].value = false;
    sensor.Process();
    return sensor.delay;
}

extern "C" unsigned transition() {
    // Skip quiet cycles, then execute the upstream transition on its due cycle.
    if (sensor.delay) sensor.delay = 1;
    else if (sensor.count) sensor.count = 1;
    sensor.Process();
    return sensor.delay ? sensor.delay : sensor.count;
}

extern "C" unsigned echo() { return SpareParts.levels[1].value; }
