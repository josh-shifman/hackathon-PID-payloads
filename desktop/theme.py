import tkinter as tk
from tkinter import ttk

BG = "#f5f7f2"
PANEL = "#ebf0e8"
FIELD = "#e1eadf"
SURFACE = "#ffffff"
LINE = "#c8d4c9"
TEXT = "#182e26"
MUTED = "#52675d"
ACCENT = "#1a4234"
SELECTED = "#d1e3d0"
FONT = "Segoe UI"


def setup(root):
    root.configure(bg=BG)
    root.option_add("*Font", (FONT, 10))
    root.option_add("*TCombobox*Listbox.background", FIELD)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", SELECTED)
    root.option_add("*TCombobox*Listbox.selectForeground", TEXT)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(
        ".",
        background=BG,
        foreground=TEXT,
        font=(FONT, 10),
        fieldbackground=FIELD,
        bordercolor=LINE,
        lightcolor=LINE,
        darkcolor=LINE,
    )
    style.configure("TFrame", background=BG)
    style.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 0, 0, 8))
    style.configure(
        "TNotebook.Tab", padding=(23, 9), background=BG, foreground=MUTED, borderwidth=0
    )
    style.map(
        "TNotebook.Tab",
        padding=[("selected", (23, 9))],
        lightcolor=[("selected", SELECTED), ("!selected", BG)],
        darkcolor=[("selected", SELECTED), ("!selected", BG)],
        background=[("selected", SELECTED)],
        foreground=[("selected", ACCENT)],
    )
    style.configure(
        "TButton", padding=(10, 7), background=FIELD, borderwidth=0, focuscolor=FIELD
    )
    style.map(
        "TButton",
        background=[("pressed", SELECTED), ("active", SELECTED)],
        foreground=[("disabled", "#667b71")],
    )
    style.configure(
        "Primary.TButton",
        background=ACCENT,
        foreground=SURFACE,
        font=(FONT, 10, "bold"),
    )
    style.map(
        "Primary.TButton",
        background=[("disabled", FIELD), ("pressed", "#285641"), ("active", "#285641")],
        foreground=[("disabled", MUTED), ("!disabled", SURFACE)],
    )
    style.configure("TEntry", padding=5, insertcolor=TEXT, fieldbackground=SURFACE)
    style.map("TEntry", bordercolor=[("focus", ACCENT)])
    style.configure("TCombobox", padding=4, arrowcolor=ACCENT)
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", FIELD)],
        foreground=[("readonly", TEXT)],
    )
    style.configure("Horizontal.TScale", troughcolor=LINE, background=ACCENT)
    for orientation in ("Vertical", "Horizontal"):
        scrollbar = f"{orientation}.TScrollbar"
        style.configure(
            scrollbar, troughcolor=PANEL, background=LINE, bordercolor=PANEL,
            lightcolor=LINE, darkcolor=LINE, arrowcolor=MUTED, width=9,
        )
        style.map(scrollbar, background=[("active", "#a5b9aa")])


def frame(parent, bg=PANEL, **kw):
    return tk.Frame(parent, bg=bg, **kw)


def label(parent, text="", size=10, color=TEXT, bold=False, **kw):
    return tk.Label(
        parent,
        text=text,
        bg=parent.cget("bg"),
        fg=color,
        anchor="w",
        justify="left",
        font=(FONT, size, "bold" if bold else "normal"),
        **kw,
    )


def wrap_to_width(widget, inset=6):
    """Wrap a horizontally filled label to its allocated width, including after DPI changes."""
    def fit(event):
        width = max(1, event.width - inset)
        if int(widget.cget("wraplength")) != width:
            widget.configure(wraplength=width)

    widget.configure(width=1, wraplength=180)
    widget.bind("<Configure>", fit, add="+")
    return widget


def button(parent, text, command, primary=False):
    return ttk.Button(
        parent,
        text=text,
        command=command,
        style="Primary.TButton" if primary else "TButton",
    )


def scroll_panel(parent, background=PANEL):
    shell = frame(parent, background)
    view = tk.Canvas(shell, bg=background, highlightthickness=0, width=1, height=1)
    bar = ttk.Scrollbar(shell, command=view.yview)
    view.configure(yscrollcommand=bar.set)
    view.pack(side="left", fill="both", expand=True)
    bar.pack(side="right", fill="y")
    content = frame(view, background, padx=16, pady=14)
    item = view.create_window(0, 0, anchor="nw", window=content)
    view.bind("<Configure>", lambda e: view.itemconfigure(item, width=e.width))
    content.bind("<Configure>", lambda _: view.configure(scrollregion=view.bbox("all")))

    def wheel(e):
        widget = e.widget
        while widget and widget != shell:
            if isinstance(widget, ttk.Combobox):
                return
            widget = getattr(widget, "master", None)
        if widget == shell:
            view.yview_scroll(-int(e.delta / 120), "units")

    shell.winfo_toplevel().bind("<MouseWheel>", wheel, add="+")
    return shell, content
