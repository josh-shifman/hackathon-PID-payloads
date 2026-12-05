"""The persistent notebook tab for measuring an active assembly and reviewing its runs."""

import asyncio
import json
import queue
import re
import sqlite3
import tempfile
import threading
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, font, ttk

import alloy_mcp
from review_run import CHECKS, assembly, export_mcap, limits_for, measure, review_context
from theme import ACCENT, BG, FIELD, MUTED, PANEL, TEXT, button, frame, label, scroll_panel

SIGNALS = {"pwm_pct": "PWM duty (%)", "range_cm": "Sensor range (cm)", "target_cm": "Target distance (cm)",
           "control": "Actuator control", "travel_m": "Peak body displacement (m)", "warnings": "Physics warnings",
           "return_pct": "Range returns (%)", "finite_pct": "Finite sensor readings (%)",
           "triggers": "Trigger count", "echoes": "Echo count"}


def error_text(err):
    if isinstance(err, BaseExceptionGroup):
        return " · ".join(dict.fromkeys(error_text(cause) for cause in err.exceptions))
    if isinstance(err, ImportError):
        return "Install desktop/requirements-alloy.txt in the app's Python environment. " + str(err)
    return str(err) or type(err).__name__


def wrapping_label(parent, *args, **kwargs):
    widget = label(parent, *args, wraplength=260, **kwargs)
    def fit(event):
        width = max(1, event.width - 2 * (int(widget["padx"]) + int(widget["borderwidth"])))
        if int(widget["wraplength"]) != width:
            widget.configure(wraplength=width)
    widget.bind("<Configure>", fit)
    return widget


