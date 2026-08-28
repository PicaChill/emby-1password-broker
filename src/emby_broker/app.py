"""Chinese-first Windows tkinter entry point for the production application."""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Iterable

from .audit import AuditWriter
from .planner import OpenAIPlanner
from .production_op_adapter import ProductionOpAdapter
from .production_registry import ServiceRegistry
from .startup_checks import StartupReport, check_startup_environment
from .warning_presentation import warning_labels_for_display
from .workflow import PreparedSession, ProductionWorkflow, render_local_preview


APP_VERSION = "0.3.1"
APP_TITLE = f"Emby 1Password Broker  ·  v{APP_VERSION}"
DEFAULT_WIDTH = 1320
DEFAULT_HEIGHT = 900
DEFAULT_MIN_WIDTH = 1120
DEFAULT_MIN_HEIGHT = 720
SIDEBAR_WIDTH = 232
DEFAULT_CONFIRM_TEXT = "确认写入 1Password"
RECREATE_CONFIRM_TEXT = "确认重建并替换"
PRIMARY_PARSE_TEXT = "识别通知"
START_STATUS_TEXT = "等待粘贴通知"
PASTE_PLACEHOLDER = "粘贴完整的 Emby 账号通知……"
PASTE_EXAMPLE = (
    "示例通知\n"
    "服务名称：Demo Emby\n账号：demo-user\n密码：••••••••\n"
    "线路：https://example.invalid\n到期时间：2099-12-31"
)


COLORS = {
    "background": "#121923",
    "sidebar": "#17212C",
    "surface": "#1A2531",
    "surface_alt": "#233241",
    "surface_soft": "#1E2A37",
    "border": "#35475A",
    "card_border": "#2B3A49",
    "text": "#F5F7FA",
    "muted": "#ACB8C5",
    "muted_soft": "#8291A1",
    "blue": "#4D8DFF",
    "blue_hover": "#3979E8",
    "green": "#5BC79A",
    "yellow": "#E6B75E",
    "red": "#EC7A7A",
}


def enable_windows_dpi_awareness() -> None:
    """Ask Windows for per-monitor DPI scaling without failing older systems."""

    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def operation_badge(operation: str) -> str:
    return "重建并替换" if operation == "recreate_existing" else "新建项目"


def masked_state(present: bool) -> str:
    return "已识别（内容已隐藏）" if present else "未提供"


def startup_chip_specs(startup_report: StartupReport) -> tuple[tuple[str, bool], ...]:
    """Map detailed startup checks to compact, user-facing status chips."""

    checks = {check.key: check for check in startup_report.checks}
    op_cli = checks["op_cli"]
    op_integration = checks["op_integration"]
    api_key = checks["openai_api_key"]
    local_state = checks["local_state"]

    specs: list[tuple[str, bool]] = []
    if op_cli.ok and op_integration.ok:
        specs.append(("1Password 已连接", True))
    else:
        if not op_cli.ok:
            specs.append(("1Password CLI 未安装", False))
        if not op_integration.ok:
            specs.append(("1Password 集成未连接", False))
    specs.append(("OpenAI 已配置" if api_key.ok else "OpenAI 未配置", api_key.ok))
    specs.append(
        ("本地状态正常" if local_state.ok else "本地状态不可用", local_state.ok)
    )
    return tuple(specs)


