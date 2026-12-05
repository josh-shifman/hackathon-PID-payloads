// Actuate website. Plain JavaScript, no build step. All data comes from the backend API.
// Pages:  #/  home   ·   #/parts[/<kind>]  catalogue   ·   #/part/<id>  one part
// Links like #/#agent open the home page and scroll to that section.

const API = "/api";
const app = document.getElementById("app");
let parts = [];

const SHOWCASE = [
  { img: "img/robot-car.png", title: "Robot car", note: "assembled from catalogue parts" },
  { img: "img/so101.png", title: "SO-101 arm", note: "real Arduino firmware in MuJoCo" },
  { img: "img/motor.png", title: "TT motor + wheel", note: "motor curve built in" },
  { img: "img/sensor.png", title: "HC-SR04", note: "ultrasonic sensor model" },
  { img: "img/board.png", title: "Arduino Uno", note: "emulated with AVR8js" },
  { img: "img/wheel.png", title: "65 mm wheel", note: "friction included" },
];

const GROUPS = [
  { title: "Sensing", kinds: ["sensor"], img: "img/sensor.png", text: "Distance, line, motion. Sensors with their noise and range worked out." },
  { title: "Control", kinds: ["board", "computer"], img: "img/board.png", text: "Microcontrollers that run your real firmware in simulation." },
  { title: "Motion", kinds: ["motor", "actuator", "wheel", "driver"], img: "img/motor.png", text: "Motors, wheels and drivers with real torque and friction." },
  { title: "Build", kinds: ["material", "hardware"], img: "img/robot-car.png", text: "Materials and standard hardware for the rest of the robot." },
];

const AGENT_PROMPT = `Set up Actuate so you can simulate my robot.

1. The parts catalogue API is at ${location.origin}/api (docs: ${location.origin}/docs).
   List parts with GET /api/parts and read one with GET /api/parts/{id}.
2. Install MuJoCo:  pip install mujoco
3. For each part I choose, download its model from the part's model_url and
   attach it to my robot with mujoco.MjSpec.attach(...) at a mount site.
4. Use each part's "behavior" values (noise, range, torque) instead of guessing.
5. Show me the assembled robot before running anything.

If you support MCP, connect to our catalogue tools instead (search_parts, get_part_bundle,
list_profiles, inspect_part): run  uv run --directory webapp/backend python mcp_server.py
from the Actuate repository.`;

// Build an element safely: text always goes in as text, never as HTML.
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") el.className = value;
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value);
  }
  for (const child of children.flat()) if (child != null && child !== false) el.append(child);
  return el;
}

const isDummy = (part) => (part.provenance || "").startsWith("Dummy");
const money = (v) => `$${v.price.toFixed(2)} ${v.currency || ""}`.trim();
const cheapest = (part) => {
  const priced = part.vendors.filter((v) => typeof v.price === "number");
  return priced.length ? priced.reduce((a, b) => (b.price < a.price ? b : a)) : null;
};

function thumb(part, src = part.images[0]) {
  return h("div", { class: "thumb" },
    src ? h("img", { src, alt: part.name, loading: "lazy" }) : h("span", { class: "glyph" }, part.kind));
}

function priceRange(part) {
  const ranges = part.price_ranges || [];
  if (!ranges.length) return null;
  const one = (r) => {
    const cur = r.currency ? ` ${r.currency}` : "";
    return r.min === r.max ? `$${r.min.toFixed(2)}${cur}` : `$${r.min.toFixed(2)} – $${r.max.toFixed(2)}${cur}`;
  };
  return ranges.map(one).join("  ·  ");
}

function stars(rating, count) {
  if (!count) return h("span", { class: "stars muted" }, "No reviews yet");
  const full = Math.round(rating);
  return h("span", { class: "stars", title: `${rating} out of 5` },
    h("span", { class: "star-glyphs" }, "★".repeat(full) + "☆".repeat(5 - full)),
    ` ${rating.toFixed(1)} (${count})`);
}

function badges(part) {
  return h("div", { class: "badges" },
    h("span", { class: "badge" }, part.kind),
    part.model_url && h("span", { class: "badge" }, "MuJoCo model"),
    isDummy(part) && h("span", { class: "badge warn" }, "Example data"));
}

// ---------- Home ----------

