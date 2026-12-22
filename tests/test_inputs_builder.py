"""
build_inputs: a failed "Energy resources" load must raise (DatabaseLoadingError),
while the other DB loads keep warning and continuing.
"""
import logging

import psycopg2
import pytest

import utils.inputs_builder as ib
from project.helper.exceptions import DatabaseLoadingError, DataLoadingError

RESOURCE_ROWS = [{"ResourceType": "PV", "Resource_Id": "12", "Cel": 4, "ResourceNode": "3"}]


def _fail(*_):
    raise psycopg2.OperationalError('connection to server at "host.docker.internal" failed: timeout expired')


@pytest.fixture
def db_stubs(monkeypatch):
    """Replace every DB fetcher used by build_inputs: no database connection in tests."""
    for name in dir(ib):
        if name.startswith("fetch_"):
            monkeypatch.setattr(ib, name, lambda *_: [])
    monkeypatch.setattr(ib, "fetch_dso_resources_input_data", lambda *_: list(RESOURCE_ROWS))
    return monkeypatch


def test_resources_are_loaded(db_stubs):
    assert ib.build_inputs()["Energy resources"] == RESOURCE_ROWS


def test_resource_load_failure_raises(db_stubs):
    db_stubs.setattr(ib, "fetch_dso_resources_input_data", _fail)
    with pytest.raises(DatabaseLoadingError, match="Failed to load Energy resources") as exc:
        ib.build_inputs()
    assert isinstance(exc.value.__cause__, psycopg2.OperationalError)
    assert isinstance(exc.value, DataLoadingError)  # existing DataLoadingError handlers still apply


@pytest.mark.parametrize("fetcher, key", [
    ("fetch_pv_data", "PV generation"),
    ("fetch_wind_data", "Wind generation"),
    ("fetch_day_ahead_market_prices", "Prices"),
])
def test_other_load_failures_are_still_swallowed(db_stubs, fetcher, key, caplog):
    db_stubs.setattr(ib, fetcher, _fail)
    with caplog.at_level(logging.INFO, logger="MyLogger"):
        inputs = ib.build_inputs()
    assert inputs[key] == []
    assert inputs["Energy resources"] == RESOURCE_ROWS
    (warning,) = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert warning.getMessage().startswith(f"Failed to load {key} — ")
    assert "Energy resources data from DB successfully merged." in caplog.messages  # INFO


# --- target date -----------------------------------------------------------------------

import datetime as dt

DATED_FETCHERS = ["fetch_pv_data", "fetch_wind_data", "fetch_geothermal_data", "fetch_hydrogen_data",
                  "fetch_biomass_data", "fetch_biogas_data", "fetch_day_ahead_market_prices"]


def test_every_dated_fetcher_gets_the_same_target_date(db_stubs, monkeypatch):
    seen = {}

    def recorder(name):
        def fetch(day, *_):
            seen[name] = day
            return []
        return fetch

    for name in DATED_FETCHERS:
        db_stubs.setattr(ib, name, recorder(name))
    inputs = ib.build_inputs(dt.date(2026, 3, 1))
    assert seen == {name: dt.date(2026, 3, 1) for name in DATED_FETCHERS}
    assert inputs[ib.TARGET_DATE_KEY] == "2026-03-01"


def test_default_target_date_is_tomorrow_in_utc(monkeypatch):
    class FakeDatetime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            # 23:30 UTC on the 27th is already the 28th in UTC+1: tomorrow must still be the 28th
            assert tz is dt.timezone.utc
            return dt.datetime(2026, 11, 27, 23, 30, tzinfo=dt.timezone.utc)

    monkeypatch.setattr(ib, "datetime", FakeDatetime)
    assert ib.default_target_date() == dt.date(2026, 11, 28)


def test_build_inputs_defaults_to_tomorrow_utc(db_stubs, monkeypatch):
    monkeypatch.setattr(ib, "default_target_date", lambda: dt.date(2030, 1, 2))
    assert ib.build_inputs()[ib.TARGET_DATE_KEY] == "2030-01-02"


