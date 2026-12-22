"""
Unit tests for json_loader.check_steps / positional_series and db_loader._build_profiles
(no database, no solver). Every input series must already have BIDDING_TIME steps: nothing is
resampled.
"""
from datetime import datetime, timedelta

import pytest

from project.helper.exceptions import ProfileLengthError, ResourceReadingError
from utils.db_loader import _build_profiles
from utils.json_loader import check_steps, positional_series


# --- check_steps -----------------------------------------------------------------------

@pytest.mark.parametrize("n", [24, 96])
def test_exact_length_is_unchanged_copy(n):
    values = [float(v) for v in range(n)]
    out = check_steps(values, n, "x")
    assert out == values
    out[0] = 99.0
    assert values[0] == 0.0


@pytest.mark.parametrize("n, target", [(24, 96), (96, 24), (57, 96), (57, 24), (0, 24), (48, 96),
                                       (23, 24), (95, 96), (97, 96), (24, 48)])
def test_other_lengths_raise_naming_the_series(n, target):
    with pytest.raises(ProfileLengthError) as exc:
        check_steps([1.0] * n, target, "price 'Energy'")
    assert str(exc.value) == f"price 'Energy': found {n} time steps, expected BIDDING_TIME={target}"


def test_length_error_is_a_resource_reading_error():
    # so the API maps it to 422 like any other ResourceReadingError
    assert issubclass(ProfileLengthError, ResourceReadingError)


# --- positional_series -----------------------------------------------------------------

def test_positional_series_orders_numerically_and_ignores_labels():
    entry = {"Resource_Id": "12", "10": 10, "2": 2, "0": 0, "1": 1,
             **{str(i): i for i in range(3, 10)}}
    assert positional_series(entry) == list(range(11))
    assert positional_series({"Price": "Energy"}) == []


# --- _build_profiles -------------------------------------------------------------------

T0 = datetime(2026, 11, 27)


def _rows(resource_id, values, step_minutes=60):
    return [(resource_id, T0 + timedelta(minutes=step_minutes * i), v) for i, v in enumerate(values)]


def test_build_profiles_positional_keys():
    rows = _rows("12", [1.0, 2.0, 3.0]) + _rows("20", [7.0, 8.0])
    (profiles,) = _build_profiles(rows)
    assert profiles == [
        {"Resource_Id": "12", "0": 1.0, "1": 2.0, "2": 3.0},
        {"Resource_Id": "20", "0": 7.0, "1": 8.0},
    ]


def test_build_profiles_96_quarter_hours():
    (profiles,) = _build_profiles(_rows(5, [float(i) for i in range(96)], step_minutes=15))
    (entry,) = profiles
    assert entry["Resource_Id"] == 5  # type kept as the DB returns it (json_loader compares as str)
    assert positional_series(entry) == [float(i) for i in range(96)]


def test_build_profiles_keys_do_not_depend_on_clock_time():
    # a day starting at 07:00 still starts at "0"
    rows = [("12", T0 + timedelta(hours=7 + i), float(i)) for i in range(3)]
    (profiles,) = _build_profiles(rows)
    assert profiles == [{"Resource_Id": "12", "0": 0.0, "1": 1.0, "2": 2.0}]


def test_build_profiles_several_series():
    rows = [("C1", T0, 4.0, 8.0, 20.0), ("C1", T0 + timedelta(hours=1), 5.0, 9.0, 21.0),
            ("C2", T0, 1.0, 2.0, 3.0)]
    down, up, power = _build_profiles(rows, n_series=3)
    assert down == [{"Resource_Id": "C1", "0": 4.0, "1": 5.0}, {"Resource_Id": "C2", "0": 1.0}]
    assert up == [{"Resource_Id": "C1", "0": 8.0, "1": 9.0}, {"Resource_Id": "C2", "0": 2.0}]
    assert power == [{"Resource_Id": "C1", "0": 20.0, "1": 21.0}, {"Resource_Id": "C2", "0": 3.0}]


def test_build_profiles_empty():
    assert _build_profiles([]) == [[]]
    assert _build_profiles([], n_series=3) == [[], [], []]


# --- db_loader: one UTC day ------------------------------------------------------------

from datetime import date

import pandas as pd

import utils.db_loader as db_loader
import utils.json_loader as json_loader
from utils.json_loader import DataLoader


def test_fetchers_query_the_half_open_utc_day(monkeypatch):
    calls = []
    monkeypatch.setattr(db_loader, "_run_query", lambda query, params=None: calls.append(params) or [])
    assert db_loader.fetch_pv_data(date(2026, 11, 28)) == []
    prices = db_loader.fetch_day_ahead_market_prices(date(2026, 11, 28))
    assert [p["Price"] for p in prices] == db_loader.PRICE_TYPES and all(len(p) == 1 for p in prices)
    day = (datetime(2026, 11, 28), datetime(2026, 11, 29))
    assert calls == [day, day]


# --- Excel path ------------------------------------------------------------------------

def test_excel_profile_with_bidding_time_steps_is_kept():
    loader = DataLoader("unused.xlsx", bidding_time=96)
    values = [float(i) for i in range(96)]
    df = pd.DataFrame([["12", *values]], columns=["Resource_Id", *range(96)])
    resource = {}
    loader._attach_profile(resource, df, "12", "profile")
    assert resource["profile"] == values


@pytest.mark.parametrize("n", [24, 30])
def test_excel_profile_with_other_length_raises(n):
    loader = DataLoader("unused.xlsx", bidding_time=96)
    df = pd.DataFrame([["12", *[1.0] * n]], columns=["Resource_Id", *range(n)])
    with pytest.raises(ProfileLengthError, match=f"'profile': found {n} time steps, expected BIDDING_TIME=96"):
        loader._attach_profile({}, df, "12", "profile")


def _prices_file(tmp_path, steps):
    labels = json_loader.REQUIRED_LABELS_PRICES
    path = tmp_path / "prices.xlsx"
    rows = [["Price", *range(1, steps + 1)]] + [[label, *[0.5] * steps] for label in labels]
    with pd.ExcelWriter(path) as writer:
        pd.DataFrame(rows).to_excel(writer, sheet_name=json_loader.SHEET_PRICES, header=False, index=False)
    return path


def test_excel_prices_with_bidding_time_steps_are_kept(tmp_path):
    prices = DataLoader(_prices_file(tmp_path, 96), bidding_time=96)._read_prices_from_excel(is_dist=True)
    assert set(prices) == set(json_loader.REQUIRED_LABELS_PRICES)
    assert all(series == [0.5] * 96 for series in prices.values())


def test_excel_hourly_prices_with_bidding_time_96_raise(tmp_path):
    loader = DataLoader(_prices_file(tmp_path, 24), bidding_time=96)
    with pytest.raises(ProfileLengthError, match="found 24 time steps, expected BIDDING_TIME=96"):
        loader._read_prices_from_excel(is_dist=True)
