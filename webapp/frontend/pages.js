// Extra pages: upload a part, review uploads, tune sensor profiles, 3D inspector.
// Uses h(), API, app and refreshParts() from app.js.

// ---------- shared helpers ----------

async function api(path, options = {}) {
  const res = await fetch(`${API}${path}`, options);
  const body = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) {
    const detail = body && body.detail;
    throw new Error(typeof detail === "string" ? detail : detail ? detail.map((d) => `${d.loc.slice(-1)[0]}: ${d.msg}`).join("\n") : res.statusText);
  }
  return body;
}

function reviewerHeaders() {
  let key = "";
  try { key = localStorage.getItem("reviewerKey") || ""; } catch { /* storage blocked */ }
  return key ? { "X-Reviewer-Key": key } : {};
}

function checkBox(check) {
  if (!check || !check.kind) return h("p", { class: "muted" }, "Not checked yet.");
  const facts = check.ok && check.kind !== "none" && check.kind !== "board-profile"
    ? `${check.bodies} bodies · ${check.geoms} geoms · ${check.joints} joints · ${check.actuators} actuators · ` +
      `${check.sensors.length} sensors${check.sensors.length ? ` (${check.sensors.map((s) => s.type).join(", ")})` : ""} · ${check.mass_kg} kg`
    : null;
  return h("div", { class: `check ${check.ok ? "ok" : "bad"}` },
    h("b", {}, check.ok ? "✓ MuJoCo check passed" : "✗ MuJoCo check failed"),
    h("p", {}, check.message),
    facts && h("p", { class: "muted" }, facts));
}

function pageHead(eyebrow, title, sub) {
  return h("div", { class: "page-head" }, h("p", { class: "eyebrow" }, eyebrow), h("h1", {}, title), sub && h("p", { class: "muted" }, sub));
}

// ---------- Upload ----------

function linesToObject(text, numbers) {
  const out = {};
  for (const line of text.split("\n")) {
    const i = line.indexOf(":");
    if (i < 1) continue;
    const key = line.slice(0, i).trim();
    const raw = line.slice(i + 1).trim();
    if (!key || !raw) continue;
    out[key] = numbers && raw !== "" && !Number.isNaN(Number(raw)) ? Number(raw) : raw;
  }
  return out;
}

function vendorsFromLines(text) {
  return text.split("\n").map((l) => l.split("|").map((s) => s.trim())).filter((p) => p[0] && p[1]).map(([name, url, price, currency]) => ({
    name, url, price: price ? Number(price) : null, currency: currency || null,
  }));
}

