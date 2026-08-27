"""Minimal Windows tkinter entry point for the production MVP."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from .audit import AuditWriter
from .planner import OpenAIPlanner
from .production_op_adapter import ProductionOpAdapter
from .production_registry import ServiceRegistry
from .startup_checks import StartupReport, check_startup_environment
from .workflow import PreparedSession, ProductionWorkflow, render_local_preview


DEFAULT_CONFIRM_TEXT = "确认写入 1Password"
RECREATE_CONFIRM_TEXT = "确认重建并替换"


class Emby1PasswordApp:
    def __init__(
        self,
        root: tk.Tk,
        workflow: ProductionWorkflow,
        *,
        startup_report: StartupReport | None = None,
    ) -> None:
        self.root = root
        self.workflow = workflow
        self.session: PreparedSession | None = None
        root.title("Emby → 1Password")
        root.geometry("900x700")
        root.protocol("WM_DELETE_WINDOW", self.close)

        frame = ttk.Frame(root, padding=12)
        frame.pack(fill="both", expand=True)
        if startup_report is not None:
            checks = ttk.LabelFrame(frame, text="Startup checks", padding=8)
            checks.pack(fill="x", pady=(0, 10))
            for line in startup_report.lines():
                ttk.Label(checks, text=line, wraplength=840).pack(anchor="w")
        ttk.Label(frame, text="粘贴完整 Emby 通知（原文只保留在本窗口内存）").pack(anchor="w")
        self.raw = tk.Text(frame, height=14, wrap="word")
        self.raw.pack(fill="x", pady=(4, 8))
        controls = ttk.Frame(frame)
        controls.pack(fill="x")
        ttk.Button(controls, text="解析并预览", command=self.parse).pack(side="left")
        ttk.Button(controls, text="取消/清空", command=self.cancel).pack(side="left", padx=8)
        self.confirm_button = ttk.Button(controls, text=DEFAULT_CONFIRM_TEXT, command=self.confirm)
        self.confirm_button.pack(side="left")
        self.confirm_button.state(["disabled"])
        self.status = tk.StringVar(value="等待输入")
        ttk.Label(controls, textvariable=self.status).pack(side="right")
        ttk.Label(frame, text="本地预览（不要复制到日志或工单）").pack(anchor="w", pady=(12, 0))
        self.preview = tk.Text(frame, height=24, wrap="none", state="disabled")
        self.preview.pack(fill="both", expand=True, pady=(4, 0))

    def _set_preview(self, value: str) -> None:
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", value)
        self.preview.configure(state="disabled")

    def parse(self) -> None:
        self.confirm_button.state(["disabled"])
        self.status.set("正在解析……")
        self.root.update_idletasks()
        try:
            session = self.workflow.prepare(self.raw.get("1.0", "end-1c"))
            self.session = session
            self._set_preview(render_local_preview(session))
            self.confirm_button.configure(
                text=(
                    RECREATE_CONFIRM_TEXT
                    if session.operation == "recreate_existing"
                    else DEFAULT_CONFIRM_TEXT
                )
            )
            self.confirm_button.state(["!disabled"])
            self.status.set("预览就绪，尚未写入")
        except Exception as exc:
            self.workflow.cancel()
            self.session = None
            self.confirm_button.configure(text=DEFAULT_CONFIRM_TEXT)
            self._set_preview("")
            self.status.set("已安全停止")
            message = str(exc) if type(exc).__module__.startswith("emby_broker") else "解析失败；详细内容已抑制。"
            messagebox.showerror("未执行写入", message)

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
            message = str(exc) if type(exc).__module__.startswith("emby_broker") else "执行失败；详细内容已抑制，禁止自动重试。"
            messagebox.showerror("已停止", message, parent=self.root)

    def cancel(self) -> None:
        self.workflow.cancel()
        self.session = None
        self.raw.delete("1.0", "end")
        self._set_preview("")
        self.confirm_button.configure(text=DEFAULT_CONFIRM_TEXT)
        self.confirm_button.state(["disabled"])
        self.status.set("已取消并清空内存引用")

    def close(self) -> None:
        self.workflow.cancel()
        self.raw.delete("1.0", "end")
        self._set_preview("")
        self.root.destroy()


def main() -> int:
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
            "本地登记或应用目录无法安全加载；详细内容已抑制。",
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