def desktop_window_geometry(
    screen_width: int, screen_height: int, dpi_scale: float = 1.0
) -> tuple[int, int, int, int]:
    """Return a centered desktop-class window that remains inside the work area."""

    usable_width = max(800, screen_width - 72)
    usable_height = max(640, screen_height - 112)
    width = min(usable_width, round(DEFAULT_WIDTH * dpi_scale))
    height = min(usable_height, round(DEFAULT_HEIGHT * dpi_scale))
    x = max(24, (screen_width - width) // 2)
    y = max(24, (usable_height - height) // 2)
    return width, height, x, y


def window_dpi_scale(root: tk.Tk) -> float:
    """Read the native Windows DPI scale, falling back to Tk's current DPI."""

    if sys.platform == "win32":
        try:
            dpi = int(ctypes.windll.user32.GetDpiForWindow(root.winfo_id()))
            if dpi >= 96:
                return dpi / 96.0
        except (AttributeError, OSError, ValueError):
            pass
    try:
        return max(1.0, float(root.winfo_fpixels("1i")) / 96.0)
    except (tk.TclError, ValueError):
        return 1.0


class Emby1PasswordApp:
    def __init__(
        self,
        root: tk.Tk,
        workflow: ProductionWorkflow,
        *,
        startup_report: StartupReport | None = None,
        ui_scale: float | None = None,
    ) -> None:
        self.root = root
        self.workflow = workflow
        self.session: PreparedSession | None = None
        self.current_step = 1
        self._placeholder_active = False
        self._last_preview = ""

        root.title(APP_TITLE)
        dpi_scale = ui_scale if ui_scale is not None else window_dpi_scale(root)
        self.ui_scale = dpi_scale
        root.tk.call("tk", "scaling", (96.0 * dpi_scale) / 72.0)
        width, height, x, y = desktop_window_geometry(
            root.winfo_screenwidth(), root.winfo_screenheight(), dpi_scale
        )
        root.geometry(f"{width}x{height}+{x}+{y}")
        root.minsize(
            min(round(DEFAULT_MIN_WIDTH * dpi_scale), width),
            min(round(DEFAULT_MIN_HEIGHT * dpi_scale), height),
        )
        root.resizable(True, True)
        root.configure(background=COLORS["background"])
        root.protocol("WM_DELETE_WINDOW", self.close)

        self._configure_styles()
        self._build_shell(startup_report)
        self._set_raw_placeholder()
        self.show_step(1)

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("App.TFrame", background=COLORS["background"])
        style.configure("Sidebar.TFrame", background=COLORS["sidebar"])
        style.configure("Surface.TFrame", background=COLORS["surface"])
        style.configure("Card.TFrame", background=COLORS["surface_alt"])
        style.configure("Soft.TFrame", background=COLORS["surface_soft"])
        style.configure(
            "Title.TLabel",
            background=COLORS["background"],
            foreground=COLORS["text"],
            font=("Segoe UI Semibold", 24),
        )
        style.configure(
            "Version.TLabel",
            background=COLORS["background"],
            foreground=COLORS["muted"],
            font=("Segoe UI", 12),
        )
        style.configure(
            "HeaderSubtitle.TLabel",
            background=COLORS["background"],
            foreground=COLORS["muted"],
            font=("Microsoft YaHei UI", 11),
        )
        style.configure(
            "PageTitle.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["text"],
            font=("Microsoft YaHei UI", 20, "bold"),
        )
        style.configure(
            "Subtitle.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            font=("Microsoft YaHei UI", 11),
        )
        style.configure(
            "Body.TLabel",
            background=COLORS["surface_alt"],
            foreground=COLORS["text"],
            font=("Microsoft YaHei UI", 12),
        )
        style.configure(
            "Muted.TLabel",
            background=COLORS["surface_alt"],
            foreground=COLORS["muted"],
            font=("Microsoft YaHei UI", 11),
        )
        style.configure(
            "CardTitle.TLabel",
            background=COLORS["surface_alt"],
            foreground=COLORS["text"],
            font=("Microsoft YaHei UI", 14, "bold"),
        )
        style.configure(
            "Eyebrow.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["blue"],
            font=("Microsoft YaHei UI", 10, "bold"),
        )
        style.configure(
            "Primary.TButton",
            background=COLORS["blue"],
            foreground="#FFFFFF",
            borderwidth=0,
            focusthickness=0,
            padding=(26, 13),
            font=("Microsoft YaHei UI", 12, "bold"),
        )
        style.map(
            "Primary.TButton",
            background=[("active", COLORS["blue_hover"]), ("disabled", "#344050")],
            foreground=[("disabled", "#8793A1")],
        )
        style.configure(
            "Secondary.TButton",
            background=COLORS["surface_alt"],
            foreground=COLORS["text"],
            borderwidth=1,
            padding=(22, 11),
            font=("Microsoft YaHei UI", 11),
        )
        style.map("Secondary.TButton", background=[("active", COLORS["border"])])
        style.configure(
            "Ghost.TButton",
            background=COLORS["background"],
            foreground=COLORS["muted"],
            borderwidth=0,
            focusthickness=0,
            padding=(12, 7),
            font=("Microsoft YaHei UI", 10),
        )
        style.map(
            "Ghost.TButton",
            background=[("active", COLORS["surface"])],
            foreground=[("active", COLORS["text"])],
        )
        style.configure(
            "Subtle.Vertical.TScrollbar",
            gripcount=0,
            background="#46596C",
            troughcolor=COLORS["surface"],
            bordercolor=COLORS["surface"],
            lightcolor="#46596C",
            darkcolor="#46596C",
            arrowcolor=COLORS["muted_soft"],
            width=10,
        )
        style.map(
            "Subtle.Vertical.TScrollbar",
            background=[("active", "#5A6F83")],
        )

    def _build_shell(self, startup_report: StartupReport | None) -> None:
        shell = ttk.Frame(self.root, style="App.TFrame", padding=(32, 24, 32, 22))
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(2, weight=1)

        header = ttk.Frame(shell, style="App.TFrame")
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        identity = ttk.Frame(header, style="App.TFrame")
        identity.grid(row=0, column=0, sticky="w")
        title_line = ttk.Frame(identity, style="App.TFrame")
        title_line.pack(anchor="w")
        ttk.Label(title_line, text="Emby 1Password Broker", style="Title.TLabel").pack(side="left")
        ttk.Label(title_line, text=f"v{APP_VERSION}", style="Version.TLabel").pack(
            side="left", padx=(12, 0), pady=(10, 0)
        )
        ttk.Label(
            identity,
            text="把 Emby 账号通知整理后，预览确认，再安全写入 1Password",
            style="HeaderSubtitle.TLabel",
        ).pack(anchor="w", pady=(5, 0))
        ttk.Button(
            header,
            text="关于",
            style="Ghost.TButton",
            command=self.show_about,
        ).grid(row=0, column=1, sticky="e")

        self._build_startup_strip(shell, startup_report)

        body = ttk.Frame(shell, style="App.TFrame")
        body.grid(row=2, column=0, sticky="nsew", pady=(22, 0))
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        sidebar = ttk.Frame(
            body,
            style="Sidebar.TFrame",
            padding=(16, 22),
            width=round(SIDEBAR_WIDTH * self.ui_scale),
        )
        sidebar.grid(row=0, column=0, sticky="ns", padx=(0, 22))
        sidebar.grid_propagate(False)
        sidebar.pack_propagate(False)
        self.sidebar = sidebar
        ttk.Label(
            sidebar,
            text="本地安全流程",
            background=COLORS["sidebar"],
            foreground=COLORS["text"],
            font=("Microsoft YaHei UI", 11, "bold"),
        ).pack(anchor="w", padx=4, pady=(0, 18))
        self.step_labels: list[tuple[tk.Frame, tk.Frame, tk.Label, tk.Label]] = []
        for number, title in ((1, "粘贴通知"), (2, "检查结果"), (3, "确认保存")):
            item = tk.Frame(
                sidebar,
                height=54,
                bg=COLORS["sidebar"],
                highlightthickness=0,
            )
            item.pack(fill="x", pady=3)
            item.pack_propagate(False)
            accent = tk.Frame(item, width=4, bg=COLORS["sidebar"])
            accent.pack(side="left", fill="y")
            number_label = tk.Label(
                item,
                text=f"{number:02d}",
                width=4,
                anchor="center",
                bg=COLORS["sidebar"],
                fg=COLORS["muted"],
                font=("Segoe UI Semibold", 11),
            )
            number_label.pack(side="left", padx=(8, 2))
            title_label = tk.Label(
                item,
                text=title,
                anchor="w",
                bg=COLORS["sidebar"],
                fg=COLORS["muted"],
                font=("Microsoft YaHei UI", 12, "bold"),
            )
            title_label.pack(side="left", fill="both", expand=True, padx=(5, 10))
            self.step_labels.append((item, accent, number_label, title_label))
        privacy = tk.Frame(
            sidebar,
            bg=COLORS["sidebar"],
            highlightthickness=0,
            padx=4,
            pady=4,
        )
        privacy.pack(side="bottom", fill="x")
        tk.Label(
            privacy,
            text="本地处理",
            anchor="w",
            bg=COLORS["sidebar"],
            fg=COLORS["muted"],
            font=("Microsoft YaHei UI", 10, "bold"),
        ).pack(fill="x")
        tk.Label(
            privacy,
            text="敏感值仅在本机隔离处理。",
            justify="left",
            anchor="w",
            bg=COLORS["sidebar"],
            fg=COLORS["muted_soft"],
            font=("Microsoft YaHei UI", 9),
            wraplength=round(190 * self.ui_scale),
        ).pack(fill="x", pady=(4, 0))

        content = ttk.Frame(body, style="Surface.TFrame", padding=(32, 28))
        content.grid(row=0, column=1, sticky="nsew")
        content.columnconfigure(0, weight=1)
        content.rowconfigure(0, weight=1)
        self.content = content
        self.pages: list[ttk.Frame] = []
        self.pages.append(self._build_paste_page(content))
        self.pages.append(self._build_preview_page(content))
        self.pages.append(self._build_confirm_page(content))

        footer = ttk.Frame(shell, style="App.TFrame")
        footer.grid(row=3, column=0, sticky="ew", pady=(14, 0))
        self.status = tk.StringVar(value=START_STATUS_TEXT)
        ttk.Label(
            footer,
            textvariable=self.status,
            background=COLORS["background"],
            foreground=COLORS["muted"],
            font=("Microsoft YaHei UI", 11),
        ).pack(side="left")

    def _build_startup_strip(
        self, parent: ttk.Frame, startup_report: StartupReport | None
    ) -> None:
        strip = ttk.Frame(parent, style="App.TFrame")
        strip.grid(row=1, column=0, sticky="ew", pady=(16, 0))
        if startup_report is None:
            return
        for text, ok in startup_chip_specs(startup_report):
            color = COLORS["green"] if ok else COLORS["yellow"]
            pill = tk.Frame(
                strip,
                bg=COLORS["surface"],
                highlightbackground=COLORS["border"],
                highlightthickness=1,
                padx=13,
                pady=8,
            )
            pill.pack(side="left", padx=(0, 10))
            tk.Label(
                pill,
                text="✓" if ok else "!",
                bg=COLORS["surface"],
                fg=color,
                font=("Segoe UI Semibold", 10),
            ).pack(side="left")
            tk.Label(
                pill,
                text=f" {text}",
                bg=COLORS["surface"],
                fg=COLORS["text"],
                font=("Microsoft YaHei UI", 10),
            ).pack(side="left")

    def _page_header(
        self, parent: ttk.Frame, step: int, title: str, subtitle: str
    ) -> None:
        ttk.Label(
            parent, text=f"步骤 {step} / 3", style="Eyebrow.TLabel"
        ).pack(anchor="w", pady=(0, 6))
        ttk.Label(parent, text=title, style="PageTitle.TLabel").pack(anchor="w")
        ttk.Label(
            parent,
            text=subtitle,
            style="Subtitle.TLabel",
            wraplength=760,
            justify="left",
        ).pack(anchor="w", pady=(8, 24))

    def _build_paste_page(self, parent: ttk.Frame) -> ttk.Frame:
        page = ttk.Frame(parent, style="Surface.TFrame")
        self._page_header(
            page,
            1,
            "粘贴 Emby 账号通知",
            "把完整通知粘贴到这里；账号、密码和线路地址会先在本地隔离。",
        )

        actions = ttk.Frame(page, style="Surface.TFrame")
        actions.pack(side="bottom", fill="x")
        ttk.Button(
            actions,
            text="清空",
            style="Secondary.TButton",
            command=self.cancel,
        ).pack(side="left")
        self.parse_button = ttk.Button(
            actions,
            text=PRIMARY_PARSE_TEXT,
            style="Primary.TButton",
            command=self.parse,
            width=14,
        )
        self.parse_button.pack(side="right")

        hint = ttk.Frame(page, style="Surface.TFrame")
        hint.pack(side="bottom", fill="x", pady=(16, 20))
        ttk.Label(
            hint,
            text="隐私提示：原文不会写入项目文件、审计日志或 1Password 命令行参数。",
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            font=("Microsoft YaHei UI", 11),
        ).pack(side="left")

        text_border = tk.Frame(
            page,
            bg=COLORS["border"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        text_border.pack(fill="both", expand=True)
        self.raw = tk.Text(
            text_border,
            wrap="word",
            relief="flat",
            borderwidth=0,
            padx=16,
            pady=14,
            bg=COLORS["surface_alt"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            selectbackground=COLORS["blue"],
            font=("Microsoft YaHei UI", 11),
            undo=True,
            height=22,
        )
        self.raw.pack(fill="both", expand=True, padx=1, pady=1)
        self.raw.bind("<FocusIn>", self._clear_placeholder)
        self.raw.bind("<FocusOut>", self._restore_placeholder)
        return page

    def _scrollable_page_body(self, parent: ttk.Frame) -> tuple[tk.Canvas, ttk.Frame]:
        holder = ttk.Frame(parent, style="Surface.TFrame")
        holder.pack(fill="both", expand=True)
        canvas = tk.Canvas(
            holder,
            bg=COLORS["surface"],
            highlightthickness=0,
            borderwidth=0,
        )
        scrollbar = ttk.Scrollbar(
            holder,
            orient="vertical",
            command=canvas.yview,
            style="Subtle.Vertical.TScrollbar",
        )
        inner = ttk.Frame(canvas, style="Surface.TFrame")
        window_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind(
            "<Configure>",
            lambda _event: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda event: canvas.itemconfigure(window_id, width=event.width),
        )
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        return canvas, inner

    def _build_preview_page(self, parent: ttk.Frame) -> ttk.Frame:
        page = ttk.Frame(parent, style="Surface.TFrame")
        self._page_header(
            page,
            2,
            "检查识别结果",
            "以下内容只在本机显示。请核对服务、线路和订阅信息；密码始终保持隐藏。",
        )
        actions = ttk.Frame(page, style="Surface.TFrame")
        actions.pack(side="bottom", fill="x", pady=(22, 0))
        self.preview_back_button = ttk.Button(
            actions,
            text="返回修改",
            style="Secondary.TButton",
            command=self.back_to_input,
        )
        self.preview_back_button.pack(side="left")
        self.continue_button = ttk.Button(
            actions,
            text="继续确认",
            style="Primary.TButton",
            command=lambda: self.show_step(3),
            width=14,
        )
        self.continue_button.pack(side="right")
        self.preview_canvas, self.preview_body = self._scrollable_page_body(page)
        return page

    def _build_confirm_page(self, parent: ttk.Frame) -> ttk.Frame:
        page = ttk.Frame(parent, style="Surface.TFrame")
        self._page_header(
            page,
            3,
            "确认保存到 1Password",
            "这是执行写入前的最后一步。请确认目标和操作类型，再使用右下角主按钮。",
        )
        actions = ttk.Frame(page, style="Surface.TFrame")
        actions.pack(side="bottom", fill="x", pady=(22, 0))
        self.confirm_back_button = ttk.Button(
            actions,
            text="返回检查",
            style="Secondary.TButton",
            command=lambda: self.show_step(2),
        )
        self.confirm_back_button.pack(side="left")
        self.confirm_button = ttk.Button(
            actions,
            text=DEFAULT_CONFIRM_TEXT,
            style="Primary.TButton",
            command=self.confirm,
            width=20,
        )
        self.confirm_button.pack(side="right")
        self.confirm_button.state(["disabled"])
        self.confirm_canvas, self.confirm_body = self._scrollable_page_body(page)
        return page

    def _card(
        self,
        parent: ttk.Frame,
        title: str,
        rows: Iterable[tuple[str, str]],
        *,
        accent: str | None = None,
    ) -> ttk.Frame:
        outer = tk.Frame(
            parent,
            bg=accent or COLORS["card_border"],
            highlightthickness=0,
        )
        outer.pack(fill="x", pady=(0, 20))
        card = ttk.Frame(outer, style="Card.TFrame", padding=(22, 19))
        card.pack(fill="both", expand=True, padx=(3 if accent else 1, 1), pady=1)
        ttk.Label(card, text=title, style="CardTitle.TLabel").pack(anchor="w")
        for label, value in rows:
            row = ttk.Frame(card, style="Card.TFrame")
            row.pack(fill="x", pady=(12, 0))
            ttk.Label(row, text=label, style="Muted.TLabel", width=13).pack(
                side="left", anchor="nw"
            )
            value_label = ttk.Label(
                row,
                text=value,
                style="Body.TLabel",
                wraplength=760,
                justify="left",
            )
            value_label.pack(side="left", fill="x", expand=True, anchor="nw")

            def resize_value(event: tk.Event[tk.Misc], target: ttk.Label = value_label) -> None:
                desired = max(360, event.width - 190)
                current = int(float(target.cget("wraplength")))
                if current != desired:
                    target.configure(wraplength=desired)

            row.bind("<Configure>", resize_value)
        return outer

    def _render_preview_cards(self, session: PreparedSession) -> None:
        for child in self.preview_body.winfo_children():
            child.destroy()
        operation_color = (
            COLORS["yellow"]
            if session.operation == "recreate_existing"
            else COLORS["green"]
        )
        self._card(
            self.preview_body,
            f"操作类型  ·  {operation_badge(session.operation)}",
            (
                ("服务名称", session.plan.service_display_name),
                ("1Password 标题", session.title),
                ("服务标识", session.service_id or "保存后生成"),
            ),
            accent=operation_color,
        )
        self._card(
            self.preview_body,
            "账号信息",
            (
                ("用户名", masked_state(session.plan.username_ref is not None)),
                ("密码", masked_state(session.plan.password_ref is not None)),
                (
                    "安全密码",
                    masked_state(session.plan.secondary_password_ref is not None),
                ),
            ),
        )
        route_rows: list[tuple[str, str]] = []
        for route in session.routes:
            suffix = ""
            route_warning_labels = warning_labels_for_display(route.warnings)
            if route_warning_labels:
                suffix = f"  ·  风险提示：{', '.join(route_warning_labels)}"
            route_rows.append((route.label, f"{route.new_url}{suffix}"))
        self._card(
            self.preview_body,
            "访问线路",
            route_rows or (("线路", "未识别到可写入线路"),),
        )
        subscription_rows: list[tuple[str, str]] = [
            ("到期时间", session.plan.expires or "未提供"),
            ("服务器", session.plan.server or "未提供"),
        ]
        known_roles = {"expires", "server"}
        subscription_rows.extend(
            (item.label, item.new_value)
            for item in session.subscriptions
            if item.role not in known_roles
        )
        self._card(self.preview_body, "订阅信息", subscription_rows)
        session_warning_labels = warning_labels_for_display(session.warnings)
        if session_warning_labels:
            self._card(
                self.preview_body,
                "需要人工复核",
                tuple(("提示", warning) for warning in session_warning_labels),
            )
        self.preview_canvas.yview_moveto(0)

    def _render_confirm_cards(self, session: PreparedSession) -> None:
        for child in self.confirm_body.winfo_children():
            child.destroy()
        operation = operation_badge(session.operation)
        action_detail = (
            "创建并验证新项目 → 切换本地登记 → 将旧项目移入 Archive"
            if session.operation == "recreate_existing"
            else "创建 1 个新登录项目，并进行非敏感字段回读验证"
        )
        self._card(
            self.confirm_body,
            "本次操作",
            (
                ("服务", session.plan.service_display_name),
                ("目标保险库", "Emby"),
                ("项目标题", session.title),
                ("类型", operation),
                ("执行顺序", action_detail),
            ),
            accent=(
                COLORS["yellow"]
                if session.operation == "recreate_existing"
                else COLORS["blue"]
            ),
        )
        risk_text = (
            "含明文 HTTP 线路；点击写入后仍会出现单独风险确认。"
            if session.requires_insecure_http_confirmation
            else "未发现需要额外确认的线路风险。"
        )
        identity_text = (
            "服务名称存在冲突；点击写入后仍会先要求身份复核。"
            if session.requires_service_review
            else "未发现服务身份冲突。"
        )
        self._card(
            self.confirm_body,
            "写入范围",
            (
                ("账号", masked_state(session.plan.username_ref is not None)),
                ("凭据", "密码内容保持隐藏，确认后由本地流程写入"),
                ("访问线路", f"{len(session.routes)} 条已核对线路"),
                (
                    "订阅信息",
                    "到期时间与服务器信息（仅写入已识别字段）",
                ),
            ),
        )
        self._card(
            self.confirm_body,
            "安全门",
            (("线路风险", risk_text), ("服务身份", identity_text)),
        )
        ttk.Label(
            self.confirm_body,
            text="点击主按钮才会开始 1Password 操作；返回或关闭窗口都不会写入。",
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            font=("Microsoft YaHei UI", 11),
            wraplength=700,
        ).pack(anchor="w", pady=(4, 0))
        self.confirm_canvas.yview_moveto(0)

    def show_step(self, step: int) -> None:
        if step not in (1, 2, 3):
            raise ValueError("step must be 1, 2, or 3")
        if step in (2, 3) and self.session is None:
            step = 1
        self.current_step = step
        for page in self.pages:
            page.pack_forget()
        self.pages[step - 1].pack(fill="both", expand=True)
        for index, (item, accent, number_label, title_label) in enumerate(
            self.step_labels, start=1
        ):
            active = index == step
            background = COLORS["surface_alt"] if active else COLORS["sidebar"]
            item.configure(bg=background)
            accent.configure(bg=COLORS["blue"] if active else COLORS["sidebar"])
            number_label.configure(
                bg=background,
                fg=COLORS["blue"] if active else COLORS["muted"],
            )
            title_label.configure(
                bg=background,
                fg=COLORS["text"] if active else COLORS["muted"],
            )
        if step == 3 and self.session is not None:
            self._render_confirm_cards(self.session)

    def _clear_placeholder(self, _event: tk.Event[tk.Misc] | None = None) -> None:
        if not self._placeholder_active:
            return
        self.raw.delete("1.0", "end")
        self.raw.configure(fg=COLORS["text"])
        self._placeholder_active = False

    def _restore_placeholder(self, _event: tk.Event[tk.Misc] | None = None) -> None:
        if not self.raw.get("1.0", "end-1c").strip():
            self._set_raw_placeholder()

    def _set_raw_placeholder(self) -> None:
        self.raw.delete("1.0", "end")
        self.raw.insert("1.0", f"{PASTE_PLACEHOLDER}\n\n")
        example_start = self.raw.index("end-1c")
        self.raw.insert("end", PASTE_EXAMPLE)
        self.raw.tag_add("placeholder_example", example_start, "end-1c")
        self.raw.tag_configure("placeholder_example", foreground=COLORS["muted_soft"])
        self.raw.configure(fg=COLORS["muted"])
        self._placeholder_active = True

    def _raw_value(self) -> str:
        return "" if self._placeholder_active else self.raw.get("1.0", "end-1c")

    def _set_preview(self, value: str) -> None:
        """Retain a non-visual compatibility hook for the audited test surface."""

        self._last_preview = value

    def parse(self) -> None:
        self.confirm_button.state(["disabled"])
        self.parse_button.state(["disabled"])
        self.status.set("正在本地隔离敏感字段并识别通知……")
        self.root.update_idletasks()
        try:
            session = self.workflow.prepare(self._raw_value())
            self.session = session
            self._set_preview(render_local_preview(session))
            self._render_preview_cards(session)
            self.confirm_button.configure(
                text=(
                    RECREATE_CONFIRM_TEXT
                    if session.operation == "recreate_existing"
                    else DEFAULT_CONFIRM_TEXT
                )
            )
            self.confirm_button.state(["!disabled"])
            self.status.set("识别完成，尚未写入 1Password")
            self.show_step(2)
        except Exception as exc:
            self.workflow.cancel()
            self.session = None
            self.confirm_button.configure(text=DEFAULT_CONFIRM_TEXT)
            self._set_preview("")
            self.status.set("识别未完成；未执行任何写入")
            message = (
                str(exc)
                if type(exc).__module__.startswith("emby_broker")
                else "通知识别失败；详细内容已抑制。请检查通知是否完整后重试。"
            )
            messagebox.showerror("未执行写入", message, parent=self.root)
        finally:
            self.parse_button.state(["!disabled"])

    def confirm(self) -> None:
        session = self.session
        if session is None:
            return
        insecure = False
        reviewed = False
        recreating = getattr(session, "operation", "create") == "recreate_existing"
        if session.requires_service_review:
            reviewed = messagebox.askyesno(
                "服务身份复核",
                "模型选择的既有 service_id 与可见服务名称存在冲突。已人工核对并继续？",
                parent=self.root,
            )
            if not reviewed:
                self.status.set("服务身份未确认，未写入")
                return
        if session.requires_insecure_http_confirmation:
            action = "重建并替换该既有项目" if recreating else "写入 1Password"
            insecure = messagebox.askyesno(
                "HTTP 风险确认",
                "检测到线路使用明文 HTTP，连接内容可能被中间人观察或篡改。\n\n"
                "你已经在预览中确认了目标地址。\n"
                f"是否仍然确认{action}？",
                parent=self.root,
            )
            if not insecure:
                self.status.set("HTTP 风险未确认，未写入")
                return
        elif not messagebox.askyesno(
            "重建替换确认" if recreating else "最后确认",
            (
                "确认重建并替换：先创建并验证新项目，切换本地 registry，"
                "最后将旧项目移入 Archive？"
                if recreating
                else "按当前本地预览执行一次写入？"
            ),
            parent=self.root,
        ):
            self.status.set("已取消，未写入")
            return
        self.confirm_button.state(["disabled"])
        try:
            result = self.workflow.confirm(
                session,
                insecure_http_confirmed=insecure,
                service_review_confirmed=reviewed,
            )
            self.raw.delete("1.0", "end")
            self._set_preview("")
            self.session = None
            self.confirm_button.configure(text=DEFAULT_CONFIRM_TEXT)
            self.status.set("写入与非敏感回读验证成功")
            if hasattr(self, "pages"):
                self._set_raw_placeholder()
                self.show_step(1)
            messagebox.showinfo(
                "完成",
                (
                    "操作成功。新项目已创建并验证，本地登记已切换。\n"
                    "旧项目已不存在，无需归档。"
                    if getattr(result, "old_item_already_absent", False)
                    else f"操作成功。service_id={result.service_id}"
                ),
                parent=self.root,
            )
        except Exception as exc:
            self.workflow.cancel()
            self.session = None
            self.confirm_button.configure(text=DEFAULT_CONFIRM_TEXT)
            self.status.set("结果失败或不确定；禁止自动重试")
            message = (
                str(exc)
                if type(exc).__module__.startswith("emby_broker")
                else "执行失败；详细内容已抑制。请先人工检查 1Password，禁止自动重试。"
            )
            messagebox.showerror("已停止", message, parent=self.root)

    def back_to_input(self) -> None:
        self.workflow.cancel()
        self.session = None
        self._set_preview("")
        self.confirm_button.configure(text=DEFAULT_CONFIRM_TEXT)
        self.confirm_button.state(["disabled"])
        self.status.set("已返回修改；先前预览已作废")
        self.show_step(1)
        self.raw.focus_set()

    def cancel(self) -> None:
        self.workflow.cancel()
        self.session = None
        self.raw.delete("1.0", "end")
        self._set_preview("")
        self.confirm_button.configure(text=DEFAULT_CONFIRM_TEXT)
        self.confirm_button.state(["disabled"])
        self._set_raw_placeholder()
        self.status.set("已清空；内存中的通知引用已取消")
        self.show_step(1)

    def show_about(self) -> None:
        messagebox.showinfo(
            "关于 Emby 1Password Broker",
            "Emby 1Password Broker\n"
            f"版本 v{APP_VERSION}\n\n"
            "本地优先：敏感值在本机隔离，预览确认后才写入 1Password。\n\n"
            "GitHub：github.com/PicaChill/emby-1password-broker",
            parent=self.root,
        )

    def close(self) -> None:
        self.workflow.cancel()
        self.raw.delete("1.0", "end")
        self._set_preview("")
        self.root.destroy()


def main() -> int:
    enable_windows_dpi_awareness()
    root = tk.Tk()
    root.withdraw()
    startup_report = check_startup_environment()
    if not startup_report.local_state_ready:
        messagebox.showerror(
            "启动环境检查失败",
            "本地状态目录不可用或不可写。请允许当前用户访问 "
            "%LOCALAPPDATA%\\Emby1PasswordAI 后重试。",
            parent=root,
        )
        root.destroy()
        return 2
    try:
        registry = ServiceRegistry().load()
        workflow = ProductionWorkflow(
            registry=registry,
            planner=OpenAIPlanner(),
            adapter=ProductionOpAdapter(),
            audit=AuditWriter(),
        )
    except Exception:
        messagebox.showerror(
            "启动失败",
            "本地登记或应用目录无法安全加载；详细内容已抑制。请检查目录权限后重试。",
            parent=root,
        )
        root.destroy()
        return 2
    root.deiconify()
    Emby1PasswordApp(root, workflow, startup_report=startup_report)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
