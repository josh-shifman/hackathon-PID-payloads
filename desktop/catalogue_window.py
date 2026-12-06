"""Shared catalogue panel (a tab in the desktop app) and standalone window.

Shows the same parts as the website (webapp/), using the website's backend API:
search, filters, sorting, pictures, price ranges, vendor links, ratings and comments,
and MuJoCo model downloads. Uses only the Python standard library.

The catalogue server must be running (see webapp/README.md). Its address defaults to
http://localhost:8000 and can be changed with the PID_CATALOGUE_URL environment variable.
"""

import base64
from concurrent.futures import Future
from http.client import HTTPException
import json
import os
import sqlite3
from threading import Thread
import tkinter as tk
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from tkinter import filedialog, messagebox, ttk

from theme import ACCENT as GREEN
from theme import BG as PAPER
from theme import FIELD as GREEN_SOFT
from theme import FONT, LINE, MUTED, setup
from theme import SURFACE as CARD
from theme import TEXT as INK

STAR, WARN = "#815813", "#f4ead3"
DEFAULT_URL = os.environ.get("PID_CATALOGUE_URL", "http://localhost:8000")


class CatalogueError(Exception):
    pass


class CatalogueClient:
    """Talks to the catalogue backend (the same API the website uses)."""

    def __init__(self, base_url=DEFAULT_URL):
        self.base = base_url.rstrip("/")

    def _request(self, path, data=None):
        body = json.dumps(data).encode() if data is not None else None
        request = urllib.request.Request(
            self.base + path, data=body, headers={"Content-Type": "application/json"} if body else {}
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.read()
        except urllib.error.HTTPError as err:
            try:
                body = json.loads(err.read())
                detail = body.get("detail", err.reason) if isinstance(body, dict) else err.reason
            except ValueError:
                detail = err.reason
            raise CatalogueError(f"The catalogue said: {detail}") from err
        except (urllib.error.URLError, HTTPException, OSError) as err:
            raise CatalogueError(
                f"Can't reach the catalogue at {self.base}.\n\n"
                "Start it from the repository with:\n"
                "  cd webapp/backend\n  uv run uvicorn app.main:app"
            ) from err

    def parts(self):
        return json.loads(self._request("/api/parts"))

    def part(self, part_id):
        return json.loads(self._request(f"/api/parts/{urllib.parse.quote(part_id)}"))

    def reviews(self, part_id):
        return json.loads(self._request(f"/api/parts/{urllib.parse.quote(part_id)}/reviews"))

    def add_review(self, part_id, author, rating, comment):
        payload = {"author": author, "rating": rating, "comment": comment}
        return json.loads(self._request(f"/api/parts/{urllib.parse.quote(part_id)}/reviews", payload))

    def image_png(self, part_id, index=0, width=320):
        return self._request(f"/api/parts/{urllib.parse.quote(part_id)}/image?index={index}&w={width}")

    def model_file(self, part):
        return self._request(part["model_url"])

    def bundle(self, part_id):
        """Model + behaviour + newest profile, in the website's pid-part/1 format."""
        return json.loads(self._request(f"/api/parts/{urllib.parse.quote(part_id)}/bundle"))


    def fetch_bundle(self, part_id):
        """Fetch only the HTTP data off-thread. The caller applies it on the UI thread."""
        result = Future()

        def fetch():
            try:
                result.set_result(self.bundle(part_id))
            except (CatalogueError, OSError, ValueError) as err:
                result.set_exception(err)

        Thread(target=fetch, daemon=True, name="catalogue-bundle").start()
        return result


def price_range(part):
    if part.get("price_min") is None:
        return "No price yet"
    cur = f" {part['currency']}" if part.get("currency") else ""
    lo, hi = part["price_min"], part["price_max"]
    return f"${lo:.2f}{cur}" if lo == hi else f"${lo:.2f} – ${hi:.2f}{cur}"


def stars(rating, count):
    if not count:
        return "No reviews yet"
    full = round(rating)
    return f"{'★' * full}{'☆' * (5 - full)}  {rating:.1f} ({count})"


def is_example(part):
    return (part.get("provenance") or "").startswith("Dummy")


class Scrollable(tk.Frame):
    """A frame with a vertical scrollbar; put widgets in `.inner`."""

    def __init__(self, parent, bg):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0)
        bar = ttk.Scrollbar(self, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(window, width=e.width))
        self.winfo_toplevel().bind("<MouseWheel>", self._wheel, add="+")

    def _wheel(self, event):
        widget = event.widget
        while widget is not self:
            if widget is None or isinstance(widget, (ttk.Combobox, tk.Text)):
                return
            widget = getattr(widget, "master", None)
        step = -1 if event.delta > 0 else 1
        self.canvas.yview_scroll(step if abs(event.delta) < 120 else step * 3, "units")

    def clear(self):
        for child in self.inner.winfo_children():
            child.destroy()
        self.canvas.yview_moveto(0)


