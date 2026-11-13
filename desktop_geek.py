from __future__ import annotations

"""Minimal native desktop skin for AI Hub.

The functional implementation stays in desktop.py.  This entry point replaces the
native window class with a polished local-only desktop surface and adds convenient
launchers for the bundled Codex/Gemini CLIs.  PyInstaller builds this file as the
main AIHub.exe entry point.
"""

import os
import queue
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any

import tkinter as tk
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import desktop as native
from ai_hub.cli_discovery import scan_local_ai_clis
from ai_hub.cli_usage import query_codex_usage
from ai_hub.mascot_stage import MascotStage


# Minimal white palette with restrained sage accents. The base implementation
# resolves these module globals at runtime so every functional tab inherits it.
PALETTE = {
    "BG": "#F4F5F7",
    "PANEL": "#FFFFFF",
    "PANEL_2": "#F5F6F7",
    "EDGE": "#E2E5E8",
    "CYAN": "#315DD8",
    "GREEN": "#315DD8",
    "PURPLE": "#74658A",
    "TEXT": "#252A30",
    "MUTED": "#626A73",
    "WARN": "#8B6336",
    "DANGER": "#A45150",
    "INPUT_BG": "#FFFFFF",
    "SELECT_BG": "#E9EEFC",
    "DEEP": "#FFFFFF",
    "SIDEBAR": "#FFFFFF",
    "HEADER": "#FFFFFF",
    "HOVER": "#F0F2F3",
    "GRID": "#EAECED",
    "RING": "#E8EAEC",
    "TERM_FG": "#34483A",
    "TERM_SELECTION": "#E4EEE7",
    "TERM_SELECTION_FG": "#28382E",
    "ACCENT_SOFT": "#E9EEFC",
    "ACCENT_BORDER": "#D6E2D9",
    "GREEN_SOFT": "#E9EEFC",
    "GREEN_BORDER": "#D5E2D7",
    "DANGER_SOFT": "#F8EEEE",
    "DANGER_BORDER": "#EBDADA",
    "CLI_BG": "#F4F6F5",
    "CLI_BORDER": "#E0E6E2",
    "LINE_BG": "#84A1C5",
    "LINE_USER_BG": "#85E249",
    "LINE_USER_BORDER": "#72C63E",
    "LINE_ASSISTANT_BG": "#FFFFFF",
    "LINE_ASSISTANT_BORDER": "#D8E2EC",
    "LINE_SYSTEM_BG": "#4A627B",
    "LINE_SYSTEM_FG": "#FFFFFF",
}
LINE_BG = "#84A1C5"
LINE_USER_BG = "#85E249"
LINE_USER_BORDER = "#72C63E"
LINE_ASSISTANT_BG = "#FFFFFF"
LINE_ASSISTANT_BORDER = "#D8E2EC"
LINE_SYSTEM_BG = "#4A627B"
LINE_SYSTEM_FG = "#FFFFFF"

for name, value in PALETTE.items():
    setattr(native, name, value)

BG = PALETTE["BG"]
PANEL = PALETTE["PANEL"]
PANEL_2 = PALETTE["PANEL_2"]
EDGE = PALETTE["EDGE"]
CYAN = PALETTE["CYAN"]
GREEN = PALETTE["GREEN"]
PURPLE = PALETTE["PURPLE"]
TEXT = PALETTE["TEXT"]
MUTED = PALETTE["MUTED"]
WARN = PALETTE["WARN"]
DANGER = PALETTE["DANGER"]
INPUT_BG = PALETTE["INPUT_BG"]
SELECT_BG = PALETTE["SELECT_BG"]
DEEP = PALETTE["DEEP"]
SIDEBAR = PALETTE["SIDEBAR"]
HEADER = PALETTE["HEADER"]
HOVER = PALETTE["HOVER"]
GRID = PALETTE["GRID"]
RING = PALETTE["RING"]
TERM_FG = PALETTE["TERM_FG"]
TERM_SELECTION = PALETTE["TERM_SELECTION"]
TERM_SELECTION_FG = PALETTE["TERM_SELECTION_FG"]
ACCENT_SOFT = PALETTE["ACCENT_SOFT"]
ACCENT_BORDER = PALETTE["ACCENT_BORDER"]
GREEN_SOFT = PALETTE["GREEN_SOFT"]
GREEN_BORDER = PALETTE["GREEN_BORDER"]
DANGER_SOFT = PALETTE["DANGER_SOFT"]
DANGER_BORDER = PALETTE["DANGER_BORDER"]
CLI_BG = PALETTE["CLI_BG"]
CLI_BORDER = PALETTE["CLI_BORDER"]

BaseDesktop = native.AIHubDesktop


