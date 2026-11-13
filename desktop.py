from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText

from ai_hub.application import AIHubApplication, ApprovalRequired
from ai_hub.security import FULL_ACCESS_PHRASE
from ai_hub.ui_depth import DepthCard, DepthMark, apply_depth_styles
from ai_hub.mascot_stage import MascotStage


BG = "#F7F8FA"
PANEL = "#FFFFFF"
PANEL_2 = "#F5F6F7"
EDGE = "#E2E5E8"
CYAN = "#476F64"
GREEN = "#50765A"
PURPLE = "#74658A"
TEXT = "#252A30"
MUTED = "#626A73"
WARN = "#8B6336"
DANGER = "#A45150"
INPUT_BG = "#FFFFFF"
SELECT_BG = "#E4EEE7"

LINE_BG = "#84A1C5"
LINE_USER_BG = "#85E249"
LINE_USER_BORDER = "#72C63E"
LINE_ASSISTANT_BG = "#FFFFFF"
LINE_ASSISTANT_BORDER = "#D8E2EC"
LINE_SYSTEM_BG = "#4A627B"
LINE_SYSTEM_FG = "#FFFFFF"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AI Hub native desktop control deck")
    parser.add_argument(
        "--max-control",
        action="store_true",
        help="明確要求 Full / MaxControl；一般桌面啟動也會採用此模式。",
    )
    parser.add_argument(
        "--safe-mode",
        action="store_true",
        help="以 workspace 權限啟動，不要求 Windows UAC。",
    )
    parser.add_argument("--self-test", action="store_true")
    return parser.parse_args()


def _is_windows_admin() -> bool:
    if os.name != "nt":
        return True
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def _max_control_requested(args: argparse.Namespace) -> bool:
    return bool(getattr(args, "max_control", False))


def _relaunch_as_admin(root: Path) -> bool:
    if os.name != "nt" or _is_windows_admin():
        return False
    executable = str(Path(sys.executable).resolve())
    if getattr(sys, "frozen", False):
        parameters = "--max-control"
    else:
        parameters = f'"{Path(__file__).resolve()}" --max-control'
    try:
        result = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", executable, parameters, str(root), 1
        )
    except (AttributeError, OSError):
        return False
    return int(result) > 32


def local_time(value: str | None, seconds: bool = False) -> str:
    if not value:
        return "--"
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone().strftime("%m/%d %H:%M:%S" if seconds else "%m/%d %H:%M")
    except ValueError:
        return value[:16]


def compact_seconds(value: int | float | None) -> str:
    if value is None:
        return "--"
    seconds = max(0, int(value))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60:02d}s"
    return f"{seconds // 3600}h {(seconds % 3600) // 60:02d}m"



