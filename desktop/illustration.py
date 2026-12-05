"""Draw the two wiring references using native canvas primitives."""

import tkinter as tk


def draw(parent, kind):
    canvas = tk.Canvas(parent, height=130, bg="#102b2b", highlightthickness=0)
    canvas.pack(fill="x", pady=(0, 12))

    def paint(event):
        c = canvas
        c.delete("all")
        width = event.width
        for x in range(0, width, 20):
            c.create_line(x, 0, x, 130, fill="#1a3838")
        for y in range(0, 130, 20):
            c.create_line(0, y, width, y, fill="#1a3838")
        x = width // 2 - 95
        c.create_rectangle(
            x, 22, x + 190, 108, fill="#185750", outline="#8bdec0", width=2
        )
        for dx, dy in ((6, 6), (184, 6), (6, 80), (184, 80)):
            c.create_oval(
                x + dx - 2, 22 + dy - 2, x + dx + 2, 22 + dy + 2, fill="#abc4ac"
            )
        if kind == "board":
            c.create_rectangle(x - 5, 37, x + 25, 58, fill="#a1bab8", outline="#e1e9dd")
            c.create_rectangle(x, 77, x + 27, 97, fill="#1a252a")
            for offset in range(50, 174, 8):
                for y in (31, 95):
                    c.create_rectangle(
                        x + offset, y, x + offset + 4, y + 4, fill="#b5caaf"
                    )
            c.create_rectangle(
                x + 72, 57, x + 156, 79, fill="#162b2b", outline="#6c9991"
            )
            c.create_text(
                x + 114, 68, text="ATmega328P", fill="#d4ede3", font=("Courier New", 9)
            )
        else:
            for cx in (x + 45, x + 145):
                for radius, color in (
                    (33, "#ced5c7"),
                    (29, "#3f5757"),
                    (24, "#789391"),
                    (21, "#253e3e"),
                ):
                    c.create_oval(
                        cx - radius,
                        61 - radius,
                        cx + radius,
                        61 + radius,
                        fill=color,
                        outline="#9cb2a7",
                    )
            for dx in (78, 89, 100, 111):
                c.create_line(x + dx, 99, x + dx, 116, fill="#c7c8a4", width=3)

    canvas.bind("<Configure>", paint)
