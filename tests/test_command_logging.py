"""命令日志与日志级别开关测试。"""
import logging

import pytest

from app.bootstrap import current_level_name, resolve_level, set_log_level, setup_logging
from app.config import settings
from core.command import run_command


@pytest.fixture(autouse=True)
def restore_settings():
    level, commands, limit = settings.log_level, settings.log_commands, settings.log_output_limit
    root_level = logging.getLogger().level
    yield
    settings.log_level, settings.log_commands, settings.log_output_limit = level, commands, limit
    logging.getLogger().setLevel(root_level)


def test_run_command_logs_command_and_result(caplog):
    with caplog.at_level(logging.INFO, logger="videosearch.command"):
        result = run_command(["printf", "videosearch-log-probe"], timeout=10, label="测试")
    assert result.ok
    assert result.stdout == "videosearch-log-probe"
    text = caplog.text
    assert "执行命令：printf videosearch-log-probe" in text
    assert "返回码=0" in text
    assert "stdout：videosearch-log-probe" in text


def test_run_command_reports_missing_binary(caplog):
    with caplog.at_level(logging.INFO, logger="videosearch.command"):
        result = run_command(["videosearch-no-such-binary"], timeout=5, label="测试")
    assert not result.ok
    assert "命令不存在" in result.error
    assert "命令不存在" in caplog.text


def test_debug_level_prints_full_output(caplog):
    settings.log_output_limit = 5
    setup_logging("DEBUG")
    with caplog.at_level(logging.DEBUG, logger="videosearch.command"):
        run_command(["printf", "0123456789"], timeout=10, label="测试")
    assert "已截断" in caplog.text
    assert "stdout 全文" in caplog.text


def test_command_log_switch_off(caplog):
    settings.log_commands = False
    with caplog.at_level(logging.INFO, logger="videosearch.command"):
        run_command(["printf", "silent"], timeout=10, label="测试")
    assert "执行命令" not in caplog.text
    assert "stdout：" not in caplog.text


def test_log_level_switch_is_runtime_effective():
    setup_logging("WARNING")
    assert current_level_name() == "WARNING"
    assert set_log_level("DEBUG") == logging.DEBUG
    assert current_level_name() == "DEBUG"
    assert settings.log_level == "DEBUG"
    assert set_log_level("ERROR") == logging.ERROR


@pytest.mark.parametrize("value,expected", [
    ("debug", logging.DEBUG), ("INFO", logging.INFO),
    ("warn", logging.WARNING), ("quiet", logging.WARNING),
    ("verbose", logging.DEBUG), ("nonsense", logging.INFO),
    (logging.ERROR, logging.ERROR),
])
def test_resolve_level(value, expected):
    assert resolve_level(value) == expected


def test_setup_logging_is_idempotent():
    setup_logging("INFO")
    count = len(logging.getLogger().handlers)
    setup_logging("DEBUG")
    assert len(logging.getLogger().handlers) == count