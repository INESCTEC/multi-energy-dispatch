"""Unit tests for utils.resource_selection (no database, no solver)."""
import pytest
from pydantic import ValidationError

from utils.resource_selection import ResourceSelection, SelectionError, select_resources


def row(rid, rtype, cel, node):
    """Same keys as utils.db_loader.fetch_dso_resources_input_data (cel_id is an integer)."""
    return {"ResourceType": rtype, "Resource_Id": rid, "Cel": cel, "ResourceNode": node,
            "Reserves participation": 1, "Maximum power": 100.0}


# Mirrors dso_resources_input_data: PV 12 is in CEL 4 / node 3, all others CEL 3 / node 2.
# EVs are not in this table (they are optimized in datafev; only their profiles are received).
ROWS = [
    row("12", "PV", 4, "3"),
    row("10", "Boiler", 3, "2"),
    row("9", "CHP", 3, "2"),
    row("20", "WindGenerator", 3, "2"),
    row("4", "GeoExchange", 3, "2"),
    row("16", "Electrolyzer", 3, "2"),
    row("17", "FuelCell", 3, "2"),
    row("30", "HydrogenStorage", 3, "2"),
    row("22", "HydrogenLoad", 3, "2"),
    row("23", "ConvGen", 3, "2"),
    row("24", "ConvLoad", 3, "2"),
]
ALL_IDS = [r["Resource_Id"] for r in ROWS]
CEL3_IDS = ["10", "9", "20", "4", "16", "17", "30", "22", "23", "24"]


def ids_of(body: dict, rows=ROWS) -> list:
    return [r["Resource_Id"] for r in select_resources(rows, ResourceSelection(**body))]


def test_fixture_matches_table_layout():
    assert len(CEL3_IDS) == 10
    assert CEL3_IDS == [r["Resource_Id"] for r in ROWS if r["Cel"] == 3]


# --- the six examples from the feature description ---------------------------------

def test_empty_body_selects_all():
    assert ids_of({}) == ALL_IDS


def test_only_resource_ids_selects_exactly_those():
    assert ids_of({"resource_ids": ["12", "30"]}) == ["12", "30"]


def test_resource_types():
    assert ids_of({"resource_types": ["PV", "CHP"]}) == ["12", "9"]


def test_cel_ids():
    assert ids_of({"cel_ids": ["3"]}) == CEL3_IDS


def test_types_and_cels_are_anded():
    assert ids_of({"resource_types": ["PV", "CHP"], "cel_ids": ["3", "4"]}) == ["12", "9"]
    assert ids_of({"resource_types": ["PV", "CHP"], "cel_ids": ["3"]}) == ["9"]
    assert ids_of({"resource_types": ["PV", "CHP"], "cel_ids": ["4"]}) == ["12"]


def test_resource_ids_add_to_filter_result():
    assert ids_of({"resource_ids": ["12"], "cel_ids": ["3"]}) == ["12"] + CEL3_IDS


# --- semantics -------------------------------------------------------------------------

def test_overlap_has_no_duplicates_and_keeps_table_order():
    assert ids_of({"resource_ids": ["9", "12"], "resource_types": ["CHP"]}) == ["12", "9"]


def test_ids_and_cels_match_as_text_or_int():
    assert ids_of({"cel_ids": [3]}) == ids_of({"cel_ids": ["3"]}) == ids_of({"cel_ids": [" 3 "]})
    assert ids_of({"resource_ids": [12]}) == ["12"]


def test_input_rows_are_not_modified():
    before = [dict(r) for r in ROWS]
    ids_of({"cel_ids": ["4"]})
    assert ROWS == before


# --- errors ----------------------------------------------------------------------------

@pytest.mark.parametrize("body, message", [
    ({"resource_ids": ["999", "12"]}, "unknown resource_ids: ['999']"),
    ({"resource_types": ["Nuclear"]}, "unknown resource_types: ['Nuclear']"),
    ({"resource_types": ["HP"]}, "unknown resource_types: ['HP']"),  # the DB type is HeatPump
    ({"cel_ids": ["77"]}, "unknown cel_ids: ['77']"),
])
def test_unknown_values_are_rejected(body, message):
    with pytest.raises(SelectionError, match=message.replace("[", r"\[").replace("]", r"\]")):
        ids_of(body)


def test_all_unknown_values_reported_together():
    with pytest.raises(SelectionError) as exc:
        ids_of({"resource_ids": ["999"], "resource_types": ["Nuclear"], "cel_ids": ["77"]})
    assert "999" in str(exc.value) and "Nuclear" in str(exc.value) and "77" in str(exc.value)


def test_known_type_with_no_rows_is_not_unknown_but_empty():
    # HeatPump is a valid type, the table just has none
    with pytest.raises(SelectionError, match="matched no resources"):
        ids_of({"resource_types": ["HeatPump"]})


def test_valid_filters_with_empty_result():
    with pytest.raises(SelectionError, match="matched no resources"):
        ids_of({"resource_types": ["PV"], "cel_ids": ["3"]})


def test_electric_vehicle_type_matches_no_resources():
    # EVs are not in dso_resources_input_data: like any type with no rows
    with pytest.raises(SelectionError, match="matched no resources"):
        ids_of({"resource_types": ["ElectricVehicle"]})


# --- request model (wrong JSON shape -> 422 in FastAPI) ---------------------------------

@pytest.mark.parametrize("body", [
    {"resource_ids": []},                 # empty lists are rejected
    {"cel_ids": []},
    {"resource_types": []},
    {"resource_ids": "12"},               # not a list
    {"resource_ids": [True]},             # bool is not an ID
    {"cel_ids": [1.5]},
    {"resource_types": [3]},
    {"resource_ids": ["  "]},             # blank value
    {"resource_id": ["12"]},              # unknown field (typo)
])
def test_invalid_request_shapes(body):
    with pytest.raises(ValidationError):
        ResourceSelection(**body)


def test_empty_model_is_empty():
    assert ResourceSelection().is_empty()
    assert not ResourceSelection(cel_ids=["3"]).is_empty()