def text(parent, value, size=10, color=INK, bold=False, bg=None, **kwargs):
    return tk.Label(
        parent, text=value, fg=color, bg=bg or parent["bg"], anchor="w", justify="left",
        font=(FONT, size, "bold" if bold else "normal"), **kwargs,
    )


class CataloguePanel(tk.Frame):
    """Browse the shared parts catalogue. Lives in a tab of the desktop app (or in
    CatalogueWindow). `local_ids` are parts this app can simulate; `open_local(id)` shows
    one of them in the component library; `use_model(id, filename, data)` puts the
    catalogue's model into the local project."""

    def __init__(
        self, master, local_ids=(), open_local=None, client=None, use_model=None, save_part=None,
    ):
        super().__init__(master, bg=PAPER)
        self.client = client or CatalogueClient()
        self.local_ids, self.open_local, self.use_model = set(local_ids), open_local, use_model
        self.save_part = save_part
        self.save_job = None
        self.bind("<Destroy>", self.cancel_save_poll)
        self.all_parts, self.images, self.selected = [], {}, None

        top = tk.Frame(self, bg=PAPER, padx=18, pady=12)
        top.pack(fill="x")
        text(top, "Shared catalogue", 20, INK, True).pack(side="left")
        self.server = text(top, f"  {self.client.base}", 9, MUTED)
        self.server.pack(side="left", padx=8)
        ttk.Button(top, text="Open website ↗", command=lambda: webbrowser.open(self.client.base + "/#/parts")).pack(side="right")
        ttk.Button(top, text="Refresh", command=self.load).pack(side="right", padx=6)

        body = tk.Frame(self, bg=PAPER)
        body.pack(fill="both", expand=True, padx=18, pady=(0, 14))

        left = tk.Frame(body, bg=PAPER, width=380)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        self.query, self.kind, self.sort = tk.StringVar(), tk.StringVar(value="All"), tk.StringVar(value="Name")
        ttk.Entry(left, textvariable=self.query).pack(fill="x")
        filters = tk.Frame(left, bg=PAPER)
        filters.pack(fill="x", pady=8)
        self.kind_box = ttk.Combobox(filters, textvariable=self.kind, state="readonly", width=16)
        self.kind_box.pack(side="left")
        ttk.Combobox(filters, textvariable=self.sort, state="readonly", width=16,
                     values=["Name", "Lowest price", "Top rated"]).pack(side="right")
        for var in (self.query, self.kind, self.sort):
            var.trace_add("write", lambda *_: self.show_list())
        self.count = text(left, "", 9, MUTED)
        self.count.pack(fill="x", pady=(0, 6))
        self.list = Scrollable(left, PAPER)
        self.list.pack(fill="both", expand=True)

        self.detail = Scrollable(body, PAPER)
        self.detail.pack(side="left", fill="both", expand=True, padx=(18, 0))
        self.load()

    # ---------- data ----------

    def load(self):
        try:
            self.all_parts = self.client.parts()
        except CatalogueError as err:
            self.all_parts = []
            self.show_list()
            self.detail.clear()
            text(self.detail.inner, str(err), 11, INK, wraplength=520).pack(anchor="w", pady=20)
            return
        self.images.clear()
        self.kind_box["values"] = ["All"] + sorted({p["kind"] for p in self.all_parts})
        self.show_list()
        if self.all_parts:
            self.show_part((self.selected or self.all_parts[0])["id"])

    def picture(self, part, width, index=0):
        """A Tk image for one of the part's pictures, or None. Cached per size."""
        key = (part["id"], index, width)
        if key not in self.images:
            try:
                png = self.client.image_png(part["id"], index, width) if part["images"] else None
                self.images[key] = tk.PhotoImage(data=base64.b64encode(png)) if png else None
            except (CatalogueError, tk.TclError):
                self.images[key] = None
        return self.images[key]

    # ---------- list ----------

    def visible_parts(self):
        q, kind = self.query.get().casefold(), self.kind.get()
        shown = [
            p for p in self.all_parts
            if (kind == "All" or p["kind"] == kind)
            and q in " ".join([p["name"], p["subtitle"], p["id"], p["description"]]).casefold()
        ]
        order = {
            "Name": lambda p: p["name"].casefold(),
            "Lowest price": lambda p: p["price_min"] if p.get("price_min") is not None else float("inf"),
            "Top rated": lambda p: (-(p.get("rating") or 0), -p["review_count"]),
        }[self.sort.get()]
        return sorted(shown, key=order)

    def show_list(self):
        self.list.clear()
        shown = self.visible_parts()
        self.count.config(text=f"{len(shown)} of {len(self.all_parts)} parts")
        for part in shown:
            active = self.selected and self.selected["id"] == part["id"]
            row = tk.Frame(self.list.inner, bg=GREEN_SOFT if active else CARD, padx=8, pady=8,
                           highlightthickness=1, highlightbackground=GREEN if active else LINE, cursor="hand2")
            row.pack(fill="x", pady=3, padx=(0, 6))
            image = self.picture(part, 72)
            thumb = tk.Label(row, bg=row["bg"], width=72 if image else 9, height=54 if image else 3)
            if image:
                thumb.config(image=image)
            else:
                thumb.config(text=part["kind"].upper(), fg=GREEN, font=(FONT, 8, "bold"))
            thumb.pack(side="left", padx=(0, 10))
            info = tk.Frame(row, bg=row["bg"])
            info.pack(side="left", fill="x", expand=True)
            text(info, part["name"], 11, INK, True).pack(anchor="w")
            text(info, part["subtitle"], 9, MUTED).pack(anchor="w")
            text(info, stars(part.get("rating"), part["review_count"]), 9, STAR if part["review_count"] else MUTED).pack(anchor="w")
            text(info, price_range(part), 10, INK, True).pack(anchor="w")
            for widget in (row, thumb, info, *info.winfo_children()):
                widget.bind("<Button-1>", lambda e, pid=part["id"]: self.show_part(pid))

    # ---------- detail ----------

    def show_part(self, part_id):
        try:
            part = self.client.part(part_id)
        except CatalogueError as err:
            messagebox.showerror("Catalogue", str(err), parent=self)
            return
        self.selected = part
        self.show_list()
        d = self.detail
        d.clear()
        page = d.inner

        top = tk.Frame(page, bg=PAPER)
        top.pack(fill="x")
        gallery = tk.Frame(top, bg=PAPER)
        gallery.pack(side="left", anchor="n")
        main_image = tk.Label(gallery, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        main_image.pack()
        self._set_picture(main_image, part, 0)
        if len(part["images"]) > 1:
            dots = tk.Frame(gallery, bg=PAPER)
            dots.pack(anchor="w", pady=4)
            for i in range(len(part["images"])):
                ttk.Button(dots, text=str(i + 1), width=3,
                           command=lambda i=i: self._set_picture(main_image, part, i)).pack(side="left", padx=(0, 4))

        head = tk.Frame(top, bg=PAPER, padx=18)
        head.pack(side="left", fill="both", expand=True)
        tags = [part["kind"]] + (["MuJoCo model"] if part.get("model_url") else [])
        tags += ["Example data"] if is_example(part) else []
        tags += ["Simulate in this app"] if part["id"] in self.local_ids else []
        tag_row = tk.Frame(head, bg=PAPER)
        tag_row.pack(anchor="w")
        for tag in tags:
            text(tag_row, f" {tag} ", 8, STAR if tag == "Example data" else GREEN,
                 bg=WARN if tag == "Example data" else GREEN_SOFT).pack(side="left", padx=(0, 4))
        text(head, part["name"], 22, INK, True, wraplength=430).pack(anchor="w", pady=(6, 0))
        text(head, part["subtitle"], 11, MUTED).pack(anchor="w")
        text(head, f"{stars(part.get('rating'), part['review_count'])}     {price_range(part)}", 11,
             INK, True).pack(anchor="w", pady=6)
        if part["description"]:
            text(head, part["description"], 10, INK, wraplength=430).pack(anchor="w")
        project_actions = tk.Frame(head, bg=PAPER)
        project_actions.pack(anchor="w", pady=(10, 2))
        if self.save_part:
            feedback = tk.StringVar(master=project_actions)
            ttk.Button(
                project_actions, text="Add to Component library", style="Primary.TButton",
                command=lambda: self.save_in_library(part, feedback),
            ).pack(side="left", padx=(0, 6))
        can_add = part["id"] in self.local_ids and self.use_model and part.get("model_url")
        if can_add:
            ttk.Button(
                project_actions, text="Add to simulation",
                command=lambda: self.use_in_project(part),
            ).pack(side="left", padx=(0, 6))
        if self.save_part:
            text(head, "", 10, GREEN, textvariable=feedback).pack(anchor="w")
        actions = tk.Frame(head, bg=PAPER)
        actions.pack(anchor="w", pady=(2, 10))
        if part.get("model_url"):
            ttk.Button(actions, text="Download MuJoCo model…",
                       command=lambda: self.download_model(part)).pack(side="left", padx=(0, 6))
        if part["id"] in self.local_ids and self.open_local:
            ttk.Button(actions, text="Open in library", command=lambda: self.open_local(part["id"])).pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="Export part bundle…", command=lambda: self.save_bundle(part)).pack(side="left", padx=(0, 6))
        if part.get("source"):
            ttk.Button(actions, text=(part.get("reference") or "Reference") + " ↗",
                       command=lambda: webbrowser.open(part["source"])).pack(side="left")

        if (self.use_model or self.save_part) and part["id"] not in self.local_ids:
            text(
                page, (
                    "Save this part to your project for planning and purchasing. A simulation adapter is unavailable."
                    if self.save_part else "A desktop simulation adapter is unavailable for this part."
                ),
                9, MUTED, wraplength=560,
            ).pack(anchor="w")

        self._section(page, "Where to buy", self._vendors, part)
        self._section(page, "Specifications", self._table, part["specs"])
        self._section(page, "Simulation behaviour", self._table, part["behavior"])
        self._section(page, f"Ratings and comments   {stars(part.get('rating'), part['review_count'])}", self._reviews, part)
        if is_example(part):
            text(page, "This is example data. Specs are typical values and prices are made up.", 9,
                 STAR, bg=WARN, padx=10, pady=6).pack(fill="x", pady=(12, 0))

    def _set_picture(self, label, part, index):
        image = self.picture(part, 300, index)
        if image:
            label.config(image=image, text="", width=300, height=210)
        else:
            label.config(image="", text=part["kind"].upper(), fg=GREEN, font=(FONT, 20, "bold"), width=18, height=7)

    def _section(self, page, title, fill, data):
        box = tk.Frame(page, bg=CARD, padx=16, pady=12, highlightthickness=1, highlightbackground=LINE)
        box.pack(fill="x", pady=(14, 0))
        text(box, title, 13, INK, True, bg=CARD).pack(anchor="w", pady=(0, 6))
        fill(box, data)

    def _table(self, box, values):
        if not values:
            text(box, "Nothing listed yet.", 10, MUTED, bg=CARD).pack(anchor="w")
            return
        grid = tk.Frame(box, bg=CARD)
        grid.pack(fill="x")
        for row, (key, value) in enumerate(values.items()):
            text(grid, key, 10, MUTED, bg=CARD).grid(row=row, column=0, sticky="w", padx=(0, 24), pady=2)
            text(grid, value if isinstance(value, str) else json.dumps(value), 10, INK, bg=CARD).grid(row=row, column=1, sticky="w")

    def _vendors(self, box, part):
        if not part["vendors"]:
            text(box, "No vendors listed yet.", 10, MUTED, bg=CARD).pack(anchor="w")
            return
        grid = tk.Frame(box, bg=CARD)
        grid.pack(fill="x")
        priced = [v["price"] for v in part["vendors"] if v.get("price") is not None]
        cheapest = min(priced) if priced else None
        vendors = sorted(part["vendors"], key=lambda v: v["price"] if v.get("price") is not None else float("inf"))
        for row, v in enumerate(vendors):
            price = f"${v['price']:.2f} {v.get('currency') or ''}" if v.get("price") is not None else "—"
            if cheapest is not None and v.get("price") == cheapest:
                price += "   cheapest"
            text(grid, v["name"], 10, INK, bg=CARD).grid(row=row, column=0, sticky="w", padx=(0, 30), pady=3)
            text(grid, price, 10, GREEN if "cheapest" in price else INK, bg=CARD).grid(row=row, column=1, sticky="w", padx=(0, 30))
            ttk.Button(grid, text="View ↗", command=lambda u=v["url"]: webbrowser.open(u)).grid(row=row, column=2, sticky="e")

    def _reviews(self, box, part):
        try:
            reviews = self.client.reviews(part["id"])
        except CatalogueError:
            reviews = []
        if not reviews:
            text(box, "No reviews yet. Be the first.", 10, MUTED, bg=CARD).pack(anchor="w")
        for r in reviews:
            item = tk.Frame(box, bg=CARD, pady=4)
            item.pack(fill="x")
            text(item, f"{r['author']}   {'★' * r['rating']}{'☆' * (5 - r['rating'])}   {r['created_at'][:10]}",
                 10, INK, True, bg=CARD).pack(anchor="w")
            if r["comment"]:
                text(item, r["comment"], 10, INK, bg=CARD, wraplength=560).pack(anchor="w")

        form = tk.Frame(box, bg=CARD, pady=8)
        form.pack(fill="x")
        text(form, "Leave a review", 11, INK, True, bg=CARD).pack(anchor="w", pady=(4, 4))
        row = tk.Frame(form, bg=CARD)
        row.pack(fill="x")
        author, rating = tk.StringVar(), tk.StringVar(value="5")
        text(row, "Name", 9, MUTED, bg=CARD).pack(side="left")
        ttk.Entry(row, textvariable=author, width=24).pack(side="left", padx=(6, 16))
        text(row, "Rating", 9, MUTED, bg=CARD).pack(side="left")
        ttk.Combobox(row, textvariable=rating, values=["5", "4", "3", "2", "1"], width=4, state="readonly").pack(side="left", padx=6)
        comment = tk.Text(form, height=3, font=(FONT, 10), relief="solid", borderwidth=1, wrap="word",
                          bg=GREEN_SOFT, fg=INK, insertbackground=INK)
        comment.pack(fill="x", pady=6)

        def post():
            try:
                self.client.add_review(part["id"], author.get().strip(), int(rating.get()), comment.get("1.0", "end").strip())
            except CatalogueError as err:
                messagebox.showerror("Couldn't post review", f"{err}\n\nCheck you entered a name.", parent=self)
                return
            self.all_parts = self.client.parts()
            self.show_part(part["id"])

        ttk.Button(form, text="Post review", style="Primary.TButton", command=post).pack(anchor="w")

    def cancel_save_poll(self, event):
        if event.widget is self and self.save_job is not None:
            self.after_cancel(self.save_job)
            self.save_job = None

    def save_in_library(self, part, feedback):
        if self.save_job is not None:
            feedback.set("Another part is being added. Try again in a moment.")
            return
        part_id = part["id"]
        download = self.client.fetch_bundle(part_id)
        feedback.set("Adding…")

        def finish():
            self.save_job = None
            if not download.done():
                self.save_job = self.after(100, finish)
                return
            try:
                self.save_part(part_id, self.client.base, download.result())
            except (CatalogueError, OSError, sqlite3.Error, ValueError) as err:
                feedback.set(f"Couldn't save catalogue part: {err}")
            else:
                feedback.set("Added to library")

        self.save_job = self.after(100, finish)

    def use_in_project(self, part):
        """Fetch the catalogue model and add its supported component to the simulation."""
        try:
            bundle = self.client.bundle(part["id"])
            filename, content = bundle.get("model_file"), bundle.get("model_content")
            if not isinstance(filename, str) or not isinstance(content, str) or not content:
                raise ValueError("This part does not have a downloadable simulation model.")
            self.use_model(part["id"], filename, content.encode("utf-8"))
        except (CatalogueError, ValueError, OSError) as err:
            messagebox.showerror("Couldn't add this part", str(err), parent=self)

    def save_bundle(self, part):
        """Save model + behaviour + profile as one JSON file for a simulator or agent."""
        path = filedialog.asksaveasfilename(parent=self, initialfile=f"{part['id']}.part.json", defaultextension=".json")
        if not path:
            return
        try:
            bundle = self.client.bundle(part["id"])
        except CatalogueError as err:
            messagebox.showerror("Couldn't get the bundle", str(err), parent=self)
            return
        with open(path, "w", encoding="utf-8") as file:
            json.dump(bundle, file, indent=2)
        messagebox.showinfo("Saved", f"Saved {part['name']} bundle to\n{path}", parent=self)

    def download_model(self, part):
        path = filedialog.asksaveasfilename(parent=self, initialfile=part.get("model_file") or f"{part['id']}.xml")
        if not path:
            return
        try:
            data = self.client.model_file(part)
        except CatalogueError as err:
            messagebox.showerror("Download failed", str(err), parent=self)
            return
        with open(path, "wb") as file:
            file.write(data)
        messagebox.showinfo("Saved", f"Saved {part['name']} model to\n{path}", parent=self)


class CatalogueWindow(tk.Toplevel):
    """The catalogue in its own window (the desktop app shows it as a tab instead)."""

    def __init__(self, master, **options):
        super().__init__(master)
        self.title("Actuate  /  Shared catalogue")
        self.geometry("1120x760")
        self.minsize(860, 560)
        self.configure(bg=PAPER)
        self.panel = CataloguePanel(self, **options)
        self.panel.pack(fill="both", expand=True)

    def __getattr__(self, name):  # window.all_parts, window.show_part(...) etc. reach the panel
        if name == "panel":
            raise AttributeError(name)
        return getattr(self.panel, name)


if __name__ == "__main__":
    # Open the catalogue on its own:  python desktop/catalogue_window.py
    root = tk.Tk()
    setup(root)
    root.withdraw()
    window = CatalogueWindow(root)
    window.protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()
