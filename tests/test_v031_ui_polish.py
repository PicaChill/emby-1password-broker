from __future__ import annotations

from pathlib import Path

from emby_broker.app import (
    APP_VERSION,
    DEFAULT_MIN_HEIGHT,
    DEFAULT_MIN_WIDTH,
    DEFAULT_CONFIRM_TEXT,
    PRIMARY_PARSE_TEXT,
    RECREATE_CONFIRM_TEXT,
    SIDEBAR_WIDTH,
    START_STATUS_TEXT,
    desktop_window_geometry,
    startup_chip_specs,
)
from emby_broker.startup_checks import StartupCheck, StartupReport, check_startup_environment


def test_chinese_startup_status_labels() -> None:
    report = check_startup_environment(
        environ={"LOCALAPPDATA": "ignored"},
        which=lambda _name: None,
        state_dir=Path("ignored"),
        write_probe=lambda _path: None,
    )
    labels = {check.key: check.label for check in report.checks}
    assert labels == {
        "op_cli": "1Password CLI",
        "op_integration": "1Password 集成",
        "openai_api_key": "OpenAI API 密钥",
        "local_state": "本地状态",
    }
    assert START_STATUS_TEXT == "等待粘贴通知"


def test_primary_action_labels_are_explicit() -> None:
    assert PRIMARY_PARSE_TEXT == "识别通知"
    assert DEFAULT_CONFIRM_TEXT == "确认写入 1Password"


def test_normal_startup_status_is_simplified_to_three_chips() -> None:
    report = StartupReport(
        (
            StartupCheck("op_cli", "1Password CLI", True, "已就绪", ""),
            StartupCheck("op_integration", "1Password 集成", True, "已连接", ""),
            StartupCheck("openai_api_key", "OpenAI API 密钥", True, "当前进程可用", ""),
            StartupCheck("local_state", "本地状态", True, "可写", ""),
        )
    )
    assert startup_chip_specs(report) == (
        ("1Password 已连接", True),
        ("OpenAI 已配置", True),
        ("本地状态正常", True),
    )


def test_abnormal_startup_status_keeps_cli_and_integration_distinct() -> None:
    report = StartupReport(
        (
            StartupCheck("op_cli", "1Password CLI", False, "未安装", ""),
            StartupCheck("op_integration", "1Password 集成", False, "未连接", ""),
            StartupCheck("openai_api_key", "OpenAI API 密钥", False, "未提供", ""),
            StartupCheck("local_state", "本地状态", True, "可写", ""),
        )
    )
    assert startup_chip_specs(report) == (
        ("1Password CLI 未安装", False),
        ("1Password 集成未连接", False),
        ("OpenAI 未配置", False),
        ("本地状态正常", True),
    )


def test_danger_confirmation_wording_is_unchanged() -> None:
    assert RECREATE_CONFIRM_TEXT == "确认重建并替换"
    source = (
        Path(__file__).resolve().parents[1] / "src" / "emby_broker" / "app.py"
    ).read_text(encoding="utf-8")
    assert '"HTTP 风险确认"' in source
    assert '"重建替换确认" if recreating else "最后确认"' in source


def test_version_label_is_v031() -> None:
    assert APP_VERSION == "0.3.1"


def test_default_window_is_centered_and_desktop_class() -> None:
    width, height, x, y = desktop_window_geometry(1920, 1080)
    assert width >= DEFAULT_MIN_WIDTH
    assert height >= DEFAULT_MIN_HEIGHT
    assert x > 0
    assert y > 0
    assert width + x < 1920
    assert height + y < 1080
    assert SIDEBAR_WIDTH >= 185


def test_api_key_value_is_never_rendered() -> None:
    sentinel = "synthetic_api_key_value_must_not_render"
    report = check_startup_environment(
        environ={"OPENAI_API_KEY": sentinel, "LOCALAPPDATA": "ignored"},
        which=lambda _name: None,
        state_dir=Path("ignored"),
        write_probe=lambda _path: None,
    )
    rendered = "\n".join(report.lines())
    assert sentinel not in rendered
    assert "当前进程可用" in rendered
