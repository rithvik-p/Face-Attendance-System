import tkinter as tk
from tkinter import messagebox


# ─── Color palette ────────────────────────────────────────────────────────────
BG       = "#1a1a2e"   # deep navy background
PANEL    = "#16213e"   # slightly lighter panel
CARD     = "#0f3460"   # card / frame background
ACCENT   = "#e94560"   # red-pink accent
SUCCESS  = "#0fa36b"   # green
WARNING  = "#f5a623"   # orange
TEXT     = "#eaeaea"   # primary text
SUBTEXT  = "#8892a4"   # secondary text
WHITE    = "#ffffff"
ENTRY_BG = "#0d1b2a"


def get_button(window, text, color, command, fg=WHITE):
    """A modern flat button with hover effect."""
    btn = tk.Button(
        window,
        text=text,
        activebackground=_darken(color),
        activeforeground=WHITE,
        fg=fg,
        bg=color,
        command=command,
        height=2,
        font=("Segoe UI", 11, "bold"),
        relief=tk.FLAT,
        bd=0,
        cursor="hand2",
        padx=20,
    )
    # Subtle hover
    btn.bind("<Enter>", lambda e: btn.config(bg=_darken(color)))
    btn.bind("<Leave>", lambda e: btn.config(bg=color))
    return btn


def get_img_label(window):
    """Label used to display webcam frames — use .pack() after calling this."""
    label = tk.Label(window, bg=PANEL)
    return label


def get_text_label(window, text):
    label = tk.Label(
        window,
        text=text,
        bg=CARD,
        fg=SUBTEXT,
        font=("Segoe UI", 11),
        justify="left",
        anchor="w",
    )
    return label


def get_entry_text(window):
    txt = tk.Text(
        window,
        height=2,
        font=("Segoe UI", 14),
        relief=tk.FLAT,
        bd=0,
        bg=ENTRY_BG,
        fg=WHITE,
        insertbackground=WHITE,
        padx=10,
        pady=8,
    )
    return txt


def msg_box(title, description):
    messagebox.showinfo(title, description)


# ─── Internal helper ──────────────────────────────────────────────────────────
def _darken(hex_color, factor=0.82):
    """Return a slightly darker shade of a hex color."""
    try:
        hex_color = hex_color.lstrip("#")
        r, g, b = (int(hex_color[i:i+2], 16) for i in (0, 2, 4))
        r, g, b = (max(0, int(c * factor)) for c in (r, g, b))
        return f"#{r:02x}{g:02x}{b:02x}"
    except Exception:
        return hex_color