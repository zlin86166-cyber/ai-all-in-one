"""Lightweight dimensional Tk surfaces; no GPU or animation loop required."""
import tkinter as tk
from tkinter import ttk


class DepthCard(tk.Frame):
    def __init__(self, parent, *, surface="#FFFFFF", padding=14, **kwargs):
        super().__init__(parent, bg="#EEF0F2", **kwargs)
        self.body = tk.Frame(self, bg=surface, bd=1, relief=tk.FLAT,
                             highlightthickness=1, highlightbackground="#E2E5E8")
        self.body.pack(fill=tk.BOTH, expand=True, padx=(0, 5), pady=(0, 6))
        self.content = ttk.Frame(self.body, style="Card.TFrame", padding=padding)
        self.content.pack(fill=tk.BOTH, expand=True)


class DepthMark(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, width=76, height=76, bg="#FFFFFF",
                         highlightthickness=0, takefocus=0)
        self.create_oval(10, 58, 69, 71, fill="#EEF0F2", outline="")
        self.create_polygon(38, 8, 66, 23, 38, 39, 10, 23,
                            fill="#E4EEE7", outline="#779283")
        self.create_polygon(10, 23, 38, 39, 38, 66, 10, 50,
                            fill="#A6B8AB", outline="#587B65")
        self.create_polygon(38, 39, 66, 23, 66, 50, 38, 66,
                            fill="#789481", outline="#587B65")
        self.create_line(38, 39, 38, 65, fill="#FFFFFF", width=2)


def apply_depth_styles(style):
    style.configure("Card.TFrame", background="#FFFFFF")
    style.configure("Card.TLabel", background="#FFFFFF", foreground="#626A73")
    style.configure("CardTitle.TLabel", background="#FFFFFF", foreground="#252A30",
                    font=("Microsoft JhengHei UI", 19, "bold"))
    style.configure("TButton", relief="flat", borderwidth=1,
                    lightcolor="#FFFFFF", darkcolor="#E2E5E8", padding=(12, 8))
    style.map("TButton", relief=[("pressed", "sunken"), ("!pressed", "flat")],
              background=[("disabled", "#F5F6F7"), ("pressed", "#E4EEE7"), ("active", "#F0F2F3")])
    style.configure("TNotebook", padding=6)
    style.configure("TNotebook.Tab", padding=(12, 10), borderwidth=2)
    style.configure("Treeview", rowheight=32)
    style.configure("TLabelframe", relief="groove", borderwidth=2)
