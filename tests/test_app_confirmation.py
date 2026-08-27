from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from emby_broker.app import Emby1PasswordApp


class FakeWorkflow:
    def __init__(self) -> None:
        self.confirm_calls: list[dict[str, bool]] = []
        self.old_item_already_absent = False

    def confirm(self, session: object, **kwargs: bool) -> object:
        self.confirm_calls.append(dict(kwargs))
        return SimpleNamespace(
            service_id="00000000-0000-4000-8000-000000000008",
            old_item_already_absent=self.old_item_already_absent,
        )

    def cancel(self) -> None:
        pass


class FakeWidget:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def delete(self, *args: object) -> None:
        self.calls.append(args)

    def state(self, *args: object) -> None:
        self.calls.append(args)

    def configure(self, **kwargs: object) -> None:
        self.calls.append((kwargs,))


class FakeStatus:
    def __init__(self) -> None:
        self.value = ""

    def set(self, value: str) -> None:
        self.value = value


def make_app(
    *, http: bool, conflict: bool = False, operation: str = "create"
) -> tuple[Emby1PasswordApp, FakeWorkflow]:
    app = Emby1PasswordApp.__new__(Emby1PasswordApp)
    workflow = FakeWorkflow()
    app.root = object()
    app.workflow = workflow
    app.session = SimpleNamespace(
        requires_insecure_http_confirmation=http,
        requires_service_review=conflict,
        operation=operation,
    )
    app.confirm_button = FakeWidget()
    app.raw = FakeWidget()
    app.status = FakeStatus()
    app._set_preview = Mock()
    return app, workflow


class AppConfirmationTests(unittest.TestCase):
    def test_typed_prompt_removed_and_yes_no_present_in_source(self) -> None:
        source = (
            Path(__file__).resolve().parents[1] / "src" / "emby_broker" / "app.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn("simpledialog", source)
        self.assertNotIn("INSECURE_HTTP", source)
        self.assertIn("messagebox.askyesno", source)
        self.assertIn("HTTP 风险确认", source)

    @patch("emby_broker.app.messagebox.showinfo")
    @patch("emby_broker.app.messagebox.askyesno", return_value=False)
    def test_http_no_causes_no_mutation(self, askyesno: Mock, showinfo: Mock) -> None:
        app, workflow = make_app(http=True)
        app.confirm()
        self.assertEqual(workflow.confirm_calls, [])
        self.assertEqual(askyesno.call_count, 1)
        self.assertEqual(askyesno.call_args.args[0], "HTTP 风险确认")
        self.assertEqual(app.status.value, "HTTP 风险未确认，未写入")
        showinfo.assert_not_called()

    @patch("emby_broker.app.messagebox.showinfo")
    @patch("emby_broker.app.messagebox.askyesno", return_value=True)
    def test_http_yes_permits_one_mutation_without_second_confirm(
        self, askyesno: Mock, showinfo: Mock
    ) -> None:
        app, workflow = make_app(http=True)
        app.confirm()
        self.assertEqual(
            workflow.confirm_calls,
            [
                {
                    "insecure_http_confirmed": True,
                    "service_review_confirmed": False,
                }
            ],
        )
        self.assertEqual(askyesno.call_count, 1)
        self.assertEqual(askyesno.call_args.args[0], "HTTP 风险确认")
        showinfo.assert_called_once()

    @patch("emby_broker.app.messagebox.showinfo")
    @patch("emby_broker.app.messagebox.askyesno", return_value=True)
    def test_non_http_path_keeps_generic_final_confirm(
        self, askyesno: Mock, showinfo: Mock
    ) -> None:
        app, workflow = make_app(http=False)
        app.confirm()
        self.assertEqual(len(workflow.confirm_calls), 1)
        self.assertEqual(
            workflow.confirm_calls[0]["insecure_http_confirmed"], False
        )
        self.assertEqual(askyesno.call_count, 1)
        self.assertEqual(askyesno.call_args.args[0], "最后确认")
        showinfo.assert_called_once()

    @patch("emby_broker.app.messagebox.showinfo")
    @patch("emby_broker.app.messagebox.askyesno", side_effect=[True, True])
    def test_service_review_precedes_http_final_confirm(
        self, askyesno: Mock, showinfo: Mock
    ) -> None:
        app, workflow = make_app(http=True, conflict=True)
        app.confirm()
        self.assertEqual(
            [call.args[0] for call in askyesno.call_args_list],
            ["服务身份复核", "HTTP 风险确认"],
        )
        self.assertEqual(len(workflow.confirm_calls), 1)
        showinfo.assert_called_once()

    @patch("emby_broker.app.messagebox.showinfo")
    @patch("emby_broker.app.messagebox.askyesno", return_value=False)
    def test_recreate_non_http_confirmation_is_explicit(
        self, askyesno: Mock, showinfo: Mock
    ) -> None:
        app, workflow = make_app(http=False, operation="recreate_existing")
        app.confirm()
        self.assertEqual(workflow.confirm_calls, [])
        self.assertEqual(askyesno.call_args.args[0], "重建替换确认")
        self.assertIn("确认重建并替换", askyesno.call_args.args[1])
        showinfo.assert_not_called()

    def test_recreate_button_wording_is_explicit_in_source(self) -> None:
        source = (
            Path(__file__).resolve().parents[1] / "src" / "emby_broker" / "app.py"
        ).read_text(encoding="utf-8")
        self.assertIn('RECREATE_CONFIRM_TEXT = "确认重建并替换"', source)

    @patch("emby_broker.app.messagebox.showinfo")
    @patch("emby_broker.app.messagebox.askyesno", return_value=True)
    def test_already_absent_recreate_shows_normal_success_message(
        self, askyesno: Mock, showinfo: Mock
    ) -> None:
        app, workflow = make_app(http=False, operation="recreate_existing")
        workflow.old_item_already_absent = True
        app.confirm()
        message = showinfo.call_args.args[1]
        self.assertIn("操作成功", message)
        self.assertIn("旧项目已不存在，无需归档", message)
        self.assertNotIn("部分", message)


if __name__ == "__main__":
    unittest.main()