function traces() {
  // Circuit-board style lines behind the hero.
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("class", "traces");
  svg.setAttribute("viewBox", "0 0 1200 700");
  svg.setAttribute("preserveAspectRatio", "xMidYMid slice");
  const lines = [
    "M0 120 H220 L300 200 H520", "M1200 90 H980 L900 170 H700", "M0 330 H140 L210 400 H420 L480 340 H600",
    "M1200 360 H1060 L990 430 H760", "M0 560 H260 L330 490 H560", "M1200 600 H900 L840 540 H640",
    "M380 0 V60 L440 120", "M820 0 V50 L760 110", "M600 700 V640 L660 580 H760",
  ];
  lines.forEach((d) => { const p = document.createElementNS(ns, "path"); p.setAttribute("d", d); svg.append(p); });
  [["M0 330 H140 L210 400 H420 L480 340 H600", "pulse"], ["M1200 90 H980 L900 170 H700", "pulse b"]].forEach(([d, c]) => {
    const p = document.createElementNS(ns, "path"); p.setAttribute("d", d); p.setAttribute("class", c); svg.append(p);
  });
  return svg;
}

function showcase() {
  const wrap = h("div", { class: "showcase" });
  const slides = SHOWCASE.map((s, i) =>
    h("figure", { class: "slide", onclick: () => { index = i; layout(); restart(); } },
      h("img", { src: s.img, alt: s.title }),
      h("figcaption", {}, s.title, h("small", {}, s.note))));
  wrap.append(...slides);
  let index = 0;
  let timer;
  const layout = () => {
    const n = slides.length;
    slides.forEach((el, i) => {
      let offset = (i - index + n) % n;
      if (offset > n / 2) offset -= n;
      const abs = Math.abs(offset);
      el.classList.toggle("center", offset === 0);
      el.style.transform = `translateX(calc(-50% + ${offset * 62}%)) scale(${1 - abs * 0.16}) rotateY(${-offset * 8}deg)`;
      el.style.zIndex = String(10 - abs);
      el.style.opacity = abs > 2 ? "0" : String(1 - abs * 0.18);
      el.style.top = `${abs * 18}px`;
    });
  };
  const restart = () => { clearInterval(timer); timer = setInterval(() => { index = (index + 1) % slides.length; layout(); }, 3500); };
  layout();
  restart();
  return wrap;
}

function countFor(kinds) {
  return parts.filter((p) => kinds.includes(p.kind)).length;
}

function homePage(scrollTo) {
  const copyBtn = h("button", {
    class: "btn btn-primary btn-small",
    onclick: async () => {
      try { await navigator.clipboard.writeText(AGENT_PROMPT); copyBtn.textContent = "Copied"; }
      catch { copyBtn.textContent = "Select and copy"; }
      setTimeout(() => (copyBtn.textContent = "Copy prompt"), 1800);
    },
  }, "Copy prompt");

  app.replaceChildren(
    h("section", { class: "hero" }, traces(),
      h("div", { class: "container" },
        h("h1", {}, "Robot Simulation Parts"),
        h("div", { class: "terminal" }, "> FROM PARTS TO SIMULATION", h("span", { class: "cursor" })),
        h("p", { class: "lede" },
          "A shared library of robot parts that already know how they behave. Pick sensors, boards and motors, " +
          "drop them into MuJoCo, and test your real firmware before you build anything."),
        h("div", { class: "ctas" },
          h("a", { class: "btn btn-primary", href: "#/parts" }, "Browse parts"),
          h("a", { class: "btn btn-ghost", href: "#/#agent" },
            h("span", { class: "agent-icons" },
              h("span", { style: "background:#166149" }, ">_"),
              h("span", { style: "background:#c2703d" }, "AI"),
              h("span", { style: "background:#3b6fb6" }, "{}")),
            "Onboard your agent")),
        h("a", { class: "learn", href: "#/#how" }, "Learn more ↓")),
      h("div", { class: "container", style: "position:relative;z-index:1" },
        h("p", { class: "showcase-cta" }, h("a", { href: "#/inspect/robot-car" }, "Inspect the robot car in 3D →"),
          "   ", h("a", { href: "#/upload" }, "Upload a part →"))),
      showcase()),

    h("section", { class: "section alt", id: "catalogue" },
      h("div", { class: "container" },
        h("h2", {}, "Catalogue"),
        h("p", { class: "sub" }, "Every part comes with its specs, where to buy it, and the numbers the simulator needs."),
        h("div", { class: "groups" }, GROUPS.map((g, i) => h("div", {},
          h("p", { class: "eyebrow" }, i < 2 ? (i === 0 ? "Electronics" : " ") : (i === 2 ? "Mechanics" : " ")),
          h("a", { class: "group-card", href: `#/parts/${g.kinds[0]}` },
            h("img", { src: g.img, alt: "" }),
            h("div", {}, h("h3", {}, g.title, h("span", { class: "count" }, `${countFor(g.kinds)} parts`)), h("p", {}, g.text)))))))),

    h("section", { class: "section", id: "how" },
      h("div", { class: "container" },
        h("h2", {}, "How it works"),
        h("p", { class: "sub" }, "From no robot to a robot you can trust, without guessing motor strength or sensor noise."),
        h("div", { class: "steps" },
          h("div", { class: "step" }, h("h3", {}, "Pick parts"), h("p", {}, "Choose real sensors, boards and motors from the catalogue, with vendor links and prices.")),
          h("div", { class: "step" }, h("h3", {}, "Assemble in MuJoCo"), h("p", {}, "Each part's model drops onto your robot. Physical properties and sensor behaviour come with it.")),
          h("div", { class: "step" }, h("h3", {}, "Run real firmware"), h("p", {}, "Your Arduino code runs on an emulated board, reads simulated sensors and drives the motors."))))),

    h("section", { class: "section alt", id: "agent" },
      h("div", { class: "container" },
        h("h2", {}, "Onboard your agent"),
        h("p", { class: "sub" }, "Paste this into your local AI agent so it can find parts and assemble your robot in MuJoCo."),
        h("div", { class: "prompt" }, h("pre", {}, AGENT_PROMPT), copyBtn))),

    h("section", { class: "section", id: "about" },
      h("div", { class: "container" },
        h("h2", {}, "About"),
        h("div", { class: "about" },
          h("p", {}, "We couldn't properly test our university robot until the night before the competition. " +
            "We had the CAD model, the parts and the firmware, but no easy way to simulate them together."),
          h("p", {}, "Actuate is the tool we wished we'd had: a community library of simulation-ready parts, " +
            "plus software that runs real microcontroller firmware against them in MuJoCo."),
          h("p", { class: "muted" }, "Early prototype built at the Alloy Robotics hackathon. Parts marked “Example data” are placeholders.")))));

  if (scrollTo) document.getElementById(scrollTo)?.scrollIntoView();
  else window.scrollTo(0, 0);
}

