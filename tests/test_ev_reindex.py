"""
EV cluster forecasts from datafev on the full planning grid (db_loader.reindex_clusters):
datafev only writes the steps where EVs are connected, the other steps must be real zeros.
No database, no solver.
"""
import logging
from datetime import datetime, timedelta

import pytest

import utils.db_loader as db_loader
from utils.db_loader import ev_grid_size, reindex_clusters
from utils.json_loader import positional_series

DAY_START = datetime(2026, 11, 28)
DAY_END = datetime(2026, 11, 28, 23, 45)
STEP = timedelta(minutes=15)
LOGGER = db_loader.logger.name  # the app logger ("MyLogger")


def _rows(cluster_id, first, last, values=(4.0, 8.0, 20.0, 3)):
    """One row per 15 minutes from `first` to `last` (both included), constant values."""
    t, rows = first, []
    while t <= last:
        rows.append((cluster_id, t, *values))
        t += STEP
    return rows


def _at(hour, minute=0):
    return DAY_START.replace(hour=hour, minute=minute)


def test_rows_only_0700_to_1145_give_96_steps_zero_outside():
    rows = _rows("1", _at(7), _at(11, 45))
    down, up, power, connected = reindex_clusters(rows, DAY_START, DAY_END, 15)

    inside = range(28, 48)  # 07:00 is step 28, 11:45 is step 47
    for profiles, value, fill in ((down, 4.0, 0.0), (up, 8.0, 0.0), (power, 20.0, 0.0), (connected, 3, 0)):
        (entry,) = profiles
        assert entry["Resource_Id"] == "1"
        series = positional_series(entry)
        assert len(series) == 96
        assert series == [value if t in inside else fill for t in range(96)]
        # real zeros, not NaN/None, so the cluster's fixed power and reserves are 0 there
        assert all(type(v) is type(fill) for t, v in enumerate(series) if t not in inside)


def test_cluster_without_rows_is_all_zero():
    down, up, power, connected = reindex_clusters(_rows("1", _at(7), _at(8)), DAY_START, DAY_END, 15,
                                                  cluster_ids=["1", "2"])
    assert [e["Resource_Id"] for e in power] == ["1", "2"]
    assert positional_series(power[1]) == [0.0] * 96
    assert positional_series(down[1]) == [0.0] * 96
    assert positional_series(up[1]) == [0.0] * 96
    assert positional_series(connected[1]) == [0] * 96


def test_cluster_ids_come_first_then_unknown_clusters_in_row_order():
    rows = _rows("9", _at(7), _at(7)) + _rows("1", _at(7), _at(7))
    *_, power, _connected = reindex_clusters(rows, DAY_START, DAY_END, 15, cluster_ids=["3", "1"])
    assert [e["Resource_Id"] for e in power] == ["3", "1", "9"]


def test_gap_between_first_and_last_row_is_zero_and_warned(caplog):
    rows = _rows("1", _at(7), _at(8)) + _rows("1", _at(9), _at(10))  # 08:15-08:45 missing
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        *_, power, _connected = reindex_clusters(rows, DAY_START, DAY_END, 15)
    series = positional_series(power[0])
    assert series[33:36] == [0.0] * 3 and series[32] == 20.0 and series[36] == 20.0
    (record,) = caplog.records
    assert record.levelno == logging.WARNING
    assert "EV cluster 1: 3 missing time step(s)" in record.getMessage()
    assert "2026-11-28 08:15:00" in record.getMessage()


def test_leading_and_trailing_zeros_are_not_warned(caplog):
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        reindex_clusters(_rows("1", _at(7), _at(11, 45)), DAY_START, DAY_END, 15, cluster_ids=["1", "2"])
    assert caplog.records == []


def test_rows_off_the_grid_are_dropped_and_warned(caplog):
    rows = [("1", _at(7, 5), 1.0, 1.0, 1.0, 1),                        # between steps
            ("1", DAY_START - STEP, 1.0, 1.0, 1.0, 1),                  # day before
            ("1", DAY_END + STEP, 1.0, 1.0, 1.0, 1),                    # day after
            ("1", _at(7), 4.0, 8.0, 20.0, 3)]
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        *_, power, _connected = reindex_clusters(rows, DAY_START, DAY_END, 15)
    assert positional_series(power[0]) == [20.0 if t == 28 else 0.0 for t in range(96)]
    assert len(caplog.records) == 3 and all("dropped" in r.getMessage() for r in caplog.records)


def test_null_values_become_zero_with_a_warning(caplog):
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        down, *_ = reindex_clusters([("1", _at(7), None, 8.0, 20.0, 3)], DAY_START, DAY_END, 15)
    assert positional_series(down[0])[28] == 0.0
    assert "NULL value" in caplog.records[0].getMessage()


@pytest.mark.parametrize("step_minutes, n_steps", [(15, 96), (60, 24)])
def test_whole_day_grid_has_one_step_per_slot_and_zeros_where_no_row(step_minutes, n_steps):
    """A whole day at 15 minutes is 96 steps, at 60 minutes 24: no resampling, empty slots are 0."""
    step = timedelta(minutes=step_minutes)
    end = DAY_START + timedelta(days=1) - step
    rows = [("1", _at(7) + i * step, 4.0, 8.0, 20.0, 3) for i in range(3)]  # three steps from 07:00
    first = (7 * 60) // step_minutes
    down, up, power, connected = reindex_clusters(rows, DAY_START, end, step_minutes, cluster_ids=["1", "2"])
    for profiles, value, fill in ((down, 4.0, 0.0), (up, 8.0, 0.0), (power, 20.0, 0.0), (connected, 3, 0)):
        series = positional_series(profiles[0])
        assert len(series) == n_steps
        assert series == [value if first <= t < first + 3 else fill for t in range(n_steps)]
        assert positional_series(profiles[1]) == [fill] * n_steps  # cluster "2" has no rows


def test_grid_follows_the_step():
    *_, power, _connected = reindex_clusters([], DAY_START, datetime(2026, 11, 28, 23), 60, cluster_ids=["1"])
    assert len(positional_series(power[0])) == 24


@pytest.mark.parametrize("end, step", [(datetime(2026, 11, 28, 23, 50), 15), (DAY_START - STEP, 15),
                                       (DAY_END, 0)])
def test_invalid_grid_raises(end, step):
    with pytest.raises(ValueError):
        ev_grid_size(DAY_START, end, step)


def test_ev_grid_warnings_use_the_app_logger():
    """The warnings go through the app logger: console and logs.log, level set by LOG_LEVEL."""
    from project.helper.helper import logger
    assert db_loader.logger is logger
    assert any(isinstance(h, logging.FileHandler) and h.baseFilename.endswith("logs.log")
               for h in logger.handlers)


def test_ev_grid_warnings_follow_the_log_level(monkeypatch, caplog):
    monkeypatch.setattr(db_loader.logger, "level", logging.ERROR)  # as with LOG_LEVEL=ERROR
    with caplog.at_level(logging.DEBUG):  # root only: the app logger keeps its own level
        reindex_clusters([("1", _at(7), None, 8.0, 20.0, 3)], DAY_START, DAY_END, 15)
    assert caplog.records == []