def test_failed_load_is_recorded_with_its_exception(db_stubs):
    db_stubs.setattr(ib, "fetch_pv_data", _fail)
    inputs = ib.build_inputs(dt.date(2026, 3, 1))
    assert inputs[ib.LOAD_ERRORS_KEY] == {
        "PV generation": 'OperationalError: connection to server at "host.docker.internal" failed: timeout expired'}


# --- no database connection: fail fast -------------------------------------------------

import utils.db_loader as db_loader
from project.helper.exceptions import DatabaseConnectionError


def test_get_connection_failure_is_a_database_connection_error(monkeypatch):
    seen = {}

    def refuse(**kwargs):
        seen.update(kwargs)
        raise psycopg2.OperationalError("connection to server failed: timeout expired")

    monkeypatch.setattr(db_loader.psycopg2, "connect", refuse)
    with pytest.raises(DatabaseConnectionError, match="Cannot connect to the database: .*timeout expired") as exc:
        db_loader.get_connection()
    assert isinstance(exc.value.__cause__, psycopg2.OperationalError)
    assert isinstance(exc.value, DatabaseLoadingError)  # mapped to 503 by the API
    assert seen["connect_timeout"] == db_loader.DB_CONNECT_TIMEOUT == 10


@pytest.mark.parametrize("first_failing", ["fetch_dso_powerflow_input_data", "fetch_dso_resources_input_data",
                                           "fetch_pv_data"])
def test_connection_failure_stops_at_the_first_load(db_stubs, first_failing):
    """
    Without a connection every load would wait for its own connect timeout (about 80 s in all).
    The first DatabaseConnectionError, from an optional or the required load, is raised at once.
    """
    calls = []

    def no_connection(*_):
        calls.append(first_failing)
        raise DatabaseConnectionError("Cannot connect to the database: timeout expired")

    def must_not_run(*_):
        pytest.fail("no load may run after the connection failed")

    # Every load that runs after the failing one must not be called
    order = ["fetch_dso_powerflow_input_data", "fetch_tso_powerflow_input_data",
             "fetch_dso_powerflow_nodes_input_data", "fetch_tso_powerflow_nodes_input_data",
             "fetch_dso_powerflow_lines_input_data", "fetch_tso_powerflow_lines_input_data",
             "fetch_dso_tso_boundary_input_data", "fetch_dso_resources_input_data",
             "fetch_electrical_load_data", "fetch_hydrogen_data", "fetch_hp_load_data", "fetch_pv_data",
             "fetch_wind_data", "fetch_biomass_data", "fetch_biogas_data", "fetch_geothermal_data",
             "fetch_day_ahead_market_prices"]
    db_stubs.setattr(ib, first_failing, no_connection)
    for name in order[order.index(first_failing) + 1:]:
        db_stubs.setattr(ib, name, must_not_run)

    with pytest.raises(DatabaseConnectionError, match="Cannot connect to the database"):
        ib.build_inputs(dt.date(2026, 3, 1))
    assert calls == [first_failing]


# --- EVs: only from datafev ------------------------------------------------------------

def test_no_ev_data_is_read_from_the_database(db_stubs):
    assert not hasattr(ib, "fetch_ev_data")
    inputs = ib.build_inputs(dt.date(2026, 3, 1))
    assert [inputs[k] for k in ("EV Downward Capability", "EV Upward Capability", "EV Cluster Power")] == [[], [], []]


def test_electric_vehicle_rows_of_the_resources_table_are_ignored(db_stubs, caplog):
    ev_rows = [{"Resource_Id": "E1", "ResourceType": "ElectricVehicle"},
               {"Resource_Id": 7, "ResourceType": "ElectricVehicle"}]
    db_stubs.setattr(ib, "fetch_dso_resources_input_data", lambda *_: list(RESOURCE_ROWS) + ev_rows)
    with caplog.at_level(logging.WARNING, logger="MyLogger"):
        inputs = ib.build_inputs(dt.date(2026, 3, 1))
    assert inputs["Energy resources"] == RESOURCE_ROWS
    (warning,) = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert warning.getMessage() == ("ElectricVehicle rows in the resources table are ignored (EVs only come "
                                    "from datafev, via \"ev\" in the request): ['E1', '7']")