class GeekDesktop(BaseDesktop):
    """Refined native-only operator deck with first-class local CLI access."""

    def __init__(self, app: native.AIHubApplication, max_control: bool = False):
        self._cpu_history: deque[tuple[float, float]] = deque(maxlen=90)
        self._memory_history: deque[tuple[float, float]] = deque(maxlen=90)
        self._dashboard_tasks: list[dict[str, Any]] = []
        self._dashboard_task_signature: tuple[Any, ...] | None = None
        self._dashboard_canvases: dict[str, tk.Canvas] = {}
        self._dashboard_kpis: dict[str, tuple[tk.StringVar, tk.StringVar]] = {}
        self._dashboard_live_var: tk.StringVar | None = None
        self._dashboard_last_sample = 0.0
        self._cli_usage_query_running = False
        self._cli_usage_timer: str | None = None
        self._cli_usage_refresh_button: ttk.Button | None = None
        self._cli_usage_checked_var: tk.StringVar | None = None
        self._gemini_usage_hint_var: tk.StringVar | None = None
        self._cli_usage_windows: dict[str, dict[str, Any]] = {}
        self._cli_scan_dialog: tk.Toplevel | None = None
        self._cli_scan_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._cli_scan_cancel: threading.Event | None = None
        self._cli_scan_running = False
        self._cli_scan_poll_after: str | None = None
        self._cli_scan_button: ttk.Button | None = None
        self._cli_scan_cancel_button: ttk.Button | None = None
        self._cli_scan_progress: ttk.Progressbar | None = None
        self._cli_scan_status: tk.StringVar | None = None
        self._cli_scan_summary: tk.StringVar | None = None
        self._cli_scan_tree: ttk.Treeview | None = None
        self._last_files_open_animation_at = 0.0
        self._account_refresh_running = False
        self._last_account_focus_refresh = 0.0
        self._cli_account_snapshots: dict[str, dict[str, Any]] = {}
        self._cli_account_combos: dict[str, ttk.Combobox] = {}
        self._cli_account_state_vars: dict[str, tk.StringVar] = {}
        self._cli_account_label_inputs: dict[str, tk.StringVar] = {}
        self._cli_account_options: dict[str, dict[str, str]] = {}
        self._cli_account_activate_buttons: dict[str, ttk.Button] = {}
        self._cli_account_pending: dict[str, str] = {}
        self._window_icon_image: tk.PhotoImage | None = None
        super().__init__(app, max_control=max_control)
        self.root.title("AI Hub")
        self.root.bind("<FocusIn>", self._refresh_cli_accounts_after_login, add="+")
        self.root.after(2200, self.refresh_cli_account_status)
        self.root.after(1500, self.refresh_cli_usage)

    def _on_notebook_tab_changed(self, _event: tk.Event | None = None) -> None:
        if self.tabs.select() == str(self.overview_tab):
            for canvas in self._dashboard_canvases.values():
                self._redraw_dashboard_chart(canvas)
        try:
            if self.tabs.index("current") != self.tabs.index(self.files_tab):
                return
        except tk.TclError:
            return
        self._play_files_open_animation()

    def open_cli_account_manager(self) -> None:
        """Show account controls in the CLI workspace instead of a blocking splash."""
        self.tabs.select(self.terminal_tab)
        self.refresh_cli_account_status()

    def _refresh_cli_accounts_after_login(self, _event: tk.Event | None = None) -> None:
        if not self._cli_account_pending:
            return
        now = time.monotonic()
        if now - self._last_account_focus_refresh < 2.0:
            return
        self._last_account_focus_refresh = now
        self.root.after(400, self.refresh_cli_account_status)

    def google_unified_login(self) -> None:
        # Kept as a compatibility callback for older controls. There is no unified
        # Google authorization flow; the CLI tab starts each vendor's official login.
        self.open_cli_account_manager()

    def open_cli_login(self, provider_id: str) -> None:
        self.open_cli_account_manager()
        provider = str(provider_id or "").lower().strip()
        if provider in self._cli_account_label_inputs:
            self._start_cli_account_login(provider)

    @staticmethod
    def _cli_account_status_text(provider: str, account: dict[str, Any] | None) -> str:
        if not account:
            return "狀態尚未載入"
        label = str(account.get("label") or "帳號")
        identity = str(account.get("identity") or "").strip()
        if identity == label:
            identity = ""
        state = str(account.get("state") or "unknown")
        suffix = f" · {identity}" if identity else ""
        if state == "missing_cli":
            return f"CLI 未安裝 · {label}"
        if provider == "codex":
            return f"{'已登入' if state == 'authenticated' else '尚未登入'} · {label}{suffix}"
        if state == "credentials_present":
            return f"偵測到本機憑證，服務授權未驗證 · {label}{suffix}"
        return f"尚未偵測到登入憑證 · {label}"

    def _active_account_summary(self) -> str:
        pieces: list[str] = []
        for provider, title in (("codex", "Codex"), ("gemini", "Gemini")):
            snapshot = self._cli_account_snapshots.get(provider) or {}
            active_id = snapshot.get("active_profile_id")
            accounts = snapshot.get("accounts") or []
            active = next((item for item in accounts if item.get("id") == active_id), None)
            if active is None:
                pieces.append(f"{title}：狀態檢查中")
                continue
            state = str(active.get("state") or "")
            identity = str(active.get("identity") or "").strip()
            if identity == str(active.get("label") or ""):
                identity = ""
            if provider == "codex":
                status = "CLI 未安裝" if state == "missing_cli" else (
                    "已登入" if state == "authenticated" else "未登入"
                )
            else:
                status = "CLI 未安裝" if state == "missing_cli" else (
                    "憑證已偵測（授權未驗證）" if state == "credentials_present" else "未登入"
                )
            pieces.append(f"{title}：{status}" + (f" · {identity}" if identity else ""))
        return "　｜　".join(pieces)

    def _selected_cli_account(self, provider: str) -> dict[str, Any] | None:
        combo = self._cli_account_combos.get(provider)
        options = self._cli_account_options.get(provider) or {}
        if combo is None:
            return None
        selected_id = options.get(combo.get())
        snapshot = self._cli_account_snapshots.get(provider) or {}
        return next(
            (item for item in snapshot.get("accounts", []) if item.get("id") == selected_id),
            None,
        )

    def _update_cli_account_controls(self) -> None:
        for provider, button in self._cli_account_activate_buttons.items():
            account = self._selected_cli_account(provider)
            state = str((account or {}).get("state") or "")
            enabled = state == "authenticated" if provider == "codex" else state == "credentials_present"
            button.configure(state=tk.NORMAL if enabled else tk.DISABLED)
            if provider in self._cli_account_state_vars:
                self._cli_account_state_vars[provider].set(
                    self._cli_account_status_text(provider, account)
                )

    def refresh_cli_account_status(self) -> None:
        if self._account_refresh_running or self.closing:
            return
        self._account_refresh_running = True
        self._set_status("正在讀取 Codex 與 Gemini CLI 帳號狀態…")

        def failed(error: Exception) -> None:
            self._account_refresh_running = False
            self.account_summary_var.set("CLI 帳號狀態暫時無法取得")
            self._set_status(f"CLI 帳號狀態讀取失敗 · {error}")

        self._async(
            self.app.accounts.cli_status,
            success=self._apply_cli_account_status,
            failure=failed,
        )

    def _apply_cli_account_status(self, snapshot: dict[str, Any]) -> None:
        self._account_refresh_running = False
        self._cli_account_snapshots = snapshot
        pending_summaries: list[str] = []
        for provider, combo in self._cli_account_combos.items():
            provider_snapshot = snapshot.get(provider) or {}
            accounts = provider_snapshot.get("accounts") or []
            options: dict[str, str] = {}
            values: list[str] = []
            display_by_id: dict[str, str] = {}
            for account in accounts:
                account_id = str(account.get("id") or "")
                label = str(account.get("label") or "帳號")
                identity = str(account.get("identity") or "").strip()
                if identity == label:
                    identity = ""
                display = f"{label} · {identity}" if identity else label
                if account.get("active"):
                    display += "（使用中）"
                values.append(display)
                options[display] = account_id
                display_by_id[account_id] = display
            self._cli_account_options[provider] = options
            combo.configure(values=values)
            preferred_id = self._cli_account_pending.get(provider)
            if preferred_id not in display_by_id:
                preferred_id = str(provider_snapshot.get("active_profile_id") or "default")
            if preferred_id not in display_by_id and accounts:
                preferred_id = str(accounts[0].get("id") or "")
            if preferred_id in display_by_id:
                combo.set(display_by_id[preferred_id])
            elif values:
                combo.current(0)

            pending = self._cli_account_pending.get(provider)
            pending_account = next(
                (item for item in accounts if item.get("id") == pending), None
            )
            if pending_account and (
                pending_account.get("state") == "authenticated"
                or (provider == "gemini" and pending_account.get("state") == "credentials_present")
            ):
                pending_name = pending_account.get("identity") or pending_account.get("label")
                pending_summaries.append(f"新登入 {provider.title()}：{pending_name}（待切換）")
                self._set_status(
                    f"已讀取新帳號：{pending_name}。"
                    "按「切換使用」即可套用；Gemini 憑證仍需由 CLI 實際驗證。"
                )
            self._update_cli_account_controls()
        summary = self._active_account_summary()
        if pending_summaries:
            summary += "　｜　" + "　｜　".join(pending_summaries)
        self.account_summary_var.set(summary)
        if not pending_summaries:
            self._set_status("CLI 帳號狀態已更新。")

    def _start_cli_account_login(self, provider: str) -> None:
        label_var = self._cli_account_label_inputs.get(provider)
        label = label_var.get().strip() if label_var else ""
        if not label:
            label = "Codex 帳號" if provider == "codex" else "Gemini 帳號"
        self._set_status(f"正在開啟 {provider.title()} 官方 CLI 登入視窗…")

        def started(result: dict[str, Any]) -> None:
            self._cli_account_pending[provider] = str(result.get("profile_id") or "")
            note = (
                "已開啟 Gemini CLI。個人 Google 帳號的 Gemini CLI 服務已停止；企業帳號或 API 金鑰仍可用。"
                if provider == "gemini"
                else "已開啟 Codex 官方登入視窗。"
            )
            self._set_status(note + " 完成登入後按「重新整理帳號」。")
            self.root.after(1500, self.refresh_cli_account_status)

        self._async(
            lambda: self.app.start_cli_account_login({"provider": provider, "label": label}),
            success=started,
        )

    def _activate_selected_cli_account(self, provider: str) -> None:
        account = self._selected_cli_account(provider)
        if not account:
            self._set_status("請先選取帳號。")
            return
        def activated(_result: dict[str, Any]) -> None:
            self._cli_account_pending.pop(provider, None)
            self.refresh_cli_account_status()

        self._async(
            lambda: self.app.activate_cli_account(
                {"provider": provider, "profile_id": str(account.get("id") or "")}
            ),
            success=activated,
        )

    def _build_cli_account_panel(self, tab: ttk.Frame) -> None:
        panel = ttk.Frame(tab, style="Card.TFrame", padding=(12, 8))
        panel.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 6))
        panel.grid_columnconfigure(0, weight=1)
        heading = ttk.Frame(panel, style="Card.TFrame")
        heading.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        heading.grid_columnconfigure(0, weight=1)
        ttk.Label(heading, text="CLI 帳號", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Button(
            heading, text="重新整理帳號", style="Ghost.TButton",
            command=self.refresh_cli_account_status,
        ).grid(row=0, column=1, sticky="e")

        providers = (("codex", "Codex CLI"), ("gemini", "Gemini CLI"))
        for column, (provider, title) in enumerate(providers):
            panel.grid_columnconfigure(column, weight=1, uniform="cli-account")
            card = ttk.Frame(panel, style="Panel2.TFrame", padding=(8, 6))
            card.grid(row=1, column=column, sticky="nsew", padx=(0 if column == 0 else 6, 0))
            card.grid_columnconfigure(0, weight=1)
            ttk.Label(card, text=title, style="Metric.TLabel").grid(row=0, column=0, sticky="w")
            state_var = tk.StringVar(value="狀態尚未載入")
            ttk.Label(
                card, textvariable=state_var, style="Muted.TLabel", anchor="w",
                wraplength=520,
            ).grid(row=1, column=0, sticky="ew", pady=(2, 4))
            combo = ttk.Combobox(card, state="readonly", width=24)
            combo.grid(row=2, column=0, sticky="ew", pady=(0, 4))
            combo.bind("<<ComboboxSelected>>", lambda _event: self._update_cli_account_controls())
            self._cli_account_combos[provider] = combo
            self._cli_account_state_vars[provider] = state_var
            actions = ttk.Frame(card, style="Panel2.TFrame")
            actions.grid(row=3, column=0, sticky="ew")
            actions.grid_columnconfigure(0, weight=1)
            label_var = tk.StringVar(value=f"新增 {title.removesuffix(' CLI')} 帳號")
            self._cli_account_label_inputs[provider] = label_var
            ttk.Entry(actions, textvariable=label_var, width=16).grid(row=0, column=0, sticky="ew", padx=(0, 4))
            ttk.Button(
                actions, text="新增登入", style="Accent.TButton", width=9,
                command=lambda selected=provider: self._start_cli_account_login(selected),
            ).grid(row=0, column=1, padx=(0, 4))
            activate = ttk.Button(
                actions, text="切換使用", style="Green.TButton", width=9,
                command=lambda selected=provider: self._activate_selected_cli_account(selected),
                state=tk.DISABLED,
            )
            activate.grid(row=0, column=2)
            self._cli_account_activate_buttons[provider] = activate

        ttk.Label(
            panel,
            text="請在各自官方 CLI 視窗完成登入，完成後切回 AI Hub 會自動更新帳號；AI Hub 不會共用或複製憑證。Gemini CLI 個人帳號服務已於 2026/6/18 停止，企業帳號或付費 API 金鑰仍可使用。",
            style="Muted.TLabel", wraplength=1200, justify=tk.LEFT,
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(5, 0))

    def _on_notebook_pointer_release(self, event: tk.Event) -> None:
        try:
            clicked_index = self.tabs.index(f"@{event.x},{event.y}")
            files_index = self.tabs.index(self.files_tab)
        except tk.TclError:
            return
        if clicked_index == files_index:
            self.root.after_idle(self._play_files_open_animation)

    def _play_files_open_animation(self) -> None:
        try:
            if self.tabs.tab(self.tabs.select(), "text") != "檔案":
                return
        except tk.TclError:
            return
        now = time.monotonic()
        if now - self._last_files_open_animation_at < 0.9:
            return
        self._last_files_open_animation_at = now
        self._set_status("正在展開專案檔案")
        providers = self._selected_provider_ids()
        if not providers:
            providers = [provider for provider, variable in self.provider_vars.items() if variable.get()]
        if not providers:
            providers = ["codex", "gemini"]
        self.play_3d_animation(
            "open_file",
            "開啟專案檔案艙",
            "目前選取的 AI 正在展開檔案視景",
            providers=providers,
        )

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=TEXT, font=("Microsoft JhengHei UI", 10))
        style.configure("TFrame", background=BG)
        style.configure("Header.TFrame", background=HEADER)
        style.configure("Sidebar.TFrame", background=SIDEBAR)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("Panel2.TFrame", background=PANEL_2)
        style.configure("Card.TFrame", background=PANEL, bordercolor=EDGE, relief="flat")
        style.configure("TLabel", background=BG, foreground=TEXT)
        style.configure("Panel.TLabel", background=PANEL, foreground=TEXT)
        style.configure("Panel2.TLabel", background=PANEL_2, foreground=TEXT)
        style.configure("Sidebar.TLabel", background=SIDEBAR, foreground=TEXT)
        style.configure("SidebarMuted.TLabel", background=SIDEBAR, foreground=MUTED)
        style.configure("HeaderMuted.TLabel", background=HEADER, foreground=MUTED)
        style.configure("PanelMuted.TLabel", background=PANEL, foreground=MUTED)
        style.configure("Muted.TLabel", background=PANEL_2, foreground=MUTED)
        style.configure("Section.TLabel", background=SIDEBAR, foreground=CYAN, font=("Microsoft JhengHei UI", 9, "bold"))
        style.configure("Title.TLabel", background=HEADER, foreground=TEXT, font=("Microsoft JhengHei UI", 16, "bold"))
        style.configure("BrandAccent.TLabel", background=HEADER, foreground=CYAN, font=("Microsoft JhengHei UI", 16, "bold"))
        style.configure("Metric.TLabel", background=PANEL_2, foreground=CYAN, font=("Cascadia Mono", 10, "bold"))
        style.configure("HeaderMetric.TLabel", background=HEADER, foreground=GREEN, font=("Microsoft JhengHei UI", 9, "bold"))
        style.configure("Hero.TLabel", background=PANEL, foreground=TEXT, font=("Microsoft JhengHei UI", 14, "bold"))
        style.configure("DashboardTitle.TLabel", background=BG, foreground=TEXT, font=("Microsoft JhengHei UI", 19, "bold"))
        style.configure("DashboardSub.TLabel", background=BG, foreground=MUTED, font=("Microsoft JhengHei UI", 9))
        style.configure("DashboardLive.TLabel", background=BG, foreground=GREEN, font=("Microsoft JhengHei UI", 9, "bold"))
        style.configure("ChartTitle.TLabel", background=PANEL, foreground=TEXT, font=("Microsoft JhengHei UI", 11, "bold"))
        style.configure("ChartMeta.TLabel", background=PANEL, foreground=MUTED, font=("Microsoft JhengHei UI", 9))
        style.configure("Kpi.TFrame", background=PANEL_2, bordercolor=EDGE, relief="flat")
        style.configure("KpiTitle.TLabel", background=PANEL_2, foreground=MUTED, font=("Microsoft JhengHei UI", 9, "bold"))
        style.configure("KpiValue.TLabel", background=PANEL_2, foreground=TEXT, font=("Cascadia Mono", 19, "bold"))
        style.configure("KpiMeta.TLabel", background=PANEL_2, foreground=MUTED, font=("Microsoft JhengHei UI", 9))
        style.configure("Quota.Horizontal.TProgressbar", troughcolor=GRID, background=GREEN, bordercolor=EDGE, lightcolor=GREEN, darkcolor=GREEN)

        style.configure("TButton", background=PANEL, foreground=TEXT, bordercolor=EDGE,
                        lightcolor=PANEL, darkcolor=EDGE, focuscolor=CYAN, padding=(12, 8),
                        font=("Microsoft JhengHei UI", 10), relief="flat")
        style.map("TButton", background=[("active", HOVER), ("pressed", SELECT_BG)],
                  foreground=[("disabled", "#92958D")],
                  bordercolor=[("focus", CYAN), ("active", "#C7D3C9")])
        style.configure("Ghost.TButton", background=HEADER, foreground=MUTED, bordercolor=EDGE, padding=(10, 6))
        style.map("Ghost.TButton", background=[("active", HOVER)], foreground=[("active", TEXT)])
        style.configure("Accent.TButton", background=ACCENT_SOFT, foreground=CYAN, bordercolor=ACCENT_BORDER, padding=(11, 7))
        style.map("Accent.TButton", background=[("active", SELECT_BG), ("pressed", "#DCE8E0")])
        style.configure("Green.TButton", background=GREEN_SOFT, foreground=GREEN, bordercolor=GREEN_BORDER, padding=(11, 7))
        style.map("Green.TButton", background=[("active", "#E3ECE5"), ("pressed", "#DCE8E0")])
        style.configure("Danger.TButton", background=DANGER_SOFT, foreground=DANGER, bordercolor=DANGER_BORDER, padding=(11, 7))
        style.map("Danger.TButton", background=[("active", "#F2E4E3")])
        style.configure("Cli.TButton", background=CLI_BG, foreground=CYAN, bordercolor=CLI_BORDER, padding=(11, 7), font=("Microsoft JhengHei UI", 9, "bold"))
        style.map("Cli.TButton", background=[("active", HOVER)], foreground=[("active", TEXT)])

        style.configure("TEntry", fieldbackground=INPUT_BG, foreground=TEXT, insertcolor=CYAN, bordercolor=EDGE, padding=8)
        style.map("TEntry", bordercolor=[("focus", CYAN)])
        style.configure("TCombobox", fieldbackground=INPUT_BG, background=INPUT_BG, foreground=TEXT, arrowcolor=CYAN, bordercolor=EDGE, padding=6)
        style.map("TCombobox", fieldbackground=[("readonly", PANEL)], foreground=[("readonly", TEXT)], bordercolor=[("focus", CYAN)])
        style.configure("TCheckbutton", background=PANEL, foreground=TEXT, indicatorcolor="#E5E8E9", padding=4)
        style.map("TCheckbutton", indicatorcolor=[("selected", GREEN)], foreground=[("disabled", MUTED)])
        style.configure("Sidebar.TCheckbutton", background=SIDEBAR, foreground=TEXT, indicatorcolor="#E5E8E9", padding=4)
        style.map("Sidebar.TCheckbutton", indicatorcolor=[("selected", GREEN)], foreground=[("disabled", MUTED)])

        style.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=TEXT,
                        bordercolor=EDGE, rowheight=36, font=("Microsoft JhengHei UI", 10))
        style.configure("Treeview.Heading", background=PANEL_2, foreground=CYAN, bordercolor=EDGE,
                        font=("Microsoft JhengHei UI", 9, "bold"), padding=(7, 8))
        style.map("Treeview", background=[("selected", SELECT_BG)], foreground=[("selected", TEXT)])
        style.map("Treeview.Heading", background=[("active", HOVER)])
        style.configure("TNotebook", background=BG, bordercolor=BG, tabmargins=(8, 8, 8, 0))
        style.configure("TNotebook.Tab", background=SIDEBAR, foreground=MUTED, bordercolor=EDGE,
                        padding=(7, 5), font=("Microsoft JhengHei UI", 9))
        style.map("TNotebook.Tab", background=[("selected", PANEL), ("active", HOVER)],
                  foreground=[("selected", CYAN), ("active", TEXT)], bordercolor=[("selected", EDGE)])
        style.configure("TProgressbar", troughcolor=GRID, background=GREEN, bordercolor=EDGE, lightcolor=GREEN, darkcolor=GREEN)
        style.configure("TLabelframe", background=PANEL, foreground=CYAN, bordercolor=EDGE, relief="solid")
        style.configure("TLabelframe.Label", background=PANEL, foreground=CYAN, font=("Microsoft JhengHei UI", 9, "bold"))
        style.configure("TSeparator", background=EDGE)

        self.root.option_add("*TCombobox*Listbox.background", INPUT_BG)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", SELECT_BG)
        self.root.option_add("*TCombobox*Listbox.selectForeground", TEXT)

    def _build_shell(self) -> None:
        self.root.configure(bg=BG)
        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_rowconfigure(1, weight=1)
        self._build_header()

        content = tk.PanedWindow(
            self.root,
            orient=tk.HORIZONTAL,
            bg=EDGE,
            sashwidth=2,
            borderwidth=0,
            sashrelief=tk.FLAT,
            showhandle=False,
        )
        content.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 0))
        available_width = min(1540, max(600, self.root.winfo_screenwidth() - 24))
        sidebar_width = min(260, max(180, int(available_width * 0.27)))
        workspace_min_width = max(400, available_width - sidebar_width - 90)
        self._sidebar_width = sidebar_width
        sidebar = ttk.Frame(content, style="Sidebar.TFrame", width=sidebar_width)
        self.main = ttk.Frame(content, style="TFrame")
        content.add(sidebar, minsize=sidebar_width, width=sidebar_width)
        content.add(self.main, minsize=workspace_min_width)
        self._build_sidebar(sidebar)
        self._build_workspace(self.main)

        self.status_var = tk.StringVar(value="正在準備本機工作台…")
        status = tk.Label(
            self.root,
            textvariable=self.status_var,
            bg=HEADER,
            fg=MUTED,
            anchor="w",
            padx=16,
            pady=7,
            font=("Microsoft JhengHei UI", 9),
            highlightthickness=1,
            highlightbackground=EDGE,
        )
        status.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 8))

    def _build_header(self) -> None:
        self._cli_mascot_images = {}
        header = ttk.Frame(self.root, style="Header.TFrame", padding=(20, 10))
        header.grid(row=0, column=0, sticky="ew", padx=8, pady=(8, 0))
        header.grid_columnconfigure(1, weight=1)
        ttk.Label(header, text="AI Hub", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        self.header_state = tk.StringVar(value="本機工作空間")
        self.account_summary_var = tk.StringVar(value="帳號狀態 · 正在檢查")
        self.header_access = tk.StringVar(value="完整控制" if self.app.full_access_unlocked() else "工作區權限")
        ttk.Button(header, text="Codex", command=lambda: self.quick_switch_model("codex")).grid(row=0, column=2, padx=3)
        ttk.Button(header, text="Gemini", command=lambda: self.quick_switch_model("gemini")).grid(row=0, column=3, padx=3)
        ttk.Button(header, text="雙 AI", command=lambda: self.quick_switch_model("dual")).grid(row=0, column=4, padx=3)
        ttk.Button(header, text="帳號", command=self.open_cli_account_manager).grid(row=0, column=5, padx=(12, 0))

    def _cloud_sync_start_dir(self) -> str:
        candidates = [
            os.environ.get("OneDriveCommercial"),
            os.environ.get("OneDriveConsumer"),
            os.environ.get("OneDrive"),
            os.environ.get("DROPBOX"),
        ]
        home = Path.home()
        candidates.extend(str(home / name) for name in ("OneDrive", "Dropbox", "Google Drive", "iCloudDrive"))
        return next((str(Path(value)) for value in candidates if value and Path(value).is_dir()), str(home))

    def add_cloud_project(self) -> None:
        selected = native.filedialog.askdirectory(
            title="選取雲端同步資料夾（OneDrive／Google Drive／Dropbox）",
            initialdir=self._cloud_sync_start_dir(),
            mustexist=True,
            parent=self.root,
        )
        if not selected:
            return
        try:
            project = self.app.add_project(selected, name=f"雲端 · {Path(selected).name}")
        except Exception as error:
            self._show_error(error)
            return
        self.current_project_id = project["id"]
        self._reload_projects()
        self._set_status(
            f"已加入雲端同步資料夾 · {project['path']} · 使用本機同步目錄，AI Hub 不會自行上傳檔案。"
        )

    def _build_sidebar(self, parent: ttk.Frame) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(4, weight=1)

        identity = ttk.Frame(parent, style="Sidebar.TFrame", padding=(16, 15, 16, 8))
        identity.grid(row=0, column=0, sticky="ew")
        identity.grid_columnconfigure(0, weight=1)
        ttk.Label(identity, text="工作空間", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(identity, text="選擇專案，繼續工作", style="SidebarMuted.TLabel", font=("Microsoft JhengHei UI", 9)).grid(row=1, column=0, sticky="w", pady=(3, 0))
        project_row = ttk.Frame(parent, style="Sidebar.TFrame", padding=(14, 3, 14, 8))
        project_row.grid(row=1, column=0, sticky="ew")
        project_row.grid_columnconfigure(0, weight=1)
        self.project_combo = ttk.Combobox(project_row, state="readonly")
        self.project_combo.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.project_combo.bind("<<ComboboxSelected>>", self._select_project)
        ttk.Button(project_row, text="雲端", width=5, style="Ghost.TButton", command=self.add_cloud_project).grid(row=0, column=1, padx=(0, 4))
        ttk.Button(project_row, text="＋", width=3, style="Ghost.TButton", command=self.add_project).grid(row=0, column=2)

        chat_bar = ttk.Frame(parent, style="Sidebar.TFrame", padding=(16, 8, 14, 6))
        chat_bar.grid(row=2, column=0, sticky="ew")
        chat_bar.grid_columnconfigure(0, weight=1)
        ttk.Label(chat_bar, text="歷史對話", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Button(chat_bar, text="新增", style="Ghost.TButton", command=self.new_conversation).grid(row=0, column=1)

        separator = tk.Frame(parent, bg=EDGE, height=1)
        separator.grid(row=3, column=0, sticky="ew", padx=14)

        tree_wrap = tk.Frame(parent, bg=SIDEBAR)
        tree_wrap.grid(row=4, column=0, sticky="nsew", padx=10, pady=(6, 4))
        tree_wrap.grid_columnconfigure(0, weight=1)
        tree_wrap.grid_rowconfigure(0, weight=1)
        self.conversation_tree = ttk.Treeview(tree_wrap, show="tree", selectmode="browse")
        self.conversation_tree.grid(row=0, column=0, sticky="nsew")
        self.conversation_tree.column("#0", width=max(150, self._sidebar_width - 44), stretch=True)
        self.conversation_tree.bind("<<TreeviewSelect>>", self._select_conversation)

        options = ttk.LabelFrame(parent, text="工作設定", style="TLabelframe", padding=10)
        options.grid(row=5, column=0, sticky="ew", padx=10, pady=(6, 8))
        options.grid_remove()
        self._settings_panel = options
        options.grid_columnconfigure(0, weight=1)
        self.provider_frame = ttk.Frame(options, style="Panel.TFrame")
        self.provider_frame.grid(row=0, column=0, sticky="ew", pady=(0, 3))
        self.provider_frame.grid_remove()
        self.collaboration_var = tk.BooleanVar(value=True)
        self.web_var = tk.BooleanVar(value=bool(self.app.settings.get("web_access", True)))
        self.crawler_var = tk.BooleanVar(value=bool(self.app.settings.get("crawler_enabled", True)))
        self.review_var = tk.BooleanVar(value=bool(self.app.settings.get("auto_peer_review", True)))
        self.adaptive_var = tk.BooleanVar(value=bool(self.app.settings.get("adaptive_performance", False)))
        ttk.Checkbutton(options, text="多 AI 任務編排", variable=self.collaboration_var).grid(row=1, column=0, sticky="w")
        ttk.Checkbutton(options, text="網路搜尋與外部資料", variable=self.web_var).grid(row=2, column=0, sticky="w")
        ttk.Checkbutton(options, text="AI 交叉審查", variable=self.review_var).grid(row=3, column=0, sticky="w")
        ttk.Checkbutton(options, text="研究網址自動索引", variable=self.crawler_var, command=self.toggle_crawler).grid(row=4, column=0, sticky="w")
        ttk.Checkbutton(options, text="自適應資源治理", variable=self.adaptive_var, command=self.toggle_adaptive).grid(row=5, column=0, sticky="w")

        permission_row = ttk.Frame(options, style="Panel.TFrame")
        permission_row.grid(row=6, column=0, sticky="ew", pady=(7, 0))
        permission_row.grid_columnconfigure(1, weight=1)
        ttk.Label(permission_row, text="權限", style="PanelMuted.TLabel", font=("Microsoft JhengHei UI", 9, "bold")).grid(row=0, column=0, padx=(0, 8))
        self.permission_var = tk.StringVar(value="full" if self.app.full_access_unlocked() else "workspace")
        self._permission_labels = {"workspace": "工作區", "observe": "只讀", "full": "完整控制"}
        self.permission_display_var = tk.StringVar(value=self._permission_labels[self.permission_var.get()])
        permission = ttk.Combobox(
            permission_row,
            textvariable=self.permission_display_var,
            values=tuple(self._permission_labels.values()),
            state="readonly",
            width=12,
        )
        permission.bind("<<ComboboxSelected>>", self._select_localized_permission)
        self.permission_var.trace_add("write", self._sync_localized_permission)
        permission.grid(row=0, column=1, sticky="ew")
        self.permission_combo = permission

        footer = ttk.Frame(parent, style="Sidebar.TFrame", padding=(12, 2, 12, 12))
        footer.grid(row=6, column=0, sticky="ew")
        ttk.Button(footer, text="工作設定", command=self._toggle_settings_panel).pack(fill=tk.X, pady=(0, 6))
        ttk.Button(footer, text="CLI 與帳號", style="Cli.TButton", command=self.focus_terminal).pack(fill=tk.X)

    def _toggle_settings_panel(self) -> None:
        if self._settings_panel.winfo_ismapped():
            self._settings_panel.grid_remove()
        else:
            self._settings_panel.grid()

    def _sync_localized_permission(self, *_args: Any) -> None:
        if hasattr(self, "permission_display_var") and self.permission_var.get() in self._permission_labels:
            self.permission_display_var.set(self._permission_labels[self.permission_var.get()])

    def _select_localized_permission(self, _event: tk.Event | None = None) -> None:
        reverse = {label: value for value, label in self._permission_labels.items()}
        selected = reverse.get(self.permission_display_var.get())
        if selected:
            self.permission_var.set(selected)

    def _build_workspace(self, parent: ttk.Frame) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)
        self.tabs = ttk.Notebook(parent)
        self.tabs.grid(row=0, column=0, sticky="nsew", padx=(8, 0), pady=(0, 0))
        self.tabs.bind("<<NotebookTabChanged>>", self._on_notebook_tab_changed)

        self.overview_tab = ttk.Frame(self.tabs)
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
            (self.overview_tab, "總覽"),
            (self.chat_tab, "對話"),
            (self.agents_tab, "任務"),
            (self.files_tab, "檔案"),
            (self.database_tab, "搜尋"),
            (self.terminal_tab, "CLI"),
            (self.models_tab, "模型"),
            (self.integrations_tab, "整合"),
            (self.plugins_tab, "外掛"),
            (self.automation_tab, "排程"),
            (self.draw_tab, "繪圖"),
        ):
            self.tabs.add(frame, text=label)

        self._build_overview_tab()
        self._build_chat_tab()
        BaseDesktop._build_agents_tab(self)
        BaseDesktop._build_files_tab(self)
        BaseDesktop._build_database_tab(self)
        self._build_terminal_tab()
        BaseDesktop._build_models_tab(self)
        BaseDesktop._build_integrations_tab(self)
        BaseDesktop._build_plugins_tab(self)
        BaseDesktop._build_automation_tab(self)
        BaseDesktop._build_draw_tab(self)
        self.tabs.select(self.chat_tab)

    def _build_overview_tab(self) -> None:
        outer_tab = self.overview_tab
        outer_tab.grid_columnconfigure(0, weight=1)
        outer_tab.grid_rowconfigure(0, weight=1)

        self._overview_scroll_canvas = tk.Canvas(
            outer_tab, background=BG, borderwidth=0, highlightthickness=0,
        )
        self._overview_scrollbar = ttk.Scrollbar(
            outer_tab, orient=tk.VERTICAL, command=self._overview_scroll_canvas.yview,
        )
        self._overview_scroll_canvas.configure(yscrollcommand=self._overview_scrollbar.set)
        self._overview_scroll_canvas.grid(row=0, column=0, sticky="nsew")
        self._overview_scrollbar.grid(row=0, column=1, sticky="ns")

        content = ttk.Frame(self._overview_scroll_canvas, style="TFrame")
        content_window = self._overview_scroll_canvas.create_window(
            (0, 0), window=content, anchor="nw",
        )

        def update_scroll_region(_event: tk.Event | None = None) -> None:
            bounds = self._overview_scroll_canvas.bbox("all")
            if bounds:
                self._overview_scroll_canvas.configure(scrollregion=bounds)

        def fit_content_width(event: tk.Event) -> None:
            self._overview_scroll_canvas.itemconfigure(content_window, width=event.width)

        content.bind("<Configure>", update_scroll_region, add="+")
        self._overview_scroll_canvas.bind("<Configure>", fit_content_width, add="+")
        self.root.bind_all("<MouseWheel>", self._on_overview_mousewheel, add="+")
        self.root.bind_all("<Button-4>", self._on_overview_mousewheel, add="+")
        self.root.bind_all("<Button-5>", self._on_overview_mousewheel, add="+")

        tab = content
        tab.grid_columnconfigure(0, weight=3, uniform="overview_top")
        tab.grid_columnconfigure(1, weight=2, uniform="overview_top")
        tab.grid_rowconfigure(2, weight=0, minsize=104)
        tab.grid_rowconfigure(3, weight=3, minsize=250)
        tab.grid_rowconfigure(4, weight=2, minsize=185)

        heading = ttk.Frame(tab, style="TFrame", padding=(14, 12, 14, 7))
        heading.grid(row=0, column=0, columnspan=2, sticky="ew")
        heading.grid_columnconfigure(0, weight=1)
        ttk.Label(heading, text="系統總覽", style="DashboardTitle.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(heading, text="本機狀態 · 即時工作區", style="DashboardSub.TLabel").grid(row=1, column=0, sticky="w", pady=(2, 0))
        self._dashboard_live_var = tk.StringVar(value="即時監測 · 等待資料")
        ttk.Label(heading, textvariable=self._dashboard_live_var, style="DashboardLive.TLabel").grid(row=0, column=1, rowspan=2, sticky="e")

        kpis = ttk.Frame(tab, style="TFrame")
        kpis.grid(row=1, column=0, columnspan=2, sticky="ew", padx=14, pady=(2, 9))
        for column in range(4):
            kpis.grid_columnconfigure(column, weight=1, uniform="overview_kpi")
        for column, (key, label) in enumerate((
            ("cpu", "處理器使用率"),
            ("memory", "記憶體"),
            ("disk", "可用磁碟"),
            ("tasks", "進行中任務"),
        )):
            card = ttk.Frame(kpis, style="Kpi.TFrame", padding=(13, 9))
            card.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 5, 5 if column < 3 else 0))
            ttk.Label(card, text=label, style="KpiTitle.TLabel").pack(anchor="w")
            value = tk.StringVar(value="--")
            meta = tk.StringVar(value="等待即時資料")
            ttk.Label(card, textvariable=value, style="KpiValue.TLabel").pack(anchor="w", pady=(4, 0))
            ttk.Label(card, textvariable=meta, style="KpiMeta.TLabel").pack(anchor="w", pady=(1, 0))
            self._dashboard_kpis[key] = (value, meta)

        self._build_cli_usage_panel(tab)

        self._dashboard_canvases["trend"] = self._chart_card(
            tab, "CPU 與記憶體使用率", "最近兩分鐘 · 即時", row=3, column=0, columnspan=2
        )
        self._dashboard_canvases["tasks"] = self._chart_card(
            tab, "任務狀態", "近期活動", row=4, column=0
        )
        self._dashboard_canvases["durations"] = self._chart_card(
            tab, "任務執行時間", "最近完成", row=4, column=1
        )

    def _on_overview_mousewheel(self, event: tk.Event) -> str | None:
        try:
            if self.tabs.select() != str(self.overview_tab):
                return None
            target = self.root.winfo_containing(event.x_root, event.y_root)
            widget = target
            while widget is not None and widget is not self._overview_scroll_canvas:
                if isinstance(widget, (tk.Text, tk.Listbox, ttk.Treeview)):
                    return None
                widget = getattr(widget, "master", None)
            if widget is not self._overview_scroll_canvas:
                return None

            button = getattr(event, "num", None)
            if button == 4:
                units = -1
            elif button == 5:
                units = 1
            else:
                delta = int(getattr(event, "delta", 0))
                if not delta:
                    return None
                units = -int(delta / 120)
                if units == 0:
                    units = -1 if delta > 0 else 1
            self._overview_scroll_canvas.yview_scroll(units, "units")
            return "break"
        except (AttributeError, tk.TclError):
            return None

    def _build_cli_usage_panel(self, parent: ttk.Frame) -> None:
        panel = tk.Frame(parent, bg=EDGE, padx=1, pady=1)
        panel.grid(row=2, column=0, columnspan=2, sticky="ew", padx=14, pady=(0, 9))
        body = ttk.Frame(panel, style="Panel.TFrame", padding=(12, 7))
        body.pack(fill=tk.BOTH, expand=True)
        for column in range(2):
            body.grid_columnconfigure(column, weight=1, uniform="cli_usage")

        codex = ttk.Frame(body, style="Panel.TFrame")
        codex.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        codex.grid_columnconfigure(0, weight=1)
        codex_header = ttk.Frame(codex, style="Panel.TFrame")
        codex_header.grid(row=0, column=0, sticky="ew")
        codex_header.grid_columnconfigure(0, weight=1)
        ttk.Label(
            codex_header,
            text="Codex CLI · 帳號用量",
            style="ChartTitle.TLabel",
            image=self._cli_mascot_images.get("codex", ""),
            compound=tk.LEFT if "codex" in self._cli_mascot_images else tk.NONE,
        ).grid(row=0, column=0, sticky="w")
        self._cli_usage_refresh_button = ttk.Button(
            codex_header, text="重新整理", style="Ghost.TButton", command=self.refresh_cli_usage
        )
        self._cli_usage_refresh_button.grid(row=0, column=1, sticky="e")
        windows = ttk.Frame(codex, style="Panel.TFrame")
        windows.grid(row=1, column=0, sticky="ew", pady=(3, 0))
        for column in range(2):
            windows.grid_columnconfigure(column, weight=1, uniform="codex_window")
        for column, key in enumerate(("primary", "secondary")):
            cell = ttk.Frame(windows, style="Panel.TFrame")
            cell.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 10, 4 if column == 0 else 0))
            cell.grid_columnconfigure(0, weight=1)
            title = tk.StringVar(value="近 5 小時 · --" if column == 0 else "近 7 天 · --")
            value = tk.StringVar(value="--")
            reset = tk.StringVar(value="等待 CLI 用量資料")
            ttk.Label(cell, textvariable=title, style="ChartMeta.TLabel").grid(row=0, column=0, sticky="w")
            ttk.Label(cell, textvariable=value, style="Metric.TLabel").grid(row=0, column=1, sticky="e", padx=(5, 0))
            bar = ttk.Progressbar(cell, maximum=100, value=0, style="Quota.Horizontal.TProgressbar")
            bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(2, 1))
            ttk.Label(cell, textvariable=reset, style="ChartMeta.TLabel").grid(row=2, column=0, columnspan=2, sticky="w")
            self._cli_usage_windows[key] = {"title": title, "value": value, "reset": reset, "bar": bar}
        self._cli_usage_checked_var = tk.StringVar(value="唯讀 · Codex CLI 用量查詢")
        ttk.Label(codex, textvariable=self._cli_usage_checked_var, style="ChartMeta.TLabel").grid(row=2, column=0, sticky="w", pady=(2, 0))

        gemini = ttk.Frame(body, style="Panel.TFrame")
        gemini.grid(row=0, column=1, sticky="nsew", padx=(12, 0))
        gemini.grid_columnconfigure(0, weight=1)
        gemini.grid_columnconfigure(1, weight=0)
        ttk.Label(
            gemini,
            text="Gemini CLI · 模型用量",
            style="ChartTitle.TLabel",
            image=self._cli_mascot_images.get("gemini", ""),
            compound=tk.LEFT if "gemini" in self._cli_mascot_images else tk.NONE,
        ).grid(row=0, column=0, sticky="w")
        ttk.Button(
            gemini,
            text="查詢模型額度",
            style="Ghost.TButton",
            command=self.open_gemini_usage,
        ).grid(row=0, column=1, sticky="e")
        self._gemini_usage_hint_var = tk.StringVar(value="CLI 互動指令提供額度資料；請在視窗輸入 /stats model。")
        ttk.Label(
            gemini,
            textvariable=self._gemini_usage_hint_var,
            style="ChartMeta.TLabel",
            wraplength=440,
            justify=tk.LEFT,
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(9, 0))

    def refresh_cli_usage(self) -> None:
        if self._cli_usage_query_running or self.closing:
            return
        if self._cli_usage_timer:
            try:
                self.root.after_cancel(self._cli_usage_timer)
            except tk.TclError:
                pass
            self._cli_usage_timer = None
        self._cli_usage_query_running = True
        if self._cli_usage_refresh_button and self._cli_usage_refresh_button.winfo_exists():
            self._cli_usage_refresh_button.configure(state=tk.DISABLED, text="查詢中…")
        if self._cli_usage_checked_var:
            self._cli_usage_checked_var.set("正在透過 Codex CLI 查詢…")

        def work() -> dict[str, Any]:
            workdir = self._current_workdir()
            return query_codex_usage(self.app.paths, workdir)

        self._async(work, success=self._apply_cli_usage, failure=self._apply_cli_usage_error)

    def _apply_cli_usage(self, snapshot: dict[str, Any]) -> None:
        self._cli_usage_query_running = False
        for item in self._cli_usage_windows.values():
            item["title"].set("沒有用量資料")
            item["value"].set("--")
            item["reset"].set("Codex CLI 未回報用量")
            item["bar"].configure(value=0)
        for window in snapshot.get("windows", []):
            key = window.get("key")
            if key not in self._cli_usage_windows:
                continue
            item = self._cli_usage_windows[key]
            remaining = float(window["remaining_percent"])
            window_label = {"5H": "近 5 小時", "7D": "近 7 天"}.get(
                str(window.get("label") or ""), str(window.get("label") or "用量區間")
            )
            item["title"].set(f"{window_label} · 剩餘")
            item["value"].set(f"{remaining:g}%")
            item["bar"].configure(value=remaining)
            reset_at = window.get("resets_at")
            if reset_at:
                reset_text = datetime.fromtimestamp(float(reset_at)).astimezone().strftime("%m/%d %H:%M")
                item["reset"].set(f"重置時間 {reset_text} · 本機時間")
            else:
                item["reset"].set("CLI 未提供重置時間")
        if self._cli_usage_checked_var:
            self._cli_usage_checked_var.set(f"唯讀 · 更新於 {datetime.now().astimezone().strftime('%H:%M:%S')}")
        self._finish_cli_usage_refresh()

    def _apply_cli_usage_error(self, error: Exception) -> None:
        self._cli_usage_query_running = False
        for item in self._cli_usage_windows.values():
            item["title"].set("Codex 用量")
            item["value"].set("--")
            item["reset"].set(str(error))
            item["bar"].configure(value=0)
        if self._cli_usage_checked_var:
            self._cli_usage_checked_var.set("尚無已驗證的 CLI 用量資料")
        self._finish_cli_usage_refresh()

    def _finish_cli_usage_refresh(self) -> None:
        if self._cli_usage_refresh_button and self._cli_usage_refresh_button.winfo_exists():
            self._cli_usage_refresh_button.configure(state=tk.NORMAL, text="重新整理")
        if not self.closing:
            self._cli_usage_timer = self.root.after(300_000, self.refresh_cli_usage)

    def open_gemini_usage(self) -> None:
        self.open_cli_shell("gemini")
        self._set_status("Gemini 用量 · 在新開啟的 CLI 輸入 /stats model 查詢剩餘額度")

    def open_cli_scanner(self) -> None:
        self.play_3d_animation(
            "open_file",
            "開啟本機 CLI 掃描艙",
            "掃描本機磁碟上的 Codex CLI 與 Gemini CLI 啟動檔",
            duration_ms=1050,
            providers=["codex", "gemini"],
        )
        dialog = self._cli_scan_dialog
        if dialog and dialog.winfo_exists():
            dialog.deiconify()
            dialog.lift()
            return

        dialog = tk.Toplevel(self.root)
        self._cli_scan_dialog = dialog
        dialog.title("AI Hub · 本機 CLI 掃描")
        dialog.configure(bg=BG)
        dialog.transient(self.root)
        screen_width = dialog.winfo_screenwidth()
        screen_height = dialog.winfo_screenheight()
        width = min(1180, max(820, screen_width - 100))
        height = min(700, max(520, screen_height - 120))
        dialog.geometry(f"{width}x{height}+{max(0, (screen_width-width)//2)}+{max(0, (screen_height-height)//2)}")
        dialog.minsize(760, 480)
        dialog.grid_columnconfigure(0, weight=1)
        dialog.grid_rowconfigure(3, weight=1)
        dialog.protocol("WM_DELETE_WINDOW", self._close_cli_scanner)

        heading = ttk.Frame(dialog, style="TFrame", padding=(22, 18, 22, 8))
        heading.grid(row=0, column=0, sticky="ew")
        heading.grid_columnconfigure(0, weight=1)
        ttk.Label(
            heading,
            text="AI 命令列工具清單",
            style="DashboardTitle.TLabel",
            image=self._cli_mascot_images.get("pair", ""),
            compound=tk.LEFT if "pair" in self._cli_mascot_images else tk.NONE,
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(heading, text="掃描本機磁碟上的 CLI 啟動檔", style="DashboardSub.TLabel").grid(row=1, column=0, sticky="w", pady=(4, 0))

        actions = ttk.Frame(dialog, style="TFrame", padding=(22, 8, 22, 10))
        actions.grid(row=1, column=0, sticky="ew")
        self._cli_scan_button = ttk.Button(
            actions, text="掃描整台電腦", style="Accent.TButton", command=self._start_cli_scan
        )
        self._cli_scan_button.pack(side=tk.LEFT)
        self._cli_scan_cancel_button = ttk.Button(
            actions, text="取消掃描", style="Ghost.TButton", command=self._cancel_cli_scan, state=tk.DISABLED
        )
        self._cli_scan_cancel_button.pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(actions, text="關閉", style="Ghost.TButton", command=self._close_cli_scanner).pack(side=tk.RIGHT)

        scope = ttk.Label(
            dialog,
            text="掃描本機固定／卸除式磁碟及系統 PATH；略過網路磁碟、Windows 系統、暫存與大型套件快取。只讀啟動檔名稱和位置，不會執行找到的程式。",
            style="PanelMuted.TLabel",
            wraplength=1080,
            justify=tk.LEFT,
        )
        scope.configure(wraplength=max(680, width - 90))
        scope.grid(row=2, column=0, sticky="ew", padx=22, pady=(0, 12))

        results = tk.Frame(dialog, bg=EDGE, padx=1, pady=1)
        results.grid(row=3, column=0, sticky="nsew", padx=22, pady=(0, 10))
        results.grid_columnconfigure(0, weight=1)
        results.grid_rowconfigure(0, weight=1)
        columns = ("tool", "command", "path")
        self._cli_scan_tree = ttk.Treeview(results, columns=columns, show="tree headings", selectmode="browse")
        self._cli_scan_tree.heading("#0", text="")
        self._cli_scan_tree.column("#0", width=34, minwidth=34, stretch=False)
        self._cli_scan_tree.heading("tool", text="AI 工具")
        self._cli_scan_tree.heading("command", text="指令")
        self._cli_scan_tree.heading("path", text="本機路徑")
        self._cli_scan_tree.column("tool", width=200, minwidth=140, stretch=False)
        self._cli_scan_tree.column("command", width=160, minwidth=120, stretch=False)
        self._cli_scan_tree.column("path", width=730, minwidth=360, stretch=True)
        self._cli_scan_tree.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(results, orient=tk.VERTICAL, command=self._cli_scan_tree.yview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(results, orient=tk.HORIZONTAL, command=self._cli_scan_tree.xview)
        horizontal.grid(row=1, column=0, sticky="ew")
        self._cli_scan_tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self._cli_scan_tree.bind("<Double-1>", self._open_scanned_cli_location)

        self._cli_scan_status = tk.StringVar(value="尚未開始 · 掃描會在背景執行，可隨時取消。")
        self._cli_scan_summary = tk.StringVar(value="尚無掃描結果")
        footer = ttk.Frame(dialog, style="TFrame", padding=(22, 0, 22, 16))
        footer.grid(row=4, column=0, sticky="ew")
        footer.grid_columnconfigure(0, weight=1)
        ttk.Label(footer, textvariable=self._cli_scan_status, style="DashboardSub.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(footer, textvariable=self._cli_scan_summary, style="DashboardLive.TLabel").grid(row=1, column=0, sticky="w", pady=(4, 0))
        self._cli_scan_progress = ttk.Progressbar(footer, mode="indeterminate", length=190)
        self._cli_scan_progress.grid(row=0, column=1, rowspan=2, sticky="e", padx=(14, 0))

        if self._cli_scan_running:
            if self._cli_scan_button:
                self._cli_scan_button.configure(state=tk.DISABLED)
            if self._cli_scan_cancel_button:
                self._cli_scan_cancel_button.configure(state=tk.NORMAL)
            if self._cli_scan_progress:
                self._cli_scan_progress.start(12)

    def _start_cli_scan(self) -> None:
        if self._cli_scan_running or not self._cli_scan_dialog or not self._cli_scan_dialog.winfo_exists():
            return
        self._cli_scan_queue = queue.Queue()
        self._cli_scan_cancel = threading.Event()
        self._cli_scan_running = True
        if self._cli_scan_button:
            self._cli_scan_button.configure(state=tk.DISABLED, text="掃描中…")
        if self._cli_scan_cancel_button:
            self._cli_scan_cancel_button.configure(state=tk.NORMAL)
        if self._cli_scan_progress:
            self._cli_scan_progress.start(12)
        if self._cli_scan_status:
            self._cli_scan_status.set("正在列舉本機磁碟…")
        if self._cli_scan_summary:
            self._cli_scan_summary.set("掃描期間不會啟動 CLI 或連線網路")
        if self._cli_scan_tree:
            for item in self._cli_scan_tree.get_children():
                self._cli_scan_tree.delete(item)

        cancel_event = self._cli_scan_cancel

        def scan() -> None:
            try:
                snapshot = scan_local_ai_clis(
                    cancel_event=cancel_event,
                    progress=lambda update: self._cli_scan_queue.put(("progress", update)),
                )
            except Exception as error:
                self._cli_scan_queue.put(("error", error))
            else:
                self._cli_scan_queue.put(("done", snapshot))

        threading.Thread(target=scan, daemon=True, name="ai-hub-cli-discovery").start()
        self._schedule_cli_scan_poll()
        self._set_status("本機 CLI 掃描 · 已開始唯讀搜尋磁碟")

    def _schedule_cli_scan_poll(self) -> None:
        if self._cli_scan_poll_after or not self._cli_scan_running or self.closing:
            return
        try:
            self._cli_scan_poll_after = self.root.after(150, self._poll_cli_scan)
        except tk.TclError:
            self._cli_scan_poll_after = None
            if self._cli_scan_cancel:
                self._cli_scan_cancel.set()

    def _poll_cli_scan(self) -> None:
        self._cli_scan_poll_after = None
        while True:
            try:
                kind, payload = self._cli_scan_queue.get_nowait()
            except queue.Empty:
                break
            dialog_is_open = bool(self._cli_scan_dialog and self._cli_scan_dialog.winfo_exists())
            if kind == "progress" and dialog_is_open:
                elapsed = int(payload.get("elapsed", 0))
                drive = payload.get("drive") or "本機磁碟"
                if self._cli_scan_status:
                    self._cli_scan_status.set(
                        f"掃描 {drive}  ·  {payload.get('directories', 0):,} 個資料夾  ·  "
                        f"PATH {payload.get('path_directories', 0)}  ·  {elapsed}s"
                    )
                if self._cli_scan_summary:
                    self._cli_scan_summary.set(
                        f"已找到 {payload.get('found', 0)} 個啟動檔  ·  無法讀取 {payload.get('inaccessible', 0)} 處"
                    )
            elif kind == "done":
                self._finish_cli_scan(payload, dialog_is_open)
            elif kind == "error":
                self._finish_cli_scan_error(payload, dialog_is_open)
        self._schedule_cli_scan_poll()

    def _finish_cli_scan(self, snapshot: dict[str, Any], dialog_is_open: bool) -> None:
        self._cli_scan_running = False
        self._cli_scan_cancel = None
        if self._cli_scan_progress:
            self._cli_scan_progress.stop()
        if self._cli_scan_button:
            self._cli_scan_button.configure(state=tk.NORMAL, text="重新掃描")
        if self._cli_scan_cancel_button:
            self._cli_scan_cancel_button.configure(state=tk.DISABLED)

        results = snapshot.get("results", [])
        shown = results[:1000]
        if dialog_is_open and self._cli_scan_tree:
            for result in shown:
                mascot = getattr(self, "_cli_mascot_images", {}).get(str(result.get("id") or "").lower(), "")
                self._cli_scan_tree.insert(
                    "",
                    tk.END,
                    image=mascot,
                    values=(result["label"], result["command"], result["path"]),
                )
        drive_count = len(snapshot.get("roots", []))
        elapsed = int(snapshot.get("elapsed", 0))
        state = "已取消" if snapshot.get("cancelled") else "掃描完成"
        summary = (
            f"{state}  ·  {len(results)} 個 CLI 啟動檔  ·  {drive_count} 個磁碟  ·  "
            f"{snapshot.get('directories', 0):,} 個資料夾  ·  PATH {snapshot.get('path_directories', 0)}  ·  "
            f"無法讀取 {snapshot.get('inaccessible', 0)} 處  ·  {elapsed}s"
        )
        if len(results) > len(shown):
            summary += f"  ·  清單顯示前 {len(shown)} 筆"
        if dialog_is_open and self._cli_scan_summary:
            self._cli_scan_summary.set(summary)
            if self._cli_scan_status:
                self._cli_scan_status.set("掃描範圍：本機磁碟與系統 PATH；所有結果皆未執行。")
        self._set_status(f"本機 CLI 掃描 · 找到 {len(results)} 個啟動檔 · 已掃描 {drive_count} 個磁碟")

    def _finish_cli_scan_error(self, error: Exception, dialog_is_open: bool) -> None:
        self._cli_scan_running = False
        self._cli_scan_cancel = None
        if self._cli_scan_progress:
            self._cli_scan_progress.stop()
        if self._cli_scan_button:
            self._cli_scan_button.configure(state=tk.NORMAL, text="重新掃描")
        if self._cli_scan_cancel_button:
            self._cli_scan_cancel_button.configure(state=tk.DISABLED)
        if dialog_is_open and self._cli_scan_status:
            self._cli_scan_status.set(f"掃描失敗：{error}")
        self._set_status(f"CLI 掃描錯誤 · {error}")

    def _cancel_cli_scan(self) -> None:
        if self._cli_scan_cancel:
            self._cli_scan_cancel.set()
            if self._cli_scan_cancel_button:
                self._cli_scan_cancel_button.configure(state=tk.DISABLED)
            if self._cli_scan_status:
                self._cli_scan_status.set("正在停止…目前磁碟資料夾處理完後會結束。")

    def _open_scanned_cli_location(self, _event: tk.Event | None = None) -> None:
        if not self._cli_scan_tree:
            return
        selected = self._cli_scan_tree.selection()
        if not selected:
            return
        raw = self._cli_scan_tree.item(selected[0], "values")
        if isinstance(raw, dict):
            values = raw.get("values") or ()
        elif isinstance(raw, (list, tuple)):
            values = raw
        else:
            values = ()
        if len(values) < 3 or not values[2]:
            return
        path = str(values[2])
        cmd = str(values[1] or "").lower()
        provider = "codex" if "codex" in cmd else ("gemini" if "gemini" in cmd else "")
        self.play_3d_animation(
            "open_file",
            f"開啟 CLI 所在位置：{Path(path).name}",
            path,
            duration_ms=1050,
            providers=[provider] if provider else ["codex", "gemini"],
        )
        try:
            if hasattr(os, "startfile"):
                os.startfile(str(Path(path).parent))
        except Exception as error:
            self._show_error(error)

    def _close_cli_scanner(self) -> None:
        if self._cli_scan_running:
            self._cancel_cli_scan()
        dialog, self._cli_scan_dialog = self._cli_scan_dialog, None
        if dialog and dialog.winfo_exists():
            dialog.destroy()

    def close(self) -> None:
        if self._cli_scan_cancel:
            self._cli_scan_cancel.set()
        super().close()

    def _chart_card(
        self, parent: ttk.Frame, title: str, meta: str, *, row: int, column: int, columnspan: int = 1
    ) -> tk.Canvas:
        frame = tk.Frame(parent, bg=EDGE, padx=1, pady=1)
        frame.grid(
            row=row,
            column=column,
            columnspan=columnspan,
            sticky="nsew",
            padx=(14 if column == 0 else 5, 14 if columnspan > 1 or column == 1 else 5),
            pady=(0, 8 if row == 3 else 12),
        )
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(1, weight=1)
        body = ttk.Frame(frame, style="Panel.TFrame")
        body.grid(row=0, column=0, rowspan=2, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(1, weight=1)
        header = ttk.Frame(body, style="Panel.TFrame", padding=(16, 12, 16, 6))
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        ttk.Label(header, text=title, style="ChartTitle.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(header, text=meta, style="ChartMeta.TLabel").grid(row=0, column=1, sticky="e")
        canvas = tk.Canvas(body, bg=PANEL, highlightthickness=0, bd=0, height=230 if row == 3 else 190)
        canvas.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 10))
        canvas.bind("<Configure>", lambda _event, chart=canvas: self._redraw_dashboard_chart(chart))
        return canvas

    def _set_dashboard_snapshot(self, snapshot: dict[str, Any]) -> None:
        now = time.monotonic()
        if now - self._dashboard_last_sample >= 1.0:
            self._dashboard_last_sample = now
            cpu = max(0.0, min(100.0, float(snapshot.get("cpu_percent") or 0)))
            memory = snapshot.get("memory") or {}
            self._cpu_history.append((now, cpu))
            self._memory_history.append((now, max(0.0, min(100.0, float(memory.get("percent") or 0)))))

        memory = snapshot.get("memory") or {}
        disk = snapshot.get("disk") or {}
        total_ram = memory.get("total_gb") or 0
        available_ram = memory.get("available_gb") or 0
        free_disk = disk.get("free_gb") or 0
        self._set_kpi("cpu", f"{float(snapshot.get('cpu_percent') or 0):.0f}%", "處理器使用率")
        self._set_kpi("memory", f"{int(memory.get('percent') or 0)}%", f"可用 {available_ram:g} / {total_ram:g} GB")
        self._set_kpi("disk", f"{free_disk:g} GB", f"已使用 {float(disk.get('percent') or 0):.0f}%")
        if self._dashboard_live_var:
            self._dashboard_live_var.set(f"● 即時 · {datetime.now().astimezone().strftime('%H:%M:%S')}")
        if self.tabs.select() == str(self.overview_tab):
            self._redraw_dashboard_chart(self._dashboard_canvases.get("trend"))

    def _set_dashboard_tasks(self, tasks: list[dict[str, Any]]) -> None:
        self._dashboard_tasks = tasks
        signature = tuple(
            (task.get("id"), task.get("status"), round(float(task.get("progress") or 0), 1), task.get("started_at"), task.get("completed_at"))
            for task in tasks
        )
        if signature == self._dashboard_task_signature:
            return
        self._dashboard_task_signature = signature
        active = sum(task.get("status") in {"queued", "running", "cancelling"} for task in tasks)
        queued = sum(task.get("status") == "queued" for task in tasks)
        self._set_kpi("tasks", str(active), f"排隊 {queued} · 近期 {len(tasks)}")
        if self.tabs.select() == str(self.overview_tab):
            self._redraw_dashboard_chart(self._dashboard_canvases.get("tasks"))
            self._redraw_dashboard_chart(self._dashboard_canvases.get("durations"))

    def _set_kpi(self, key: str, value: str, meta: str) -> None:
        variables = self._dashboard_kpis.get(key)
        if variables:
            variables[0].set(value)
            variables[1].set(meta)

    def _redraw_dashboard_chart(self, canvas: tk.Canvas | None) -> None:
        if canvas is None or not canvas.winfo_exists():
            return
        chart = next((name for name, item in self._dashboard_canvases.items() if item is canvas), "")
        if chart == "trend":
            self._draw_trend_chart(canvas)
        elif chart == "tasks":
            self._draw_task_chart(canvas)
        elif chart == "durations":
            self._draw_duration_chart(canvas)

    def _draw_trend_chart(self, canvas: tk.Canvas) -> None:
        canvas.delete("all")
        width, height = max(canvas.winfo_width(), 240), max(canvas.winfo_height(), 145)
        left, right, top, bottom = 48, width - 18, 24, height - 32
        plot_height = bottom - top
        now = time.monotonic()
        for value in (0, 50, 100):
            y = bottom - plot_height * value / 100
            canvas.create_line(left, y, right, y, fill=EDGE, dash=(2, 4))
            canvas.create_text(left - 10, y, text=str(value), fill=MUTED, anchor="e", font=("Cascadia Mono", 9))
        for age in (120, 60, 0):
            x = left + (right - left) * (120 - age) / 120
            canvas.create_line(x, top, x, bottom, fill=GRID, dash=(1, 5))
            time_label = "2 分鐘前" if age == 120 else ("1 分鐘前" if age == 60 else "現在")
            canvas.create_text(x, height - 8, text=time_label, fill=MUTED, anchor="s", font=("Microsoft JhengHei UI", 9))

        for history, color in ((self._cpu_history, CYAN), (self._memory_history, GREEN)):
            points: list[float] = []
            for timestamp, value in history:
                age = max(0.0, now - timestamp)
                if age > 120:
                    continue
                x = right - (right - left) * age / 120
                y = bottom - plot_height * max(0.0, min(100.0, value)) / 100
                points.extend((x, y))
            if len(points) >= 4:
                canvas.create_line(*points, fill=color, width=3, smooth=True, splinesteps=16)

        canvas.create_line(width - 174, 13, width - 155, 13, fill=CYAN, width=3)
        canvas.create_text(width - 148, 13, text="處理器", fill=TEXT, anchor="w", font=("Microsoft JhengHei UI", 9, "bold"))
        canvas.create_line(width - 96, 13, width - 77, 13, fill=GREEN, width=3)
        canvas.create_text(width - 70, 13, text="記憶體", fill=TEXT, anchor="w", font=("Microsoft JhengHei UI", 9, "bold"))
        if len(self._cpu_history) < 2:
            canvas.create_text((left + right) / 2, (top + bottom) / 2, text="等待即時取樣…", fill=MUTED, font=("Microsoft JhengHei UI", 11))

    def _draw_task_chart(self, canvas: tk.Canvas) -> None:
        canvas.delete("all")
        width, height = max(canvas.winfo_width(), 240), max(canvas.winfo_height(), 130)
        states = (
            ("執行中", {"running", "cancelling"}, CYAN),
            ("排隊中", {"queued"}, WARN),
            ("已完成", {"completed"}, GREEN),
            ("失敗", {"failed"}, DANGER),
            ("已取消", {"cancelled"}, MUTED),
        )
        counts = [(label, sum(task.get("status") in statuses for task in self._dashboard_tasks), color) for label, statuses, color in states]
        total = sum(count for _label, count, _color in counts)
        diameter = min(height - 24, 148)
        x0, y0 = 20, max(10, (height - diameter) / 2)
        bbox = (x0, y0, x0 + diameter, y0 + diameter)
        canvas.create_oval(*bbox, outline=RING, width=16)
        if total:
            angle = 90
            for _label, count, color in counts:
                if not count:
                    continue
                extent = 360 * count / total
                canvas.create_arc(*bbox, start=angle, extent=-extent, style=tk.ARC, outline=color, width=16)
                angle -= extent
        canvas.create_text(x0 + diameter / 2, y0 + diameter / 2 - 5, text=str(total), fill=TEXT, font=("Cascadia Mono", 22, "bold"))
        canvas.create_text(x0 + diameter / 2, y0 + diameter / 2 + 19, text="任務", fill=MUTED, font=("Microsoft JhengHei UI", 9, "bold"))
        legend_x = x0 + diameter + 28
        legend_y = max(12, (height - len(counts) * 24) / 2)
        for index, (label, count, color) in enumerate(counts):
            y = legend_y + index * 24
            canvas.create_oval(legend_x, y - 5, legend_x + 9, y + 4, fill=color, outline="")
            canvas.create_text(legend_x + 17, y, text=label, fill=MUTED, anchor="w", font=("Cascadia Mono", 9, "bold"))
            canvas.create_text(width - 16, y, text=str(count), fill=TEXT, anchor="e", font=("Cascadia Mono", 10, "bold"))

    @staticmethod
    def _task_duration(task: dict[str, Any]) -> float | None:
        try:
            start = datetime.fromisoformat(str(task.get("started_at") or "").replace("Z", "+00:00"))
            end = datetime.fromisoformat(str(task.get("completed_at") or "").replace("Z", "+00:00"))
            return max(0.0, (end - start).total_seconds())
        except (TypeError, ValueError):
            return None

    def _draw_duration_chart(self, canvas: tk.Canvas) -> None:
        canvas.delete("all")
        width, height = max(canvas.winfo_width(), 260), max(canvas.winfo_height(), 130)
        completed = [
            (task, self._task_duration(task))
            for task in self._dashboard_tasks
            if task.get("status") == "completed"
        ]
        rows = sorted(
            ((task, duration) for task, duration in completed if duration is not None),
            key=lambda item: str(item[0].get("completed_at") or ""),
            reverse=True,
        )[:6]
        if not rows:
            canvas.create_text(width / 2, height / 2, text="尚無已完成任務", fill=MUTED, font=("Cascadia Mono", 11))
            return
        left, right = 116, width - 55
        top = 14
        row_height = min(31, max(20, (height - 24) / len(rows)))
        max_duration = max(duration for _task, duration in rows) or 1.0
        mascots = getattr(self, "_cli_mascot_images", {})
        for index, (task, duration) in enumerate(rows):
            y = top + index * row_height
            provider_key = str(task.get("provider_id") or "").lower()
            mascot = mascots.get(provider_key)
            if mascot is not None:
                canvas.create_image(14, y + 7, image=mascot, anchor="w")
            title = str(task.get("provider_id") or task.get("title") or "任務")[:12]
            canvas.create_text(left - 10, y + 7, text=title, fill=MUTED, anchor="e", font=("Cascadia Mono", 9))
            canvas.create_rectangle(left, y, right, y + 13, fill=RING, outline="")
            canvas.create_rectangle(left, y, left + max(3, (right - left) * duration / max_duration), y + 13, fill=GREEN, outline="")
            canvas.create_text(width - 8, y + 7, text=native.compact_seconds(duration), fill=TEXT, anchor="e", font=("Cascadia Mono", 9))
        canvas.create_text(left, height - 4, text="較短", fill=MUTED, anchor="sw", font=("Microsoft JhengHei UI", 8))
        canvas.create_text(right, height - 4, text="較長", fill=MUTED, anchor="se", font=("Microsoft JhengHei UI", 8))

    def _mono_text(self, parent: tk.Misc, **kwargs: Any) -> ScrolledText:
        return ScrolledText(
            parent,
            bg=INPUT_BG,
            fg=TEXT,
            insertbackground=CYAN,
            selectbackground=SELECT_BG,
            selectforeground=TEXT,
            relief=tk.FLAT,
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=EDGE,
            highlightcolor=CYAN,
            font=("Microsoft JhengHei UI", 10),
            padx=14,
            pady=12,
            wrap=tk.WORD,
            undo=True,
            **kwargs,
        )

    def _build_chat_tab(self) -> None:
        tab = self.chat_tab
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)
        heading = ttk.Frame(tab, padding=(24, 20, 24, 8))
        heading.grid(row=0, column=0, sticky="ew")
        heading.grid_columnconfigure(0, weight=1)
        ttk.Label(heading, text="對話", style="DashboardTitle.TLabel").grid(row=0, column=0, sticky="w")
        self.feasibility_score = tk.StringVar(value="")
        self.feasibility_detail = tk.StringVar(value="")
        ttk.Label(heading, textvariable=self.feasibility_score, style="DashboardSub.TLabel").grid(row=0, column=1, sticky="e")
        self.chat_text = ScrolledText(tab, bg=PANEL, fg=TEXT, relief=tk.FLAT, borderwidth=0,
                                      padx=24, pady=20, wrap=tk.WORD, font=("Microsoft JhengHei UI", 11),
                                      selectbackground=SELECT_BG, selectforeground=TEXT)
        self.chat_text.grid(row=1, column=0, sticky="nsew", padx=24)
        self.chat_text.tag_configure("role", foreground=CYAN, font=("Microsoft JhengHei UI", 10, "bold"), spacing1=10, spacing3=5)
        self.chat_text.tag_configure("body", foreground=TEXT, spacing3=18)
        self.chat_text.tag_configure("empty", foreground=MUTED, font=("Microsoft JhengHei UI", 11))
        self.chat_text.configure(state=tk.DISABLED)
        composer = ttk.Frame(tab, padding=(0, 12, 0, 20))
        composer.grid(row=2, column=0, sticky="ew", padx=24)
        composer.grid_columnconfigure(0, weight=1)
        self.context_var = tk.StringVar(value="尚未選取檔案")
        ttk.Label(composer, textvariable=self.context_var, style="DashboardSub.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 6))
        ttk.Button(composer, text="選取檔案", command=self.open_files_tab).grid(row=0, column=1, sticky="e")
        self.prompt_text = tk.Text(composer, height=4, bg=INPUT_BG, fg=TEXT, insertbackground=CYAN,
                                   relief=tk.FLAT, highlightthickness=1, highlightbackground=EDGE,
                                   highlightcolor=CYAN, font=("Microsoft JhengHei UI", 11), padx=12, pady=10, wrap=tk.WORD, undo=True)
        self.prompt_text.grid(row=1, column=0, sticky="ew", padx=(0, 10))
        actions = ttk.Frame(composer)
        actions.grid(row=1, column=1, sticky="ns")
        ttk.Button(actions, text="送出  Ctrl+Enter", style="Green.TButton", command=self.send_prompt).pack(fill=tk.X)
        ttk.Button(actions, text="停止", command=self.stop_latest_task).pack(fill=tk.X, pady=(6, 0))
        self.prompt_text.bind("<Control-Return>", lambda _event: self.send_prompt() or "break")

    def refresh_messages(self) -> None:
        if not self.current_conversation_id:
            return
        messages = self.app.database.list_messages(self.current_conversation_id)
        signature = tuple((m.get("id"), m.get("role"), m.get("provider_id"), m.get("content"), str(m.get("metadata"))) for m in messages)
        if signature == self.message_signature:
            return
        self.message_signature = signature
        at_bottom = self.chat_text.yview()[1] >= 0.98
        self.chat_text.configure(state=tk.NORMAL)
        self.chat_text.delete("1.0", tk.END)
        if not messages:
            self.chat_text.insert(tk.END, "開始新的對話。輸入你的需求，或先選擇專案與模型。", "empty")
        for message in messages:
            role = message.get("role", "system")
            name = "你" if role == "user" else (str(message.get("provider_id") or "AI") if role == "assistant" else "系統")
            self.chat_text.insert(tk.END, name + "\n", "role")
            self.chat_text.insert(tk.END, str(message.get("content", "")).strip() + "\n\n", "body")
            files = (message.get("metadata") or {}).get("selected_files") or []
            if files:
                self.chat_text.insert(tk.END, "附件：" + "、".join(os.path.basename(str(f)) for f in files) + "\n\n", "empty")
            feasibility = (message.get("metadata") or {}).get("feasibility")
            if feasibility:
                self._show_feasibility(feasibility)
        self.chat_text.configure(state=tk.DISABLED)
        if at_bottom:
            self.chat_text.see(tk.END)

    def play_3d_animation(self, *args: Any, **kwargs: Any) -> None:
        # Keep actions immediate; decorative animation does not affect their result.
        return

    def _refresh_loop(self) -> None:
        if self.closing:
            return
        self._tick += 1
        # Keep task/terminal progress current while reducing repeated database and
        # system work. A failed refresh must not prevent the others from running.
        jobs = [self.refresh_messages, self.refresh_tasks]
        if self._tick % 3 == 1:
            jobs.append(self.refresh_system)
        if self._tick % 30 == 0:
            jobs.append(self.reload_schedules)
        if self._tick % 60 == 0:
            jobs.append(lambda: self.refresh_providers(True))
        for job in jobs:
            try:
                job()
            except Exception as error:
                self._set_status(f"重新整理失敗 · {error}")
        self.root.after(2000, self._refresh_loop)

    def _build_terminal_tab(self) -> None:
        tab = self.terminal_tab
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(4, weight=1)

        hero = ttk.Frame(tab, style="Card.TFrame", padding=(16, 13))
        hero.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 6))
        hero.grid_columnconfigure(0, weight=1)
        ttk.Label(hero, text="本機 CLI 操作", style="Hero.TLabel").grid(row=0, column=0, sticky="w")
        self.cli_status_var = tk.StringVar(value=self._cli_status_text())
        ttk.Label(hero, textvariable=self.cli_status_var, style="Metric.TLabel").grid(row=1, column=0, sticky="w", pady=(3, 0))
        cli_actions = ttk.Frame(hero, style="Panel2.TFrame")
        cli_actions.grid(row=0, column=1, rowspan=2, sticky="e")
        ttk.Button(
            cli_actions,
            text="管理 CLI 帳號",
            image=self._cli_mascot_images.get("pair", ""),
            compound=tk.LEFT if "pair" in self._cli_mascot_images else tk.NONE,
            style="Green.TButton",
            command=self.open_cli_account_manager,
        ).pack(side=tk.LEFT, padx=3)
        ttk.Button(
            cli_actions,
            text="開啟 Codex CLI",
            image=self._cli_mascot_images.get("codex", ""),
            compound=tk.LEFT if "codex" in self._cli_mascot_images else tk.NONE,
            style="Cli.TButton",
            command=lambda: self.open_cli_shell("codex"),
        ).pack(side=tk.LEFT, padx=3)
        ttk.Button(
            cli_actions,
            text="開啟 Gemini CLI",
            image=self._cli_mascot_images.get("gemini", ""),
            compound=tk.LEFT if "gemini" in self._cli_mascot_images else tk.NONE,
            style="Cli.TButton",
            command=lambda: self.open_cli_shell("gemini"),
        ).pack(side=tk.LEFT, padx=3)
        ttk.Button(cli_actions, text="掃描 CLI", style="Accent.TButton", command=self.open_cli_scanner).pack(side=tk.LEFT, padx=3)
        ttk.Button(cli_actions, text="安裝 CLI", style="Accent.TButton", command=self.install_cli).pack(side=tk.LEFT, padx=(8, 0))

        self._build_cli_account_panel(tab)

        quick = ttk.Frame(tab, style="Panel2.TFrame", padding=(12, 9))
        quick.grid(row=2, column=0, sticky="ew", padx=12, pady=6)
        ttk.Label(quick, text="常用指令", style="Metric.TLabel").pack(side=tk.LEFT, padx=(0, 10))
        for label, command in (
            ("測試", "python -m unittest discover -v"),
            ("檔案", "Get-ChildItem -Force"),
            ("Git", "git status --short"),
            ("環境", "Get-Command codex,gemini -ErrorAction SilentlyContinue | Select-Object Name,Source"),
        ):
            ttk.Button(quick, text=label, style="Ghost.TButton", command=lambda value=command: self.set_terminal_command(value)).pack(side=tk.LEFT, padx=3)
        ttk.Button(quick, text="VS Code", style="Ghost.TButton", command=lambda: self.set_terminal_command("code .")).pack(side=tk.RIGHT, padx=3)
        ttk.Button(quick, text="開啟程式", style="Ghost.TButton", command=self.launch_local_app).pack(side=tk.RIGHT, padx=3)

        command_box = ttk.Frame(tab, style="Card.TFrame", padding=10)
        command_box.grid(row=3, column=0, sticky="ew", padx=12, pady=(0, 6))
        command_box.grid_columnconfigure(0, weight=1)
        self.terminal_command = tk.Text(
            command_box,
            height=4,
            bg=DEEP,
            fg=TERM_FG,
            insertbackground=GREEN,
            selectbackground=SELECT_BG,
            relief=tk.FLAT,
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=EDGE,
            highlightcolor=GREEN,
            font=("Cascadia Mono", 10),
            padx=12,
            pady=9,
        )
        self.terminal_command.insert("1.0", "# 輸入 PowerShell 指令，或直接使用上方 Codex / Gemini CLI")
        self.terminal_command.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.terminal_command.bind("<Control-Return>", lambda _event: self.run_terminal() or "break")
        ttk.Button(command_box, text="執行\nCtrl+Enter", style="Green.TButton", command=self.run_terminal).grid(row=0, column=1, sticky="ns")

        output_wrap = tk.Frame(tab, bg=EDGE, padx=1, pady=1)
        output_wrap.grid(row=4, column=0, sticky="nsew", padx=12, pady=(0, 12))
        output_wrap.grid_columnconfigure(0, weight=1)
        output_wrap.grid_rowconfigure(0, weight=1)
        self.terminal_output = ScrolledText(
            output_wrap,
            bg=DEEP,
            fg=TERM_FG,
            insertbackground=GREEN,
            selectbackground=TERM_SELECTION,
            selectforeground=TERM_SELECTION_FG,
            relief=tk.FLAT,
            borderwidth=0,
            font=("Cascadia Mono", 9),
            padx=14,
            pady=12,
            wrap=tk.WORD,
        )
        self.terminal_output.grid(row=0, column=0, sticky="nsew")
        self.terminal_output.insert("1.0", "AI Hub 本機終端 · 已就緒\n\n")
        self.terminal_output.configure(state=tk.DISABLED)

    def _bind_shortcuts(self) -> None:
        BaseDesktop._bind_shortcuts(self)
        self.root.bind("<Control-grave>", lambda _event: self.focus_terminal() or "break")

    def focus_terminal(self) -> None:
        if hasattr(self, "tabs") and hasattr(self, "terminal_tab"):
            self.tabs.select(self.terminal_tab)
            if hasattr(self, "terminal_command"):
                self.terminal_command.focus_set()

    def _current_workdir(self) -> Path:
        if self.current_project_id:
            try:
                return Path(self.app.get_project(self.current_project_id)["path"]).resolve()
            except Exception:
                pass
        return Path(self.app.paths.root).resolve()

    def _cli_bin(self) -> Path:
        return Path(self.app.paths.root) / ".runtime" / "cli" / "node_modules" / ".bin"

    def _cli_status_text(self) -> str:
        cli_bin = self._cli_bin()
        codex = (cli_bin / "codex.cmd").is_file()
        gemini = (cli_bin / "gemini.cmd").is_file()
        codex_status = "已就緒" if codex else "尚未安裝"
        gemini_status = "已就緒" if gemini else "尚未安裝"
        return f"Codex CLI：{codex_status}   ·   Gemini CLI：{gemini_status}"

    @staticmethod
    def _ps_quote(value: str) -> str:
        return value.replace("'", "''")

    def install_cli(self) -> None:
        if os.name != "nt":
            messagebox.showerror("AI Hub", "CLI 初始化目前只支援 Windows 發行版。", parent=self.root)
            return
        setup = Path(self.app.paths.root) / "setup.ps1"
        if not setup.is_file():
            messagebox.showerror("AI Hub", "找不到 setup.ps1，請重新下載完整 Windows 套件。", parent=self.root)
            return
        if not messagebox.askyesno(
            "初始化 AI 命令列工具",
            "將安裝 AI Hub 測試過的 Codex CLI 與 Gemini CLI。\n需要網路連線，可能會下載 Node.js。\n\n繼續嗎？",
            parent=self.root,
        ):
            return
        subprocess.Popen(
            [
                "powershell.exe",
                "-NoLogo",
                "-NoExit",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(setup),
                "-InstallCli",
            ],
            cwd=str(self._current_workdir()),
            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
        )
        self._set_status("CLI 設定 · 已開啟初始化視窗；完成後可按 Codex CLI 或 Gemini CLI")
        self.root.after(3000, self._refresh_cli_badge)

    def _refresh_cli_badge(self) -> None:
        if hasattr(self, "cli_status_var"):
            self.cli_status_var.set(self._cli_status_text())

    def open_cli_shell(self, provider: str) -> None:
        if os.name != "nt":
            messagebox.showerror("AI Hub", "本機 CLI Deck 目前只支援 Windows。", parent=self.root)
            return
        provider = provider.lower().strip()
        workdir = self._current_workdir()
        cli_bin = self._cli_bin()
        active_homes = self.app.accounts.active_profile_homes()
        env = self.app.accounts.environment_for(
            provider, active_homes.get(provider), os.environ.copy()
        )
        env["PATH"] = str(cli_bin) + os.pathsep + env.get("PATH", "")
        env["PYTHONUTF8"] = "1"
        env["AI_HUB_LIVE_BOARD"] = str(self.app.paths.data / "ai-live-board.json")
        env["AI_HUB_PROJECT_LIVE_BOARD"] = str(workdir / ".aihub-live.json")
        try:
            self.app.live_board.sync_board_files(workdir)
        except Exception:
            pass

        names = {"codex": "codex.cmd", "gemini": "gemini.cmd"}
        launcher_name = names.get(provider)
        if not launcher_name:
            return
        launcher = cli_bin / launcher_name
        if not launcher.is_file():
            self._refresh_cli_badge()
            if messagebox.askyesno(
                "CLI 尚未安裝",
                f"找不到 {provider.upper()} CLI。\n\n要現在開啟 CLI 初始化嗎？",
                parent=self.root,
            ):
                self.install_cli()
            return

        command = f"& '{self._ps_quote(str(launcher))}'"
        subprocess.Popen(
            ["powershell.exe", "-NoLogo", "-NoExit", "-Command", command],
            cwd=str(workdir),
            env=env,
            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
        )
        self.play_3d_animation(
            "switch_model",
            f"啟動 {provider.upper()} CLI 工作艙",
            str(workdir),
            duration_ms=1050,
            providers=[provider],
        )
        self._refresh_cli_badge()
        self._set_status(f"已開啟 {provider.title()} CLI · {workdir}")


# desktop.main() performs argument parsing, self-test support and application setup.
# Replacing the class here keeps all of that logic intact while making the packaged
# executable use the refined native surface.
native.AIHubDesktop = GeekDesktop

if __name__ == "__main__":
    raise SystemExit(native.main())