function uploadPage() {
  const field = (name, label, attrs = {}, hint) => h("label", { class: "field" }, h("span", {}, label),
    attrs.rows ? h("textarea", { name, ...attrs }) : h("input", { name, ...attrs }), hint && h("small", { class: "muted" }, hint));
  const kinds = [...new Set(["sensor", "board", "motor", "actuator", "wheel", "driver", "material", "hardware", "computer", ...parts.map((p) => p.kind)])];
  const result = h("div", {});
  const files = {
    picture: h("input", { type: "file", name: "picture", accept: "image/png,image/jpeg,image/webp" }),
    model: h("input", { type: "file", name: "model", accept: ".xml,.json" }),
    step: h("input", { type: "file", name: "step", accept: ".step,.stp" }),
  };

  const form = h("form", { class: "panel upload-form", onsubmit: submit },
    h("h2", {}, "Part details"),
    h("div", { class: "form-grid" },
      field("id", "Part ID", { required: "", pattern: "[a-z0-9]+(-[a-z0-9]+)*", placeholder: "e.g. gp2y0a21" }, "Lowercase letters, numbers and dashes. Used in links."),
      field("name", "Name", { required: "", placeholder: "e.g. Sharp GP2Y0A21" }),
      h("label", { class: "field" }, h("span", {}, "Kind"), h("select", { name: "kind" }, kinds.map((k) => h("option", { value: k }, k)))),
      field("subtitle", "Short description", { placeholder: "e.g. Infrared distance sensor" })),
    field("description", "Description", { rows: "3" }),
    h("div", { class: "form-grid" },
      field("specs", "Specifications", { rows: "5", placeholder: "Range: 10–80 cm\nSupply: 5 V" }, "One per line: name: value"),
      field("behavior", "Simulation behaviour", { rows: "5", placeholder: "range_min_m: 0.1\nrange_max_m: 0.8\nnoise_std_m: 0.008" }, "Numbers the simulator uses. Put the unit in the name.")),
    field("vendors", "Where to buy", { rows: "3", placeholder: "SparkFun | https://www.sparkfun.com/products/242 | 15.50 | USD" },
      "One per line: shop | product page link | price | currency. Price is optional; product pages also give us a photo."),
    h("div", { class: "form-grid" },
      field("source", "Datasheet or reference link", { type: "url", placeholder: "https://…" }),
      field("reference", "Reference link label", { placeholder: "e.g. Datasheet" })),
    field("provenance", "Where the numbers come from", { placeholder: "e.g. Datasheet values; noise measured on our bench" }),
    h("h2", {}, "Files"),
    h("div", { class: "form-grid three" },
      h("label", { class: "field" }, h("span", {}, "Photo"), files.picture, h("small", { class: "muted" }, "JPEG, PNG or WebP")),
      h("label", { class: "field" }, h("span", {}, "MuJoCo model"), files.model, h("small", { class: "muted" }, ".xml model or .json board profile. Checked in MuJoCo.")),
      h("label", { class: "field" }, h("span", {}, "CAD model (STEP)"), files.step, h("small", { class: "muted" }, "Optional, for placing the part in your own 3D design"))),
    h("div", { class: "ctas", style: "justify-content:flex-start" },
      h("button", { class: "btn btn-primary", type: "submit" }, "Submit for review"),
      h("button", { class: "btn btn-ghost", type: "button", onclick: fillExample }, "Fill with example part")),
    result);

  async function fillExample() {
    const ex = await (await fetch("examples/gp2y0a21.json")).json();
    const set = (name, value) => { form.elements[name].value = value ?? ""; };
    set("id", `${ex.id}-${Math.random().toString(36).slice(2, 6)}`);
    ["name", "kind", "subtitle", "description", "source", "reference", "provenance"].forEach((k) => set(k, ex[k]));
    set("specs", Object.entries(ex.specs).map(([k, v]) => `${k}: ${v}`).join("\n"));
    set("behavior", Object.entries(ex.behavior).map(([k, v]) => `${k}: ${v}`).join("\n"));
    set("vendors", ex.vendors.map((v) => [v.name, v.url, v.price ?? "", v.currency ?? ""].join(" | ")).join("\n"));
    for (const [input, file, type] of [[files.picture, "gp2y0a21.png", "image/png"], [files.model, "gp2y0a21.xml", "application/xml"], [files.step, "gp2y0a21.step", "application/step"]]) {
      const blob = await (await fetch(`examples/${file}`)).blob();
      const transfer = new DataTransfer();
      transfer.items.add(new File([blob], file, { type }));
      input.files = transfer.files;
    }
    result.replaceChildren(h("p", { class: "muted" }, "Example filled in, including a photo, MuJoCo model and STEP file. Press Submit for review."));
  }

  async function submit(e) {
    e.preventDefault();
    const f = form.elements;
    const part = {
      id: f.id.value.trim(), name: f.name.value.trim(), kind: f.kind.value, subtitle: f.subtitle.value.trim(),
      description: f.description.value.trim(), specs: linesToObject(f.specs.value, false),
      behavior: linesToObject(f.behavior.value, true), vendors: vendorsFromLines(f.vendors.value),
      source: f.source.value.trim() || null, reference: f.reference.value.trim() || null, provenance: f.provenance.value.trim(),
    };
    result.replaceChildren(h("p", { class: "muted" }, "Uploading…"));
    try {
      await api("/parts", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(part) });
      let saved = await api(`/parts/${part.id}`);
      const data = new FormData();
      for (const [name, input] of Object.entries(files)) if (input.files[0]) data.append(name, input.files[0]);
      if ([...data.keys()].length) saved = await api(`/parts/${part.id}/files`, { method: "POST", body: data });
      result.replaceChildren(h("div", { class: "note ok-note" },
        h("b", {}, `“${saved.name}” is uploaded and waiting for review.`),
        checkBox(saved.model_check),
        h("p", {}, h("a", { href: "#/review" }, "Go to the review page →"))));
    } catch (err) {
      result.replaceChildren(h("p", { class: "note bad-note" }, `Couldn't upload: ${err.message}`));
    }
  }

  app.replaceChildren(h("div", { class: "container detail" },
    pageHead("Contribute", "Upload a part", "Share a part's specs, where to buy it, and its simulation files. A reviewer checks it before it appears in the catalogue."),
    form));
  window.scrollTo(0, 0);
}

