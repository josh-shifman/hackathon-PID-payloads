/* Local design prototype. All samples come from the bundled bench capture. */
const $ = (id) => document.getElementById(id);
const sampleAt = (ms) => samples[Math.max(0, Math.min(samples.length - 1, Math.round(ms / 2) - 1))];
let view = "review";
let nearWindow = false;
let cursor = 444;
let connection = "local";
let budget = 30;

function meanDuty(startMs, endMs) {
  const window = samples.filter(row => startMs < row[0] && row[0] <= endMs);
  return window.reduce((total, row) => total + row[2], 0) / window.length;
}
const nearSamples = samples.filter(row => row[0] > 400 && row[0] <= 800);
const firstLow = nearSamples.find((row, i) => i + 2 < nearSamples.length &&
  nearSamples.slice(i, i + 3).every(sample => sample[2] <= 5));
const responseMs = firstLow[0] - 400;
const nearDuty = meanDuty(700, 800);
const farDuties = [meanDuty(300, 400), meanDuty(1100, 1200)];

function markCheck(id, passed, measurement = "") {
  $(id).textContent = measurement + (passed ? "Pass" : "Fail");
  $(id).className = passed ? "pass" : "fail";
}

function refreshChecks() {
  const passed = budget >= responseMs;
  const nearPassed = nearDuty <= 5;
  const farPassed = farDuties.every(duty => duty >= 59 && duty <= 67);
  const failedCount = [passed, nearPassed, farPassed].filter(ok => !ok).length;
  $("verdict").textContent = failedCount ? failedCount + " failed" : "3 / 3 passed";
  $("verdict").className = failedCount ? "status warn" : "status ok";
  $("responseMs").textContent = responseMs;
  markCheck("timingMark", passed);
  markCheck("nearMark", nearPassed, nearDuty.toFixed(2) + "% · ");
  markCheck("farMark", farPassed, [...new Set(farDuties.map(duty => duty.toFixed(2) + "%"))].join(" / ") + " · ");
  $("timingNote").textContent = budget + " ms budget · " + Math.abs(responseMs - budget) + (passed ? " ms inside budget" : " ms over budget");
  $("findingTitle").textContent = passed ? "The output went low within the timing budget." : "The output stayed active past the timing budget.";
  $("findingBody").textContent = "Run 001 moved the target near at 0.400 s. The sensor read 10 cm by 0.402 s, but PWM was still active at 0.442 s. The first sustained low reading was at 0.444 s, a 44 ms response against the selected " + budget + " ms limit.";
}

function cloudControls() {
  const states = {
    local: ["Run 001 is stored locally. Connect Alloy to link a recording and request a finding.", "Connect Alloy"],
    connected: ["Demo workspace connected. Match run 001 to a recording already uploaded to Alloy.", "Link recording"],
    linked: ["Sample mission linked. Review the near-step delay against the selected timing budget.", "Request feedback"]
  };
  const [hint, action] = states[connection];
  $("connectionHint").textContent = hint;
  $("cloudAction").textContent = action;
}

function connectionDialog() {
  if (connection === "linked") {
    navigate("feedback");
    return;
  }
  const local = connection === "local";
  $("dialogTitle").textContent = local ? "Connect to Alloy" : "Link recording";
  $("dialogText").textContent = local
    ? "In the app, this opens the organisation’s Alloy sign-in page in your browser. Preview that connection here."
    : "In the app, upload the run’s MCAP in Alloy, then match its run ID. This preview includes one sample match.";
  $("detailLabel").textContent = local ? "Example organisation endpoint" : "Example mission match";
  $("detailValue").textContent = local ? "https://aus.usealloy.ai/mcp" : "Demo workspace / Sensor bench / Run 001";
  $("confirm").textContent = local ? "Preview connected state" : "Link sample mission";
  $("connect").returnValue = "";
  $("connect").showModal();
}

function drawPlot() {
  if (view !== "review") return;
  const canvas = $("plot");
  const {width, height} = canvas.getBoundingClientRect();
  if (!width || !height) return;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  const lo = nearWindow ? 380 : 0;
  const hi = nearWindow ? 480 : 1200;
  const left = 43, right = width - 18;
  const x = (ms) => left + (ms - lo) / (hi - lo) * (right - left);
  const rows = [{top: 26, bottom: 82, ceiling: 50, col: 1, color: "#bded9e", unit: "cm"},
                {top: 106, bottom: 163, ceiling: 100, col: 2, color: "#90cadd", unit: "%"}];
  function line(x1, y1, x2, y2, color) {
    ctx.strokeStyle = color;
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
  }
  function label(value, px, py, color, align = "left") {
    ctx.font = "12px Consolas, monospace";
    ctx.textAlign = align; ctx.fillStyle = color; ctx.fillText(value, px, py);
  }
  ctx.fillStyle = "#382f26";
  ctx.fillRect(x(400), rows[0].top, x(444) - x(400), rows[1].bottom - rows[0].top);
  const ticks = nearWindow ? [380,400,420,440,460,480] : [0,200,400,600,800,1000,1200];
  for (const ms of ticks) {
    line(x(ms), 26, x(ms), 163, "#303739");
    label((ms / 1000).toFixed(2), x(ms), 181, "#adb8b2", "center");
  }
  const slice = samples.filter(s => s[0] >= lo && s[0] <= hi);
  for (const row of rows) {
    const y = (value) => row.bottom - (row.bottom - row.top) * value / row.ceiling;
    for (const value of [0, row.ceiling / 2, row.ceiling]) {
      line(left, y(value), right, y(value), "#374043");
      label(String(value), left - 8, y(value) + 3, "#adb8b2", "right");
    }
    label(row.unit, 0, row.top - 8, row.color);
    ctx.strokeStyle = row.color; ctx.lineWidth = 1.8; ctx.beginPath();
    ctx.moveTo(x(slice[0][0]), y(slice[0][row.col]));
    for (let i = 1; i < slice.length; i++) {
      ctx.lineTo(x(slice[i][0]), y(slice[i - 1][row.col]));
      ctx.lineTo(x(slice[i][0]), y(slice[i][row.col]));
    }
    ctx.stroke(); ctx.lineWidth = 1;
  }
  line(x(400), 20, x(400), 163, "#d9a474");
  label("Near", x(400) + 4, 15, "#f4bf82");
  if (!nearWindow) label("Far", x(800) + 4, 15, "#adb8b2");
  ctx.setLineDash([3,3]); line(x(cursor), 24, x(cursor), 163, "#edf2ed"); ctx.setLineDash([]);
  const selected = sampleAt(cursor);
  for (const row of rows) {
    const y = row.bottom - selected[row.col] / row.ceiling * (row.bottom - row.top);
    ctx.beginPath(); ctx.arc(x(cursor), y, 3.6, 0, 2 * Math.PI); ctx.fillStyle = row.color; ctx.fill();
  }
  label("Simulation time (s)", (left + right) / 2, 199, "#adb8b2", "center");
}

