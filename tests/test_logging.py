"""
Logging: LOG_LEVEL sets the level (default INFO); at INFO the JSON inputs are summarised (rows,
steps per series, a warning for series without BIDDING_TIME steps) and the full datafev response
and JSON inputs are only logged at DEBUG. No database, no datafev, no solver.
"""
import logging

import httpx
import pytest

import services.app as app_module
from project.helper.helper import ConsoleFormatter, apply_log_level, log_level_from_env, logger
from utils.inputs_builder import summarize_inputs

LOGGER = "MyLogger"


def _series(rid, n, key="Resource_Id"):
    return {key: rid, **{str(t): 1.0 for t in range(n)}}


# --- LOG_LEVEL ---------------------------------------------------------------------------

@pytest.mark.parametrize("value, level", [(None, logging.INFO), ("", logging.INFO), ("debug", logging.DEBUG),
                                          (" WARNING ", logging.WARNING), ("ERROR", logging.ERROR)])
def test_log_level_from_env(monkeypatch, value, level):
    if value is None:
        monkeypatch.delenv("LOG_LEVEL", raising=False)
    else:
        monkeypatch.setenv("LOG_LEVEL", value)
    assert log_level_from_env() == (level, None)


def test_unknown_log_level_falls_back_to_info(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "verbose")
    assert log_level_from_env() == (logging.INFO, "VERBOSE")


def test_unknown_log_level_warns_without_a_level_in_the_text(monkeypatch, caplog):
    monkeypatch.setattr(logger, "level", logger.level)  # restored after the test
    monkeypatch.setenv("LOG_LEVEL", "verbose")
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        apply_log_level()
    assert logger.level == logging.INFO
    (record,) = caplog.records
    assert record.levelno == logging.WARNING
    assert record.getMessage() == "LOG_LEVEL='VERBOSE' is not a log level: INFO used."  # label from format


def test_apply_log_level_sets_the_logger_level(monkeypatch):
    monkeypatch.setattr(logger, "level", logger.level)  # restored after the test
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    apply_log_level()
    assert logger.level == logging.DEBUG
    monkeypatch.delenv("LOG_LEVEL")
    apply_log_level()
    assert logger.level == logging.INFO


# --- console format ----------------------------------------------------------------------

def _record(level, message):
    return logging.LogRecord("MyLogger", level, __file__, 1, message, None, None)


@pytest.mark.parametrize("level, message, line", [
    (logging.DEBUG, "JSON INPUTS: {}", "JSON INPUTS: {}"),
    (logging.INFO, "Data loaded successfully.", "Data loaded successfully."),
    (logging.WARNING, "EV cluster 1: NULL value", "WARNING: EV cluster 1: NULL value"),
    (logging.ERROR, "Database error: x", "ERROR: Database error: x"),
    (logging.CRITICAL, "down", "CRITICAL: down"),
    (logging.WARNING, "DATAFEV_URL is not set", "WARNING: DATAFEV_URL is not set"),
])
def test_console_shows_the_level_from_warning_up(level, message, line):
    assert ConsoleFormatter().format(_record(level, message)) == line


def test_console_and_file_handlers_formats():
    console = [h for h in logger.handlers if type(h) is logging.StreamHandler]
    files = [h for h in logger.handlers if isinstance(h, logging.FileHandler)]
    assert [type(h.formatter) for h in console] == [ConsoleFormatter]
    # logs.log unchanged: time, level and message on every line
    assert [h.formatter._fmt for h in files] == ['%(asctime)s - %(levelname)s - %(message)s']


# --- summarize_inputs --------------------------------------------------------------------

def test_summary_counts_rows_and_steps_and_skips_metadata():
    inputs = {"Target date": "2026-11-28", "Load errors": {"Wind generation": "OperationalError: x"},
              "Energy resources": [{"Resource_Id": "12", "ResourceType": "PV"}] * 3,
              "Nodes DSO": [],
              "PV generation": [_series("12", 96), _series("13", 96)],
              "Prices": [_series("Energy", 96, key="Price")]}
    info, warnings = summarize_inputs(inputs, 96)
    assert info == ["Inputs (BIDDING_TIME=96):",
                    "  Energy resources: 3 rows",
                    "  Nodes DSO: 0 rows",
                    "  PV generation: 2 series, 96 steps (2)",
                    "  Prices: 1 series, 96 steps (1)"]
    assert warnings == []


def test_summary_flags_series_without_bidding_time_steps():
    inputs = {"EV Cluster Power": [_series("C1", 96), _series("C2", 24), _series("C3", 24)],
              "Prices": [_series("Energy", 96, key="Price"), {"Price": "Gas"}]}  # Gas: no values
    info, warnings = summarize_inputs(inputs, 96)
    assert info[1:] == ["  EV Cluster Power: 3 series, 24 steps (2), 96 steps (1)",
                        "  Prices: 2 series, 0 steps (1), 96 steps (1)"]
    assert warnings == ["EV Cluster Power: 2 series with a length != BIDDING_TIME=96: ['C2', 'C3']",
                        "Prices: 1 series with a length != BIDDING_TIME=96: ['Gas']"]


# --- app: dumps only at DEBUG ------------------------------------------------------------

INPUTS = {"Energy resources": [{"Resource_Id": "12", "ResourceType": "PV"}],
          "PV generation": [_series("12", 5)]}


def test_json_inputs_at_info_are_summarised(caplog):
    with caplog.at_level(logging.INFO, logger=LOGGER):
        app_module.log_json_inputs(INPUTS)
    assert not any("JSON INPUTS" in m for m in caplog.messages)
    assert f"Inputs (BIDDING_TIME={app_module.BIDDING_TIME}):" in caplog.messages
    assert "  PV generation: 1 series, 5 steps (1)" in caplog.messages
    (warning,) = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "PV generation: 1 series with a length != BIDDING_TIME" in warning.getMessage()


def test_json_inputs_at_debug_are_dumped(caplog):
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        app_module.log_json_inputs(INPUTS)
    (dump,) = [r for r in caplog.records if r.getMessage().startswith("JSON INPUTS: ")]
    assert dump.levelno == logging.DEBUG and '"PV generation"' in dump.getMessage()


@pytest.fixture
def datafev(monkeypatch):
    monkeypatch.setattr(app_module, "DATAFEV_URL", "http://datafev.test:8000")
    response = {"cluster_forecasts": [{"cluster_id": "1"}], "charging_schedules": [], "secret_detail": 42}
    monkeypatch.setattr(app_module.httpx, "post", lambda url, json, timeout: httpx.Response(
        200, json=response, request=httpx.Request("POST", url)))
    return app_module.EvRequest(cel_id=4)


@pytest.mark.parametrize("level, dumped", [(logging.INFO, False), (logging.DEBUG, True)])
def test_datafev_response_is_dumped_only_at_debug(caplog, datafev, level, dumped):
    with caplog.at_level(level, logger=LOGGER):
        app_module.call_datafev(datafev)
    assert "datafev OK: 1 cluster forecasts, 0 charging schedules" in caplog.messages
    dumps = [r for r in caplog.records if r.getMessage().startswith("datafev full response: ")]
    assert len(dumps) == dumped
    assert all(r.levelno == logging.DEBUG and "secret_detail" in r.getMessage() for r in dumps)