// ---------- Catalogue ----------

function cataloguePage(kind) {
  const state = { kind: kind || "all", q: "", sort: "name" };
  const sorters = {
    name: (a, b) => a.name.localeCompare(b.name),
    price: (a, b) => (a.price_min ?? Infinity) - (b.price_min ?? Infinity),
    rating: (a, b) => (b.rating ?? 0) - (a.rating ?? 0) || b.review_count - a.review_count,
  };
  const kinds = ["all", ...new Set(parts.map((p) => p.kind))];
  const grid = h("div", { class: "grid" });

  const renderGrid = () => {
    const q = state.q.toLowerCase();
    const shown = parts.filter((p) =>
      (state.kind === "all" || p.kind === state.kind) &&
      [p.name, p.subtitle, p.id, p.description].join(" ").toLowerCase().includes(q)).sort(sorters[state.sort]);
    grid.replaceChildren(...(shown.length ? shown.map(card) : [h("p", { class: "muted" }, "No parts match.")]));
  };
  const chips = h("div", { class: "chips" }, kinds.map((k) =>
    h("button", {
      class: "chip" + (k === state.kind ? " active" : ""),
      onclick: (e) => {
        state.kind = k;
        chips.querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
        e.currentTarget.classList.add("active");
        history.replaceState(null, "", k === "all" ? "#/parts" : `#/parts/${k}`);
        renderGrid();
      },
    }, k === "all" ? "All" : k)));

  app.replaceChildren(h("div", { class: "container" },
    h("div", { class: "page-head" },
      h("p", { class: "eyebrow" }, "Catalogue"),
      h("h1", {}, "Simulation-ready parts"),
      h("p", { class: "muted" }, `${parts.length} parts · specs, vendors and MuJoCo models`)),
    h("div", { class: "toolbar" },
      h("input", { type: "search", placeholder: "Search parts (e.g. ultrasonic, motor)…", oninput: (e) => { state.q = e.target.value; renderGrid(); } }),
      h("select", { class: "sort", "aria-label": "Sort", onchange: (e) => { state.sort = e.target.value; renderGrid(); } },
        h("option", { value: "name" }, "Sort: name"),
        h("option", { value: "price" }, "Sort: lowest price"),
        h("option", { value: "rating" }, "Sort: top rated")),
      chips),
    grid));
  renderGrid();
  window.scrollTo(0, 0);
}

function card(part) {
  const range = priceRange(part);
  return h("a", { class: "card", href: `#/part/${part.id}` },
    thumb(part),
    h("div", { class: "card-body" },
      badges(part),
      h("h3", {}, part.name),
      h("div", { class: "muted" }, part.subtitle),
      stars(part.rating, part.review_count),
      h("div", { class: "price" }, range || h("span", { class: "muted" }, "No price yet"))));
}