// ---------- Review ----------

async function reviewPage() {
  let key = "";
  try { key = localStorage.getItem("reviewerKey") || ""; } catch { /* storage blocked */ }
  const health = await api("/health");
  const list = h("div", { class: "review-list" }, h("p", { class: "muted" }, "Loading…"));
  const keyBox = health.reviewer_key_required && h("label", { class: "field", style: "max-width:320px" }, h("span", {}, "Reviewer key"),
    h("input", { type: "password", value: key, oninput: (e) => { try { localStorage.setItem("reviewerKey", e.target.value); } catch { /* ignore */ } } }));

  async function load() {
    const pending = await api("/review");
    if (!pending.length) {
      list.replaceChildren(h("p", { class: "muted" }, "Nothing waiting for review. ", h("a", { href: "#/upload" }, "Upload a part")));
      return;
    }
    list.replaceChildren(...pending.map((p) => {
      const msg = h("p", { class: "form-msg" });
      const act = async (path, method, label) => {
        try {
          await api(path, { method, headers: reviewerHeaders() });
          msg.textContent = `${label}.`;
          await refreshParts();
          load();
        } catch (err) { msg.textContent = err.message; }
      };
      return h("div", { class: "panel review-item" },
        h("div", { class: "review-top" },
          thumb(p),
          h("div", {},
            badges(p),
            h("h3", {}, p.name, h("span", { class: "muted" }, `  ${p.id}`)),
            h("p", { class: "muted" }, p.subtitle),
            h("p", { class: "muted" }, [
              p.model_url ? `Model: ${p.model_file}` : "No model", p.step_url ? "STEP file ✓" : "No STEP",
              `${p.images.length} photo(s)`, `${p.vendors.length} vendor link(s)`].join(" · ")),
            checkBox(p.model_check),
            h("div", { class: "ctas", style: "justify-content:flex-start;margin-top:10px" },
              h("button", { class: "btn btn-primary btn-small", onclick: () => act(`/parts/${p.id}/approve`, "POST", "Approved") }, "Approve"),
              h("button", { class: "btn btn-ghost btn-small", onclick: () => confirm(`Reject and delete “${p.name}”?`) && act(`/parts/${p.id}`, "DELETE", "Rejected") }, "Reject"),
              h("button", { class: "btn btn-ghost btn-small", onclick: () => act(`/parts/${p.id}/check`, "GET", "Checked again") }, "Re-run MuJoCo check"),
              h("a", { class: "btn btn-ghost btn-small", href: `#/part/${p.id}` }, "View"),
              p.model_url && !(p.model_file || "").endsWith(".json") && h("a", { class: "btn btn-ghost btn-small", href: `#/inspect/${p.id}` }, "Inspect in 3D")),
            msg)));
    }));
  }

  app.replaceChildren(h("div", { class: "container detail" },
    pageHead("Review", "Parts waiting for review", "Approve parts to publish them. A part whose MuJoCo model fails the check can't be approved."),
    keyBox, list));
  load();
  window.scrollTo(0, 0);
}

// ---------- Profile editor ----------

