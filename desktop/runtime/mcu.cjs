// Persistent local Uno process. One request per physics tick, time in CPU cycles.
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const readline = require("node:readline");
const avr = require("./vendor/avr8js/cjs/index.js");

function loadFlash(hex, bytes) {
  const image = Buffer.alloc(bytes, 0xff);
  let base = 0;
  let ended = false;
  for (const text of hex.trim().split(/\r?\n/).filter(Boolean)) {
    if (ended || !/^:(?:[a-f\d]{2})+$/i.test(text)) throw Error("Invalid Intel HEX");
    const row = Buffer.from(text.slice(1), "hex");
    if (row.length !== row[0] + 5 || (row.reduce((a, b) => a + b, 0) & 255)) {
      throw Error("Firmware record length or checksum mismatch");
    }
    const offset = row.readUInt16BE(1);
    const type = row[3];
    if (type === 0) {
      if (base + offset + row[0] > bytes) throw Error("Firmware exceeds flash");
      row.copy(image, base + offset, 4, 4 + row[0]);
    } else if (type === 2 || type === 4) {
      base = row.readUInt16BE(4) * (type === 2 ? 16 : 65536);
    } else if (type === 1) ended = true;
    else if (type !== 3 && type !== 5) throw Error("Unknown HEX record");
  }
  if (!ended) throw Error("Missing HEX EOF");
  const words = new Uint16Array(bytes / 2);
  for (let i = 0; i < words.length; i++) words[i] = image.readUInt16LE(i * 2);
  return words;
}

function makeRuntime(config) {
  const { board, bindings, behavior } = config;
  if (board.mcu !== "atmega328p" || board.clock_hz !== 16000000) throw Error("Expected Uno R3");
  const hz = board.clock_hz;
  const cpu = new avr.CPU(loadFlash(config.hex, board.flash_bytes), 2048);
  const portD = new avr.AVRIOPort(cpu, avr.portDConfig);
  const portB = new avr.AVRIOPort(cpu, avr.portBConfig);
  new avr.AVRIOPort(cpu, avr.portCConfig);
  for (const timer of [avr.timer0Config, avr.timer1Config, avr.timer2Config]) new avr.AVRTimer(cpu, timer);

  const pin = n => ({port: n < 8 ? portD : portB, bit: n % 8});
  const trig = pin(bindings.trigger_pin), echo = pin(bindings.echo_pin), pwm = pin(bindings.pwm_pin);
  const module = new WebAssembly.Module(fs.readFileSync(path.join(__dirname, "vendor/picsimlab/sensor.wasm")));
  const sensor = new WebAssembly.Instance(module).exports;
  let rise = null, cm = null, budget = 0, triggers = 0, echoes = 0;
  function transition() {
    const next = sensor.transition();
    const high = Boolean(sensor.echo());
    echo.port.setPin(echo.bit, high);
    if (high) echoes++;
    if (next) cpu.addClockEvent(transition, next);
  }
  trig.port.addListener((value, previous) => {
    const mask = 1 << trig.bit;
    if (!((value ^ previous) & mask)) return;
    if (value & mask) { rise = cpu.cycles; return; }
    if (rise !== null && cpu.cycles - rise >= hz * behavior.trigger_min_us / 1e6) {
      triggers++;
      if (cm !== null) {
        cpu.clearClockEvent(transition);
        cpu.addClockEvent(transition, sensor.trigger(cm, hz));
      }
    }
    rise = null;
  });

  // Integrate the real PWM pin over each physics interval, including static 0/1.
  let high = false, edge = 0, highCycles = 0;
  pwm.port.addListener((value, previous) => {
    const mask = 1 << pwm.bit;
    if (!((value ^ previous) & mask)) return;
    if (high) highCycles += cpu.cycles - edge;
    edge = cpu.cycles;
    high = Boolean(value & mask);
  });
  return ({seconds, distance}) => {
    if (!(seconds > 0 && seconds <= 1) || !Number.isFinite(distance)) throw Error("Invalid physics sample");
    cm = distance >= behavior.min_m && distance <= behavior.max_m ? distance * 100 : null;
    const start = cpu.cycles;
    edge = start;
    highCycles = 0;
    budget += seconds * hz;
    while (cpu.cycles < Math.round(budget)) {
      avr.avrInstruction(cpu);
      cpu.tick();
    }
    if (high) highCycles += cpu.cycles - edge;
    const duty = cpu.cycles > start ? highCycles / (cpu.cycles - start) : Number(high);
    return {duty, cycles: cpu.cycles, triggers, echoes};
  };
}

let advance;
const lines = readline.createInterface({input: process.stdin, crlfDelay: Infinity});
lines.on("line", line => {
  try {
    const request = JSON.parse(line);
    if (!advance) {
      advance = makeRuntime(request);
      process.stdout.write('{"ready":true}\n');
    } else process.stdout.write(JSON.stringify(advance(request)) + "\n");
  } catch (error) {
    process.stderr.write(String(error) + "\n");
    process.exit(1);
  }
});