// ---------- Part page ----------

function keyValues(obj) {
  const rows = Object.entries(obj || {});
  if (!rows.length) return h("p", { class: "muted" }, "Nothing listed yet.");
  return h("table", { class: "kv" }, rows.map(([k, v]) =>
    h("tr", {}, h("td", {}, k), h("td", {}, typeof v === "object" ? JSON.stringify(v) : String(v)))));
}

function vendors(part) {
  if (!part.vendors.length) return h("p", { class: "muted" }, "No vendors listed yet.");
  const best = cheapest(part);
  const sorted = [...part.vendors].sort((a, b) => (a.price ?? Infinity) - (b.price ?? Infinity));
  return h("table", {}, sorted.map((v) =>
    h("tr", {},
      h("td", {}, v.name),
      h("td", {}, typeof v.price === "number" ? money(v) : h("span", { class: "muted" }, "—"),
        v === best && h("span", { class: "cheapest" }, "cheapest"),
        v.price_source === "shop" && h("span", { class: "live-price", title: "Read from the shop's product page" }, "shop price")),
      h("td", { style: "text-align:right" },
        h("a", { class: "btn btn-primary btn-small", href: v.url, target: "_blank", rel: "noopener noreferrer" }, "View")))));
}

async function partPage(id) {
  const res = await fetch(`${API}/parts/${encodeURIComponent(id)}`);
  if (!res.ok) {
    app.replaceChildren(h("p", { class: "container pad" }, "Part not found. ", h("a", { href: "#/parts" }, "Back to catalogue")));
    return;
  }
  const part = await res.json();
  let mainThumb = thumb(part);
  const gallery = part.images.length > 1 && h("div", { class: "gallery" }, part.images.map((src) =>
    h("button", { class: "gallery-item", onclick: () => { const next = thumb(part, src); mainThumb.replaceWith(next); mainThumb = next; } },
      h("img", { src, alt: "" }))));
  const range = priceRange(part);
  app.replaceChildren(h("div", { class: "container detail" },
    h("a", { href: "#/parts" }, "← All parts"),
    h("div", { class: "detail-top" },
      h("div", {}, mainThumb, gallery),
      h("div", {},
        badges(part),
        h("h1", {}, part.name),
        h("p", { class: "muted" }, part.subtitle),
        h("div", { class: "detail-meta" },
          stars(part.rating, part.review_count),
          range && h("span", { class: "range" }, range)),
        part.description && h("p", {}, part.description),
        h("div", { class: "ctas", style: "justify-content:flex-start;margin-top:20px" },
          h("a", {
            class: "btn btn-primary",
            href: `http://127.0.0.1:8769/add-part?${new URLSearchParams({ part: part.id, catalogue: window.location.origin })}`,
            target: "_blank", rel: "noopener noreferrer",
            title: "Open Actuate and confirm the destination project",
          }, "Add to Actuate"),
          part.model_url && h("a", { class: "btn btn-ghost", href: part.model_url }, "Download MuJoCo model"),
          part.vendors.length > 0 && fetchPicturesButton(part),
          part.model_url && !(part.model_file || "").endsWith(".json") && h("a", { class: "btn btn-ghost", href: `#/inspect/${part.id}` }, "Inspect in 3D"),
          h("a", { class: "btn btn-ghost", href: `#/part/${part.id}/profile` }, part.kind === "sensor" ? "Tune sensor profile" : "Tune profile"),
          part.step_url && h("a", { class: "btn btn-ghost", href: part.step_url }, "Download STEP"),
          part.source && h("a", { class: "btn btn-ghost", href: part.source, target: "_blank", rel: "noopener noreferrer" }, part.reference || "Reference")))),
    h("div", { class: "panels" },
      h("div", { class: "panel" }, h("h2", {}, "Where to buy"), vendors(part)),
      h("div", { class: "panel" }, h("h2", {}, "Specifications"), keyValues(part.specs)),
      h("div", { class: "panel" }, h("h2", {}, "Simulation behaviour"), keyValues(part.behavior)),
      h("div", { class: "panel" }, h("h2", {}, "MuJoCo model"),
        part.model_url ? h("p", {}, `File: ${part.model_file}`) : h("p", { class: "muted" }, "No simulation model yet."),
        part.model_url && checkBox(part.model_check),
        h("p", {}, h("a", { href: `${API}/parts/${part.id}/bundle`, target: "_blank" }, "Part bundle for simulators (JSON)")),
        part.provenance && h("p", { class: "muted" }, part.provenance))),
    reviewsPanel(part),
    isDummy(part) && h("p", { class: "note" }, "This is example data. Specs are typical values and prices are made up.")));
  window.scrollTo(0, 0);
}