function mulberry32(seed) {
  return () => {
    seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// Simulate a target moving away and back; return actual distance, ideal and realistic readings.
function simulateSensor(p) {
  const rand = mulberry32(42);
  const gauss = () => Math.sqrt(-2 * Math.log(rand() + 1e-12)) * Math.cos(2 * Math.PI * rand());
  const T = 6, dt = 0.005, top = (p.range_max_m || 1) * 1.2;
  const actual = [], ideal = [], real = [];
  const history = [];
  let held = null, nextSample = 0;
  for (let t = 0; t <= T; t += dt) {
    const d = t < T / 2 ? (t / (T / 2)) * top : (2 - t / (T / 2)) * top;
    actual.push([t, d]);
    const inRange = d >= (p.range_min_m ?? 0) && d <= (p.range_max_m ?? Infinity);
    ideal.push([t, inRange ? d : null]);
    history.push([t, d]);
    const delayed = history.find(([ht]) => ht >= t - (p.latency_ms ?? 0) / 1000) || history[0];
    if (t >= nextSample) {
      nextSample = t + 1 / Math.max(p.update_hz ?? 50, 0.1);
      const dd = delayed[1];
      const ok = dd >= (p.range_min_m ?? 0) && dd <= (p.range_max_m ?? Infinity) && rand() >= (p.dropout_rate ?? 0);
      held = ok ? dd + (p.bias ?? 0) + gauss() * (p.noise_std ?? 0) : null;
    }
    real.push([t, held]);
  }
  return { actual, ideal, real, top, T };
}

function drawChart(canvas, data) {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, hgt = canvas.clientHeight;
  canvas.width = w * dpr; canvas.height = hgt * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  const css = getComputedStyle(document.documentElement);
  const pad = { l: 48, r: 12, t: 12, b: 30 };
  const x = (t) => pad.l + (t / data.T) * (w - pad.l - pad.r);
  const y = (d) => hgt - pad.b - (d / data.top) * (hgt - pad.t - pad.b);
  ctx.clearRect(0, 0, w, hgt);
  ctx.strokeStyle = css.getPropertyValue("--line"); ctx.fillStyle = css.getPropertyValue("--muted");
  ctx.font = "12px Inter, sans-serif"; ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const d = (data.top / 4) * i;
    ctx.beginPath(); ctx.moveTo(pad.l, y(d)); ctx.lineTo(w - pad.r, y(d)); ctx.stroke();
    ctx.fillText(`${d.toFixed(2)} m`, 4, y(d) + 4);
  }
  ctx.fillText("time (s) →", w - 80, hgt - 8);
  const line = (points, color, width, dash = []) => {
    ctx.strokeStyle = color; ctx.lineWidth = width; ctx.setLineDash(dash); ctx.beginPath();
    let pen = false;
    for (const [t, d] of points) {
      if (d == null) { pen = false; continue; }
      pen ? ctx.lineTo(x(t), y(d)) : ctx.moveTo(x(t), y(d)); pen = true;
    }
    ctx.stroke(); ctx.setLineDash([]);
  };
  line(data.actual, "#9aa59f", 1.5, [5, 4]);
  line(data.ideal, css.getPropertyValue("--green"), 2.5);
  line(data.real, "#d9821e", 1.5);
}

async function profilePage(id) {
  const [part, profiles] = await Promise.all([api(`/parts/${encodeURIComponent(id)}`), api(`/parts/${encodeURIComponent(id)}/profiles`)]);
  let current = profiles[profiles.length - 1];
  let values = { ...current.params };
  const isSensor = part.kind === "sensor";
  const canvas = isSensor && h("canvas", { class: "chart" });
  const slidersBox = h("div", { class: "sliders" });
  const msg = h("p", { class: "form-msg muted" });

  const redraw = () => canvas && drawChart(canvas, simulateSensor(values));
  const renderSliders = () => {
    const specs = { ...profiles[0].sliders, ...current.sliders };
    slidersBox.replaceChildren(...Object.keys(values).map((key) => {
      const s = specs[key] || { label: key, unit: "", min: 0, max: Math.max(1, values[key] * 3), step: 0.001 };
      const out = h("span", { class: "slider-value" }, `${values[key]} ${s.unit}`);
      return h("label", { class: "slider" },
        h("span", { class: "slider-label" }, s.label, h("small", { class: "muted" }, `  ${key}`)),
        h("input", { type: "range", min: String(s.min), max: String(s.max), step: String(s.step), value: String(values[key]),
          oninput: (e) => { values[key] = Number(e.target.value); out.textContent = `${values[key]} ${s.unit}`; redraw(); } }),
        out);
    }));
  };
  const picker = h("select", { onchange: (e) => { current = profiles[Number(e.target.value)]; values = { ...current.params }; renderSliders(); redraw(); } },
    profiles.map((p, i) => h("option", { value: String(i), ...(p === current ? { selected: "" } : {}) }, `${p.name}${p.id ? ` (by ${p.author})` : ""}`)));
  const save = h("form", { class: "form-row", onsubmit: async (e) => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(save));
    try {
      await api(`/parts/${encodeURIComponent(id)}/profiles`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: d.name, author: d.author, params: values }) });
      profilePage(id);
    } catch (err) { msg.textContent = err.message; }
  } },
    h("input", { name: "name", placeholder: "Profile name, e.g. Measured on carpet", required: "", maxlength: "60" }),
    h("input", { name: "author", placeholder: "Your name", required: "", maxlength: "60" }),
    h("button", { class: "btn btn-primary btn-small", type: "submit" }, "Save as new profile"));

  app.replaceChildren(h("div", { class: "container detail" },
    h("a", { href: `#/part/${id}` }, `← ${part.name}`),
    pageHead("Sensor profile", `Tune ${part.name}`, "Move the sliders to match how your real part behaves. The chart simulates a target moving away and back."),
    h("div", { class: "profile-layout" },
      h("div", { class: "panel" },
        h("label", { class: "field" }, h("span", {}, "Start from profile"), picker),
        slidersBox),
      h("div", { class: "panel" },
        isSensor ? [h("h2", {}, "Ideal vs realistic reading"), canvas,
          h("p", { class: "legend" },
            h("span", { class: "key dashed" }), "Actual distance  ", h("span", { class: "key green" }), "Ideal sensor  ",
            h("span", { class: "key orange" }), "Simulated reading (noise, delay, update rate, dropouts)")]
          : h("p", { class: "muted" }, "Live preview is available for sensors. These values are still saved with the profile."),
        h("h2", { style: "margin-top:18px" }, "Save"), save, msg,
        h("p", {}, h("a", { href: `${API}/parts/${id}/bundle${current.id ? `?profile_id=${current.id}` : ""}`, target: "_blank" },
          "Download part bundle (model + behaviour + profile) for the simulator"))))));
  renderSliders();
  redraw();
  window.addEventListener("resize", redraw, { once: true });
  window.scrollTo(0, 0);
}

