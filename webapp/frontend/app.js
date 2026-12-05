// Parts catalogue website. Plain JavaScript, no build step.
// Pages: "#/" (browse) and "#/part/<id>" (one part). All data comes from the backend API.

const API = "/api";
const app = document.getElementById("app");
let parts = [];
let filter = { kind: "all", q: "" };

// Build an element safely: text always goes in as text, never as HTML.
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") el.className = value;
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child != null && child !== false) el.append(child);
  }
  return el;
}

const isDummy = (part) => (part.provenance || "").startsWith("Dummy");
const money = (v) => `$${v.price.toFixed(2)} ${v.currency || ""}`.trim();

function cheapest(part) {
  const priced = part.vendors.filter((v) => typeof v.price === "number");
  return priced.length ? priced.reduce((a, b) => (b.price < a.price ? b : a)) : null;
}

function badges(part) {
  return h("div", { class: "badges" },
    h("span", { class: "badge" }, part.kind),
    part.model_url && h("span", { class: "badge" }, "MuJoCo model"),
    isDummy(part) && h("span", { class: "badge warn" }, "Example data"),
  );
}

// ---------- Browse page ----------

function browsePage() {
  const kinds = ["all", ...new Set(parts.map((p) => p.kind))];
  const grid = h("div", { class: "grid" });

  const renderGrid = () => {
    const q = filter.q.toLowerCase();
    const shown = parts.filter((p) =>
      (filter.kind === "all" || p.kind === filter.kind) &&
      [p.name, p.subtitle, p.id, p.description].join(" ").toLowerCase().includes(q));
    grid.replaceChildren(...(shown.length ? shown.map(card) : [h("p", { class: "muted" }, "No parts match.")]));
  };

  const chips = h("div", { class: "chips" }, kinds.map((kind) =>
    h("button", {
      class: "chip" + (kind === filter.kind ? " active" : ""),
      onclick: (e) => {
        filter.kind = kind;
        chips.querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
        e.currentTarget.classList.add("active");
        renderGrid();
      },
    }, kind === "all" ? "All" : kind)));

  const search = h("input", {
    type: "search", placeholder: "Search parts (e.g. ultrasonic, motor)…", value: filter.q,
    oninput: (e) => { filter.q = e.target.value; renderGrid(); },
  });

  app.replaceChildren(
    h("section", { class: "hero" },
      h("h1", {}, "Robot parts, ready for simulation"),
      h("p", { class: "muted" },
        "Sensors, boards, motors and materials with their real-world behaviour already worked out. " +
        "See where to buy each part and download its MuJoCo model.")),
    h("div", { class: "toolbar" }, search, chips),
    grid,
  );
  renderGrid();
}

function card(part) {
  const best = cheapest(part);
  return h("a", { class: "card", href: `#/part/${part.id}` },
    badges(part),
    h("h3", {}, part.name),
    h("div", { class: "muted" }, part.subtitle),
    h("div", { class: "price" }, best ? `from ${money(best)}` : h("span", { class: "muted" }, "No price yet")),
  );
}

// ---------- Part page ----------

function keyValueTable(obj) {
  const rows = Object.entries(obj || {});
  if (!rows.length) return h("p", { class: "muted" }, "Nothing listed yet.");
  return h("table", {}, rows.map(([k, v]) =>
    h("tr", {}, h("td", {}, k), h("td", {}, typeof v === "object" ? JSON.stringify(v) : String(v)))));
}

function vendorTable(part) {
  if (!part.vendors.length) return h("p", { class: "muted" }, "No vendors listed yet.");
  const best = cheapest(part);
  const sorted = [...part.vendors].sort((a, b) => (a.price ?? Infinity) - (b.price ?? Infinity));
  return h("table", { class: "buy" }, sorted.map((v) =>
    h("tr", {},
      h("td", {}, v.name),
      h("td", {}, typeof v.price === "number" ? money(v) : h("span", { class: "muted" }, "—"),
        v === best && h("span", { class: "cheapest" }, "cheapest")),
      h("td", {}, h("a", { class: "button small", href: v.url, target: "_blank", rel: "noopener noreferrer" }, "View")))));
}

async function partPage(id) {
  const res = await fetch(`${API}/parts/${encodeURIComponent(id)}`);
  if (!res.ok) {
    app.replaceChildren(h("p", {}, "Part not found. ", h("a", { href: "#/" }, "Back to catalogue")));
    return;
  }
  const part = await res.json();
  app.replaceChildren(
    h("section", { class: "detail" },
      h("a", { href: "#/" }, "← All parts"),
      h("h1", {}, part.name),
      h("p", { class: "muted" }, part.subtitle),
      badges(part),
      part.description && h("p", {}, part.description),
      h("div", { class: "columns" },
        h("div", { class: "panel" }, h("h2", {}, "Where to buy"), vendorTable(part)),
        h("div", { class: "panel" }, h("h2", {}, "Specifications"), keyValueTable(part.specs)),
        h("div", { class: "panel" }, h("h2", {}, "Simulation behaviour"), keyValueTable(part.behavior)),
        h("div", { class: "panel" },
          h("h2", {}, "MuJoCo model"),
          part.model_url
            ? [h("p", { class: "muted" }, `File: ${part.model_file}`),
               h("a", { class: "button", href: part.model_url }, "Download model")]
            : h("p", { class: "muted" }, "No simulation model yet."),
          part.source && h("p", {}, h("a", { href: part.source, target: "_blank", rel: "noopener noreferrer" },
            part.reference || "Reference")))),
      part.provenance && h("p", { class: isDummy(part) ? "note" : "muted" }, part.provenance)));
}

// ---------- Startup ----------

async function route() {
  const match = location.hash.match(/^#\/part\/(.+)$/);
  if (match) await partPage(decodeURIComponent(match[1]));
  else browsePage();
  window.scrollTo(0, 0);
}

async function start() {
  try {
    const health = await (await fetch(`${API}/health`)).json();
    document.getElementById("status").textContent = `server OK · MuJoCo ${health.mujoco_version}`;
    parts = await (await fetch(`${API}/parts`)).json();
  } catch {
    app.replaceChildren(h("p", {}, "Can't reach the backend. Is the server running?"));
    return;
  }
  window.addEventListener("hashchange", route);
  route();
}

start();