function fetchPicturesButton(part) {
  const button = h("button", {
    class: "btn btn-ghost",
    title: "Download the product photo from each shop link (works for product pages, not store searches)",
    onclick: async () => {
      button.disabled = true;
      button.textContent = "Getting pictures…";
      try {
        const res = await fetch(`${API}/parts/${encodeURIComponent(part.id)}/images/from-vendors`, { method: "POST" });
        const result = await res.json();
        const got = result.added.length;
        const skipped = result.failed.map((f) => `${f.vendor}: ${f.reason}`).join("\n");
        alert(`${got ? `Added ${got} picture${got > 1 ? "s" : ""}.` : "No new pictures."}${skipped ? `\n\nSkipped:\n${skipped}` : ""}`);
        await refreshParts();
        partPage(part.id);
      } catch {
        button.disabled = false;
        button.textContent = "Get pictures from shop links";
        alert("Couldn't reach the server.");
      }
    },
  }, "Get pictures from shop links");
  return button;
}

function reviewsPanel(part) {
  const url = `${API}/parts/${encodeURIComponent(part.id)}/reviews`;
  const list = h("div", { class: "reviews" }, h("p", { class: "muted" }, "Loading reviews…"));
  const load = async () => {
    const reviews = await (await fetch(url)).json();
    list.replaceChildren(...(reviews.length ? reviews.map((r) =>
      h("div", { class: "review" },
        h("div", { class: "review-head" },
          h("b", {}, r.author),
          h("span", { class: "star-glyphs" }, "★".repeat(r.rating) + "☆".repeat(5 - r.rating)),
          h("span", { class: "muted" }, new Date(r.created_at).toLocaleDateString())),
        r.comment && h("p", {}, r.comment)))
      : [h("p", { class: "muted" }, "No reviews yet. Be the first.")]));
  };

  const message = h("p", { class: "form-msg muted" });
  const form = h("form", {
    class: "review-form",
    onsubmit: async (e) => {
      e.preventDefault();
      const data = Object.fromEntries(new FormData(form));
      const res = await fetch(url, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ author: data.author, rating: Number(data.rating), comment: data.comment }),
      });
      if (res.ok) { form.reset(); message.textContent = "Thanks, your review is posted."; load(); refreshParts(); }
      else message.textContent = "Couldn't post that. Check your name and rating.";
    },
  },
    h("h3", {}, "Leave a review"),
    h("div", { class: "form-row" },
      h("input", { name: "author", placeholder: "Your name", required: "", maxlength: "60" }),
      h("select", { name: "rating", required: "", "aria-label": "Rating" },
        [5, 4, 3, 2, 1].map((n) => h("option", { value: String(n) }, `${"★".repeat(n)}  ${n}`)))),
    h("textarea", { name: "comment", rows: "3", maxlength: "2000", placeholder: "How well did the simulation match the real part?" }),
    h("button", { class: "btn btn-primary btn-small", type: "submit" }, "Post review"),
    message);

  load();
  return h("div", { class: "panel reviews-panel" },
    h("h2", {}, "Ratings and comments ", stars(part.rating, part.review_count)),
    list, form);
}

async function refreshParts() {
  parts = await (await fetch(`${API}/parts`)).json();
}

// ---------- Router ----------

function route() {
  const hash = location.hash || "#/";
  let m;
  if (hash === "#/upload") return uploadPage();
  if (hash === "#/review") return reviewPage();
  if ((m = hash.match(/^#\/inspect\/(.+)$/))) return inspectPage(decodeURIComponent(m[1]));
  if ((m = hash.match(/^#\/part\/(.+)\/profile$/))) return profilePage(decodeURIComponent(m[1]));
  if ((m = hash.match(/^#\/part\/(.+)$/))) return partPage(decodeURIComponent(m[1]));
  if ((m = hash.match(/^#\/parts(?:\/([^/]+))?$/))) return cataloguePage(m[1] && decodeURIComponent(m[1]));
  if ((m = hash.match(/^#\/#(.+)$/))) return homePage(m[1]);
  return homePage();
}

async function start() {
  try {
    const health = await (await fetch(`${API}/health`)).json();
    document.getElementById("status").textContent = `server OK · MuJoCo ${health.mujoco_version}`;
    parts = await (await fetch(`${API}/parts`)).json();
  } catch {
    app.replaceChildren(h("p", { class: "container pad" }, "Can't reach the backend. Is the server running?"));
    return;
  }
  window.addEventListener("hashchange", route);
  route();
}

start();