// ---------- 3D inspector ----------

const THREE_URLS = [
  "https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js",
  "https://cdn.jsdelivr.net/npm/three@0.128.0/examples/js/controls/OrbitControls.js",
];
let threeReady;
function loadThree() {
  threeReady ||= THREE_URLS.reduce((chain, src) => chain.then(() => new Promise((ok, fail) => {
    const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = () => fail(new Error(`Couldn't load ${src}`));
    document.head.append(s);
  })), Promise.resolve());
  return threeReady;
}

async function inspectPage(target) {
  const isCar = target === "robot-car";
  const url = isCar ? "/assemblies/robot-car/inspect" : `/parts/${encodeURIComponent(target)}/inspect`;
  const title = isCar ? "Robot car (assembled from catalogue parts)" : (await api(`/parts/${encodeURIComponent(target)}`)).name;
  const view = h("div", { class: "viewer" }, h("p", { class: "muted pad" }, "Loading 3D view…"));
  const side = h("div", { class: "inspect-side" });
  app.replaceChildren(h("div", { class: "container detail" },
    h("a", { href: isCar ? "#/" : `#/part/${target}` }, "← Back"),
    pageHead("Inspect", title, "Computed by MuJoCo. Step through the sensors to see where each reading comes from, and move the joints with the sliders."),
    h("div", { class: "inspect-layout" }, view, side)));

  let scene;
  try {
    [scene] = await Promise.all([api(url), loadThree()]);
  } catch (err) {
    view.replaceChildren(h("p", { class: "note bad-note" }, err.message));
    return;
  }
  const T = window.THREE;
  const renderer = new T.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(window.devicePixelRatio || 1);
  view.replaceChildren(renderer.domElement);
  const world = new T.Scene();
  const camera = new T.PerspectiveCamera(40, 1, 0.001, 50);
  camera.up.set(0, 0, 1);
  const controls = new T.OrbitControls(camera, renderer.domElement);
  world.add(new T.AmbientLight(0xffffff, 0.65));
  const sun = new T.DirectionalLight(0xffffff, 0.75); sun.position.set(1, -1.5, 2); world.add(sun);

  const matrixOf = (pos, mat) => new T.Matrix4().set(mat[0], mat[1], mat[2], pos[0], mat[3], mat[4], mat[5], pos[1], mat[6], mat[7], mat[8], pos[2], 0, 0, 0, 1);
  const geomMeshes = scene.geoms.map((g) => {
    let geo;
    const [a, b, c] = g.size;
    if (g.type === "box") geo = new T.BoxGeometry(2 * a, 2 * b, 2 * c);
    else if (g.type === "sphere") geo = new T.SphereGeometry(a, 24, 16);
    else if (g.type === "ellipsoid") { geo = new T.SphereGeometry(1, 24, 16); geo.scale(a, b, c); }
    else if (g.type === "cylinder" || g.type === "capsule") { geo = new T.CylinderGeometry(a, a, 2 * b, 32); geo.rotateX(Math.PI / 2); }
    else if (g.type === "plane") geo = new T.PlaneGeometry(2 * (a || 2), 2 * (b || 2));
    else geo = new T.BoxGeometry(0.01, 0.01, 0.01);
    const [r, gg, bb, alpha] = g.rgba;
    const mesh = new T.Mesh(geo, new T.MeshStandardMaterial({ color: new T.Color(r, gg, bb), transparent: alpha < 1, opacity: alpha, roughness: 0.75 }));
    mesh.matrixAutoUpdate = false;
    mesh.matrix.copy(matrixOf(g.pos, g.mat));
    mesh.userData.plane = g.type === "plane";
    mesh.userData.world = g.body === "world";  // floor, test wall, line: not part of the robot
    world.add(mesh);
    return mesh;
  });

  const overlay = new T.Group(); world.add(overlay);
  let selected = 0, showAll = false, showAxes = true;

  function drawOverlays() {
    overlay.clear();
    scene.sensors.forEach((s, i) => {
      if (!s.pos || !s.dir) return;
      const active = i === selected;
      if (!active && !showAll) return;
      const reading = s.reading[0];
      const length = reading > 0 ? Math.min(reading, s.range_max_m) : Math.min(s.range_max_m, 0.6);
      const half = ((s.cone_deg || 0) / 2) * (Math.PI / 180);
      if (half > 0) {
        const cone = new T.ConeGeometry(Math.max(length * Math.tan(half), 0.001), length, 32, 1, true);
        cone.translate(0, -length / 2, 0); cone.rotateX(-Math.PI / 2);
        const m = new T.Mesh(cone, new T.MeshBasicMaterial({ color: active ? 0xd9821e : 0x166149, transparent: true, opacity: active ? 0.28 : 0.12, side: T.DoubleSide, depthWrite: false }));
        m.matrixAutoUpdate = false; m.matrix.copy(matrixOf(s.pos, s.mat)); overlay.add(m);
      }
      const start = new T.Vector3(...s.pos), dir = new T.Vector3(...s.dir);
      const end = start.clone().add(dir.clone().multiplyScalar(length));
      overlay.add(new T.Line(new T.BufferGeometry().setFromPoints([start, end]), new T.LineBasicMaterial({ color: active ? 0xd9821e : 0x166149 })));
      const dot = new T.Mesh(new T.SphereGeometry(active ? 0.004 : 0.003, 12, 8), new T.MeshBasicMaterial({ color: reading > 0 ? 0xd9241e : 0x999999 }));
      dot.position.copy(reading > 0 ? end : start); overlay.add(dot);
    });
    if (showAxes) {
      for (const j of scene.joints) {
        const arrow = new T.ArrowHelper(new T.Vector3(...j.axis).normalize(), new T.Vector3(...j.anchor), 0.06, 0x3b6fb6, 0.015, 0.01);
        overlay.add(arrow);
      }
    }
  }

  // Frame the camera on everything except the floor.
  const box = new T.Box3();
  const robotMeshes = geomMeshes.filter((m) => !m.userData.plane && !m.userData.world);
  (robotMeshes.length ? robotMeshes : geomMeshes.filter((m) => !m.userData.plane)).forEach((m) => {
    m.geometry.computeBoundingBox(); box.union(m.geometry.boundingBox.clone().applyMatrix4(m.matrix));
  });
  const center = box.getCenter(new T.Vector3()), size = box.getSize(new T.Vector3()).length() || 0.2;
  controls.target.copy(center);
  camera.position.copy(center).add(new T.Vector3(size * 0.9, -size * 1.4, size * 0.75));
  const grid = new T.GridHelper(1, 20, 0xbfc7bf, 0xdde2d9); grid.rotateX(Math.PI / 2); grid.position.z = 0.0005; world.add(grid);

  function resize() {
    const w = view.clientWidth, hgt = Math.max(380, Math.min(620, w * 0.7));
    renderer.setSize(w, hgt); camera.aspect = w / hgt; camera.updateProjectionMatrix();
  }
  resize();
  window.addEventListener("resize", resize);
  (function loop() { if (!renderer.domElement.isConnected) return; controls.update(); renderer.render(world, camera); requestAnimationFrame(loop); })();

  // Side panel: sensors, joints/actuators.
  const qpos = Object.fromEntries(scene.joints.map((j) => [j.name, j.value]));
  let pending;
  const refresh = () => {
    clearTimeout(pending);
    pending = setTimeout(async () => {
      scene = await api(`${url}?qpos=${encodeURIComponent(JSON.stringify(qpos))}`);
      scene.geoms.forEach((g, i) => geomMeshes[i] && geomMeshes[i].matrix.copy(matrixOf(g.pos, g.mat)));
      drawOverlays(); renderSide();
    }, 60);
  };

  function renderSide() {
    const s = scene.sensors[selected];
    const sensorCard = s ? h("div", { class: "panel" },
      h("h2", {}, `Sensor ${selected + 1} of ${scene.sensors.length}`),
      h("p", {}, h("b", {}, s.name), h("span", { class: "muted" }, `  ${s.type}`)),
      h("table", { class: "kv" },
        h("tr", {}, h("td", {}, "Reading"), h("td", {}, s.type === "rangefinder" ? (s.reading[0] < 0 ? "no echo (nothing in range)" : `${s.reading[0].toFixed(3)} m`) : s.reading.join(", "))),
        s.site && h("tr", {}, h("td", {}, "Comes from"), h("td", {}, `site “${s.site}”`)),
        s.pos && h("tr", {}, h("td", {}, "Position"), h("td", {}, s.pos.map((v) => v.toFixed(3)).join(", ") + " m")),
        s.dir && h("tr", {}, h("td", {}, "Points along"), h("td", {}, s.dir.map((v) => v.toFixed(2)).join(", "))),
        s.cone_deg ? h("tr", {}, h("td", {}, "Beam width"), h("td", {}, `${s.cone_deg}°`)) : null),
      h("div", { class: "ctas", style: "justify-content:flex-start;margin-top:10px" },
        h("button", { class: "btn btn-ghost btn-small", onclick: () => { selected = (selected - 1 + scene.sensors.length) % scene.sensors.length; drawOverlays(); renderSide(); } }, "← Previous"),
        h("button", { class: "btn btn-primary btn-small", onclick: () => { selected = (selected + 1) % scene.sensors.length; drawOverlays(); renderSide(); } }, "Next sensor →")))
      : h("div", { class: "panel" }, h("h2", {}, "Sensors"), h("p", { class: "muted" }, "This model has no sensors."));

    const driving = Object.fromEntries(scene.actuators.filter((a) => a.joint).map((a) => [a.joint, a.name]));
    const jointCard = h("div", { class: "panel" },
      h("h2", {}, "Joints and actuators"),
      scene.joints.length ? scene.joints.map((j) => {
        const range = j.limited ? j.range : j.type === "hinge" ? [-Math.PI, Math.PI] : [-0.1, 0.1];
        const out = h("span", { class: "slider-value" }, j.type === "hinge" ? `${(qpos[j.name] * 180 / Math.PI).toFixed(0)}°` : `${qpos[j.name].toFixed(3)} m`);
        return h("label", { class: "slider" },
          h("span", { class: "slider-label" }, j.name, h("small", { class: "muted" }, `  ${j.type}${driving[j.name] ? ` · driven by ${driving[j.name]}` : " · passive"}`)),
          h("input", { type: "range", min: String(range[0]), max: String(range[1]), step: "0.01", value: String(qpos[j.name]),
            oninput: (e) => { qpos[j.name] = Number(e.target.value); out.textContent = j.type === "hinge" ? `${(qpos[j.name] * 180 / Math.PI).toFixed(0)}°` : `${qpos[j.name].toFixed(3)} m`; refresh(); } }),
          out);
      }) : h("p", { class: "muted" }, "No moving joints: everything is fixed."),
      h("label", { class: "check-row" }, h("input", { type: "checkbox", ...(showAll ? { checked: "" } : {}), onchange: (e) => { showAll = e.target.checked; drawOverlays(); } }), " Show all sensor beams"),
      h("label", { class: "check-row" }, h("input", { type: "checkbox", ...(showAxes ? { checked: "" } : {}), onchange: (e) => { showAxes = e.target.checked; drawOverlays(); } }), " Show joint axes (blue arrows)"));
    side.replaceChildren(sensorCard, jointCard, h("p", { class: "muted small" }, `MuJoCo ${scene.mujoco_version} · drag to orbit, scroll to zoom`));
  }
  drawOverlays();
  renderSide();
}