function setCursor(value) {
  const limits = nearWindow ? [380,480] : [2,1200];
  cursor = sampleAt(Math.max(limits[0], Math.min(limits[1], value)))[0];
  $("cursor").min = limits[0]; $("cursor").max = limits[1]; $("cursor").value = cursor;
  const s = sampleAt(cursor);
  $("sampleValue").textContent = (s[0] / 1000).toFixed(3) + " s · " + s[1].toFixed(1) + " cm · " + s[2].toFixed(1) + "%";
  drawPlot();
}

function setWindow(near, position = cursor) {
  nearWindow = near;
  for (const [id, active] of [["whole", !near], ["detail", near]]) {
    $(id).classList.toggle("active", active);
    $(id).setAttribute("aria-pressed", active);
  }
  setCursor(position);
}

function renderLog(value) {
  const s = sampleAt(value);
  $("logTime").value = s[0];
  const start = Math.max(0, Math.min(samples.length - 11, (s[0] / 2) - 6));
  const rows = samples.slice(start, start + 11).map(row => {
    const tr = document.createElement("tr");
    if (row[0] === s[0]) tr.className = "selected";
    for (const field of [(row[0]/1000).toFixed(3), row[1].toFixed(1), row[2].toFixed(3), row[3], row[4]]) {
      tr.insertCell().textContent = field;
    }
    return tr;
  });
  $("logRows").replaceChildren(...rows);
}

function renderView() {
  const name = location.hash.slice(1);
  view = ["review", "logs", "setup", "feedback"].includes(name) ? name : "review";
  $("review").hidden = view !== "review" && view !== "logs";
  $("telemetryCard").hidden = $("events").hidden = view !== "review";
  $("logCard").hidden = view !== "logs";
  $("setup").hidden = view !== "setup";
  $("feedback").hidden = view !== "feedback";
  $("setupButton").textContent = view === "setup" ? "Back to run" : "Configure test";
  $("heading").textContent = view === "setup" ? "Configure near / far test" : "Near / far response";
  $("contextName").textContent = view === "setup" ? "Test setup" : "Run 001";
  document.querySelectorAll("[data-view]").forEach(button => {
    const active = button.dataset.view === view;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", active);
  });
  if (view === "logs") renderLog(cursor);
  if (view === "review") setCursor(cursor);
}
function navigate(name) {
  if (location.hash === "#" + name) renderView();
  else location.hash = name;
}

document.querySelectorAll("[data-view]").forEach(b => b.onclick = () => navigate(b.dataset.view));
document.querySelectorAll("[data-ms]").forEach(b => b.onclick = () => {
  const ms = Number(b.dataset.ms);
  setWindow(ms === 400 || ms === 444, ms);
});
document.querySelectorAll("[data-log]").forEach(b => b.onclick = () => {
  cursor = Number(b.dataset.log);
  navigate("logs");
});
$("inspectEvidence").onclick = () => { setWindow(true, 444); navigate("review"); };
$("setupButton").onclick = () => { $("budget").value = budget; navigate(view === "setup" ? "review" : "setup"); };
$("runButton").onclick = () => { budget = Number($("budget").value); refreshChecks(); setWindow(false, 444); navigate("review"); };
$("whole").onclick = () => setWindow(false);
$("detail").onclick = () => setWindow(true, 444);
$("cursor").oninput = () => setCursor(Number($("cursor").value));
$("logTime").onchange = () => { cursor = sampleAt(Number($("logTime").value))[0]; renderLog(cursor); };
$("cloudAction").onclick = connectionDialog;
$("connect").addEventListener("close", () => {
  if ($("connect").returnValue === "confirm") connection = connection === "local" ? "connected" : "linked";
  cloudControls();
});
$("plot").onclick = e => {
  const rect = $("plot").getBoundingClientRect();
  const fraction = (e.clientX - rect.left - 43) / (rect.width - 61);
  setCursor(nearWindow ? 380 + 100 * fraction : 1200 * fraction);
};
window.addEventListener("hashchange", renderView);
new ResizeObserver(drawPlot).observe($("plot"));
refreshChecks(); cloudControls(); setWindow(false); renderView();