class TypingIndicator(tk.Canvas):
    def __init__(self, parent: tk.Misc, bg: str = "#FFFFFF") -> None:
        super().__init__(parent, width=64, height=22, bg=bg, highlightthickness=0, bd=0)
        self._frame = 0
        self._timer: str | None = None
        self._animate()

    def _animate(self) -> None:
        try:
            if not self.winfo_exists():
                return
            self.delete("all")
            for i in range(3):
                offset = math.sin((self._frame + i * 2) * 0.45) * 3.5
                cy = 11 + offset
                cx = 16 + i * 16
                color = "#059669" if i == (self._frame // 3) % 3 else "#94A3B8"
                self.create_oval(cx - 3, cy - 3, cx + 3, cy + 3, fill=color, outline="")
            self._frame += 1
            self._timer = self.after(70, self._animate)
        except Exception:
            pass

    def destroy(self) -> None:
        if self._timer is not None:
            try:
                self.after_cancel(self._timer)
            except Exception:
                pass
        super().destroy()

class AIHubDesktop:
    def __init__(self, app: AIHubApplication, max_control: bool = False):
        self.app = app
        self.closing = False
        self.current_project_id: str | None = None
        self.current_conversation_id: str | None = None
        self.current_directory: str | None = None
        self.current_file: str | None = None
        self.selected_files: set[str] = set()
        self.provider_vars: dict[str, tk.BooleanVar] = {}
        self.provider_status: dict[str, dict[str, Any]] = {}
        self.project_labels: dict[str, str] = {}
        self.search_rows: dict[str, dict[str, Any]] = {}
        self.file_rows: dict[str, dict[str, Any]] = {}
        self.comfy_last_status: dict[str, Any] | None = None
        self.message_signature: tuple[Any, ...] | None = None
        self.task_signature: tuple[Any, ...] | None = None
        self.terminal_task_id: str | None = None
        self.terminal_last_event = 0
        self.terminal_final_signature: tuple[str, str | None, str | None] | None = None
        self._provider_refresh_running = False
        self._search_after: str | None = None
        self._tick = 0

        if max_control:
            # Consent is renewed on every process launch and lasts for that long-running session.
            self.app.unlock_full_access(FULL_ACCESS_PHRASE, minutes=525_600)
            self.app.update_settings(
                {
                    "permission_mode": "full",
                    "web_access": True,
                    "crawler_enabled": True,
                    "auto_peer_review": True,
                    "adaptive_performance": True,
                    "performance_memory_threshold": 90,
                    "unsafe_full_cli": True,
                }
            )
        self.app.start_background()

        self.root = tk.Tk()
        self.root.title("AI Hub · 本機多模型工作台")
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        window_width = min(1540, max(600, screen_width - 24))
        window_height = min(930, max(600, screen_height - 40))
        window_x = max(0, (screen_width - window_width) // 2)
        window_y = max(0, (screen_height - window_height) // 2)
        self.root.geometry(f"{window_width}x{window_height}+{window_x}+{window_y}")
        self.root.minsize(min(600, screen_width), min(600, screen_height))
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self._configure_styles()
        self._build_shell()
        self._bind_shortcuts()
        self._load_initial_state()
        if not self.app.settings.get("quick_start_seen", False):
            self.root.after(800, self.show_quick_start)
        self.root.after(500, self._refresh_loop)

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=TEXT, font=("Microsoft JhengHei UI", 10))
        style.configure("TFrame", background=BG)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("Panel2.TFrame", background=PANEL_2)
        style.configure("TLabel", background=BG, foreground=TEXT)
        style.configure("Panel.TLabel", background=PANEL, foreground=TEXT)
        style.configure("Muted.TLabel", background=PANEL_2, foreground=MUTED)
        style.configure("HeaderMuted.TLabel", background=BG, foreground=MUTED)
        style.configure("PanelMuted.TLabel", background=PANEL, foreground=MUTED)
        style.configure("Title.TLabel", background=BG, foreground=GREEN, font=("Cascadia Mono", 17, "bold"))
        style.configure("Metric.TLabel", background=PANEL_2, foreground=CYAN, font=("Cascadia Mono", 10, "bold"))
        style.configure("HeaderMetric.TLabel", background=BG, foreground=CYAN, font=("Cascadia Mono", 10, "bold"))
        style.configure(
            "TButton", background=PANEL, foreground=TEXT, bordercolor=EDGE,
            lightcolor=PANEL, darkcolor=EDGE, focuscolor=CYAN, padding=(10, 7),
            font=("Microsoft JhengHei UI", 9),
        )
        style.map("TButton", background=[("active", "#F0F2F3"), ("pressed", SELECT_BG)])
        style.configure("Accent.TButton", background="#EDF3EF", foreground=CYAN, bordercolor="#D6E2D9")
        style.map("Accent.TButton", background=[("active", SELECT_BG)], foreground=[("active", TEXT)])
        style.configure("Green.TButton", background="#EDF4EE", foreground=GREEN, bordercolor="#D5E2D7")
        style.map("Green.TButton", background=[("active", "#E3ECE5")], foreground=[("active", TEXT)])
        style.configure("Danger.TButton", background="#F8EEEE", foreground=DANGER, bordercolor="#EBDADA")
        style.map("Danger.TButton", background=[("active", "#F2E4E3")])
        style.configure("TEntry", fieldbackground=INPUT_BG, foreground=TEXT, insertcolor=CYAN, bordercolor=EDGE, padding=7)
        style.configure("TCombobox", fieldbackground=INPUT_BG, background=INPUT_BG, foreground=TEXT, arrowcolor=CYAN, padding=5)
        style.map("TCombobox", fieldbackground=[("readonly", INPUT_BG)], foreground=[("readonly", TEXT)])
        style.configure("TCheckbutton", background=PANEL, foreground=TEXT, indicatorcolor="#E5E8E9", padding=3)
        style.map("TCheckbutton", indicatorcolor=[("selected", CYAN)], foreground=[("disabled", MUTED)])
        style.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=TEXT, bordercolor=EDGE, rowheight=28)
        style.configure("Treeview.Heading", background=PANEL_2, foreground=CYAN, bordercolor=EDGE, font=("Cascadia Mono", 9, "bold"))
        style.map("Treeview", background=[("selected", SELECT_BG)], foreground=[("selected", CYAN)])
        style.map("Treeview.Heading", background=[("active", "#F0F2F3")])
        style.configure("TNotebook", background=BG, bordercolor=EDGE)
        style.configure("TNotebook.Tab", background=PANEL_2, foreground=MUTED, padding=(13, 8), font=("Cascadia Mono", 9, "bold"))
        style.map("TNotebook.Tab", background=[("selected", PANEL)], foreground=[("selected", CYAN), ("active", TEXT)])
        style.configure("TProgressbar", troughcolor=PANEL_2, background=GREEN, bordercolor=EDGE, lightcolor=GREEN, darkcolor=GREEN)
        style.configure("TLabelframe", background=PANEL, foreground=CYAN, bordercolor=EDGE)
        style.configure("TLabelframe.Label", background=PANEL, foreground=CYAN, font=("Cascadia Mono", 9, "bold"))
        style.configure(
            "AccessBadge.TLabel",
            background="#EDF4EE",
            foreground=GREEN,
            padding=(8, 4),
            font=("Cascadia Mono", 9, "bold"),
        )
        apply_depth_styles(style)
        self.root.option_add("*TCombobox*Listbox.background", INPUT_BG)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", SELECT_BG)
        self.root.option_add("*TCombobox*Listbox.selectForeground", CYAN)

    def _build_shell(self) -> None:
        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_rowconfigure(1, weight=1)
        self._build_header()
        content = tk.PanedWindow(
            self.root, orient=tk.HORIZONTAL, bg=EDGE, sashwidth=1, borderwidth=0,
            sashrelief=tk.FLAT,
        )
        content.grid(row=1, column=0, sticky="nsew")
        sidebar = ttk.Frame(content, style="Panel.TFrame", width=282)
        self.main = ttk.Frame(content)
        content.add(sidebar, minsize=250, width=282)
        content.add(self.main, minsize=850)
        self._build_sidebar(sidebar)
        self._build_workspace(self.main)
        self.status_var = tk.StringVar(value="正在初始化本機工作台…")
        status = tk.Label(
            self.root, textvariable=self.status_var, bg="#FFFFFF", fg=MUTED,
            anchor="w", padx=14, pady=5, font=("Cascadia Mono", 9),
        )
        status.grid(row=2, column=0, sticky="ew")

    def _load_cli_mascot_images(self) -> None:
        self._cli_mascot_images: dict[str, tk.PhotoImage] = {}
        bundle_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        image_files = {
            "codex": ("codex-black-cat.png", 6),
            "gemini": ("gemini-white-cat.png", 4),
            "pair": ("codex-gemini-pair-snapped.png", 4),
        }
        for provider, (filename, reduction) in image_files.items():
            image_path = bundle_root / "assets" / "cli-mascots" / filename
            try:
                image = tk.PhotoImage(master=self.root, file=str(image_path))
                self._cli_mascot_images[provider] = image.subsample(reduction, reduction)
            except (OSError, tk.TclError):
                continue

    def _build_header(self) -> None:
        self._load_cli_mascot_images()
        card = DepthCard(self.root, padding=(16, 10))
        card.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 8))
        header = card.content
        header.grid_columnconfigure(2, weight=1)
        DepthMark(header).grid(row=0, column=0, rowspan=2, padx=(0, 12))
        ttk.Label(header, text="AI Hub", style="CardTitle.TLabel").grid(row=0, column=1, sticky="w")
        ttk.Label(header, text="選專案 → 選 AI → 開始工作", style="Card.TLabel").grid(row=1, column=1, sticky="w")
        self.header_access = tk.StringVar(
            value="完整控制" if self.app.full_access_unlocked() else "工作區權限"
        )
        ttk.Label(
            header, textvariable=self.header_access, style="AccessBadge.TLabel"
        ).grid(row=0, column=2, sticky="e", padx=(10, 10))
        ttk.Button(header, text="使用說明 · F1", command=self.show_quick_start).grid(row=0, column=3, sticky="e")
        ttk.Button(
            header,
            text="帳號",
            style="Green.TButton",
            command=self.google_unified_login,
        ).grid(row=0, column=4, sticky="e", padx=(6, 0))
        self.header_state = tk.StringVar(value="正在檢查本機環境")
        ttk.Label(header, textvariable=self.header_state, style="Card.TLabel").grid(
            row=2, column=0, columnspan=5, sticky="w", pady=(4, 0)
        )

    def confirm_cli_login(self) -> None:
        self.google_unified_login()

    def _build_sidebar(self, parent: ttk.Frame) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(3, weight=1)
        title = ttk.Frame(parent, style="Panel.TFrame", padding=(14, 13, 14, 7))
        title.grid(row=0, column=0, sticky="ew")
        title.grid_columnconfigure(0, weight=1)
        ttk.Label(title, text="專案範圍", style="Panel.TLabel", font=("Microsoft JhengHei UI", 10, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Button(title, text="＋", width=3, command=self.add_project).grid(row=0, column=1)
        self.project_combo = ttk.Combobox(parent, state="readonly")
        self.project_combo.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 10))
        self.project_combo.bind("<<ComboboxSelected>>", self._select_project)

        chat_bar = ttk.Frame(parent, style="Panel.TFrame", padding=(14, 3, 14, 7))
        chat_bar.grid(row=2, column=0, sticky="ew")
        chat_bar.grid_columnconfigure(0, weight=1)
        ttk.Label(chat_bar, text="歷史對話", style="PanelMuted.TLabel", font=("Microsoft JhengHei UI", 10, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Button(chat_bar, text="新增", command=self.new_conversation).grid(row=0, column=1)
        ttk.Button(chat_bar, text="刪除", command=self.delete_current_conversation).grid(row=0, column=2, padx=(5, 0))
        self.conversation_tree = ttk.Treeview(parent, show="tree", selectmode="browse")
        self.conversation_tree.grid(row=3, column=0, sticky="nsew", padx=10)
        self.conversation_tree.column("#0", width=246, stretch=True)
        self.conversation_tree.bind("<<TreeviewSelect>>", self._select_conversation)

        options = ttk.LabelFrame(parent, text="選擇 AI", style="TLabelframe", padding=8)
        options.grid(row=4, column=0, sticky="ew", padx=10, pady=10)
        options.grid_columnconfigure(0, weight=1)
        self.provider_frame = ttk.Frame(options, style="Panel.TFrame")
        self.provider_frame.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.collaboration_var = tk.BooleanVar(value=True)
        self.web_var = tk.BooleanVar(value=bool(self.app.settings.get("web_access", True)))
        self.crawler_var = tk.BooleanVar(value=bool(self.app.settings.get("crawler_enabled", True)))
        self.review_var = tk.BooleanVar(value=bool(self.app.settings.get("auto_peer_review", True)))
        self.adaptive_var = tk.BooleanVar(value=bool(self.app.settings.get("adaptive_performance", False)))
        self.advanced_settings = ttk.Frame(options, style="Panel.TFrame")
        self.advanced_settings.grid(row=2, column=0, sticky="ew")
        self.advanced_settings.grid_columnconfigure(0, weight=1)
        self.advanced_button = ttk.Button(options, text="進階設定 ▸", command=self.toggle_advanced_settings)
        self.advanced_button.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        self.advanced_settings.grid_remove()
        ttk.Checkbutton(self.advanced_settings, text="多 AI 協作（需選兩個以上）", variable=self.collaboration_var).grid(row=1, column=0, sticky="w")
        ttk.Checkbutton(self.advanced_settings, text="保留上網 / 搜尋", variable=self.web_var).grid(row=2, column=0, sticky="w")
        ttk.Checkbutton(self.advanced_settings, text="AI 交叉監控與審查", variable=self.review_var).grid(row=3, column=0, sticky="w")
        ttk.Checkbutton(
            self.advanced_settings,
            text="本機模型自動研究網址",
            variable=self.crawler_var,
            command=self.toggle_crawler,
        ).grid(row=4, column=0, sticky="w")
        ttk.Checkbutton(
            self.advanced_settings,
            text="負載加速（接上電源且記憶體低於門檻時）",
            variable=self.adaptive_var,
            command=self.toggle_adaptive,
        ).grid(row=5, column=0, sticky="w")
        permission_row = ttk.Frame(self.advanced_settings, style="Panel.TFrame")
        permission_row.grid(row=6, column=0, sticky="ew", pady=(5, 0))
        permission_row.grid_columnconfigure(1, weight=1)
        ttk.Label(permission_row, text="權限", style="PanelMuted.TLabel").grid(row=0, column=0, padx=(0, 7))
        self.permission_var = tk.StringVar(value="full" if self.app.full_access_unlocked() else "workspace")
        self.permission_combo = ttk.Combobox(
            permission_row, textvariable=self.permission_var,
            values=(("full", "workspace", "observe") if self.app.full_access_unlocked() else ("workspace", "observe")),
            state="readonly", width=12,
        )
        self.permission_combo.grid(row=0, column=1, sticky="ew")
        ttk.Button(permission_row, text="解鎖完整控制 / 系統授權", command=self.unlock_full_access).grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0)
        )
        ttk.Button(permission_row, text="鎖定", command=self.lock_full_access).grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=(4, 0)
        )

    def toggle_advanced_settings(self) -> None:
        if self.advanced_settings.winfo_ismapped():
            self.advanced_settings.grid_remove()
            self.advanced_button.configure(text="進階設定 ▸")
        else:
            self.advanced_settings.grid()
            self.advanced_button.configure(text="收起進階設定 ▾")

    def use_prompt_template(self, text: str) -> None:
        current = self.prompt_text.get("1.0", tk.END).strip()
        if current and not messagebox.askyesno(
            "替換草稿", "輸入框已有內容，要以範本替換嗎？", parent=self.root
        ):
            return
        self.prompt_text.delete("1.0", tk.END)
        self.prompt_text.insert("1.0", text)
        self.prompt_text.focus_set()
        self._set_status("範本已填入；請修改需求，再按開始。")

    def show_quick_start(self) -> None:
        existing = getattr(self, "_quick_start_window", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            return
        window = tk.Toplevel(self.root)
        self._quick_start_window = window
        window.title("AI Hub · 開始使用")
        window.geometry("620x520")
        window.minsize(520, 460)
        window.transient(self.root)
        self.app.update_settings({"quick_start_seen": True})
        body = ttk.Frame(window, padding=20)
        body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(body, text="三步開始第一個工作", style="Title.TLabel").pack(anchor="w")
        access_label = (
            "完整控制（本次啟動已開啟）"
            if self.app.full_access_unlocked()
            else "工作區權限（需要時可解鎖完整控制）"
        )
        ttk.Label(
            body,
            text=f"目前權限：{access_label}。不需要先下載大型模型。",
            wraplength=550,
        ).pack(anchor="w", pady=(8, 16))

        def navigate(tab=None, action=None):
            window.destroy()
            if tab is not None:
                self.tabs.select(tab)
            if action is not None:
                action()

        for title, detail, action in (
            ("1 · 選擇專案", "選擇 AI 可以處理的資料夾；檔案修改預設限制在這裡。",
             lambda: navigate(action=self.add_project)),
            ("2 · 連接一個 AI", "在整合頁安裝 CLI、登入或設定相容端點；完成後按 F5。",
             lambda: navigate(self.integrations_tab)),
            ("3 · 輸入工作", "左側勾選已就緒 AI，輸入需求後按 Ctrl+Enter。",
             lambda: navigate(self.chat_tab)),
        ):
            ttk.Button(body, text=title, command=action).pack(fill=tk.X, pady=(5, 3))
            ttk.Label(body, text=detail, wraplength=550).pack(anchor="w", pady=(0, 8))
        ttk.Label(
            body,
            text="權限：只讀＝檢視；工作區＝在選定專案內操作；完整控制＝進階系統操作。\n"
                 "下載、覆寫與帳號操作仍需個別核准；可用 --safe-mode 啟動受限模式。\n\n"
                 "快捷鍵：F1 使用說明 · F5 重新檢查 · Ctrl+K 搜尋 · Ctrl+N 新對話",
            wraplength=550,
        ).pack(anchor="w", pady=12)
        ttk.Button(body, text="開始使用", command=window.destroy).pack(anchor="e")

    def _build_workspace(self, parent: ttk.Frame) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)
        self.tabs = ttk.Notebook(parent)
        self.tabs.grid(row=0, column=0, sticky="nsew", padx=(1, 0))
        self.chat_tab = ttk.Frame(self.tabs)
        self.agents_tab = ttk.Frame(self.tabs)
        self.files_tab = ttk.Frame(self.tabs)
        self.database_tab = ttk.Frame(self.tabs)
        self.terminal_tab = ttk.Frame(self.tabs)
        self.models_tab = ttk.Frame(self.tabs)
        self.integrations_tab = ttk.Frame(self.tabs)
        self.plugins_tab = ttk.Frame(self.tabs)
        self.automation_tab = ttk.Frame(self.tabs)
        self.draw_tab = ttk.Frame(self.tabs)
        for frame, label in (
            (self.chat_tab, "對話"), (self.agents_tab, "執行進度"), (self.files_tab, "檔案"),
            (self.database_tab, "快速查詢"), (self.terminal_tab, "終端機"),
            (self.models_tab, "模型與訓練"), (self.integrations_tab, "整合"),
            (self.plugins_tab, "外掛"),
            (self.automation_tab, "自動工作"), (self.draw_tab, "繪圖"),
        ):
            self.tabs.add(frame, text=label)
        self._build_chat_tab()
        self._build_agents_tab()
        self._build_files_tab()
        self._build_database_tab()
        self._build_terminal_tab()
        self._build_models_tab()
        self._build_integrations_tab()
        self._build_plugins_tab()
        self._build_automation_tab()
        self._build_draw_tab()

    def _attach_copy_menu(self, widget: tk.Misc, text_content: str) -> None:
        def show_menu(event: tk.Event) -> None:
            menu = tk.Menu(widget, tearoff=0)
            menu.add_command(label="📋 複製訊息", command=lambda: self._copy_text(text_content))
            menu.tk_popup(event.x_root, event.y_root)
        widget.bind("<Button-3>", show_menu)

    def _copy_text(self, text: str) -> None:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.status_var.set("已複製訊息到剪貼簿")
        except Exception:
            pass

    def _on_chat_resize(self, event: tk.Event) -> None:
        width = event.width
        if width <= 100:
            return
        new_wrap = max(240, int(width * 0.62))
        if abs(new_wrap - getattr(self, "_last_wrap_w", 0)) > 30:
            self._last_wrap_w = new_wrap
            for lbl in getattr(self, "_chat_bubble_labels", []):
                try:
                    if lbl.winfo_exists():
                        lbl.configure(wraplength=new_wrap)
                except Exception:
                    pass

    def _mono_text(self, parent: tk.Misc, **kwargs: Any) -> ScrolledText:
        return ScrolledText(
            parent, bg=INPUT_BG, fg=TEXT, insertbackground=CYAN, selectbackground=SELECT_BG,
            relief=tk.FLAT, borderwidth=0, font=("Cascadia Mono", 10), padx=12, pady=10,
            wrap=tk.WORD, undo=True, **kwargs,
        )

    def _build_chat_tab(self) -> None:
        tab = self.chat_tab
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)
        summary = ttk.Frame(tab, style="Panel2.TFrame", padding=(13, 9))
        summary.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 6))
        summary.grid_columnconfigure(1, weight=1)
        self.feasibility_score = tk.StringVar(value="成功性前檢 · 等待工作")
        self.feasibility_detail = tk.StringVar(value="輸入工作後，先估算成功率、可信度與時間")
        ttk.Label(summary, textvariable=self.feasibility_score, style="Metric.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(summary, textvariable=self.feasibility_detail, style="Muted.TLabel").grid(row=0, column=1, sticky="e")

        self.chat_text = ScrolledText(
            tab,
            bg=LINE_BG,
            fg="#111827",
            insertbackground="#111827",
            selectbackground="#597C9F",
            relief=tk.FLAT,
            borderwidth=0,
            padx=12,
            pady=12,
            wrap=tk.WORD,
        )
        self.chat_text.grid(row=1, column=0, sticky="nsew", padx=10)
        self.chat_text.configure(state=tk.DISABLED)
        self.chat_text.tag_configure("line_center", justify="center")
        self.chat_text.tag_configure("line_left", justify="left")
        self.chat_text.tag_configure("line_right", justify="right")
        self.chat_text.bind("<Configure>", self._on_chat_resize)

        composer_card = DepthCard(tab, padding=12)
        composer_card.grid(row=2, column=0, sticky="ew", padx=10, pady=(10, 12))
        composer = composer_card.content
        composer.grid_columnconfigure(0, weight=1)
        top_bar = ttk.Frame(composer, style="Panel2.TFrame")
        top_bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        top_bar.grid_columnconfigure(0, weight=1)
        self.context_var = tk.StringVar(value="尚未選取檔案範圍")
        ttk.Label(top_bar, textvariable=self.context_var, style="Muted.TLabel", font=("Cascadia Mono", 8)).grid(row=0, column=0, sticky="w")
        quick_models = ttk.Frame(top_bar, style="Panel2.TFrame")
        quick_models.grid(row=0, column=1, sticky="e")
        ttk.Label(quick_models, text="一鍵切換模型：", style="Muted.TLabel", font=("Cascadia Mono", 8)).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(quick_models, text="⚡ Codex [Alt+1]", image=self._cli_mascot_images.get("codex"), compound=tk.LEFT, style="Accent.TButton", command=lambda: self.quick_switch_model("codex")).pack(side=tk.LEFT, padx=2)
        ttk.Button(quick_models, text="⚡ Gemini [Alt+2]", image=self._cli_mascot_images.get("gemini"), compound=tk.LEFT, style="Accent.TButton", command=lambda: self.quick_switch_model("gemini")).pack(side=tk.LEFT, padx=2)
        ttk.Button(quick_models, text="🤝 雙 AI 協作 [Alt+3]", image=self._cli_mascot_images.get("pair"), compound=tk.LEFT, style="Green.TButton", command=lambda: self.quick_switch_model("dual")).pack(side=tk.LEFT, padx=2)
        self.mascot_stage = MascotStage(composer, bg_color=PANEL)
        self.mascot_stage.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        self.prompt_text = tk.Text(
            composer, height=5, bg=INPUT_BG, fg=TEXT, insertbackground=CYAN,
            selectbackground=SELECT_BG, relief=tk.FLAT, borderwidth=1, highlightthickness=1,
            highlightbackground=EDGE, highlightcolor=CYAN,
            font=("Cascadia Mono", 10), padx=10, pady=8, wrap=tk.WORD, undo=True,
        )
        self.prompt_text.grid(row=2, column=0, sticky="ew", padx=(0, 8))
        action = ttk.Frame(composer, style="Panel2.TFrame")
        action.grid(row=2, column=1, sticky="ns")
        ttk.Button(action, text="開始  Ctrl+Enter", style="Green.TButton", command=self.send_prompt).pack(fill=tk.X)
        ttk.Button(action, text="停止", style="Danger.TButton", command=self.stop_latest_task).pack(fill=tk.X, pady=(6, 0))
        self.prompt_text.bind("<Control-Return>", lambda _event: self.send_prompt() or "break")
        self.prompt_text.bind("<Key>", lambda _event: getattr(self, "mascot_stage", None) and self.mascot_stage.notify_typing(True))
        templates = ttk.Frame(composer, style="Card.TFrame")
        templates.grid(row=3, column=0, columnspan=2, sticky="w", pady=(10, 0))
        for label, prompt in (
            ("了解專案", "請先唯讀檢查目前專案，說明用途、啟動方法與需要注意的地方。不要修改檔案。"),
            ("檢查問題", "請先檢查目前專案，找出可重現的問題與改善建議，附上證據；這一輪先不要修改。"),
            ("開始實作", "我想完成：［請填入需求］。請檢查現有程式，完成修改並驗證結果。"),
        ):
            ttk.Button(templates, text=label, command=lambda value=prompt: self.use_prompt_template(value)).pack(
                side=tk.LEFT, padx=(0, 8))


    def _build_agents_tab(self) -> None:
        tab = self.agents_tab
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=3)
        tab.grid_rowconfigure(2, weight=2)
        live_bar = ttk.Frame(tab, style="Panel2.TFrame", padding=(10, 7))
        live_bar.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 0))
        live_bar.grid_columnconfigure(0, weight=1)
        self.live_board_summary_var = tk.StringVar(value="多 AI 即時看板 · 正在掃描所有代理狀態…")
        ttk.Label(
            live_bar,
            textvariable=self.live_board_summary_var,
            image=getattr(self, "_cli_mascot_images", {}).get("pair", ""),
            compound=tk.LEFT if "pair" in getattr(self, "_cli_mascot_images", {}) else tk.NONE,
            style="Metric.TLabel",
        ).grid(row=0, column=0, sticky="w")
        ttk.Button(
            live_bar,
            text="檢視所有 AI 即時動態",
            image=getattr(self, "_cli_mascot_images", {}).get("pair", ""),
            compound=tk.LEFT if "pair" in getattr(self, "_cli_mascot_images", {}) else tk.NONE,
            style="Accent.TButton",
            command=self.show_live_board_details,
        ).grid(row=0, column=1, padx=(6, 4))
        ttk.Button(live_bar, text="同步狀態檔", command=self.sync_live_board_now).grid(row=0, column=2)

        columns = ("provider", "title", "status", "stage", "progress", "eta", "end")
        self.task_tree = ttk.Treeview(tab, columns=columns, show="tree headings", selectmode="browse")
        self.task_tree.heading("#0", text="")
        self.task_tree.column("#0", width=34, minwidth=34, stretch=False)
        headings = {
            "provider": "AI 代理", "title": "工作", "status": "狀態", "stage": "階段",
            "progress": "進度", "eta": "預估時間", "end": "結束時間",
        }
        widths = {"provider": 125, "title": 225, "status": 90, "stage": 210, "progress": 55, "eta": 80, "end": 110}
        for key in columns:
            self.task_tree.heading(key, text=headings[key])
            self.task_tree.column(key, width=widths[key], stretch=key in {"title", "stage"})
        self.task_tree.grid(row=1, column=0, sticky="nsew", padx=10, pady=(8, 5))
        self.task_tree.bind("<<TreeviewSelect>>", self._show_task_details)
        self.task_tree.tag_configure("completed", foreground=GREEN)
        self.task_tree.tag_configure("failed", foreground=DANGER)
        self.task_tree.tag_configure("running", foreground=CYAN)
        self.task_tree.tag_configure("queued", foreground=WARN)

        lower = ttk.Frame(tab, style="Panel2.TFrame", padding=8)
        lower.grid(row=2, column=0, sticky="nsew", padx=10, pady=(5, 10))
        lower.grid_columnconfigure(0, weight=1)
        lower.grid_rowconfigure(1, weight=1)
        controls = ttk.Frame(lower, style="Panel2.TFrame")
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.task_detail_var = tk.StringVar(value="請選擇一項 AI 任務")
        ttk.Label(controls, textvariable=self.task_detail_var, style="Metric.TLabel").pack(side=tk.LEFT)
        ttk.Button(controls, text="停止", style="Danger.TButton", command=self.stop_selected_task).pack(side=tk.RIGHT)
        ttk.Button(controls, text="✕ 驗證失敗", command=lambda: self.rate_task(False)).pack(side=tk.RIGHT, padx=5)
        ttk.Button(controls, text="✓ 驗證成功", command=lambda: self.rate_task(True)).pack(side=tk.RIGHT)
        self.task_event_text = self._mono_text(lower, height=12)
        self.task_event_text.grid(row=1, column=0, sticky="nsew")
        self.task_event_text.configure(state=tk.DISABLED)

    def _build_files_tab(self) -> None:
        tab = self.files_tab
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)
        bar = ttk.Frame(tab, style="Panel2.TFrame", padding=9)
        bar.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 5))
        bar.grid_columnconfigure(1, weight=1)
        ttk.Button(bar, text="↑", width=3, command=self.file_up).grid(row=0, column=0, padx=(0, 6))
        self.file_path_var = tk.StringVar()
        path_entry = ttk.Entry(bar, textvariable=self.file_path_var)
        path_entry.grid(row=0, column=1, sticky="ew")
        path_entry.bind("<Return>", lambda _event: self.refresh_file_view(self.file_path_var.get()))
        ttk.Button(bar, text="重新整理", command=self.refresh_file_view).grid(row=0, column=2, padx=6)
        ttk.Button(bar, text="檔案總管", command=self.open_in_explorer).grid(row=0, column=3)
        self.download_url_var = tk.StringVar()
        ttk.Label(bar, text="下載網址", style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(bar, textvariable=self.download_url_var).grid(row=1, column=1, sticky="ew", pady=(8, 0))
        transfer_actions = ttk.Frame(bar, style="Panel2.TFrame")
        transfer_actions.grid(row=1, column=2, columnspan=2, sticky="e", padx=(6, 0), pady=(8, 0))
        ttk.Button(transfer_actions, text="下載", style="Accent.TButton", command=self.download_from_url).pack(side=tk.LEFT)
        ttk.Button(transfer_actions, text="匯入", command=self.import_external_file).pack(side=tk.LEFT, padx=(5, 0))
        ttk.Button(transfer_actions, text="匯出", command=self.export_selected_file).pack(side=tk.LEFT, padx=(5, 0))
        ttk.Button(transfer_actions, text="藍牙傳輸", command=self.open_bluetooth_transfer).pack(side=tk.LEFT, padx=(5, 0))

        panes = tk.PanedWindow(tab, orient=tk.HORIZONTAL, bg=EDGE, sashwidth=1, borderwidth=0)
        panes.grid(row=1, column=0, sticky="nsew", padx=10, pady=(5, 10))
        left = ttk.Frame(panes, style="Panel.TFrame")
        right = ttk.Frame(panes, style="Panel2.TFrame")
        panes.add(left, minsize=330, width=440)
        panes.add(right, minsize=430)
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(0, weight=1)
        self.file_tree = ttk.Treeview(left, columns=("size", "modified"), show="tree headings", selectmode="browse")
        self.file_tree.heading("#0", text="名稱")
        self.file_tree.heading("size", text="大小")
        self.file_tree.heading("modified", text="修改時間")
        self.file_tree.column("#0", width=245, stretch=True)
        self.file_tree.column("size", width=90, anchor="e")
        self.file_tree.column("modified", width=135)
        self.file_tree.grid(row=0, column=0, sticky="nsew")
        self.file_tree.bind("<Double-1>", self._open_file_tree_item)
        self.file_tree.bind("<<TreeviewSelect>>", self._preview_file_tree_item)
        file_actions = ttk.Frame(left, style="Panel.TFrame", padding=(0, 7, 0, 0))
        file_actions.grid(row=1, column=0, sticky="ew")
        ttk.Button(file_actions, text="＋ 加入 AI 脈絡", style="Accent.TButton", command=self.add_selected_file).pack(side=tk.LEFT)
        ttk.Button(file_actions, text="移出脈絡", command=self.remove_selected_file).pack(side=tk.LEFT, padx=6)

        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)
        self.file_info_var = tk.StringVar(value="選取檔案即可預覽")
        ttk.Label(right, textvariable=self.file_info_var, style="Metric.TLabel").grid(row=0, column=0, sticky="ew", padx=10, pady=8)
        self.file_editor = self._mono_text(right)
        self.file_editor.grid(row=1, column=0, sticky="nsew")
        editor_actions = ttk.Frame(right, style="Panel2.TFrame", padding=8)
        editor_actions.grid(row=2, column=0, sticky="ew")
        ttk.Button(editor_actions, text="核准後儲存", style="Green.TButton", command=self.save_current_file).pack(side=tk.RIGHT)

    def _build_database_tab(self) -> None:
        tab = self.database_tab
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=3)
        tab.grid_rowconfigure(2, weight=2)
        bar = ttk.Frame(tab, style="Panel2.TFrame", padding=10)
        bar.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 5))
        bar.grid_columnconfigure(0, weight=1)
        self.search_var = tk.StringVar()
        search = ttk.Entry(bar, textvariable=self.search_var, font=("Cascadia Mono", 11))
        search.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        search.bind("<Return>", lambda _event: self.run_global_search())
        search.bind("<KeyRelease>", self._queue_search)
        self.search_entry = search
        ttk.Button(bar, text="搜尋本機索引", style="Accent.TButton", command=self.run_global_search).grid(row=0, column=1)
        self.search_stats_var = tk.StringVar(value="本機索引 · 專案、對話、任務、研究與稽核紀錄")
        ttk.Label(bar, textvariable=self.search_stats_var, style="Muted.TLabel").grid(row=1, column=0, columnspan=2, sticky="w", pady=(7, 0))
        crawler_row = ttk.Frame(bar, style="Panel2.TFrame")
        crawler_row.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(7, 0))
        crawler_row.grid_columnconfigure(1, weight=1)
        ttk.Label(crawler_row, text="公開網址研究", style="Muted.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 7))
        self.crawler_url_var = tk.StringVar()
        ttk.Entry(crawler_row, textvariable=self.crawler_url_var).grid(row=0, column=1, sticky="ew")
        ttk.Button(crawler_row, text="擷取並加入索引", style="Accent.TButton", command=self.crawl_public_url).grid(row=0, column=2, padx=(7, 0))

        self.search_tree = ttk.Treeview(tab, columns=("kind", "title", "updated"), show="headings", selectmode="browse")
        for key, title, width in (("kind", "類型", 110), ("title", "搜尋結果", 600), ("updated", "更新時間", 150)):
            self.search_tree.heading(key, text=title)
            self.search_tree.column(key, width=width, stretch=key == "title")
        self.search_tree.grid(row=1, column=0, sticky="nsew", padx=10, pady=5)
        self.search_tree.bind("<<TreeviewSelect>>", self._show_search_result)
        self.search_tree.bind("<Double-1>", self._open_search_result)
        self.search_preview = self._mono_text(tab, height=12)
        self.search_preview.grid(row=2, column=0, sticky="nsew", padx=10, pady=(5, 10))
        self.search_preview.configure(state=tk.DISABLED)

    def _build_terminal_tab(self) -> None:
        tab = self.terminal_tab
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(2, weight=1)
        quick = ttk.Frame(tab, style="Panel2.TFrame", padding=9)
        quick.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 5))
        ttk.Label(quick, text="開發工具", style="Metric.TLabel").pack(side=tk.LEFT, padx=(0, 9))
        for label, command in (
            ("測試", "python -m unittest discover -v"),
            ("檔案", "Get-ChildItem -Force"),
            ("GIT", "git status --short"),
            ("環境", "Get-Command codex,gemini -ErrorAction SilentlyContinue | Select-Object Name,Source"),
        ):
            ttk.Button(quick, text=label, command=lambda value=command: self.set_terminal_command(value)).pack(side=tk.LEFT, padx=3)
        ttk.Button(quick, text="開啟本機程式", command=self.launch_local_app).pack(side=tk.RIGHT)
        ttk.Button(quick, text="VS Code", command=lambda: self.set_terminal_command("code .")).pack(side=tk.RIGHT, padx=5)

        command_box = ttk.Frame(tab, style="Panel2.TFrame", padding=9)
        command_box.grid(row=1, column=0, sticky="ew", padx=10, pady=5)
        command_box.grid_columnconfigure(0, weight=1)
        self.terminal_command = tk.Text(
            command_box, height=4, bg=INPUT_BG, fg=TEXT, insertbackground=CYAN,
            relief=tk.FLAT, borderwidth=1, highlightthickness=1, highlightbackground=EDGE,
            highlightcolor=CYAN, font=("Cascadia Mono", 10), padx=9, pady=8,
        )
        self.terminal_command.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.terminal_command.bind("<Control-Return>", lambda _event: self.run_terminal() or "break")
        ttk.Button(command_box, text="執行  Ctrl+Enter", style="Green.TButton", command=self.run_terminal).grid(row=0, column=1, sticky="ns")
        self.terminal_output = self._mono_text(tab)
        self.terminal_output.grid(row=2, column=0, sticky="nsew", padx=10, pady=(5, 10))
        self.terminal_output.configure(state=tk.DISABLED)

    def _build_models_tab(self) -> None:
        tab = self.models_tab
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=3)
        tab.grid_rowconfigure(2, weight=1)
        top = ttk.Frame(tab, style="Panel2.TFrame", padding=10)
        top.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 5))
        top.grid_columnconfigure(0, weight=1)
        self.model_readiness_var = tk.StringVar(value="正在檢查模型硬體條件…")
        ttk.Label(top, textvariable=self.model_readiness_var, style="Metric.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Button(top, text="官方來源", command=self.open_model_source).grid(row=0, column=1, padx=5)
        ttk.Button(top, text="重新檢查", command=self.refresh_models).grid(row=0, column=2, padx=5)
        ttk.Button(top, text="下載選取模型", style="Green.TButton", command=self.download_model).grid(row=0, column=3)
        columns = ("family", "model", "params", "runtime", "state", "disk", "notes")
        self.model_tree = ttk.Treeview(tab, columns=columns, show="headings", selectmode="browse")
        settings = (
            ("family", "系列", 90), ("model", "模型", 280), ("params", "規模", 70),
            ("runtime", "執行環境", 130), ("state", "可用狀態", 105), ("disk", "磁碟空間", 70),
            ("notes", "說明", 410),
        )
        for key, title, width in settings:
            self.model_tree.heading(key, text=title)
            self.model_tree.column(key, width=width, stretch=key in {"model", "notes"})
        self.model_tree.grid(row=1, column=0, sticky="nsew", padx=10, pady=(5, 5))
        self.model_tree.tag_configure("ready", foreground=GREEN)
        self.model_tree.tag_configure("downloaded", foreground=PURPLE)
        self.model_tree.tag_configure("available", foreground=CYAN)
        self.model_tree.tag_configure("remote", foreground=WARN)
        self.model_tree.tag_configure("blocked", foreground=DANGER)

        training = ttk.LabelFrame(tab, text="QLoRA 真實訓練", style="TLabelframe", padding=10)
        training.grid(row=2, column=0, sticky="nsew", padx=10, pady=(5, 10))
        training.grid_columnconfigure(1, weight=1)
        training.grid_columnconfigure(4, weight=1)
        self.training_dataset_var = tk.StringVar()
        self.training_output_var = tk.StringVar()
        self.training_epochs_var = tk.StringVar(value="1.0")
        self.training_rank_var = tk.StringVar(value="16")
        self.training_status_var = tk.StringVar(
            value="先選擇文字模型與 JSONL 資料集；未通過 CUDA / VRAM / RAM / 磁碟前檢時不會假裝訓練。"
        )
        ttk.Label(training, text="JSONL 資料集", style="PanelMuted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Entry(training, textvariable=self.training_dataset_var).grid(row=0, column=1, sticky="ew", padx=(7, 5))
        ttk.Button(training, text="選擇", command=self.pick_training_dataset).grid(row=0, column=2, padx=(0, 12))
        ttk.Label(training, text="輸出資料夾", style="PanelMuted.TLabel").grid(row=0, column=3, sticky="w")
        ttk.Entry(training, textvariable=self.training_output_var).grid(row=0, column=4, sticky="ew", padx=(7, 5))
        ttk.Button(training, text="選擇", command=self.pick_training_output).grid(row=0, column=5)
        ttk.Label(training, text="訓練輪數", style="PanelMuted.TLabel").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(training, textvariable=self.training_epochs_var, width=8).grid(row=1, column=1, sticky="w", padx=(7, 0), pady=(8, 0))
        ttk.Label(training, text="LoRA 階數", style="PanelMuted.TLabel").grid(row=1, column=2, sticky="e", padx=(8, 7), pady=(8, 0))
        ttk.Entry(training, textvariable=self.training_rank_var, width=8).grid(row=1, column=3, sticky="w", pady=(8, 0))
        ttk.Button(training, text="硬體與資料前檢", style="Accent.TButton", command=self.training_preflight).grid(row=1, column=4, sticky="e", padx=(8, 5), pady=(8, 0))
        ttk.Button(training, text="開始 QLoRA", style="Green.TButton", command=self.start_training).grid(row=1, column=5, sticky="e", pady=(8, 0))
        ttk.Label(training, textvariable=self.training_status_var, style="PanelMuted.TLabel", wraplength=1050).grid(
            row=2, column=0, columnspan=6, sticky="ew", pady=(9, 0)
        )

    def _build_integrations_tab(self) -> None:
        tab = self.integrations_tab
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(0, weight=0)
        tab.grid_rowconfigure(2, weight=1)
        status_frame = ttk.Frame(tab, style="Panel2.TFrame", padding=9)
        status_frame.grid(row=0, column=0, sticky="nsew", padx=10, pady=(10, 5))
        status_frame.grid_columnconfigure(0, weight=1)
        status_frame.grid_rowconfigure(0, weight=1)
        self.integration_tree = ttk.Treeview(
            status_frame, columns=("name", "kind", "state", "detail"), show="tree headings",
            selectmode="browse", height=6,
        )
        self.integration_tree.bind("<Double-1>", self._on_integration_double_click)
        self.integration_tree.heading("#0", text="")
        self.integration_tree.column("#0", width=34, minwidth=34, stretch=False)
        for key, title, width in (
            ("name", "服務名稱", 190), ("kind", "類型", 90),
            ("state", "狀態", 120), ("detail", "詳細資訊", 650),
        ):
            self.integration_tree.heading(key, text=title)
            self.integration_tree.column(key, width=width, stretch=key == "detail")
        self.integration_tree.grid(row=0, column=0, columnspan=4, sticky="nsew")
        self.integration_tree.tag_configure("online", foreground=GREEN)
        self.integration_tree.tag_configure("setup", foreground=WARN)
        ttk.Button(status_frame, text="重新檢查", command=lambda: self.refresh_providers(True)).grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Button(status_frame, text="安裝 / 更新 CLI (Codex · Gemini)", command=self.install_clis).grid(row=1, column=1, padx=5, pady=(8, 0))
        ttk.Button(
            status_frame,
            text="管理 CLI 帳號（Codex / Gemini）",
            image=getattr(self, "_cli_mascot_images", {}).get("pair", ""),
            compound=tk.LEFT if "pair" in getattr(self, "_cli_mascot_images", {}) else tk.NONE,
            style="Green.TButton",
            command=self.google_unified_login,
        ).grid(row=1, column=2, columnspan=2, sticky="e", padx=5, pady=(8, 0))

        ops = ttk.LabelFrame(tab, text="工具整合與發布", style="TLabelframe", padding=10)
        ops.grid(row=1, column=0, sticky="ew", padx=10, pady=5)
        ops.grid_columnconfigure(0, weight=1)
        self.resource_policy_var = tk.StringVar(value="資源管理 · 正在檢查")
        ttk.Label(ops, textvariable=self.resource_policy_var, style="PanelMuted.TLabel").grid(row=0, column=0, columnspan=5, sticky="w", pady=(0, 8))
        ttk.Button(ops, text="同步 Kimi / DeepSeek", style="Accent.TButton", command=self.sync_official_models).grid(row=1, column=0, sticky="w")
        ttk.Button(ops, text="Google Play", command=self.publish_google_play).grid(row=1, column=1, padx=5)
        ttk.Button(ops, text="Google Sites", command=self.open_google_sites).grid(row=1, column=2, padx=5)
        ttk.Button(ops, text="立即維護", command=self.run_maintenance_now).grid(row=1, column=3, padx=5)
        ttk.Button(ops, text="重新檢查", command=lambda: self.refresh_providers(True)).grid(row=1, column=4, sticky="e")

        config = ttk.Frame(tab, style="Panel2.TFrame", padding=12)
        config.grid(row=2, column=0, sticky="nsew", padx=10, pady=(5, 10))
        config.grid_columnconfigure(1, weight=1)
        config.grid_columnconfigure(3, weight=1)
        ttk.Label(config, text="開源推論節點與繪圖服務設定", style="Metric.TLabel").grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 9))
        provider_config = self.app.settings.get("provider_config", {})
        compatible = provider_config.get("compatible", {})
        comfyui = provider_config.get("comfyui", {})
        self.compatible_url = tk.StringVar(value=compatible.get("base_url", "http://127.0.0.1:8000/v1"))
        self.compatible_model = tk.StringVar(value=compatible.get("model", ""))
        self.compatible_env = tk.StringVar(value=compatible.get("api_key_env", "AI_HUB_API_KEY"))
        self.comfy_url = tk.StringVar(value=comfyui.get("base_url", "http://127.0.0.1:8188"))
        self.comfy_checkpoint = tk.StringVar(value=comfyui.get("checkpoint", ""))
        fields = (
            ("相容服務端點 URL", self.compatible_url, 1, 0),
            ("相容模型名稱", self.compatible_model, 1, 2),
            ("相容金鑰環境變數", self.compatible_env, 2, 0),
            ("ComfyUI 繪圖 URL", self.comfy_url, 3, 0),
            ("繪圖模型檔", self.comfy_checkpoint, 3, 2),
        )
        for label, variable, row, column in fields:
            ttk.Label(config, text=label, style="Muted.TLabel").grid(row=row, column=column, sticky="w", padx=(0, 7), pady=5)
            ttk.Entry(config, textvariable=variable).grid(row=row, column=column + 1, sticky="ew", padx=(0, 14), pady=5)
        ttk.Label(
            config,
            text="Codex 與 Gemini 使用官方 CLI；其他模型可透過相容端點或本機推論服務連線。",
            style="Muted.TLabel",
        ).grid(row=4, column=0, columnspan=3, sticky="w", pady=(12, 0))
        ttk.Button(config, text="儲存並重新載入", style="Green.TButton", command=self.save_integrations).grid(row=4, column=3, sticky="e", pady=(12, 0))

    def _build_automation_tab(self) -> None:
        tab = self.automation_tab
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(0, weight=1)
        columns = ("name", "window", "interval", "duration", "mode", "enabled", "last")
        self.schedule_tree = ttk.Treeview(tab, columns=columns, show="tree headings", selectmode="browse")
        self.schedule_tree.heading("#0", text="")
        self.schedule_tree.column("#0", width=34, minwidth=34, stretch=False)
        for key, title, width in (
            ("name", "排程名稱", 220), ("window", "執行時段", 130), ("interval", "間隔", 90),
            ("duration", "時長上限", 90), ("mode", "模式", 100), ("enabled", "狀態", 90),
            ("last", "上次執行", 150),
        ):
            self.schedule_tree.heading(key, text=title)
            self.schedule_tree.column(key, width=width, stretch=key == "name")
        self.schedule_tree.grid(row=0, column=0, sticky="nsew", padx=10, pady=(10, 5))

        form = ttk.Frame(tab, style="Panel2.TFrame", padding=11)
        form.grid(row=1, column=0, sticky="ew", padx=10, pady=(5, 10))
        form.grid_columnconfigure(1, weight=1)
        form.grid_columnconfigure(5, weight=1)
        self.schedule_name = tk.StringVar(value="每日小範圍改善")
        self.schedule_window_start = tk.StringVar(value="00:00")
        self.schedule_window_end = tk.StringVar(value="23:59")
        self.schedule_interval = tk.StringVar(value="1440")
        self.schedule_duration = tk.StringVar(value="60")
        self.schedule_mode = tk.StringVar(value="improve")
        self.schedule_mode_display = tk.StringVar(value="改善工作")
        ttk.Label(form, text="名稱", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Entry(form, textvariable=self.schedule_name).grid(row=0, column=1, columnspan=3, sticky="ew", padx=(7, 14))
        ttk.Label(form, text="模式", style="Muted.TLabel").grid(row=0, column=4, sticky="w")
        mode_combo = ttk.Combobox(form, textvariable=self.schedule_mode_display, values=("改善工作", "繪圖"), state="readonly", width=12)
        mode_combo.grid(row=0, column=5, sticky="ew", padx=(7, 0))
        mode_combo.bind("<<ComboboxSelected>>", self._select_schedule_mode)
        ttk.Label(form, text="開始時間", style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=7)
        ttk.Entry(form, textvariable=self.schedule_window_start, width=9).grid(row=1, column=1, sticky="w", padx=(7, 14))
        ttk.Label(form, text="結束時間", style="Muted.TLabel").grid(row=1, column=2, sticky="w")
        ttk.Entry(form, textvariable=self.schedule_window_end, width=9).grid(row=1, column=3, sticky="w", padx=(7, 14))
        ttk.Label(form, text="間隔（分鐘）", style="Muted.TLabel").grid(row=1, column=4, sticky="w")
        ttk.Entry(form, textvariable=self.schedule_interval, width=8).grid(row=1, column=5, sticky="w", padx=(7, 0))
        ttk.Label(form, text="執行時長（分鐘）", style="Muted.TLabel").grid(row=2, column=0, sticky="w")
        ttk.Entry(form, textvariable=self.schedule_duration, width=9).grid(row=2, column=1, sticky="w", padx=(7, 14))
        ttk.Label(form, text="工作指令", style="Muted.TLabel").grid(row=3, column=0, sticky="nw", pady=(8, 0))
        self.schedule_prompt = tk.Text(
            form, height=4, bg=INPUT_BG, fg=TEXT, insertbackground=CYAN,
            relief=tk.FLAT, borderwidth=1, highlightthickness=1, highlightbackground=EDGE,
            highlightcolor=CYAN, font=("Cascadia Mono", 9), padx=8, pady=6, wrap=tk.WORD,
        )
        self.schedule_prompt.insert("1.0", "檢查目前專案，找出一項高價值且小範圍的改善，保留原始意圖，修改後執行測試。")
        self.schedule_prompt.grid(row=3, column=1, columnspan=5, sticky="ew", padx=(7, 0), pady=(8, 0))
        controls = ttk.Frame(form, style="Panel2.TFrame")
        controls.grid(row=4, column=0, columnspan=6, sticky="ew", pady=(9, 0))
        ttk.Label(controls, text="全天候工作需讓 AI Hub 保持開啟；每次工作的時長都有上限。", style="Muted.TLabel").pack(side=tk.LEFT)
        ttk.Button(controls, text="刪除排程", style="Danger.TButton", command=self.delete_schedule).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(controls, text="建立排程", style="Green.TButton", command=self.create_schedule).pack(side=tk.RIGHT)

    def _build_draw_tab(self) -> None:
        tab = self.draw_tab
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)
        status = ttk.Frame(tab, style="Panel2.TFrame", padding=10)
        status.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 5))
        status.grid_columnconfigure(0, weight=1)
        self.comfy_status_var = tk.StringVar(value="ComfyUI · 尚未檢查")
        ttk.Label(status, textvariable=self.comfy_status_var, style="Metric.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Button(status, text="檢查服務", command=self.refresh_comfy).grid(row=0, column=1)

        form = ttk.Frame(tab, style="Panel2.TFrame", padding=12)
        form.grid(row=1, column=0, sticky="nsew", padx=10, pady=(5, 10))
        form.grid_columnconfigure(1, weight=1)
        form.grid_rowconfigure(1, weight=1)
        ttk.Label(form, text="繪圖描述", style="Muted.TLabel").grid(row=0, column=0, sticky="nw", padx=(0, 9))
        self.image_prompt = self._mono_text(form, height=10)
        self.image_prompt.grid(row=0, column=1, columnspan=5, sticky="nsew")
        ttk.Label(form, text="排除內容", style="Muted.TLabel").grid(row=1, column=0, sticky="nw", padx=(0, 9), pady=(9, 0))
        self.image_negative = self._mono_text(form, height=5)
        self.image_negative.insert("1.0", "低品質、模糊、變形、浮水印")
        self.image_negative.grid(row=1, column=1, columnspan=5, sticky="nsew", pady=(9, 0))
        self.image_width = tk.StringVar(value="768")
        self.image_height = tk.StringVar(value="768")
        self.image_steps = tk.StringVar(value="24")
        self.image_seed = tk.StringVar(value="")
        self.image_checkpoint = tk.StringVar(value=self.comfy_checkpoint.get())
        inputs = (
            ("寬度", self.image_width, 0), ("高度", self.image_height, 1),
            ("步數", self.image_steps, 2), ("隨機種子", self.image_seed, 3),
        )
        for label, variable, column in inputs:
            box = ttk.Frame(form, style="Panel2.TFrame")
            box.grid(row=2, column=column + 1, sticky="ew", padx=(0, 7), pady=10)
            ttk.Label(box, text=label, style="Muted.TLabel").pack(anchor="w")
            ttk.Entry(box, textvariable=variable, width=12).pack(fill=tk.X)
        checkpoint_box = ttk.Frame(form, style="Panel2.TFrame")
        checkpoint_box.grid(row=3, column=1, columnspan=4, sticky="ew", padx=(0, 7))
        ttk.Label(checkpoint_box, text="模型檔", style="Muted.TLabel").pack(anchor="w")
        self.checkpoint_combo = ttk.Combobox(checkpoint_box, textvariable=self.image_checkpoint)
        self.checkpoint_combo.pack(fill=tk.X)
        ttk.Button(form, text="開始繪圖", style="Green.TButton", command=self.generate_image).grid(row=3, column=5, sticky="nsew")
        ttk.Label(
            form,
            text="選擇「自動化」模式並指定時段，可持續進行繪圖工作。",
            style="Muted.TLabel",
        ).grid(row=4, column=1, columnspan=5, sticky="w", pady=(12, 0))

    def _build_plugins_tab(self) -> None:
        tab = self.plugins_tab
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)

        # Header Bar
        header = ttk.Frame(tab, style="Panel2.TFrame", padding=(12, 10))
        header.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 6))
        header.grid_columnconfigure(1, weight=1)

        self.plugins_status_var = tk.StringVar(value="外掛擴充庫 · 正在掃描...")
        ttk.Label(header, textvariable=self.plugins_status_var, style="Metric.TLabel").grid(row=0, column=0, sticky="w")

        btn_box = ttk.Frame(header, style="Panel2.TFrame")
        btn_box.grid(row=0, column=1, sticky="e")
        ttk.Button(btn_box, text="📂 開啟外掛目錄", command=self.open_plugins_folder).pack(side=tk.LEFT, padx=3)
        ttk.Button(btn_box, text="📥 安裝外掛檔案 (.zip / .py)", style="Accent.TButton", command=self.install_plugin_file).pack(side=tk.LEFT, padx=3)
        ttk.Button(btn_box, text="🔄 重新整理", command=self.refresh_plugins).pack(side=tk.LEFT, padx=3)

        # Main List View
        tree_card = ttk.Frame(tab, style="Panel2.TFrame", padding=10)
        tree_card.grid(row=1, column=0, sticky="nsew", padx=10, pady=4)
        tree_card.grid_columnconfigure(0, weight=1)
        tree_card.grid_rowconfigure(0, weight=1)

        self.plugin_tree = ttk.Treeview(
            tree_card,
            columns=("name", "id", "version", "author", "state", "tools", "description"),
            show="tree headings",
            selectmode="browse",
        )
        self.plugin_tree.heading("#0", text="圖示")
        self.plugin_tree.column("#0", width=42, minwidth=42, stretch=False)
        for col, title, width in (
            ("name", "外掛名稱", 200),
            ("id", "識別碼", 130),
            ("version", "版本", 70),
            ("author", "作者", 130),
            ("state", "運作狀態", 100),
            ("tools", "擴充工具", 90),
            ("description", "功能說明", 520),
        ):
            self.plugin_tree.heading(col, text=title)
            self.plugin_tree.column(col, width=width, stretch=(col == "description"))

        self.plugin_tree.grid(row=0, column=0, sticky="nsew")
        tree_scroll = ttk.Scrollbar(tree_card, orient=tk.VERTICAL, command=self.plugin_tree.yview)
        self.plugin_tree.configure(yscrollcommand=tree_scroll.set)
        tree_scroll.grid(row=0, column=1, sticky="ns")

        self.plugin_tree.tag_configure("enabled", foreground=GREEN)
        self.plugin_tree.tag_configure("disabled", foreground=MUTED)
        self.plugin_tree.bind("<Double-1>", lambda _e: self.toggle_selected_plugin())

        # Action Footer Bar
        actions = ttk.Frame(tab, style="Panel2.TFrame", padding=(12, 9))
        actions.grid(row=2, column=0, sticky="ew", padx=10, pady=(6, 10))
        actions.grid_columnconfigure(3, weight=1)

        ttk.Button(actions, text="⚡ 一鍵切換 啟用/停用 (雙擊)", style="Green.TButton", command=self.toggle_selected_plugin).grid(row=0, column=0, padx=(0, 6))
        ttk.Button(actions, text="🧪 測試執行外掛工具", command=self.test_selected_plugin_tool).grid(row=0, column=1, padx=6)
        ttk.Button(actions, text="🗑️ 解除安裝外掛", command=self.uninstall_selected_plugin).grid(row=0, column=2, padx=6)
        ttk.Label(
            actions,
            text="外掛存放在 plugins/ 目錄，可放入 Python 腳本或資料夾直接擴充 AI 功能與自訂工具。",
            style="Muted.TLabel",
        ).grid(row=0, column=3, sticky="e")

    def refresh_plugins(self) -> None:
        if not hasattr(self, "plugin_tree"):
            return
        plugins = self.app.plugins.list_plugins()
        self.plugin_tree.delete(*self.plugin_tree.get_children())
        enabled_count = 0
        for p in plugins:
            pid = p.get("id", "")
            name = p.get("name", "")
            icon = p.get("icon", "🔌")
            version = p.get("version", "1.0.0")
            author = p.get("author", "")
            enabled = p.get("enabled", True)
            desc = p.get("description", "")
            tools = p.get("tools", [])
            tools_str = f"{len(tools)} 個工具" if tools else "無"
            state_str = "🟢 已啟用" if enabled else "⚪ 已停用"
            tag = "enabled" if enabled else "disabled"
            if enabled:
                enabled_count += 1
            self.plugin_tree.insert(
                "",
                tk.END,
                iid=pid,
                text=f" {icon} ",
                values=(name, pid, f"v{version}", author, state_str, tools_str, desc),
                tags=(tag,),
            )
        self.plugins_status_var.set(
            f"已安裝 {len(plugins)} 個外掛程式 · {enabled_count} 個運作中 · 支援工具與自訂擴充"
        )

    def toggle_selected_plugin(self) -> None:
        sel = self.plugin_tree.selection()
        if not sel:
            messagebox.showinfo("提示", "請先在列表中選取要切換的外掛程式。")
            return
        pid = sel[0]
        new_state = self.app.plugins.toggle_plugin(pid)
        state_txt = "啟用" if new_state else "停用"
        self.status_var.set(f"外掛 [{pid}] 已{state_txt}")
        self.refresh_plugins()

    def open_plugins_folder(self) -> None:
        self.app.plugins.open_plugins_folder()
        self.status_var.set("已開啟外掛目錄")

    def install_plugin_file(self) -> None:
        from tkinter import filedialog
        file_path = filedialog.askopenfilename(
            title="選取外掛檔案 (.zip 或 .py)",
            filetypes=[("外掛封裝檔", "*.zip;*.py"), ("ZIP 壓縮檔", "*.zip"), ("Python 腳本", "*.py"), ("所有檔案", "*.*")]
        )
        if not file_path:
            return
        res = self.app.plugins.install_plugin(file_path)
        if res.get("status") == "ok":
            messagebox.showinfo("安裝成功", res.get("message", "外掛已成功安裝！"))
            self.refresh_plugins()
        else:
            messagebox.showerror("安裝失敗", res.get("error", "未知錯誤"))

    def uninstall_selected_plugin(self) -> None:
        sel = self.plugin_tree.selection()
        if not sel:
            messagebox.showinfo("提示", "請先選取要解除安裝的外掛程式。")
            return
        pid = sel[0]
        if not messagebox.askyesno("確認移除", f"確定要解除安裝並刪除外掛 [{pid}] 嗎？"):
            return
        res = self.app.plugins.uninstall_plugin(pid)
        if res.get("status") == "ok":
            self.status_var.set(res.get("message", "外掛已移除"))
            self.refresh_plugins()
        else:
            messagebox.showerror("移除失敗", res.get("error", "未知錯誤"))

    def test_selected_plugin_tool(self) -> None:
        sel = self.plugin_tree.selection()
        if not sel:
            messagebox.showinfo("提示", "請先選取一個外掛。")
            return
        pid = sel[0]
        plugin = self.app.plugins.get_plugin(pid)
        if not plugin or not plugin.tools:
            messagebox.showinfo("提示", f"外掛 [{pid}] 未定義可直接呼叫的獨立工具。")
            return
        tool = plugin.tools[0]
        tool_name = tool.get("name")
        self.status_var.set(f"正在測試外掛工具 {tool_name}...")
        sample_args = {}
        if tool_name == "web_search":
            sample_args = {"query": "AI 最新發展", "max_results": 2}
        elif tool_name == "run_python":
            sample_args = {"code": "import sys; print('Hello from Plugin Python Sandbox!', sys.version)"}
        elif tool_name == "count_words":
            sample_args = {"file_path": "desktop.py"}
        elif tool_name == "notify":
            sample_args = {"title": "AI Hub 外掛測試", "message": "外掛測試通知發送成功！"}

        res = self.app.plugins.execute_tool(tool_name, sample_args)
        result_str = json.dumps(res, ensure_ascii=False, indent=2)
        messagebox.showinfo(f"工具 [{tool_name}] 測試結果", result_str[:800])
        self.status_var.set(f"工具 {tool_name} 執行完畢")

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-n>", lambda _event: self.new_conversation())
        self.root.bind("<Control-k>", self._focus_search)
        self.root.bind("<F5>", lambda _event: self.force_refresh())
        self.root.bind("<F1>", lambda _event: self.show_quick_start())
        self.root.bind("<Alt-Key-1>", lambda _event: self.quick_switch_model("codex"))
        self.root.bind("<Alt-Key-2>", lambda _event: self.quick_switch_model("gemini"))
        self.root.bind("<Alt-Key-3>", lambda _event: self.quick_switch_model("dual"))

    def _focus_search(self, _event: tk.Event | None = None) -> str:
        self.tabs.select(self.database_tab)
        self.search_entry.focus_set()
        self.search_entry.selection_range(0, tk.END)
        return "break"

    def _load_initial_state(self) -> None:
        self._reload_projects()
        self.refresh_providers(True)
        self.refresh_models()
        self.reload_schedules()
        self.refresh_comfy()
        self.refresh_plugins()

    def _set_status(self, message: str, color: str | None = None) -> None:
        self.status_var.set(message)

    def _async(
        self,
        work: Callable[[], Any],
        success: Callable[[Any], None] | None = None,
        failure: Callable[[Exception], None] | None = None,
    ) -> None:
        def runner() -> None:
            try:
                result = work()
            except Exception as error:
                callback = failure or self._show_error
                self._after(lambda error=error, callback=callback: callback(error))
            else:
                if success:
                    self._after(lambda result=result: success(result))

        threading.Thread(target=runner, daemon=True, name="ai-hub-ui-worker").start()

    def _after(self, callback: Callable[[], None]) -> None:
        if self.closing:
            return
        try:
            self.root.after(0, callback)
        except tk.TclError:
            pass

    def _show_error(self, error: Exception) -> None:
        self._set_status(f"發生錯誤 · {error}")
        messagebox.showerror("AI Hub", str(error), parent=self.root)

    def _guarded(
        self,
        builder: Callable[[str | None], Any],
        success: Callable[[Any], None],
        approval_id: str | None = None,
    ) -> None:
        def work() -> Any:
            return builder(approval_id)

        def failure(error: Exception) -> None:
            if isinstance(error, ApprovalRequired):
                approval = error.approval
                approved = messagebox.askyesno(
                    "一次性權限核准",
                    f"{approval.get('summary', str(error))}\n\n"
                    "只核准這一次且會寫入本機稽核紀錄。",
                    icon="warning",
                    parent=self.root,
                )
                self.app.database.resolve_approval(approval["id"], approved)
                if approved:
                    self._guarded(builder, success, approval["id"])
                else:
                    self._set_status("已取消 · 未執行該操作")
                return
            self._show_error(error)

        self._async(work, success, failure)

    def _reload_projects(self) -> None:
        projects = self.app.database.list_projects()
        self.project_labels.clear()
        values: list[str] = []
        for project in projects:
            label = f"{project['name']}  //  {project['path']}"
            self.project_labels[label] = project["id"]
            values.append(label)
        self.project_combo["values"] = values
        desired = self.current_project_id or self.app.default_project["id"]
        label = next((key for key, value in self.project_labels.items() if value == desired), values[0] if values else "")
        if label:
            self.project_combo.set(label)
            self._set_project(self.project_labels[label])

    def _select_project(self, _event: tk.Event | None = None) -> None:
        project_id = self.project_labels.get(self.project_combo.get())
        if project_id:
            changed = project_id != self.current_project_id
            self._set_project(project_id)
            if changed:
                project = self.app.get_project(project_id)
                self.play_3d_animation(
                    "open_file",
                    f"切換專案：{project['name']}",
                    project["path"],
                    duration_ms=1100,
                    providers=self._selected_provider_ids(),
                )

    def _set_project(self, project_id: str) -> None:
        if self.current_project_id != project_id:
            self.selected_files.clear()
            self._update_context_label()
        self.current_project_id = project_id
        project = self.app.get_project(project_id)
        self.current_directory = project["path"]
        self.file_path_var.set(project["path"])
        self._reload_conversations()
        self.load_files(project["path"])
        self._set_status(f"已開啟專案 · {project['name']} · {project['path']}")

    def add_project(self) -> None:
        selected = filedialog.askdirectory(title="選擇 AI Hub 專案資料夾", mustexist=True, parent=self.root)
        if not selected:
            return
        try:
            project = self.app.add_project(selected)
        except Exception as error:
            self._show_error(error)
            return
        self.current_project_id = project["id"]
        self._reload_projects()
        self.play_3d_animation(
            "open_file",
            f"開啟專案：{project['name']}",
            project["path"],
            duration_ms=1150,
            providers=self._selected_provider_ids(),
        )

    def _reload_conversations(self) -> None:
        if not self.current_project_id:
            return
        conversations = [
            item for item in self.app.database.list_conversations()
            if item.get("project_id") == self.current_project_id
        ]
        current = self.current_conversation_id
        self.conversation_tree.delete(*self.conversation_tree.get_children())
        for conversation in conversations:
            self.conversation_tree.insert(
                "", tk.END, iid=conversation["id"],
                text=f"  {conversation['title']}", values=(conversation.get("updated_at"),),
            )
        if current and self.conversation_tree.exists(current):
            self.conversation_tree.selection_set(current)
        elif conversations:
            self._set_current_conversation(conversations[0]["id"])
        else:
            self.new_conversation()

    def _select_conversation(self, _event: tk.Event | None = None) -> None:
        selected = self.conversation_tree.selection()
        if selected:
            self._set_current_conversation(selected[0])

    def _set_current_conversation(self, conversation_id: str) -> None:
        conversation = self.app.database.get_conversation(conversation_id)
        if not conversation:
            return
        if conversation.get("project_id") and conversation.get("project_id") != self.current_project_id:
            self.current_project_id = conversation["project_id"]
            self._reload_projects()
            return
        self.current_conversation_id = conversation_id
        if self.conversation_tree.exists(conversation_id):
            if self.conversation_tree.selection() != (conversation_id,):
                self.conversation_tree.selection_set(conversation_id)
            self.conversation_tree.see(conversation_id)
        self.message_signature = None
        self.refresh_messages()
        self._set_status(f"已開啟對話 · {conversation['title']}")

    def delete_current_conversation(self) -> None:
        conversation_id = self.current_conversation_id
        conversation = self.app.database.get_conversation(conversation_id or "")
        if not conversation:
            messagebox.showinfo("AI Hub", "請先選取要刪除的對話。", parent=self.root)
            return

        active_tasks = self.app.database.list_tasks(
            conversation_id=conversation_id, active_only=True, limit=20
        )
        task_note = (
            "\n\n已啟動的工作會繼續執行，工作紀錄會保留；完成結果不會再寫回這個對話。"
            if active_tasks
            else ""
        )
        if not messagebox.askyesno(
            "永久刪除對話",
            f"確定永久刪除「{conversation['title']}」及其所有訊息嗎？\n"
            f"此動作無法復原。{task_note}",
            icon="warning",
            parent=self.root,
        ):
            return

        try:
            if not self.app.delete_conversation(conversation_id):
                messagebox.showwarning("AI Hub", "這個對話已不存在。", parent=self.root)
                return
        except Exception as error:
            self._show_error(error)
            return

        self.current_conversation_id = None
        self.message_signature = None
        self.task_signature = None
        self._reload_conversations()
        if self.current_conversation_id:
            self._set_current_conversation(self.current_conversation_id)
        self._set_status(f"已刪除對話 · {conversation['title']}")

    def new_conversation(self) -> None:
        if not self.current_project_id:
            self._set_status("請先選擇或新增專案，再建立對話。")
            self.project_combo.focus_set()
            return
        try:
            conversation = self.app.create_conversation(self.current_project_id)
        except Exception as error:
            self._show_error(error)
            return
        self.current_conversation_id = conversation["id"]
        self._reload_conversations()
        self.prompt_text.focus_set()

    def refresh_providers(self, force: bool = False) -> None:
        if self._provider_refresh_running:
            return
        self._provider_refresh_running = True

        def done(items: list[dict[str, Any]]) -> None:
            self._provider_refresh_running = False
            items = [item for item in items if str(item.get("id") or "").lower() in {"codex", "gemini"}]
            self.provider_status = {item["id"]: item for item in items}
            existing = {key: variable.get() for key, variable in self.provider_vars.items()}
            first_population = not self.provider_vars
            for child in self.provider_frame.winfo_children():
                child.destroy()
            self.provider_vars = {}
            first_available: str | None = None
            for row, item in enumerate(items):
                if item.get("available") and first_available is None:
                    first_available = item["id"]
                selected = existing.get(item["id"], False)
                if first_population and item["id"] == "codex" and item.get("available"):
                    selected = True
                variable = tk.BooleanVar(value=selected and bool(item.get("available")))
                self.provider_vars[item["id"]] = variable
                marker = "●" if item.get("available") else "○"
                mascot = getattr(self, "_cli_mascot_images", {}).get(str(item.get("id") or "").lower(), "")
                checkbox = ttk.Checkbutton(
                    self.provider_frame,
                    text=f"{marker} {item['label']}",
                    image=mascot,
                    compound=tk.LEFT if mascot else tk.NONE,
                    variable=variable,
                    state=tk.NORMAL if item.get("available") else tk.DISABLED,
                    command=lambda pid=item["id"], lbl=item["label"]: self._on_provider_checkbox_toggled(pid, lbl),
                )
                checkbox.grid(row=row, column=0, sticky="w", pady=1)
            if first_population and not any(variable.get() for variable in self.provider_vars.values()) and first_available:
                self.provider_vars[first_available].set(True)
            self._populate_integrations(items)
            online = sum(1 for item in items if item.get("available"))
            self._set_status(f"整合服務 · {online}/{len(items)} 項可用")

        def failed(error: Exception) -> None:
            self._provider_refresh_running = False
            self._show_error(error)

        self._async(lambda: self.app.providers.status(force=force), done, failed)

    def _on_provider_checkbox_toggled(self, provider_id: str, label: str) -> None:
        checked = [pid for pid, var in self.provider_vars.items() if var.get()]
        active_labels = " + ".join(
            self.provider_status.get(pid, {}).get("label", pid) for pid in checked
        ) or label
        self.play_3d_animation(
            "switch_model",
            f"切換模型：{active_labels}",
            "已更新側邊欄選取的 CLI 代理",
            providers=checked or [provider_id],
        )
        self._set_status(f"模型切換 · 已更新選取項目：{active_labels}")

    def _selected_provider_ids(self) -> list[str]:
        return [
            provider_id for provider_id, variable in self.provider_vars.items()
            if variable.get() and self.provider_status.get(provider_id, {}).get("available")
        ]

    def send_prompt(self) -> None:
        prompt = self.prompt_text.get("1.0", tk.END).strip()
        if not prompt:
            self._set_status("請先輸入工作內容，再按開始。")
            self.prompt_text.focus_set()
            return
        providers = self._selected_provider_ids()
        if not providers:
            if messagebox.askyesno(
                "尚未選擇可用 AI",
                    "目前沒有可用的 AI。要開啟 CLI 帳號管理並分別檢查 Codex 與 Gemini CLI 嗎？",
                parent=self.root,
            ):
                self.google_unified_login()
            else:
                self.tabs.select(self.integrations_tab)
            return
        if not self.current_project_id or not self.current_conversation_id:
            self._set_status("請先選擇專案與對話，再開始工作。")
            self.project_combo.focus_set()
            return
        payload = {
            "prompt": prompt,
            "project_id": self.current_project_id,
            "conversation_id": self.current_conversation_id,
            "provider_ids": providers,
            "permission_mode": self.permission_var.get(),
            "selected_files": sorted(self.selected_files),
            "web_access": self.web_var.get(),
            "collaboration": self.collaboration_var.get() and len(providers) > 1,
            "peer_review": self.review_var.get(),
        }
        self._set_status(f"任務預檢 · 正使用 {len(providers)} 個已選 AI 分析")
        if hasattr(self, "mascot_stage"):
            self.mascot_stage.set_activity(True, providers)

        def builder(approval_id: str | None) -> dict[str, Any]:
            return self.app.run_prompt({**payload, "approval_id": approval_id})

        def done(result: dict[str, Any]) -> None:
            if self.prompt_text.get("1.0", tk.END).strip() == prompt:
                self.prompt_text.delete("1.0", tk.END)
            self._show_feasibility(result.get("feasibility") or {})
            self.message_signature = None
            self.task_signature = None
            self.refresh_messages()
            self.refresh_tasks()
            task_ids = ", ".join(task["id"][-8:] for task in result.get("tasks", []))
            self._set_status(f"工作執行中 · {task_ids}")

        self._guarded(builder, done)

    def _show_feasibility(self, feasibility: dict[str, Any]) -> None:
        if not feasibility:
            return
        score = feasibility.get("score", "--")
        confidence = feasibility.get("confidence", "--")
        eta = compact_seconds(feasibility.get("estimated_seconds"))
        self.feasibility_score.set(f"成功性前檢 · {score}% · {feasibility.get('label', '')}")
        weakest = sorted(feasibility.get("factors") or [], key=lambda item: item.get("score", 100))[:2]
        weak_text = " · ".join(f"{item.get('label')} {item.get('score')}" for item in weakest)
        calibration = feasibility.get("calibration") or {}
        quality_labels = {
            "measured-better": "已由本機驗證資料證明優於固定基準",
            "measured-not-better": "已有量測，但尚未優於固定基準",
            "not-yet-measured": "蒐集驗證樣本中",
        }
        brier = calibration.get("validation_brier")
        brier_text = f" · Brier {brier}" if brier is not None else ""
        self.feasibility_detail.set(
            f"可信度 {confidence}% · 預估時間 {eta} · {weak_text} · "
            f"{quality_labels.get(calibration.get('quality'), calibration.get('state', '--'))}{brier_text}"
        )

    def refresh_messages(self) -> None:
        if not self.current_conversation_id:
            return
        messages = self.app.database.list_messages(self.current_conversation_id)
        active_list = self.app.database.list_tasks(active_only=True, limit=5)
        has_active = any(not t.get("conversation_id") or t.get("conversation_id") == self.current_conversation_id for t in active_list)
        signature = (
            len(messages),
            messages[-1]["id"] if messages else None,
            len(messages[-1].get("content", "")) if messages else 0,
            has_active,
        )
        if signature == self.message_signature:
            return
        self.message_signature = signature
        self._chat_bubble_labels: list[tk.Label] = []
        self.chat_text.configure(state=tk.NORMAL)
        self.chat_text.delete("1.0", tk.END)

        cur_w = self.chat_text.winfo_width()
        wrap_w = max(260, int(cur_w * 0.62)) if cur_w > 100 else 460
        self._last_wrap_w = wrap_w

        if not messages:
            pill = tk.Frame(self.chat_text, bg=LINE_SYSTEM_BG, padx=14, pady=5)
            pair_mascot = getattr(self, "_cli_mascot_images", {}).get("pair")
            if pair_mascot is not None:
                tk.Label(pill, image=pair_mascot, bg=LINE_SYSTEM_BG).pack(side=tk.LEFT, padx=(0, 6))
            tk.Label(
                pill,
                text="對話已建立，等待工作指令。",
                bg=LINE_SYSTEM_BG,
                fg=LINE_SYSTEM_FG,
                font=("Microsoft JhengHei UI", 9),
            ).pack(side=tk.LEFT)
            self.chat_text.insert(tk.END, "\n", "line_center")
            self.chat_text.insert(tk.END, " ", "line_center")
            self.chat_text.window_create(tk.END, window=pill)
            self.chat_text.insert(tk.END, "\n\n", "line_center")
        else:
            self.chat_text.insert(tk.END, "\n")
            for message in messages:
                role = message.get("role", "system")
                content = str(message.get("content", "")).strip()
                created_at = message.get("created_at")
                time_str = local_time(created_at, True)

                if role == "user":
                    row = tk.Frame(self.chat_text, bg=LINE_BG)
                    meta_box = tk.Frame(row, bg=LINE_BG)
                    meta_box.pack(side=tk.LEFT, anchor="s", padx=(0, 6), pady=(0, 2))
                    read_lbl = tk.Label(meta_box, text="已讀", bg=LINE_BG, fg="#FFFFFF", font=("Segoe UI", 8))
                    read_lbl.pack(anchor="e")
                    time_lbl = tk.Label(meta_box, text=time_str, bg=LINE_BG, fg="#E2E8F0", font=("Segoe UI", 8))
                    time_lbl.pack(anchor="e")

                    bubble_wrap = tk.Frame(row, bg=LINE_USER_BORDER, padx=1, pady=1)
                    bubble_wrap.pack(side=tk.LEFT, anchor="s")
                    bubble = tk.Frame(bubble_wrap, bg=LINE_USER_BG, padx=13, pady=9)
                    bubble.pack()

                    lbl = tk.Label(
                        bubble,
                        text=content,
                        bg=LINE_USER_BG,
                        fg="#111827",
                        font=("Microsoft JhengHei UI", 10),
                        justify="left",
                        wraplength=wrap_w,
                        anchor="w",
                    )
                    lbl.pack(fill="both", expand=True)
                    self._chat_bubble_labels.append(lbl)

                    files = (message.get("metadata") or {}).get("selected_files") or []
                    if files:
                        f_box = tk.Frame(bubble, bg="#77CC3F", padx=6, pady=3)
                        f_box.pack(anchor="w", pady=(6, 0))
                        for f in files:
                            fname = os.path.basename(str(f))
                            tk.Label(f_box, text=f"📎 {fname}", bg="#77CC3F", fg="#064E3B", font=("Segoe UI", 8)).pack(anchor="w")

                    self._attach_copy_menu(lbl, content)
                    self._attach_copy_menu(bubble, content)
                    self._attach_copy_menu(bubble_wrap, content)

                    self.chat_text.insert(tk.END, " ", "line_right")
                    self.chat_text.window_create(tk.END, window=row)
                    self.chat_text.insert(tk.END, "\n\n", "line_right")

                    metadata = message.get("metadata") or {}
                    if metadata.get("feasibility"):
                        self._show_feasibility(metadata["feasibility"])

                elif role == "assistant":
                    provider = str(message.get("provider_id") or "助理")
                    pk = provider.lower()
                    if "codex" in pk:
                        label = "Codex"
                        mascot_key = "codex"
                    elif "gemini" in pk:
                        label = "Gemini"
                        mascot_key = "gemini"
                    elif "collab" in pk or "pair" in pk or "dual" in pk:
                        label = "雙 AI 協作"
                        mascot_key = "pair"
                    else:
                        label = provider
                        mascot_key = pk

                    row = tk.Frame(self.chat_text, bg=LINE_BG)

                    mascot_img = getattr(self, "_cli_mascot_images", {}).get(mascot_key)
                    avatar_box = tk.Frame(row, bg="#FFFFFF", width=34, height=34, padx=2, pady=2)
                    avatar_box.pack(side=tk.LEFT, anchor="n", padx=(4, 8), pady=(2, 0))
                    if mascot_img is not None:
                        tk.Label(avatar_box, image=mascot_img, bg="#FFFFFF").pack()
                    else:
                        tk.Label(avatar_box, text=label[:2], bg="#FFFFFF", fg="#1F2937", font=("Microsoft JhengHei UI", 9, "bold")).pack()

                    body_box = tk.Frame(row, bg=LINE_BG)
                    body_box.pack(side=tk.LEFT, anchor="n")

                    name_lbl = tk.Label(body_box, text=label, bg=LINE_BG, fg="#FFFFFF", font=("Microsoft JhengHei UI", 9, "bold"))
                    name_lbl.pack(anchor="w", pady=(0, 3))

                    bubble_row = tk.Frame(body_box, bg=LINE_BG)
                    bubble_row.pack(anchor="w")

                    bubble_wrap = tk.Frame(bubble_row, bg=LINE_ASSISTANT_BORDER, padx=1, pady=1)
                    bubble_wrap.pack(side=tk.LEFT, anchor="s")
                    bubble = tk.Frame(bubble_wrap, bg=LINE_ASSISTANT_BG, padx=13, pady=9)
                    bubble.pack()

                    lbl = tk.Label(
                        bubble,
                        text=content,
                        bg=LINE_ASSISTANT_BG,
                        fg="#1F2937",
                        font=("Microsoft JhengHei UI", 10),
                        justify="left",
                        wraplength=wrap_w,
                        anchor="w",
                    )
                    lbl.pack(fill="both", expand=True)
                    self._chat_bubble_labels.append(lbl)

                    meta_box = tk.Frame(bubble_row, bg=LINE_BG)
                    meta_box.pack(side=tk.LEFT, anchor="s", padx=(6, 0), pady=(0, 2))
                    time_lbl = tk.Label(meta_box, text=time_str, bg=LINE_BG, fg="#E2E8F0", font=("Segoe UI", 8))
                    time_lbl.pack(anchor="w")

                    self._attach_copy_menu(lbl, content)
                    self._attach_copy_menu(bubble, content)
                    self._attach_copy_menu(bubble_wrap, content)

                    self.chat_text.insert(tk.END, " ", "line_left")
                    self.chat_text.window_create(tk.END, window=row)
                    self.chat_text.insert(tk.END, "\n\n", "line_left")

                else:
                    pill = tk.Frame(self.chat_text, bg=LINE_SYSTEM_BG, padx=14, pady=5)
                    tk.Label(pill, text=f"ℹ️ {content}", bg=LINE_SYSTEM_BG, fg=LINE_SYSTEM_FG, font=("Microsoft JhengHei UI", 9)).pack()
                    self.chat_text.insert(tk.END, " ", "line_center")
                    self.chat_text.window_create(tk.END, window=pill)
                    self.chat_text.insert(tk.END, "\n\n", "line_center")

        # Dynamic LINE typing bubble if a task is currently executing
        active_tasks = self.app.database.list_tasks(active_only=True, limit=5)
        conv_active = [t for t in active_tasks if not t.get("conversation_id") or t.get("conversation_id") == self.current_conversation_id]
        if conv_active:
            active_task = conv_active[0]
            provider = str(active_task.get("provider_id") or "助理")
            pk = provider.lower()
            if "codex" in pk:
                label = "Codex"
                mascot_key = "codex"
            elif "gemini" in pk:
                label = "Gemini"
                mascot_key = "gemini"
            elif "collab" in pk or "pair" in pk or "dual" in pk:
                label = "雙 AI 協作"
                mascot_key = "pair"
            else:
                label = provider
                mascot_key = pk

            typing_row = tk.Frame(self.chat_text, bg=LINE_BG)
            mascot_img = getattr(self, "_cli_mascot_images", {}).get(mascot_key)
            av_box = tk.Frame(typing_row, bg="#FFFFFF", width=34, height=34, padx=2, pady=2)
            av_box.pack(side=tk.LEFT, anchor="n", padx=(4, 8), pady=(2, 0))
            if mascot_img is not None:
                tk.Label(av_box, image=mascot_img, bg="#FFFFFF").pack()
            else:
                tk.Label(av_box, text=label[:2], bg="#FFFFFF", fg="#1F2937", font=("Microsoft JhengHei UI", 9, "bold")).pack()

            t_body = tk.Frame(typing_row, bg=LINE_BG)
            t_body.pack(side=tk.LEFT, anchor="n")

            name_lbl = tk.Label(t_body, text=f"{label} · 正在思考與運算中...", bg=LINE_BG, fg="#FFFFFF", font=("Microsoft JhengHei UI", 9, "bold"))
            name_lbl.pack(anchor="w", pady=(0, 3))

            b_row = tk.Frame(t_body, bg=LINE_BG)
            b_row.pack(anchor="w")

            b_wrap = tk.Frame(b_row, bg=LINE_ASSISTANT_BORDER, padx=1, pady=1)
            b_wrap.pack(side=tk.LEFT, anchor="s")

            b_inner = tk.Frame(b_wrap, bg=LINE_ASSISTANT_BG, padx=14, pady=8)
            b_inner.pack()

            typing_anim = TypingIndicator(b_inner, bg=LINE_ASSISTANT_BG)
            typing_anim.pack()

            self.chat_text.insert(tk.END, " ", "line_left")
            self.chat_text.window_create(tk.END, window=typing_row)
            self.chat_text.insert(tk.END, "\n\n", "line_left")

        self.chat_text.configure(state=tk.DISABLED)
        self.chat_text.see(tk.END)

    def _task_remaining(self, task: dict[str, Any]) -> str:
        if task.get("status") not in {"queued", "running", "cancelling"}:
            if task.get("started_at") and task.get("completed_at"):
                try:
                    duration = datetime.fromisoformat(task["completed_at"]) - datetime.fromisoformat(task["started_at"])
                    return compact_seconds(duration.total_seconds())
                except ValueError:
                    pass
            return "--"
        try:
            predicted = datetime.fromisoformat(task.get("predicted_end_at") or "")
            if predicted.tzinfo is None:
                predicted = predicted.replace(tzinfo=timezone.utc)
            return compact_seconds((predicted - datetime.now(timezone.utc)).total_seconds())
        except ValueError:
            return compact_seconds(task.get("predicted_seconds"))

    def refresh_tasks(self) -> None:
        tasks = self.app.database.list_tasks(limit=160)
        dashboard_tasks = getattr(self, "_set_dashboard_tasks", None)
        if callable(dashboard_tasks):
            dashboard_tasks(tasks)
        signature = tuple(
            (item["id"], item.get("status"), round(float(item.get("progress") or 0), 1), item.get("stage"), item.get("completed_at"))
            for item in tasks
        )
        if signature == self.task_signature:
            self._refresh_terminal_task()
            return
        self.task_signature = signature
        selected = self.task_tree.selection()
        selected_id = selected[0] if selected else None
        self.task_tree.delete(*self.task_tree.get_children())
        for task in tasks:
            title = task.get("title") or "工作"
            if task.get("parent_task_id"):
                title = "↳ " + title
            status = task.get("status") or "unknown"
            mascot = getattr(self, "_cli_mascot_images", {}).get(str(task.get("provider_id") or "").lower(), "")
            self.task_tree.insert(
                "", tk.END, iid=task["id"], image=mascot,
                values=(
                    task.get("provider_id"), title, status, task.get("stage"),
                    f"{float(task.get('progress') or 0):.0f}", self._task_remaining(task),
                    local_time(task.get("completed_at") or task.get("predicted_end_at")),
                ),
                tags=(status,),
            )
        if selected_id and self.task_tree.exists(selected_id):
            self.task_tree.selection_set(selected_id)
        self._refresh_live_board_summary()
        self._refresh_terminal_task()
        if hasattr(self, "mascot_stage"):
            active_tasks = [t for t in tasks if t.get("status") in {"running", "queued", "active"}]
            active_pids = list({str(t.get("provider_id")).lower() for t in active_tasks if t.get("provider_id")})
            self.mascot_stage.set_activity(bool(active_tasks), active_pids or self._selected_provider_ids())

    def _refresh_live_board_summary(self) -> None:
        if not hasattr(self, "live_board_summary_var") or not hasattr(self.app, "live_board"):
            return
        try:
            snap = self.app.live_board.snapshot(
                self.current_directory or self.app.paths.root, include_workspace_scan=False
            )
            active = snap.get("active_agents") or []
            names = ", ".join(str(item.get("label") or item.get("agent_id"))[:28] for item in active[:3])
            detail = f" · {names}" if names else " · 等待或已完成"
            self.live_board_summary_var.set(
                f"多 AI 即時看板 · {len(active)} 個 AI 正在工作{detail} · 共用檔案：{Path(snap.get('project_board_file') or snap.get('board_file')).name}"
            )
        except Exception:
            pass

    def sync_live_board_now(self) -> None:
        try:
            snap = self.app.live_board_snapshot(self.current_project_id)
            self._refresh_live_board_summary()
            self._set_status(
                f"即時看板已同步 · {snap.get('active_count', 0)} 個 AI 正在工作 · {snap.get('project_board_file') or snap.get('board_file')}"
            )
        except Exception as error:
            self._show_error(error)

    def show_live_board_details(self) -> None:
        try:
            project = self.app.get_project(self.current_project_id) if self.current_project_id else self.app.default_project
            text = self.app.live_board.format_peer_context(project_path=project.get("path"))
            self.task_detail_var.set("多 AI 即時共享狀態與工作區檔案監控")
            self._replace_text(self.task_event_text, text)
            mascot = getattr(self, "_cli_mascot_images", {}).get("pair")
            if mascot is not None:
                self.task_event_text.image_create("1.0", image=mascot, padx=4, pady=2)
                self.task_event_text.insert("1.1", "\n")
            self.task_event_text.configure(state=tk.DISABLED)
        except Exception as error:
            self._show_error(error)

    def _selected_task_id(self) -> str | None:
        selected = self.task_tree.selection()
        return selected[0] if selected else None

    def _show_task_details(self, _event: tk.Event | None = None) -> None:
        task_id = self._selected_task_id()
        if not task_id:
            return
        task = self.app.database.get_task(task_id)
        if not task:
            return
        events = self.app.database.list_task_events(task_id)
        task_state = {
            "queued": "排隊中", "running": "執行中", "cancelling": "正在停止",
            "completed": "已完成", "failed": "失敗", "cancelled": "已取消",
        }.get(str(task.get("status") or ""), str(task.get("status") or "未知"))
        self.task_detail_var.set(
            f"{task.get('provider_id')} · {task_state} · {float(task.get('progress') or 0):.0f}% · {task_id[-8:]}"
        )
        lines = [
            f"工作：{task.get('title')}",
            f"建立時間：{local_time(task.get('created_at'), True)}",
            f"預估結束：{local_time(task.get('predicted_end_at'), True)}",
            f"實際結束：{local_time(task.get('completed_at'), True)}",
            "",
        ]
        for event in events:
            progress = f" {float(event['progress']):.0f}%" if event.get("progress") is not None else ""
            event_level = {"info": "資訊", "warning": "警告", "error": "錯誤", "success": "成功"}.get(
                str(event.get("level") or "info").lower(), str(event.get("level") or "資訊")
            )
            lines.append(f"[{local_time(event.get('created_at'), True)}] {event_level}{progress}  {event.get('message', '')}")
        if task.get("result"):
            lines.extend(["", "── 執行結果 ──", str(task["result"])])
        if task.get("error"):
            lines.extend(["", "── 錯誤資訊 ──", str(task["error"])])
        self._replace_text(self.task_event_text, "\n".join(lines))
        mascot = getattr(self, "_cli_mascot_images", {}).get(
            str(task.get("provider_id") or "").lower()
        )
        if mascot is not None:
            self.task_event_text.image_create("1.0", image=mascot, padx=4, pady=2)
            self.task_event_text.insert("1.1", "\n")
        self.task_event_text.configure(state=tk.DISABLED)

    def stop_selected_task(self) -> None:
        task_id = self._selected_task_id()
        if task_id:
            stopped = self.app.tasks.cancel(task_id)
            self._set_status("已送出停止要求" if stopped else "任務已結束")

    def stop_latest_task(self) -> None:
        active = self.app.database.list_tasks(self.current_conversation_id, active_only=True, limit=20)
        if not active:
            self._set_status("目前對話沒有執行中的任務")
            return
        self.app.tasks.cancel(active[0]["id"])
        self._set_status(f"已送出停止訊號 · {active[0]['id'][-8:]}")

    def rate_task(self, success: bool) -> None:
        task_id = self._selected_task_id()
        if not task_id:
            return
        try:
            self.app.database.set_task_feedback(task_id, success, "桌面端人工驗證")
        except Exception as error:
            self._show_error(error)
            return
        self._set_status(f"成功率校準樣本 · {task_id[-8:]} = {'成功' if success else '失敗'}")

    @staticmethod
    def _size_label(size: int | float | None) -> str:
        value = float(size or 0)
        for unit in ("B", "KB", "MB", "GB"):
            if value < 1024 or unit == "GB":
                return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
            value /= 1024
        return f"{value:.1f} GB"

    def open_files_tab(self) -> None:
        target = self.current_directory or ""
        self.play_3d_animation(
            "open_file",
            "開啟專案檔案艙",
            str(target or "目前選取的 AI 正在展開檔案視景"),
            duration_ms=1050,
            providers=self._selected_provider_ids(),
        )
        self.tabs.select(self.files_tab)

    def refresh_file_view(self, path: str | None = None) -> None:
        if not self.current_project_id:
            return
        target = path or self.current_directory or ""
        folder_name = Path(str(target)).name if target else "專案根目錄"
        self.play_3d_animation(
            "open_file",
            f"重新載入資料夾：{folder_name}",
            str(target),
            duration_ms=1050,
            providers=self._selected_provider_ids(),
        )
        self.load_files(path)

    def load_files(self, path: str | None = None) -> None:
        if not self.current_project_id:
            return
        target = path or self.current_directory
        project_id = self.current_project_id
        self._set_status(f"正在讀取檔案 · {target or '專案根目錄'}")

        def done(payload: dict[str, Any]) -> None:
            if project_id != self.current_project_id:
                return
            self.current_directory = payload["path"]
            self.file_path_var.set(payload["path"])
            self.file_rows.clear()
            self.file_tree.delete(*self.file_tree.get_children())
            for index, entry in enumerate(payload.get("entries", [])):
                iid = f"file_{index}"
                self.file_rows[iid] = entry
                icon = "▸" if entry.get("is_dir") else "·"
                self.file_tree.insert(
                    "", tk.END, iid=iid, text=f" {icon}  {entry['name']}",
                    values=("<DIR>" if entry.get("is_dir") else self._size_label(entry.get("size")), local_time(entry.get("modified_at"))),
                )
            self._set_status(f"檔案清單已載入 · {len(payload.get('entries', []))} 個項目 · {payload['path']}")

        self._async(lambda: self.app.list_files(project_id, target), done)

    def file_up(self) -> None:
        if not self.current_project_id or not self.current_directory:
            return
        project = self.app.get_project(self.current_project_id)
        current = Path(self.current_directory).resolve()
        root = Path(project["path"]).resolve()
        if current == root:
            return
        try:
            current.parent.relative_to(root)
        except ValueError:
            return
        parent = current.parent
        self.play_3d_animation(
            "open_file",
            f"返回上層資料夾：{parent.name or root.name}",
            str(parent),
            providers=self._selected_provider_ids(),
        )
        self.load_files(str(parent))

    def _selected_file_entry(self) -> dict[str, Any] | None:
        selected = self.file_tree.selection()
        return self.file_rows.get(selected[0]) if selected else None

    def _open_file_tree_item(self, _event: tk.Event | None = None) -> None:
        entry = self._selected_file_entry()
        if not entry:
            return
        if entry.get("is_dir"):
            self.play_3d_animation(
                "open_file",
                f"展開資料夾：{entry.get('name', Path(entry['path']).name)}",
                entry["path"],
                duration_ms=1050,
                providers=self._selected_provider_ids(),
            )
            self.load_files(entry["path"])
        else:
            self.preview_file(entry["path"])

    def _preview_file_tree_item(self, _event: tk.Event | None = None) -> None:
        entry = self._selected_file_entry()
        if entry and not entry.get("is_dir"):
            self.preview_file(entry["path"])

    def preview_file(self, path: str) -> None:
        if not self.current_project_id:
            return
        project_id = self.current_project_id
        self.play_3d_animation(
            "open_file",
            f"開啟檔案：{Path(path).name}",
            path,
            providers=self._selected_provider_ids(),
        )

        def done(payload: dict[str, Any]) -> None:
            if project_id != self.current_project_id:
                return
            self.current_file = payload["path"]
            self.file_info_var.set(
                f"FILE // {Path(payload['path']).name} // {self._size_label(payload.get('size'))}"
                + (" // BINARY" if payload.get("binary") else " // UTF-8 EDIT")
            )
            content = "Binary file preview is disabled." if payload.get("binary") else payload.get("content", "")
            self._replace_text(self.file_editor, content, readonly=bool(payload.get("binary")))

        self._async(lambda: self.app.read_file(project_id, path), done)

    def add_selected_file(self) -> None:
        entry = self._selected_file_entry()
        if not entry or entry.get("is_dir"):
            return
        self.selected_files.add(entry["path"])
        self._update_context_label()
        self._set_status(f"已加入 AI 脈絡 · {entry['path']}")
        self.play_3d_animation(
            "open_file",
            f"掛載檔案：{entry.get('name', entry['path'])}",
            f"{entry['path']} · 共 {len(self.selected_files)} 個對話檔案",
            duration_ms=1100,
        )

    def remove_selected_file(self) -> None:
        entry = self._selected_file_entry()
        target = entry.get("path") if entry else self.current_file
        if target:
            self.selected_files.discard(str(target))
            self._update_context_label()
            self._set_status(f"已從 AI 脈絡移除 · {target}")

    def _update_context_label(self) -> None:
        if not self.selected_files:
            self.context_var.set("尚未選取檔案範圍")
            return
        names = ", ".join(Path(path).name for path in sorted(self.selected_files)[:4])
        suffix = f" +{len(self.selected_files) - 4}" if len(self.selected_files) > 4 else ""
        self.context_var.set(f"已選取 {len(self.selected_files)} 個檔案 · {names}{suffix}")

    def save_current_file(self) -> None:
        if not self.current_project_id or not self.current_file:
            return
        content = self.file_editor.get("1.0", tk.END)
        payload = {
            "project_id": self.current_project_id,
            "path": self.current_file,
            "content": content,
            "permission_mode": self.permission_var.get(),
        }

        def builder(approval_id: str | None) -> dict[str, Any]:
            return self.app.write_file({**payload, "approval_id": approval_id})

        def done(result: dict[str, Any]) -> None:
            self._set_status(f"已儲存 · {result['path']} · {self._size_label(result['size'])}")
            self.play_3d_animation(
                "open_file",
                f"已儲存檔案：{Path(result['path']).name}",
                result["path"],
                duration_ms=1050,
                providers=self._selected_provider_ids(),
            )
            self.load_files()

        self._guarded(builder, done)

    def open_in_explorer(self) -> None:
        if not self.current_project_id:
            return
        entry = self._selected_file_entry()
        target = entry.get("path") if entry else self.current_directory
        try:
            self.play_3d_animation(
                "open_file",
                f"開啟檔案總管：{Path(str(target or '')).name or '專案根目錄'}",
                str(target or ""),
                duration_ms=1100,
                providers=self._selected_provider_ids(),
            )
            self.app.open_in_explorer(self.current_project_id, target)
        except Exception as error:
            self._show_error(error)

    def _show_transfer_task(self, result: dict[str, Any], label: str) -> None:
        task = result["task"]
        self._set_status(f"{label} · 工作 {task['id'][-8:]} 已開始")
        self.play_3d_animation(
            "open_file",
            f"{label}檔案工作已啟動",
            str(task.get("title") or task["id"][-8:]),
            duration_ms=1100,
            providers=self._selected_provider_ids(),
        )
        self.task_signature = None
        self.refresh_tasks()
        self.tabs.select(self.agents_tab)

    def download_from_url(self) -> None:
        if not self.current_project_id:
            return
        url = self.download_url_var.get().strip()
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            messagebox.showwarning("AI Hub", "請輸入有效的 HTTP/HTTPS 下載網址。", parent=self.root)
            return
        default_name = Path(urllib.parse.unquote(parsed.path)).name or "download.bin"
        target = filedialog.asksaveasfilename(
            parent=self.root,
            title="選擇下載位置",
            initialdir=self.current_directory or self.app.paths.downloads,
            initialfile=default_name,
        )
        if not target:
            return
        overwrite = Path(target).exists()
        if overwrite and not messagebox.askyesno("覆寫檔案", f"檔案已存在，確定覆寫？\n{target}", parent=self.root):
            return
        payload = {
            "url": url,
            "target": target,
            "overwrite": overwrite,
            "project_id": self.current_project_id,
            "conversation_id": self.current_conversation_id,
            "permission_mode": self.permission_var.get(),
        }

        def builder(approval_id: str | None) -> dict[str, Any]:
            return self.app.download_url({**payload, "approval_id": approval_id})

        self._guarded(builder, lambda result: self._show_transfer_task(result, "下載"))

    def import_external_file(self) -> None:
        if not self.current_project_id:
            return
        source = filedialog.askopenfilename(parent=self.root, title="從本機、網路或外接裝置匯入")
        if not source:
            return
        self.play_3d_animation(
            "open_file",
            f"已選取匯入檔案：{Path(source).name}",
            source,
            duration_ms=1050,
            providers=self._selected_provider_ids(),
        )
        target = filedialog.asksaveasfilename(
            parent=self.root,
            title="儲存到目前專案",
            initialdir=self.current_directory or self.app.get_project(self.current_project_id)["path"],
            initialfile=Path(source).name,
        )
        if not target:
            return
        overwrite = Path(target).exists()
        if overwrite and not messagebox.askyesno("覆寫檔案", f"檔案已存在，確定覆寫？\n{target}", parent=self.root):
            return
        payload = {
            "source": source,
            "target": target,
            "overwrite": overwrite,
            "project_id": self.current_project_id,
            "conversation_id": self.current_conversation_id,
            "permission_mode": self.permission_var.get(),
        }

        def builder(approval_id: str | None) -> dict[str, Any]:
            return self.app.transfer_file({**payload, "approval_id": approval_id})

        self._guarded(builder, lambda result: self._show_transfer_task(result, "匯入"))

    def export_selected_file(self) -> None:
        if not self.current_project_id:
            return
        entry = self._selected_file_entry()
        source = str(entry.get("path")) if entry and not entry.get("is_dir") else self.current_file
        if not source or not Path(source).is_file():
            messagebox.showwarning("AI Hub", "請先選取要匯出的檔案。", parent=self.root)
            return
        target = filedialog.asksaveasfilename(
            parent=self.root,
            title="匯出到本機、網路或外接裝置",
            initialfile=Path(source).name,
        )
        if not target:
            return
        overwrite = Path(target).exists()
        if overwrite and not messagebox.askyesno("覆寫檔案", f"檔案已存在，確定覆寫？\n{target}", parent=self.root):
            return
        payload = {
            "source": source,
            "target": target,
            "overwrite": overwrite,
            "project_id": self.current_project_id,
            "conversation_id": self.current_conversation_id,
            "permission_mode": self.permission_var.get(),
        }

        def builder(approval_id: str | None) -> dict[str, Any]:
            return self.app.transfer_file({**payload, "approval_id": approval_id})

        self._guarded(builder, lambda result: self._show_transfer_task(result, "匯出"))

    def open_bluetooth_transfer(self) -> None:
        if not self.current_project_id:
            return
        payload = {
            "project_id": self.current_project_id,
            "permission_mode": self.permission_var.get(),
        }

        def builder(approval_id: str | None) -> dict[str, Any]:
            return self.app.launch_bluetooth_transfer({**payload, "approval_id": approval_id})

        def done(_result: dict[str, Any]) -> None:
            self._set_status("已開啟 Windows Bluetooth 檔案傳輸精靈")
            self.play_3d_animation(
                "open_file",
                "開啟藍牙檔案傳輸精靈",
                "Windows Bluetooth File Transfer",
                duration_ms=1050,
                providers=self._selected_provider_ids(),
            )

        self._guarded(builder, done)

    def _queue_search(self, _event: tk.Event | None = None) -> None:
        if self._search_after:
            try:
                self.root.after_cancel(self._search_after)
            except tk.TclError:
                pass
        self._search_after = self.root.after(280, self.run_global_search)

    def crawl_public_url(self) -> None:
        url = self.crawler_url_var.get().strip()
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            messagebox.showwarning("AI Hub", "請輸入有效的公開 HTTP/HTTPS 網址。", parent=self.root)
            return
        if not messagebox.askyesno(
            "公開網址研究",
            f"將依 robots.txt 擷取最多 2 MB 文字並存入本機索引：\n{url}\n\n繼續嗎？",
            parent=self.root,
        ):
            return
        self._set_status(f"正在擷取公開網址 · {parsed.hostname}")

        def done(document: dict[str, Any]) -> None:
            self.crawler_url_var.set("")
            self.search_var.set(document.get("title") or parsed.hostname or "")
            self.run_global_search()
            self._set_status(f"研究資料已加入本機索引 · {document.get('title')}")
            self.play_3d_animation(
                "open_file",
                f"已索引研究文件：{document.get('title') or parsed.hostname or ''}",
                url,
                duration_ms=1050,
                providers=self._selected_provider_ids(),
            )

        self._async(lambda: self.app.crawler.fetch(url), done)

    def run_global_search(self) -> None:
        self._search_after = None
        query = self.search_var.get().strip()
        self.search_tree.delete(*self.search_tree.get_children())
        self.search_rows.clear()
        if not query:
            self.search_stats_var.set("本機索引 · 輸入關鍵字搜尋已儲存的工作內容")
            return
        try:
            rows = self.app.database.search(query, limit=120)
        except Exception as error:
            self._show_error(error)
            return
        for index, row in enumerate(rows):
            iid = f"search_{index}"
            self.search_rows[iid] = row
            title = row.get("title") or row.get("excerpt") or row.get("ref_id")
            self.search_tree.insert(
                "", tk.END, iid=iid,
                values=(str(row.get("kind", "")).upper(), title, local_time(row.get("updated_at"), True)),
            )
        self.search_stats_var.set(f"全文索引 · 找到 {len(rows)} 筆 · 搜尋：{query}")
        if rows:
            self.search_tree.selection_set("search_0")
            self._show_search_result()

    def _selected_search_row(self) -> dict[str, Any] | None:
        selected = self.search_tree.selection()
        return self.search_rows.get(selected[0]) if selected else None

    def _show_search_result(self, _event: tk.Event | None = None) -> None:
        row = self._selected_search_row()
        if not row:
            return
        detail: dict[str, Any] = dict(row)
        metadata = row.get("metadata") or {}
        if row.get("kind") == "task":
            detail["task"] = self.app.database.get_task(row["ref_id"])
        elif row.get("kind") in {"message", "conversation"} and metadata.get("conversation_id"):
            messages = self.app.database.list_messages(metadata["conversation_id"])
            detail["conversation_tail"] = messages[-8:]
        self._replace_text(self.search_preview, json.dumps(detail, ensure_ascii=False, indent=2))
        provider_id = str(
            (detail.get("task") or {}).get("provider_id")
            or metadata.get("provider_id")
            or ""
        ).lower()
        mascot = getattr(self, "_cli_mascot_images", {}).get(provider_id)
        if mascot is not None:
            self.search_preview.image_create("1.0", image=mascot, padx=4, pady=2)
            self.search_preview.insert("1.1", "\n")
        self.search_preview.configure(state=tk.DISABLED)

    def _open_search_result(self, _event: tk.Event | None = None) -> None:
        row = self._selected_search_row()
        if not row:
            return
        title = str(row.get("title") or row.get("excerpt") or row.get("ref_id") or "")
        self.play_3d_animation(
            "open_file",
            f"開啟搜尋結果：{title[:28]}",
            f"{str(row.get('kind') or 'index').upper()} · {row.get('ref_id', '')}",
            duration_ms=1050,
            providers=self._selected_provider_ids(),
        )
        metadata = row.get("metadata") or {}
        conversation_id = metadata.get("conversation_id")
        project_id = metadata.get("project_id")
        if project_id and project_id != self.current_project_id:
            self._set_project(project_id)
        if conversation_id:
            self._set_current_conversation(conversation_id)
            self.tabs.select(self.chat_tab)
            return
        if row.get("kind") == "task" and self.task_tree.exists(row["ref_id"]):
            self.task_tree.selection_set(row["ref_id"])
            self.task_tree.see(row["ref_id"])
            self.tabs.select(self.agents_tab)
            self._show_task_details()
            return
        if row.get("kind") == "research" and metadata.get("url"):
            webbrowser.open(metadata["url"])

    def _replace_text(self, widget: tk.Text, content: str, readonly: bool = False) -> None:
        widget.configure(state=tk.NORMAL)
        widget.delete("1.0", tk.END)
        widget.insert("1.0", content)
        if readonly:
            widget.configure(state=tk.DISABLED)

    def _append_text(self, widget: tk.Text, content: str) -> None:
        widget.configure(state=tk.NORMAL)
        widget.insert(tk.END, content)
        widget.configure(state=tk.DISABLED)
        widget.see(tk.END)

    def launch_local_app(self) -> None:
        if not self.current_project_id:
            return
        executable = filedialog.askopenfilename(
            parent=self.root,
            title="選擇要開啟的本機程式",
            filetypes=(("Windows applications", "*.exe *.com *.bat *.cmd"), ("All files", "*.*")),
        )
        if not executable:
            return
        payload = {
            "executable": executable,
            "project_id": self.current_project_id,
            "permission_mode": self.permission_var.get(),
        }

        def builder(approval_id: str | None) -> dict[str, Any]:
            return self.app.launch_external_app({**payload, "approval_id": approval_id})

        def done(result: dict[str, Any]) -> None:
            opened = str(result.get("opened") or executable)
            self._set_status(f"已開啟本機程式 · {opened}")
            self.play_3d_animation(
                "open_file",
                f"開啟本機程式：{Path(opened).name or opened}",
                opened,
                duration_ms=1050,
                providers=self._selected_provider_ids(),
            )

        self._guarded(builder, done)

    def set_terminal_command(self, command: str) -> None:
        self.terminal_command.delete("1.0", tk.END)
        self.terminal_command.insert("1.0", command)
        self.terminal_command.focus_set()

    def run_terminal(self) -> None:
        command = self.terminal_command.get("1.0", tk.END).strip()
        if not command or not self.current_project_id:
            return
        payload = {
            "command": command,
            "project_id": self.current_project_id,
            "conversation_id": self.current_conversation_id,
            "permission_mode": self.permission_var.get(),
        }
        self._replace_text(self.terminal_output, f"PS> {command}\n\n", readonly=True)

        def builder(approval_id: str | None) -> dict[str, Any]:
            return self.app.run_terminal({**payload, "approval_id": approval_id})

        def done(result: dict[str, Any]) -> None:
            task = result["task"]
            self.terminal_task_id = task["id"]
            self.terminal_last_event = 0
            self.terminal_final_signature = None
            self._set_status(f"終端機執行中 · {task['id'][-8:]}")

        self._guarded(builder, done)

    def _refresh_terminal_task(self) -> None:
        if not self.terminal_task_id:
            return
        events = self.app.database.list_task_events(self.terminal_task_id, self.terminal_last_event)
        for event in events:
            self.terminal_last_event = max(self.terminal_last_event, int(event["id"]))
            self._append_text(
                self.terminal_output,
                f"[{local_time(event.get('created_at'), True)}] {event.get('message', '')}\n",
            )
        task = self.app.database.get_task(self.terminal_task_id)
        if not task or task.get("status") in {"queued", "running", "cancelling"}:
            return
        signature = (task.get("status", ""), task.get("result"), task.get("error"))
        if signature == self.terminal_final_signature:
            return
        self.terminal_final_signature = signature
        final = task.get("result") or task.get("error") or task.get("status")
        self._append_text(self.terminal_output, f"\n── {task.get('status', '').upper()} ──\n{final}\n")

    def refresh_models(self) -> None:
        def work() -> tuple[list[dict[str, Any]], dict[str, Any]]:
            return self.app.models.catalog(), self.app.models.readiness()

        def done(payload: tuple[list[dict[str, Any]], dict[str, Any]]) -> None:
            catalog, readiness = payload
            self.model_tree.delete(*self.model_tree.get_children())
            for item in catalog:
                state = item.get("compatibility", {}).get("state", "unknown")
                if item.get("installed"):
                    state = "ready"
                parameters = f"{item['parameters_b']}B" if item.get("parameters_b") is not None else "--"
                self.model_tree.insert(
                    "", tk.END, iid=item["id"],
                    values=(
                        item.get("family"), item.get("label"), parameters, item.get("runtime"),
                        state.upper(), f"{item.get('disk_gb', '--')} GB", item.get("notes"),
                    ), tags=(state,),
                )
            detected = readiness.get("lora_training", {}).get("detected", "")
            self.model_readiness_var.set(f"HARDWARE // {detected} // 32B+ routed to remote GPU")

        self._async(work, done)

    def _selected_model_id(self) -> str | None:
        selected = self.model_tree.selection()
        return selected[0] if selected else None

    def open_model_source(self) -> None:
        model_id = self._selected_model_id()
        if not model_id:
            return
        item = next((entry for entry in self.app.models.catalog() if entry["id"] == model_id), None)
        source = (item or {}).get("source")
        if not source:
            messagebox.showinfo("AI Hub", "此本機模型項目沒有外部來源頁。", parent=self.root)
            return
        self.play_3d_animation(
            "open_file",
            f"開啟模型來源文件：{(item or {}).get('label') or model_id}",
            str(source),
            duration_ms=1050,
            providers=self._selected_provider_ids(),
        )
        webbrowser.open(str(source))

    def pick_training_dataset(self) -> None:
        selected = filedialog.askopenfilename(
            parent=self.root,
            title="選擇 JSONL 訓練資料集",
            filetypes=(("JSON Lines", "*.jsonl"), ("JSON", "*.json"), ("All files", "*.*")),
        )
        if selected:
            self.training_dataset_var.set(selected)
            self.play_3d_animation(
                "open_file",
                f"已選取訓練資料集：{Path(selected).name}",
                selected,
                duration_ms=1050,
                providers=self._selected_provider_ids(),
            )

    def pick_training_output(self) -> None:
        initial = self.app.get_project(self.current_project_id)["path"] if self.current_project_id else str(self.app.paths.root)
        selected = filedialog.askdirectory(parent=self.root, title="選擇 LoRA adapter 輸出資料夾", initialdir=initial)
        if selected:
            self.training_output_var.set(selected)
            self.play_3d_animation(
                "open_file",
                f"已選取訓練輸出資料夾：{Path(selected).name or selected}",
                selected,
                duration_ms=1050,
                providers=self._selected_provider_ids(),
            )

    @staticmethod
    def _training_summary(preflight: dict[str, Any]) -> str:
        requirements = preflight.get("requirements") or {}
        dataset = preflight.get("dataset") or {}
        cuda = preflight.get("cuda") or {}
        state = "可開始" if preflight.get("ready") else "不可開始"
        blockers = "；".join(preflight.get("blockers") or []) or "所有必要條件已通過"
        return (
            f"{state} · {preflight.get('training_model')} · 資料 {dataset.get('examples', 0)} 筆 · "
            f"CUDA {cuda.get('name')} {cuda.get('vram_gb', 0)} GB · "
            f"最低需求 VRAM {requirements.get('vram_gb', '--')} / RAM {requirements.get('ram_gb', '--')} / "
            f"磁碟 {requirements.get('disk_gb', '--')} GB · {blockers}"
        )

    def training_preflight(self) -> None:
        model_id = self._selected_model_id()
        dataset = self.training_dataset_var.get().strip()
        if not model_id or not dataset:
            messagebox.showwarning("AI Hub", "請先選擇可訓練文字模型與 JSONL 資料集。", parent=self.root)
            return
        self.training_status_var.set("正在驗證資料集、CUDA、VRAM、RAM 與磁碟…")

        def done(result: dict[str, Any]) -> None:
            self.training_status_var.set(self._training_summary(result))

        self._async(lambda: self.app.models.training_preflight(model_id, dataset), done)

    def start_training(self) -> None:
        if not self.current_project_id:
            return
        model_id = self._selected_model_id()
        dataset = self.training_dataset_var.get().strip()
        output = self.training_output_var.get().strip()
        if not model_id or not dataset or not output:
            messagebox.showwarning("AI Hub", "請先選擇模型、JSONL 資料集與輸出資料夾。", parent=self.root)
            return
        try:
            epochs = float(self.training_epochs_var.get())
            rank = int(self.training_rank_var.get())
        except ValueError:
            messagebox.showwarning("AI Hub", "訓練輪數或 LoRA 階數格式無效。", parent=self.root)
            return
        payload = {
            "model_id": model_id,
            "dataset": dataset,
            "output": output,
            "epochs": epochs,
            "lora_rank": rank,
            "project_id": self.current_project_id,
            "conversation_id": self.current_conversation_id,
            "permission_mode": self.permission_var.get(),
        }

        def builder(approval_id: str | None) -> dict[str, Any]:
            return self.app.run_training({**payload, "approval_id": approval_id})

        def done(result: dict[str, Any]) -> None:
            self.training_status_var.set(self._training_summary(result["preflight"]))
            self._show_transfer_task(result, "QLoRA 訓練")

        self._guarded(builder, done)

    def download_model(self) -> None:
        model_id = self._selected_model_id()
        if not model_id or not self.current_project_id:
            return
        item = next((entry for entry in self.app.models.catalog() if entry["id"] == model_id), None)
        if item and not messagebox.askyesno(
            "下載模型",
            f"即將下載 {item.get('label')}，預估磁碟 {item.get('disk_gb', '--')} GB。\n"
            f"{item.get('compatibility', {}).get('reason', '')}\n\n繼續嗎？",
            parent=self.root,
        ):
            return
        project = self.app.get_project(self.current_project_id)
        try:
            task = self.app.models.pull(model_id, project, self.current_conversation_id)
        except Exception as error:
            self._show_error(error)
            return
        self._set_status(f"模型下載工作已建立 · {model_id} · {task['id'][-8:]}")
        self.tabs.select(self.agents_tab)

    def _on_integration_double_click(self, event: tk.Event) -> None:
        row_id = self.integration_tree.identify_row(event.y)
        if row_id not in {"codex", "gemini"}:
            return
        values = self.integration_tree.item(row_id, "values")
        state = str(values[2]).strip() if len(values) > 2 else ""
        if state not in {"需要登入", "已連線"}:
            return
        label = str(values[0] or row_id)
        if state == "已連線":
            title = "重新登入或切換 CLI 帳號"
            detail = (
                f"{label} 目前可用。Codex 與 Gemini CLI 各自管理登入；AI Hub 不會複製或共用 OAuth 憑證。\n\n"
                "要開啟 CLI 帳號管理嗎？"
            )
        else:
            title = "啟動 CLI 登入流程"
            detail = (
                f"{label} 目前需要登入。Codex 與 Gemini CLI 必須各自在官方流程中登入。\n\n"
                "要開啟 CLI 帳號管理嗎？"
            )
        if messagebox.askyesno(
            title,
            detail,
            parent=self.root,
        ):
            self.google_unified_login()

    def _populate_integrations(self, items: list[dict[str, Any]]) -> None:
        self.integration_tree.delete(*self.integration_tree.get_children())
        for item in items:
            installed = item.get("installed")
            if item.get("available"):
                state = "READY"
            elif installed:
                state = "LOGIN REQUIRED"
            else:
                state = "SETUP"
            tag = "online" if item.get("available") else "setup"
            mascot = getattr(self, "_cli_mascot_images", {}).get(str(item.get("id") or "").lower(), "")
            state_label = {"READY": "已連線", "LOGIN REQUIRED": "需要登入", "SETUP": "待設定"}.get(state, state)
            kind_label = {"cli": "命令列", "models": "模型", "image": "繪圖", "account": "帳號", "browser": "瀏覽器"}.get(
                str(item.get("kind") or "").lower(), item.get("kind")
            )
            detail = item.get("detail")
            if item.get("id") == "codex":
                detail = "Codex 命令列介面"
            elif item.get("id") == "gemini":
                detail = "Gemini 命令列介面"
            self.integration_tree.insert(
                "", tk.END, iid=item["id"],
                image=mascot,
                values=(item.get("label"), kind_label, state_label, detail),
                tags=(tag,),
            )
        comfy = self.comfy_last_status
        if comfy:
            state = "已連線" if comfy.get("available") else "離線"
            values = (
                "ComfyUI", "繪圖", state,
                f"{comfy.get('base_url')} · {comfy.get('detail')}",
            )
            tag = "online" if comfy.get("available") else "setup"
        else:
            values = ("ComfyUI", "繪圖", "等待檢查", self.comfy_url.get())
            tag = "setup"
        self.integration_tree.insert("", tk.END, iid="comfyui", values=values, tags=(tag,))
        integration_state = self.app.integrations.status()
        play = integration_state.get("google_play", {})
        self.integration_tree.insert("", tk.END, iid="google-play", values=("Google Play", "帳號", "已連線" if play.get("token_present") else "需要權杖", "Google Play 發佈整合"), tags=("online" if play.get("token_present") else "setup",))
        self.integration_tree.insert("", tk.END, iid="google-sites", values=("Google Sites", "網站", "使用者確認後操作", "透過瀏覽器工作階段協助發布"), tags=("online",))
        sync = integration_state.get("model_sync", {})
        self.integration_tree.insert("", tk.END, iid="model-sync", values=("Kimi / DeepSeek 模型資訊", "模型", "已同步" if sync.get("metadata_present") else "需要同步", "官方組織提供的模型資訊"), tags=("online" if sync.get("metadata_present") else "setup",))
        if hasattr(self, "resource_policy_var"):
            policy = self.app.hardware.resource_policy(int(self.app.settings.get("max_parallel_agents", 3)))
            reasons = " · ".join(policy.get("reasons") or [])
            self.resource_policy_var.set(f"資源調度 · 同時代理 {policy.get('max_parallel_agents')} · 優先遠端模型 {policy.get('prefer_remote_model')} · {reasons}")

    def save_integrations(self) -> None:
        values = {
            "provider_config": {
                "compatible": {
                    "base_url": self.compatible_url.get().strip(),
                    "model": self.compatible_model.get().strip(),
                    "api_key_env": self.compatible_env.get().strip() or "AI_HUB_API_KEY",
                },
                "comfyui": {
                    "base_url": self.comfy_url.get().strip(),
                    "checkpoint": self.comfy_checkpoint.get().strip(),
                },
            }
        }
        try:
            self.app.update_settings(values)
        except Exception as error:
            self._show_error(error)
            return
        self.image_checkpoint.set(self.comfy_checkpoint.get().strip())
        self._set_status("整合服務 · 設定已儲存")
        self.refresh_providers(True)
        self.refresh_comfy()

    def sync_official_models(self) -> None:
        if not self.current_project_id:
            return
        self._set_status("正在同步官方模型資訊")
        self._async(
            lambda: self.app.sync_models({"project_id": self.current_project_id, "conversation_id": self.current_conversation_id}),
            lambda result: self._show_transfer_task(result, "官方模型同步"),
        )

    def publish_google_play(self) -> None:
        if not self.current_project_id:
            return
        artifact = filedialog.askopenfilename(parent=self.root, title="選擇 APK / AAB", filetypes=(("Android artifacts", "*.apk *.aab"), ("All files", "*.*")))
        if not artifact:
            return
        self.play_3d_animation(
            "open_file",
            f"已選取封裝檔案：{Path(artifact).name}",
            artifact,
            duration_ms=1050,
            providers=self._selected_provider_ids(),
        )
        package = simpledialog.askstring("Google Play", "Package name", parent=self.root)
        if not package:
            return
        track = simpledialog.askstring("Google Play", "Track (internal / alpha / beta / production)", initialvalue="internal", parent=self.root) or "internal"
        status = simpledialog.askstring("Google Play", "Release status (draft / inProgress / halted / completed)", initialvalue="draft", parent=self.root) or "draft"
        commit = messagebox.askyesno("Google Play", "要正式 COMMIT 這個 edit 嗎？\n\n選「否」只會 upload + validate。", icon="warning", parent=self.root)
        payload = {"project_id": self.current_project_id, "conversation_id": self.current_conversation_id,
                   "permission_mode": self.permission_var.get(), "package": package.strip(), "artifact": artifact,
                   "track": track.strip(), "status": status.strip(), "commit": commit}
        def builder(approval_id: str | None) -> dict[str, Any]:
            return self.app.publish_play({**payload, "approval_id": approval_id})
        self._guarded(builder, lambda result: self._show_transfer_task(result, "Google Play"))

    def open_google_sites(self) -> None:
        if not self.current_project_id:
            return
        title = simpledialog.askstring("Google Sites", "網站標題", parent=self.root)
        if not title:
            return
        profile = simpledialog.askstring("Google Sites", "Chrome / Edge profile（選填，例如 Default）", parent=self.root)
        payload = {"project_id": self.current_project_id, "conversation_id": self.current_conversation_id,
                   "title": title.strip(), "profile": profile.strip() if profile else None}
        def builder(approval_id: str | None) -> dict[str, Any]:
            return self.app.open_sites({**payload, "approval_id": approval_id})
        self._guarded(builder, lambda result: self._show_transfer_task(result, "Google Sites"))

    def run_maintenance_now(self) -> None:
        self._async(
            lambda: self.app.run_maintenance({"permission_mode": self.permission_var.get()}),
            lambda result: self._set_status(f"維護工作完成 · 備份狀態：{result.get('backup', '正常')}"),
        )

    def install_clis(self) -> None:
        setup = self.app.paths.root / "setup.ps1"
        if not setup.is_file():
            self._show_error(FileNotFoundError(f"找不到 {setup}"))
            return
        if not messagebox.askyesno(
            "安裝 / 更新 CLI",
            "將從官方來源更新 Codex CLI 與 Gemini CLI。繼續嗎？",
            parent=self.root,
        ):
            return
        try:
            subprocess.Popen(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(setup),
                    "-InstallCli",
                ],
                cwd=str(self.app.paths.root),
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            )
        except OSError as error:
            self._show_error(error)
            return
        self.app.database.audit("cli.install_opened", str(setup))
        self._set_status("CLI 更新視窗已開啟；完成後按重新檢查")

    def quick_switch_model(self, mode: str) -> None:
        mode = mode.lower().strip()
        for provider_id, var in self.provider_vars.items():
            if mode == "dual":
                var.set(provider_id in {"codex", "gemini"})
            else:
                var.set(provider_id == mode)
        if mode == "dual":
            self.collaboration_var.set(True)
            label = "Codex CLI + Gemini CLI 雙 AI 協作"
        elif mode == "gemini":
            self.collaboration_var.set(False)
            label = "Gemini CLI"
        else:
            self.collaboration_var.set(False)
            label = "Codex CLI"
        self.play_3d_animation(
            "switch_model",
            f"切換模型：{label}",
            "已切換選取的 CLI 代理",
            providers=["codex", "gemini"] if mode == "dual" else [mode],
        )
        self._set_status(f"模型切換 · 已一鍵切換至 {label}")

    def play_3d_animation(
        self,
        action: str,
        title: str,
        subtitle: str = "",
        providers: list[str] | None = None,
    ) -> None:
        selected_providers = [
            provider for provider in (providers or [])
            if provider in {"codex", "gemini"}
        ]
        if not selected_providers and action == "login":
            selected_providers = ["codex", "gemini"]
        elif not selected_providers and action in {"open_file", "switch_model"}:
            selected_providers = [
                provider_id
                for provider_id, variable in getattr(self, "provider_vars", {}).items()
                if provider_id in {"codex", "gemini"} and variable.get()
            ] or ["codex", "gemini"]
        try:
            self.app.trigger_3d_animation(
                action,
                detail=f"{title} · {subtitle}".strip(" ·"),
                metadata={"providers": selected_providers},
                project_id=self.current_project_id,
            )
        except Exception:
            pass
        if getattr(self, "closing", False) or not hasattr(self, "root"):
            return
        try:
            import math
            old = getattr(self, "_active_3d_canvas", None)
            if old is not None and old.winfo_exists():
                old.destroy()
            width, height = 500, 220
            win_w = max(self.root.winfo_width(), 600)
            win_h = max(self.root.winfo_height(), 400)
            x = (win_w - width) // 2
            y = (win_h - height) // 2
            badge_map = {
                "login": ("Google 統一登入", GREEN),
                "open_file": ("3D 工作區檔案入口", WARN),
                "switch_model": ("3D 模型快速切換", PURPLE),
            }
            badge_text, accent = badge_map.get(action, ("3D 工作區場景", CYAN))
            canvas = tk.Canvas(
                self.root,
                width=width,
                height=height,
                bg="#F7F8FA",
                highlightthickness=2,
                highlightbackground=accent,
            )
            canvas.place(x=x, y=y)
            self._active_3d_canvas = canvas
            vertices = [
                (-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
                (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1),
            ]
            edges = [
                (0, 1), (1, 2), (2, 3), (3, 0),
                (4, 5), (5, 6), (6, 7), (7, 4),
                (0, 4), (1, 5), (2, 6), (3, 7),
            ]
            def step_frame(frame: int) -> None:
                if not canvas.winfo_exists():
                    return
                if frame >= 18:
                    canvas.destroy()
                    return
                canvas.delete("all")
                angle_y = frame * 0.22
                angle_x = 0.45 + math.sin(frame * 0.25) * 0.2
                if action == "login":
                    cx, cy = 88, 111
                    for ring_index, (radius, flatten, phase) in enumerate(((49, 0.42, 0.0), (38, 0.7, 1.2))):
                        points: list[float] = []
                        for step in range(41):
                            theta = step * math.tau / 40 + frame * (0.12 if ring_index == 0 else -0.16) + phase
                            points.extend((
                                cx + math.cos(theta) * radius,
                                cy + math.sin(theta) * radius * flatten,
                            ))
                        canvas.create_line(*points, fill=accent if ring_index == 0 else CYAN, width=2, smooth=True)
                    pulse = 9 + (frame % 5)
                    canvas.create_polygon(
                        cx, cy - pulse, cx + pulse, cy, cx, cy + pulse, cx - pulse, cy,
                        fill="#EDF3EF", outline=accent, width=2,
                    )
                    canvas.create_text(cx, cy, text="登入", fill=TEXT, font=("Microsoft JhengHei UI", 6, "bold"))
                elif action == "open_file":
                    # Folder portal with three offset holographic file slabs.
                    lift = int((frame % 6) * 2)
                    canvas.create_polygon(
                        34, 111, 79, 111, 91, 122, 146, 122, 146, 168, 34, 168,
                        fill="#EDF3EF", outline=accent, width=2,
                    )
                    for page_index in range(3):
                        offset = page_index * 9 + lift
                        top = 148 - page_index * 5 - lift
                        canvas.create_polygon(
                            49 + offset, top, 80 + offset, top - 8,
                            103 + offset, top + 1, 72 + offset, top + 9,
                            fill="#F5F6F7", outline=accent if page_index == 0 else CYAN, width=1,
                        )
                    canvas.create_line(42, 145, 137, 145, fill=accent, width=2)
                else:
                    cx, cy = 83, 108
                    scale = 34
                    projected: list[tuple[float, float]] = []
                    for vx, vy, vz in vertices:
                        rx = vx * math.cos(angle_y) - vz * math.sin(angle_y)
                        rz = vx * math.sin(angle_y) + vz * math.cos(angle_y)
                        ry = vy * math.cos(angle_x) - rz * math.sin(angle_x)
                        rz2 = vy * math.sin(angle_x) + rz * math.cos(angle_x)
                        depth = 3.2 / (3.2 - rz2 * 0.45)
                        projected.append((cx + rx * scale * depth, cy + ry * scale * depth))
                    for i, j in edges:
                        x1, y1 = projected[i]
                        x2, y2 = projected[j]
                        canvas.create_line(x1, y1, x2, y2, fill=accent, width=2)
                canvas.create_text(166, 48, text=badge_text, fill=accent, anchor="w", font=("Cascadia Mono", 9, "bold"))
                canvas.create_text(166, 86, text=title[:23], fill=TEXT, anchor="w", font=("Microsoft JhengHei UI", 12, "bold"))
                canvas.create_text(166, 122, text=subtitle[:34], fill=MUTED, anchor="w", font=("Cascadia Mono", 8))
                canvas.create_rectangle(166, 174, 166 + int(194 * (frame + 1) / 18), 180, fill=accent, outline="")
                mascot_images = getattr(self, "_cli_mascot_images", {})
                visible_providers = [provider for provider in selected_providers if provider in {"codex", "gemini"}]
                mascot_x = [390, 450] if len(visible_providers) > 1 else [420]
                for index, (provider, image_x) in enumerate(zip(visible_providers, mascot_x)):
                    image = mascot_images.get(provider)
                    if image is not None:
                        image_y = 126 + int(math.sin(frame * 0.48 + index) * 5)
                        canvas.create_image(image_x, image_y, image=image, anchor=tk.CENTER)
                        canvas.create_text(image_x, 157, text=provider.upper(), fill=accent, font=("Cascadia Mono", 7, "bold"))
                self.root.after(42, lambda: step_frame(frame + 1))

            step_frame(0)
        except Exception:
            pass

    def google_unified_login(self) -> None:
        result = self.app.start_google_unified_login("CLI 帳號管理")
        message = str(result.get("message") or "請分別使用各 CLI 的官方登入流程。")
        self._set_status(message)
        messagebox.showinfo("CLI 帳號登入", message, parent=self.root)

    def open_cli_login(self, provider_id: str) -> None:
        self.google_unified_login()

    @staticmethod
    def _valid_clock(value: str) -> bool:
        try:
            datetime.strptime(value, "%H:%M")
            return True
        except ValueError:
            return False

    def reload_schedules(self) -> None:
        schedules = self.app.database.list_schedules()
        self.schedule_tree.delete(*self.schedule_tree.get_children())
        mascots = getattr(self, "_cli_mascot_images", {})
        for schedule in schedules:
            pids = {str(pid).lower() for pid in (schedule.get("provider_ids") or [])}
            if "codex" in pids and "gemini" in pids:
                mascot = mascots.get("pair", "")
            elif "codex" in pids:
                mascot = mascots.get("codex", "")
            elif "gemini" in pids:
                mascot = mascots.get("gemini", "")
            else:
                mascot = ""
            self.schedule_tree.insert(
                "", tk.END, iid=schedule["id"],
                image=mascot,
                values=(
                    schedule.get("name"),
                    f"{schedule.get('start_time')}–{schedule.get('end_time')}",
                    f"{schedule.get('interval_minutes')}m",
                    f"{schedule.get('duration_minutes')}m",
                    schedule.get("mode"),
                    "已啟用" if schedule.get("enabled") else "已停用",
                    local_time(schedule.get("last_run_at"), True),
                ),
            )

    def _select_schedule_mode(self, _event: tk.Event | None = None) -> None:
        self.schedule_mode.set("image" if self.schedule_mode_display.get() == "繪圖" else "improve")

    def create_schedule(self) -> None:
        if not self.current_project_id:
            return
        start = self.schedule_window_start.get().strip()
        end = self.schedule_window_end.get().strip()
        if not self._valid_clock(start) or not self._valid_clock(end):
            messagebox.showwarning("AI Hub", "時間格式必須是 HH:MM。", parent=self.root)
            return
        try:
            interval = max(5, int(self.schedule_interval.get()))
            duration = max(1, int(self.schedule_duration.get()))
        except ValueError:
            messagebox.showwarning("AI Hub", "間隔與時長必須是整數分鐘。", parent=self.root)
            return
        mode = self.schedule_mode.get()
        providers = [] if mode == "image" else self._selected_provider_ids()
        if mode != "image" and not providers:
            messagebox.showwarning("AI Hub", "改善排程至少需要一個已就緒 AI。", parent=self.root)
            return
        prompt = self.schedule_prompt.get("1.0", tk.END).strip()
        if not prompt:
            return
        payload = {
            "name": self.schedule_name.get().strip() or "自動工作",
            "prompt": prompt,
            "project_id": self.current_project_id,
            "provider_ids": providers,
            "start_time": start,
            "end_time": end,
            "duration_minutes": duration,
            "interval_minutes": interval,
            "weekdays": [0, 1, 2, 3, 4, 5, 6],
            "mode": mode,
            "enabled": True,
        }
        try:
            schedule = self.app.database.create_schedule(payload)
            self.app.database.audit("schedule.created", schedule["id"], {"mode": mode})
        except Exception as error:
            self._show_error(error)
            return
        self.reload_schedules()
        self.play_3d_animation(
            "switch_model" if mode != "image" else "open_file",
            f"已建立自動排程：{schedule['name']}",
            f"{start}–{end} · 每 {interval} 分鐘",
            duration_ms=1050,
            providers=providers or ["codex", "gemini"],
        )
        self._set_status(f"自動排程已建立 · {schedule['name']}")

    def delete_schedule(self) -> None:
        selected = self.schedule_tree.selection()
        if not selected:
            return
        schedule_id = selected[0]
        if not messagebox.askyesno(
            "刪除排程", "確定要刪除選取的自動排程？", icon="warning", parent=self.root
        ):
            return
        self.app.database.delete_schedule(schedule_id)
        self.app.database.audit("schedule.deleted", schedule_id)
        self.reload_schedules()
        self._set_status(f"自動排程已刪除 · {schedule_id[-8:]}")

    def refresh_comfy(self) -> None:
        def done(status: dict[str, Any]) -> None:
            self.comfy_last_status = status
            state = "已連線" if status.get("available") else "離線"
            self.comfy_status_var.set(f"ComfyUI · {state} · {status.get('detail')}")
            checkpoints = status.get("checkpoints") or []
            self.checkpoint_combo["values"] = checkpoints
            selected = status.get("selected_checkpoint")
            if selected:
                self.image_checkpoint.set(selected)
                self.comfy_checkpoint.set(selected)
            values = ("ComfyUI", "繪圖", state, f"{status.get('base_url')} · {status.get('detail')}")
            tag = "online" if status.get("available") else "setup"
            if self.integration_tree.exists("comfyui"):
                self.integration_tree.item("comfyui", values=values, tags=(tag,))
            else:
                self.integration_tree.insert("", tk.END, iid="comfyui", values=values, tags=(tag,))

        self._async(self.app.images.status, done)

    def generate_image(self) -> None:
        if not self.current_project_id:
            return
        prompt = self.image_prompt.get("1.0", tk.END).strip()
        if not prompt:
            return
        try:
            seed = int(self.image_seed.get()) if self.image_seed.get().strip() else None
            project = self.app.get_project(self.current_project_id)
            task = self.app.images.launch(
                {
                    "prompt": prompt,
                    "negative": self.image_negative.get("1.0", tk.END).strip(),
                    "checkpoint": self.image_checkpoint.get().strip(),
                    "width": int(self.image_width.get()),
                    "height": int(self.image_height.get()),
                    "steps": int(self.image_steps.get()),
                    "seed": seed,
                },
                project,
                self.current_conversation_id,
            )
        except Exception as error:
            self._show_error(error)
            return
        self._set_status(f"繪圖進行中 · {task['id'][-8:]}")
        self.tabs.select(self.agents_tab)

    def toggle_adaptive(self) -> None:
        try:
            self.app.update_settings(
                {
                    "adaptive_performance": self.adaptive_var.get(),
                    "performance_memory_threshold": 90,
                }
            )
        except Exception as error:
            self._show_error(error)
            return
        self._set_status(
            "效能加速已啟用 · 插電且記憶體低於門檻時加速；記憶體偏高時自動降載"
            if self.adaptive_var.get()
            else "效能加速已關閉"
        )

    def unlock_full_access(self) -> None:
        phrase = simpledialog.askstring(
            "解鎖完整系統權限",
            f"請輸入確認文字：{FULL_ACCESS_PHRASE}",
            show="*",
            parent=self.root,
        )
        if phrase is None:
            return
        if phrase.strip() != FULL_ACCESS_PHRASE:
            self._show_error(PermissionError("確認文字不正確。"))
            return
        if os.name == "nt":
            try:
                is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
            except (AttributeError, OSError):
                is_admin = False
            if not is_admin:
                script = (
                    Path(sys.executable).resolve().parent / "start.ps1"
                    if getattr(sys, "frozen", False)
                    else Path(__file__).resolve().parent / "start.ps1"
                )
                if not script.is_file():
                    self._show_error(PermissionError("找不到 start.ps1，無法啟動 UAC 完整權限工作階段。"))
                    return
                if messagebox.askyesno(
                    "需要 UAC",
                    "完整系統權限必須由 Windows UAC 核准。現在重新啟動 AI Hub 嗎？",
                    parent=self.root,
                ):
                    subprocess.Popen(
                        [
                            "powershell.exe",
                            "-NoProfile",
                            "-ExecutionPolicy",
                            "Bypass",
                            "-File",
                            str(script),
                            "-Elevate",
                            "-MaxControl",
                        ],
                        cwd=str(script.parent),
                    )
                    self._set_status("已要求 UAC；目前工作階段將關閉。")
                    self.root.after(100, self.close)
                return
        try:
            self.app.unlock_full_access(phrase, minutes=30)
        except Exception as error:
            self._show_error(error)
            return
        self.permission_combo["values"] = ("full", "workspace", "observe")
        self.permission_var.set("full")
        self._set_status("完整控制已解鎖 · 本次工作階段 30 分鐘")

    def lock_full_access(self) -> None:
        try:
            self.app.lock_full_access()
        except Exception as error:
            self._show_error(error)
            return
        self.permission_combo["values"] = ("workspace", "observe")
        self.permission_var.set("workspace")
        self._set_status("完整控制已鎖定 · 已返回工作區權限")

    def toggle_crawler(self) -> None:
        try:
            self.app.update_settings({"crawler_enabled": self.crawler_var.get()})
        except Exception as error:
            self._show_error(error)
            return
        self._set_status(
            "本機研究已啟用：自動擷取指令中的公開網址並遵守 robots.txt"
            if self.crawler_var.get()
            else "本機自動研究已停用"
        )

    def refresh_system(self) -> None:
        try:
            snapshot = self.app.hardware.snapshot()
        except Exception as error:
            self._set_status(f"系統狀態檢查失敗 · {error}")
            return
        memory = snapshot.get("memory") or {}
        disk = snapshot.get("disk") or {}
        power = snapshot.get("power") or {}
        try:
            admin = bool(ctypes.windll.shell32.IsUserAnAdmin()) if os.name == "nt" else False
        except OSError:
            admin = False
        unsafe_cli = bool(self.app.settings.get("unsafe_full_cli", False)) or os.environ.get(
            "AI_HUB_UNSAFE_FULL_CLI"
        ) == "1"
        access = (
            "MAX-CLI"
            if self.app.full_access_unlocked() and unsafe_cli
            else ("FULL" if self.app.full_access_unlocked() else "WORKSPACE")
        )
        access_label = (
            "最高控制"
            if access == "MAX-CLI"
            else ("完整控制" if access == "FULL" else "工作區權限")
        )
        self.header_access.set(access_label)
        boost = "效能加速" if snapshot.get("performance_boost_active") else "一般模式"
        power_label = "已接電源" if power.get("ac_connected") else "電池供電"
        identity_label = "管理員" if admin else "一般使用者"
        self.header_state.set(
            f"CPU {snapshot.get('cpu_percent', 0):.0f}% · 記憶體 {memory.get('percent', 0)}% · "
            f"可用磁碟 {disk.get('free_gb', 0):.1f} GB · {power_label} · "
            f"{identity_label} · {access_label} · {boost}"
        )
        dashboard_snapshot = getattr(self, "_set_dashboard_snapshot", None)
        if callable(dashboard_snapshot):
            dashboard_snapshot(snapshot)

    def force_refresh(self) -> None:
        self.message_signature = None
        self.task_signature = None
        self.refresh_messages()
        self.refresh_tasks()
        self._reload_projects()
        self.refresh_providers(True)
        self.refresh_models()
        self.reload_schedules()
        self.refresh_comfy()
        self.refresh_system()

    def _refresh_loop(self) -> None:
        if self.closing:
            return
        self._tick += 1
        try:
            self.refresh_messages()
            self.refresh_tasks()
            if self._tick % 2 == 0:
                self.refresh_system()
            if self._tick % 20 == 0:
                self.reload_schedules()
            if self._tick % 30 == 0:
                self.refresh_providers(True)

            # Dynamic pulsating live header indicator
            spinners = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
            pulse_dots = ["🟢", "●", "🟢", "●"]
            spin = spinners[self._tick % len(spinners)]
            pulse = pulse_dots[self._tick % len(pulse_dots)]
            now_time = datetime.now().strftime("%H:%M:%S")

            active = self.app.database.list_tasks(active_only=True, limit=10)
            if active:
                t_title = str(active[0].get("title", "運算中"))[:15]
                self.header_state.set(f"{spin} 雙 AI 協作運算中 · 正在執行 {len(active)} 項工作（{t_title}）· {now_time}")
                if hasattr(self, "mascot_stage"):
                    self.mascot_stage.set_activity(True, [t.get("provider_id") for t in active])
            else:
                self.header_state.set(f"{pulse} 本機就緒 · 雙 AI 即時監控中 · {now_time}")
                if hasattr(self, "mascot_stage"):
                    self.mascot_stage.set_activity(False, [])
        except Exception as error:
            self._set_status(f"重新整理失敗 · {error}")
        self.root.after(500, self._refresh_loop)

    def close(self) -> None:
        active = self.app.database.list_tasks(active_only=True, limit=100)
        if active and not messagebox.askyesno(
            "關閉 AI Hub",
            f"目前有 {len(active)} 個工作仍在執行。關閉會停止這些工作與排程，確定嗎？",
            icon="warning",
            parent=self.root,
        ):
            return
        self.closing = True
        for task in active:
            self.app.tasks.cancel(task["id"])
        self.app.stop()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> int:
    args = parse_args()
    max_control = _max_control_requested(args)
    if os.name == "nt":
        dpi_context_set = False
        try:
            set_dpi_context = ctypes.windll.user32.SetProcessDpiAwarenessContext
            set_dpi_context.argtypes = [ctypes.c_void_p]
            set_dpi_context.restype = ctypes.c_bool
            dpi_context_set = bool(
                set_dpi_context(ctypes.c_void_p(-4))
            )
        except (AttributeError, OSError, TypeError):
            pass
        if not dpi_context_set:
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except (AttributeError, OSError):
                pass
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AIHub.Local.ControlDeck")
        except (AttributeError, OSError):
            pass
    root = (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent
    )
    if max_control and os.name == "nt" and not _is_windows_admin():
        if _relaunch_as_admin(root):
            return 0
        print(
            "AI Hub 需要 Windows 系統管理員權限才能啟用 Full / MaxControl；"
            "若要略過 UAC，請使用 --safe-mode。",
            file=sys.stderr,
        )
        return 1

    app = AIHubApplication(root)
    if args.safe_mode and not args.max_control:
        app.lock_full_access()
        app.update_settings({"permission_mode": "workspace", "unsafe_full_cli": False})
    if args.self_test:
        if max_control:
            app.unlock_full_access(FULL_ACCESS_PHRASE, 240)
        payload = {
            "native_ui": "tkinter",
            "tk_version": tk.TkVersion,
            "fts5": bool(getattr(app.database, "_fts_enabled", False)),
            "full_access": app.full_access_unlocked(),
            "project_count": len(app.database.list_projects()),
            "conversation_count": len(app.database.list_conversations()),
            "search_probe": len(app.database.search("AI Hub", 5)),
        }
        print(json.dumps(payload, ensure_ascii=False))
        app.stop()
        return 0
    AIHubDesktop(app, max_control=max_control).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