class RunReviewPane(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app, self.db = app, app.store.db
        self.events = queue.Queue()
        self.cancel = threading.Event()
        self.running = self.network_busy = False
        self.cancel_network = threading.Event()
        self.profile = self.selected_run = self.connected = None
        self.fields, self.history = {}, {}
        self.tool_roles = {}
        self.page = 0
        self.poll_id = None
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS review_runs(id TEXT PRIMARY KEY, robot TEXT NOT NULL,
                started INTEGER NOT NULL, result TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS review_feedback(run_id TEXT NOT NULL, endpoint TEXT NOT NULL,
                tool TEXT NOT NULL, reference TEXT NOT NULL, body TEXT NOT NULL);
        """)

        left = frame(self, PANEL, width=self.winfo_pixels("230p"))
        left.pack(side="left", fill="y", padx=(0, 9))
        left.pack_propagate(False)
        self.bind("<Configure>", lambda e: left.configure(width=min(self.winfo_pixels("230p"), max(1, e.width // 3))))
        settings_shell, self.setup = scroll_panel(left)
        settings_shell.pack(fill="both", expand=True)
        wrapping_label(self.setup, "Test setup", 18, bold=True).pack(fill="x")
        self.robot_text = tk.StringVar(value="Open a robot in Simulation.")
        wrapping_label(self.setup, color=ACCENT, textvariable=self.robot_text).pack(fill="x", pady=6)
        self.run_button = button(self.setup, "Run tests", self.start, True)
        self.run_button.pack(fill="x", pady=(0, 8))
        self.description = tk.StringVar()
        wrapping_label(self.setup, textvariable=self.description, color=MUTED).pack(fill="x")
        wrapping_label(self.setup, "Pass / fail thresholds", 12, bold=True).pack(fill="x", pady=(8, 0))
        self.requirements = frame(self.setup)
        self.requirements.pack(fill="x")

        right = frame(self, BG)
        right.pack(side="left", fill="both", expand=True)
        bar = frame(right, BG)
        bar.pack(fill="x", pady=(0, 8))
        label(bar, "Run review", 18, bold=True).pack(side="left")
        self.run_choice = ttk.Combobox(bar, state="readonly", width=39)
        self.run_choice.pack(side="right", fill="x", expand=True, padx=(12, 0))
        self.run_choice.bind("<<ComboboxSelected>>", lambda _: self.show_run())
        self.notice = tk.StringVar(value="Run the selected robot to record measurements.")
        wrapping_label(right, textvariable=self.notice, color=MUTED).pack(fill="x", pady=(0, 7))
        self.pages = ttk.Notebook(right)
        self.pages.pack(fill="both", expand=True)
        metrics_shell, metrics = scroll_panel(self.pages)
        log = frame(self.pages, PANEL, padx=13, pady=10)
        cloud_shell, cloud = scroll_panel(self.pages)
        for tab, name in [(metrics_shell, "Measurements"), (log, "Sample log"), (cloud_shell, "Alloy feedback")]:
            self.pages.add(tab, text=name)
        self.metrics_title = tk.StringVar(value="No run selected")
        wrapping_label(metrics, textvariable=self.metrics_title, size=13, bold=True).pack(fill="x")
        self.signal = ttk.Combobox(metrics, state="readonly")
        self.signal.pack(fill="x", pady=6)
        self.signal.bind("<<ComboboxSelected>>", lambda _: self.chart())
        style = ttk.Style(self)
        self.table_font = font.Font(self, font=style.lookup("Treeview", "font"))
        self.heading_font = font.Font(self, font=style.lookup("Treeview.Heading", "font"))
        line_height = self.table_font.metrics("linespace")
        self.plot = tk.Canvas(metrics, bg=BG, width=1, height=6 * line_height, highlightthickness=0)
        self.plot.pack(fill="x")
        self.plot.bind("<Configure>", lambda _: self.chart())
        self.plot.bind("<Button-1>", self.inspect_plot)
        style.configure("RunReview.Treeview", background=PANEL, fieldbackground=PANEL, font=self.table_font,
                        foreground=TEXT, rowheight=line_height + self.winfo_pixels("5p"))
        score_shell = frame(metrics)
        score_shell.pack(fill="x", pady=8)
        score_shell.columnconfigure(0, weight=1)
        self.scores = ttk.Treeview(score_shell, style="RunReview.Treeview", columns=("test", "result", "limit", "verdict"),
                                   show="headings", height=1)
        for key, title in zip(self.scores["columns"], ("Check", "Measured", "Limit", "Result")):
            self.scores.heading(key, text=title, anchor="w")
        self.scores.grid(row=0, column=0, sticky="ew")
        score_scroll = ttk.Scrollbar(score_shell, orient="horizontal", command=self.scores.xview)
        score_scroll.grid(row=1, column=0, sticky="ew")
        def scroll_columns(first, last):
            score_scroll.set(first, last)
            if float(first) > 0 or float(last) < 1:
                score_scroll.grid()
            else:
                score_scroll.grid_remove()
        self.scores.configure(xscrollcommand=scroll_columns)
        self.scores.tag_configure("fail", background="#332b24", foreground="#f4bf82")
        self.scores.tag_configure("pass", background=PANEL, foreground=TEXT)
        self.export_button = button(metrics, "Export run as MCAP…", self.export)
        self.export_button.pack(anchor="w")
        self.export_button.state(["disabled"])
        pages = frame(log)
        pages.pack(fill="x")
        button(pages, "Previous", lambda: self.show_log(self.page-1)).pack(side="left")
        self.page_text = tk.StringVar()
        label(pages, textvariable=self.page_text).pack(side="left", padx=6)
        button(pages, "Next", lambda: self.show_log(self.page+1)).pack(side="left")
        self.log = self.text_area(log, wrap="none")

        self.address = tk.StringVar(value=self.setting("alloy_endpoint", alloy_mcp.DEFAULT_ENDPOINT))
        label(cloud, "Alloy MCP endpoint", 12, bold=True).pack(anchor="w")
        self.url_entry = ttk.Entry(cloud, textvariable=self.address)
        self.url_entry.pack(fill="x", pady=4)
        self.address.trace_add("write", lambda *_: self.endpoint_changed())
        actions = frame(cloud)
        actions.pack(fill="x")
        self.connect_button = button(actions, "Connect Alloy", self.connect)
        self.connect_button.pack(side="left")
        self.disconnect_button = button(actions, "Sign out", self.disconnect)
        self.disconnect_button.pack(side="left", padx=5)
        self.network_stop = button(actions, "Cancel request", self.cancel_network.set)
        self.cloud_status = tk.StringVar(value="Connect to your organisation using browser sign-in.")
        label(cloud, textvariable=self.cloud_status, color=MUTED, wraplength=485).pack(anchor="w", pady=8)
        label(cloud, "Available Alloy tool").pack(anchor="w")
        self.tool = ttk.Combobox(cloud, state="readonly")
        self.tool.pack(fill="x", pady=(2, 6))
        label(cloud, "Mission, report or job ID (optional for an investigation)").pack(anchor="w")
        self.reference = ttk.Entry(cloud)
        self.reference.pack(fill="x", pady=3)
        self.ask = button(cloud, "Get feedback for selected run", self.feedback, True)
        self.ask.pack(anchor="w", pady=4)
        self.preview_visible = tk.BooleanVar(value=False)
        self.preview_toggle = ttk.Checkbutton(cloud, text="Show robot, tests and sensor readings sent for investigation",
                                              variable=self.preview_visible, command=self.show_context)
        self.preview_toggle.pack(anchor="w", pady=4)
        self.preview_toggle.state(["disabled"])
        preview_slot = frame(cloud)
        preview_slot.pack(fill="x")
        self.preview_frame = frame(preview_slot)
        self.preview = self.text_area(self.preview_frame, height=10)
        self.reply = self.text_area(cloud, height=10)
        self.network_controls()
        self.reload_history()
        self.bind("<Destroy>", self.destroyed)

    @staticmethod
    def text_area(parent, wrap="word", height=14):
        shell = frame(parent)
        shell.pack(fill="both", expand=True, pady=6)
        box = tk.Text(shell, height=height, width=1, bg=FIELD, fg=TEXT, wrap=wrap,
                      relief="flat", padx=8, pady=6, font=("Consolas", 10), state="disabled")
        bar = ttk.Scrollbar(shell, command=box.yview)
        bar.pack(side="right", fill="y")
        if wrap == "none":
            horizontal = ttk.Scrollbar(shell, orient="horizontal", command=box.xview)
            horizontal.pack(side="bottom", fill="x")
            box.configure(xscrollcommand=horizontal.set)
        box.configure(yscrollcommand=bar.set)
        box.pack(fill="both", expand=True)
        return box

    @staticmethod
    def put(box, text):
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("end", text)
        box.configure(state="disabled")

    def setting(self, key, fallback):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else fallback

    def save_setting(self, key, value):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(value)))

    def activate(self):
        try:
            config, _, _, profile = assembly(self.app.simulation, self.app.store)
        except ValueError as err:
            self.robot_text.set(str(err))
            self.run_button.state(["!disabled" if self.running else "disabled"])
            return
        self.run_button.state(["!disabled"])
        sensors = len(config["sensors"])
        self.robot_text.set(f"{config['robot']}\n{sensors} sensor{'s' if sensors != 1 else ''} · "
                            f"{len(config['cameras'])} cameras · {'Firmware + physics' if config['firmware_sha256'] else 'Physics only'}")
        if config["target"]:
            mode = "Target sequence  ·  47 → 10 → 47 cm"
        elif config["bound"] is not None:
            mode = "Add a range test target in Simulation to measure the near / far response."
        else:
            mode = "Tests the assembled scene for 1.2 simulated seconds."
        self.description.set(mode)
        if self.profile == profile and list(self.fields) == config["checks"]:
            return
        self.profile = profile
        for widget in self.requirements.winfo_children():
            widget.destroy()
        saved = self.setting("review_limits_" + profile, {})
        self.fields = {}
        for key in config["checks"]:
            spec = CHECKS[key]
            wrapping_label(self.requirements, f"{spec.label}  {spec.direction}  ({spec.unit})", size=9).pack(fill="x", pady=(5, 1))
            variable = tk.StringVar(value=str(saved.get(key, spec.default)))
            ttk.Entry(self.requirements, textvariable=variable).pack(fill="x")
            self.fields[key] = variable

    def start(self):
        if self.running:
            return
        self.activate()
        folder = None
        try:
            config, manifest, assets, profile = assembly(self.app.simulation, self.app.store)
            limits = limits_for(config["checks"], {k: v.get() for k, v in self.fields.items()})
            self.save_setting("review_limits_" + profile, limits)
            folder = tempfile.TemporaryDirectory(prefix="pid-review-")
            snapshot = Path(folder.name) / "assembly.mjb"
            self.app.simulation.mj.mj_saveModel(self.app.simulation.model, str(snapshot))
        except Exception as err:
            if folder:
                folder.cleanup()
            self.notice.set(error_text(err))
            return
        self.cancel.clear()
        self.running = True
        self.run_button.configure(text="Cancel run", command=self.cancel.set)
        self.notice.set("Testing " + config["robot"] + "…")
        def worker():
            try:
                with folder:
                    run = measure(snapshot, config, manifest, assets, limits, self.cancel,
                                  lambda message: self.events.put(("progress", message)))
                self.events.put(("run", run))
            except Exception as err:
                self.events.put(("run_error", error_text(err)))
        threading.Thread(target=worker, daemon=True).start()
        self.schedule()

    def reload_history(self, select=None):
        rows = self.db.execute("SELECT id,robot,started FROM review_runs ORDER BY started DESC").fetchall()
        self.history = {f"{r[1]} · {datetime.fromtimestamp(r[2]/1e9):%m-%d %H:%M:%S} · {r[0][:8]}": r[0] for r in rows}
        self.run_choice["values"] = list(self.history)
        if self.history:
            title = next((name for name, uid in self.history.items() if uid == select), next(iter(self.history)))
            self.run_choice.set(title)
            self.show_run()

    def show_run(self):
        uid = self.history[self.run_choice.get()]
        run = json.loads(self.db.execute("SELECT result FROM review_runs WHERE id=?", (uid,)).fetchone()[0])
        self.selected_run = run
        self.reference.delete(0, "end")
        self.scores.delete(*self.scores.get_children())
        widths = [self.heading_font.measure(self.scores.heading(key, "text")) for key in self.scores["columns"]]
        for check in run["checks"].values():
            passed = check["passed"]
            unit = check["unit"]
            observed = "No reading" if check["value"] is None else f"{check['value']:.4g} {unit}"
            values = (check["label"], observed, f"{check['op']} {check['limit']:g} {unit}", "Pass" if passed else "Fail")
            self.scores.insert("", "end", values=values, tags=("pass" if passed else "fail",))
            widths = [max(width, self.table_font.measure(value)) for width, value in zip(widths, values)]
        for key, width in zip(self.scores["columns"], widths):
            width += self.winfo_pixels("12p")
            self.scores.column(key, width=width, minwidth=width)
        self.scores.configure(height=max(1, len(run["checks"])))
        count = sum(c["passed"] for c in run["checks"].values())
        verdict = "Cancelled" if run.get("status") == "cancelled" else f"{count}/{len(run['checks'])} passed"
        self.metrics_title.set(f"{verdict}   ·   {len(run['samples'])} samples   ·   {run['samples'][-1]['time_s']:.3f} s")
        keys = list(run["samples"][0])
        keys.remove("time_s")
        self.signal_keys = keys
        self.signal["values"] = [SIGNALS.get(k, k) for k in keys]
        preferred = next((k for k in ("pwm_pct", "range_cm", "travel_m", "return_pct") if k in keys), keys[0])
        self.signal.current(keys.index(preferred))
        self.chart()
        self.show_log(0)
        self.export_button.state(["!disabled"])
        self.preview_toggle.state(["!disabled"])
        self.show_context()
        self.network_controls()
        self.show_replies()

    def show_context(self):
        if not self.preview_visible.get() or not self.selected_run:
            self.preview_frame.pack_forget()
            return
        context = review_context(self.selected_run)
        lines = [f"Robot  ·  {context['robot']}"]
        part = context["selected_sensor"]
        if part:
            lines.append(f"Library sensor  ·  {part['name']} ({part['model_sensor'] or 'no matching mount in this run'})")
        lines.extend(["", "Tests"])
        for check in context["checks"].values():
            actual = "Not evaluated"
            if "passed" in check:
                value = check["value"]
                actual = "No reading" if value is None else f"{value:.5g} {check['unit']}"
                actual += " · Pass" if check["passed"] else " · Fail"
            lines.extend([check["label"], check["purpose"],
                          f"Expected {check['op']} {check['limit']:g} {check['unit']}   ·   {actual}", ""])
        lines.append("Sensor and camera readings")
        if not context["sensor_channels"]:
            lines.append("No sensor or camera in this run.")
        for channel in context["sensor_channels"]:
            lines.extend([f"{channel['name']}  ·  {channel['type']}", channel["expected"]])
            if not channel["readings"]:
                lines.append("No individual readings saved for this channel.")
            for reading in channel["readings"]:
                value = reading["value"]
                if isinstance(value, list):
                    observed = ", ".join("missing" if v is None else f"{v:.5g}" for v in value)
                else:
                    observed = "missing" if value is None else f"{value:.5g}"
                target = f"   ·   target {reading['target_cm']:g} cm" if "target_cm" in reading else ""
                lines.append(f"  {reading['time_s']:.3f} s   {observed} {channel['unit']}{target}")
            lines.append("")
        self.put(self.preview, "\n".join(lines))
        self.preview_frame.pack(fill="x")

    def chart(self):
        self.plot.delete("all")
        self.plot_bounds = None
        if not self.selected_run:
            return
        rows = self.selected_run["samples"]
        key = self.signal_keys[self.signal.current()]
        vals = [r[key] for r in rows if r.get(key) is not None]
        if not vals:
            self.plot.create_text(4, 4, text="No valid readings", anchor="nw", font=self.table_font, fill=MUTED)
            return
        lo, hi = min(0, min(vals)), max(vals)
        if hi == lo:
            hi = lo + 1
        span = hi-lo
        end = rows[-1]["time_s"]
        high_label, low_label = f"{hi:.3g}", f"{lo:.3g}"
        line = self.table_font.metrics("linespace")
        left = max(self.table_font.measure(high_label), self.table_font.measure(low_label)) + 10
        right = self.plot.winfo_width() - 5
        top, bottom = line // 2 + 3, self.plot.winfo_height() - line - 5
        if right <= left or bottom <= top:
            return
        self.plot_bounds = (left, right)
        for caption, y in [(high_label, top), (low_label, bottom)]:
            self.plot.create_line(left, y, right, y, fill=FIELD)
            self.plot.create_text(left-5, y, text=caption, font=self.table_font, fill=MUTED, anchor="e")
        for event in self.selected_run["events"]:
            x = left + (right-left) * event["time_s"]/end
            self.plot.create_line(x, top, x, bottom, fill="#87715b", dash=(3, 3))
        # Break at missing samples. A gap in sensor data must remain visible.
        chain = []
        for row in rows:
            value = row.get(key)
            if value is None:
                if len(chain) >= 4:
                    self.plot.create_line(*chain, fill=ACCENT)
                chain = []
            else:
                chain.extend((left+(right-left)*row["time_s"]/end, bottom-(bottom-top)*(value-lo)/span))
        if len(chain) >= 4:
            self.plot.create_line(*chain, fill=ACCENT)
        self.plot.create_text(left, bottom+2, text="0 s", font=self.table_font, fill=MUTED, anchor="nw")
        self.plot.create_text(right, bottom+2, text=f"{end:.3f} s", font=self.table_font, fill=MUTED, anchor="ne")

    def inspect_plot(self, event):
        if self.selected_run and self.plot_bounds:
            left, right = self.plot_bounds
            fraction = (event.x-left)/(right-left)
            count = len(self.selected_run["samples"])
            index = max(0, min(count-1, round(fraction*count)-1))
            self.show_log(index//40, index)
            self.pages.select(1)

    def show_log(self, page, selected=None):
        if not self.selected_run:
            return
        rows = self.selected_run["samples"]
        self.page = max(0, min(page, (len(rows)-1)//40))
        portion = rows[self.page*40:(self.page+1)*40]
        keys = list(dict.fromkeys(k for row in portion for k in row))
        widths = [max(10, len(k)) for k in keys]
        lines = [" ".join(k.rjust(w) for k,w in zip(keys, widths))]
        for row in portion:
            lines.append(" ".join((f"{row[k]:.5f}" if row.get(k) is not None else "—").rjust(w)
                                  for k,w in zip(keys, widths)))
        self.put(self.log, "\n".join(lines))
        if selected is not None:
            line = selected - self.page*40 + 2
            self.log.tag_add("selected", f"{line}.0", f"{line}.end")
            self.log.tag_configure("selected", background="#334039", foreground=ACCENT)
            self.log.see(f"{line}.0")
        self.page_text.set(f"Samples {self.page*40+1}–{self.page*40+len(portion)} of {len(rows)}")

    def export(self):
        run = self.selected_run
        filename = filedialog.asksaveasfilename(parent=self, initialfile=f"pid-{run['id']}.mcap",
                                                 defaultextension=".mcap", filetypes=[("MCAP recording", "*.mcap")])
        if filename:
            try:
                export_mcap(run, filename)
                self.notice.set(f"Saved {Path(filename).name} for upload to Alloy.")
            except Exception as err:
                self.notice.set(error_text(err))

    def endpoint_changed(self):
        self.connected = None
        self.tool_roles = {}
        self.tool.set("")
        self.tool["values"] = ()
        self.cloud_status.set("Connect to verify this endpoint.")
        self.network_controls()

    def network_controls(self):
        self.url_entry.state(["disabled" if self.network_busy else "!disabled"])
        self.connect_button.state(["disabled" if self.network_busy else "!disabled"])
        self.disconnect_button.state(["disabled" if self.network_busy else "!disabled"])
        if self.network_busy:
            self.network_stop.pack(side="left")
        else:
            self.network_stop.pack_forget()
        ready = self.selected_run and self.connected and self.tool.get() and not self.network_busy
        self.ask.state(["!disabled" if ready else "disabled"])

    def network(self, operation, callback):
        self.network_busy = True
        self.cancel_network.clear()
        self.network_controls()
        async def until_cancelled():
            task = asyncio.create_task(operation())
            try:
                while not task.done():
                    if self.cancel_network.is_set():
                        raise InterruptedError("Stopped waiting for Alloy.")
                    await asyncio.wait({task}, timeout=.2)
                return task.result()
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        def worker():
            try:
                self.events.put(("network", (callback, asyncio.run(asyncio.wait_for(until_cancelled(), 420)))))
            except Exception as err:
                self.events.put(("network_error", error_text(err)))
        threading.Thread(target=worker, daemon=True).start()
        self.schedule()

    def connect(self):
        try:
            url = alloy_mcp.endpoint(self.address.get())
        except ValueError as err:
            self.cloud_status.set(str(err))
            return
        self.connected = None
        self.cloud_status.set("Connecting to Alloy. Complete browser sign-in if prompted…")
        def connected(result):
            self.connected = url
            self.save_setting("alloy_endpoint", url)
            self.tool_roles = result["tools"]
            names = sorted(self.tool_roles, key=lambda n: self.tool_roles[n] != "analyse")
            self.tool["values"] = names
            self.tool.set(names[0] if names else "")
            summary = f"Connected · {result['total']} tools advertised."
            if not names:
                summary += " This organisation exposes no supported investigation or report tool."
            self.cloud_status.set(summary)
            if result["identity"]:
                self.put(self.reply, result["identity"])
        self.network(lambda: alloy_mcp.connect(url), connected)

    def disconnect(self):
        try:
            alloy_mcp.Credentials(alloy_mcp.endpoint(self.address.get())).forget()
            self.endpoint_changed()
            self.cloud_status.set("Signed out on this device.")
        except Exception as err:
            self.cloud_status.set(error_text(err))

    def feedback(self):
        run, url, name, reference = self.selected_run, self.connected, self.tool.get(), self.reference.get().strip()
        if not run or not url or not name:
            return
        if self.tool_roles.get(name) != "analyse" and not reference:
            self.cloud_status.set(f"Enter the mission, report or job ID for {name}.")
            return
        self.cloud_status.set(f"Waiting for {name} on run {run['id'][:8]}…")
        def received(body):
            with self.db:
                self.db.execute("INSERT INTO review_feedback VALUES (?,?,?,?,?)", (run["id"], url, name, reference, body))
            self.cloud_status.set(f"Saved Alloy's response to run {run['id'][:8]}.")
            self.show_replies()
        self.network(lambda: alloy_mcp.request_feedback(url, name, run, reference), received)

    def show_replies(self):
        rows = self.db.execute("SELECT endpoint,tool,reference,body FROM review_feedback WHERE run_id=? ORDER BY rowid DESC",
                               (self.selected_run["id"],))
        body = "\n\n".join(f"{tool}  {reference}\n{url}\n{reply}" for url, tool, reference, reply in rows)
        self.put(self.reply, body or "No Alloy feedback for this run yet.")
        for tag in self.reply.tag_names():
            if tag.startswith("citation-"):
                self.reply.tag_delete(tag)
        for match in re.finditer(r"\[t=(\d+(?:\.\d+)?)s\]|https://[^\s<>\])]+", body):
            stamp = match.group(1)
            if stamp:
                seconds = float(stamp)
                if seconds > self.selected_run["samples"][-1]["time_s"]:
                    continue
                index = max(0, round(seconds/self.selected_run["timestep_s"])-1)
                def follow(_, row=index):
                    self.show_log(row//40, row)
                    self.pages.select(1)
            else:
                url = match.group().rstrip(".,")
                if url == self.connected or url.endswith("/mcp"):
                    continue
                def follow(_, link=url):
                    webbrowser.open(link)
            tag = f"citation-{match.start()}"
            self.reply.tag_add(tag, f"1.0+{match.start()}c", f"1.0+{match.end()}c")
            self.reply.tag_configure(tag, foreground=ACCENT, underline=True)
            self.reply.tag_bind(tag, "<Button-1>", follow)

    def schedule(self):
        if self.poll_id is None:
            self.poll_id = self.after(80, self.poll)

    def poll(self):
        self.poll_id = None
        while True:
            try:
                kind, data = self.events.get_nowait()
            except queue.Empty:
                break
            try:
                if kind == "progress":
                    self.notice.set(data)
                elif kind in ("run", "run_error"):
                    self.running = False
                    self.run_button.configure(text="Run tests", command=self.start)
                    self.activate()
                    if kind == "run_error":
                        self.notice.set(data)
                    else:
                        with self.db:
                            self.db.execute("INSERT INTO review_runs VALUES (?,?,?,?)", (data["id"], data["assembly"]["robot"],
                                            data["start_ns"], json.dumps(data, allow_nan=False, separators=(",", ":"))))
                        self.reload_history(data["id"])
                        self.pages.select(0)
                        self.notice.set(f"Saved run {data['id'][:8]} · {data['assembly']['robot']}")
                else:
                    self.network_busy = False
                    if kind == "network":
                        callback, result = data
                        callback(result)
                    else:
                        self.cloud_status.set("Alloy: " + data)
                    self.network_controls()
            except (ValueError, OSError, sqlite3.Error) as err:
                self.notice.set(error_text(err))
        if self.running or self.network_busy:
            self.schedule()

    def destroyed(self, event):
        if event.widget == self:
            self.cancel.set()
            self.cancel_network.set()
            if self.poll_id:
                self.after_cancel(self.poll_id)
