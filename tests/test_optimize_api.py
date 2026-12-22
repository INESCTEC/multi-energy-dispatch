"""
API tests for /optimize (GET and POST, with and without EV clusters) and the error mapping, with build_inputs and datafev stubbed: no database, no datafev, no Excel
output. Uses the real pipeline and ipopt.
"""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pyomo.environ import SolverFactory, SolverStatus, TerminationCondition

import project.config as config
import project.save_results as save_results
import services.app as app_module
import utils.json_loader as json_loader
from project.helper.exceptions import DatabaseLoadingError, OptimizationError
from project.resources_models.resources_CHP import CHP
from project.resources_models.resources_PV import PV
from project.resources_models.resources_boiler import Boiler
from project.resources_models.resources_evcluster import ElectricVehicle
from project.resources_models.resources_geoexchange import GeoExchange
from project.resources_models.resources_windgenerator import WindGenerator

HOURS = config.BIDDING_TIME
REAL_CALL_DATAFEV = app_module.call_datafev

if config.POWERFLOW or config.DISTRIBUTION_SYSTEM or config.TRANSMISSION_SYSTEM:
    pytest.skip("API tests assume POWERFLOW = DISTRIBUTION_SYSTEM = TRANSMISSION_SYSTEM = 0",
                allow_module_level=True)


@pytest.fixture(autouse=True)
def datafev_url(monkeypatch):
    """A fixed DATAFEV_URL, so the tests do not depend on .env (no request reaches it)."""
    monkeypatch.setattr(app_module, "DATAFEV_URL", "http://datafev.test:8000")


# Exported values are rounded to save_results.RESULT_DECIMALS: each is off by at most ROUNDING
ROUNDING = 0.5 * 10 ** -save_results.RESULT_DECIMALS


def rounding_tol(rows) -> float:
    """Tolerance for comparing a sum of exported values with another exported (rounded) value."""
    return ROUNDING * (len(rows) + 1) + 1e-9


def _series(values):
    return {str(h): v for h, v in enumerate(values)}


def _resource(rid, rtype, cel, **params):
    """Same keys as utils.db_loader.fetch_dso_resources_input_data."""
    return {"ResourceType": rtype, "Resource_Id": rid, "Cel": cel, "ResourceNode": "3" if cel == 4 else "2",
            "Reserves participation": 0, **params}


def make_inputs(*_) -> dict:
    """A DB-shaped json_inputs dict, as build_inputs(target_date) returns it."""
    flat = [100.0] * HOURS
    prices = {"Energy": [0.10] * HOURS, "Secondary band up": [0.0] * HOURS, "Secondary band down": [0.0] * HOURS,
              "Upward activation": [0.0] * HOURS, "Downward activation": [0.0] * HOURS, "Gas": [0.05] * HOURS,
              "Biomass": [0.04] * HOURS, "Ratio up": [0.0] * HOURS, "Ratio down": [0.0] * HOURS}
    return {
        "GRID DSO": [], "GRID TSO": [], "Nodes DSO": [], "Nodes TSO": [], "Lines DSO": [], "Lines TSO": [],
        "Line Connect": [], "Electrical loads": [], "Hydrogen loads": [], "HP loads": [],
        "EV Downward Capability": [], "EV Upward Capability": [], "EV Cluster Power": [],
        "Energy resources": [
            _resource("12", "PV", 4, **{"Maximum power": 50.0}),
            _resource("10", "Boiler", 3, **{"Maximum power": 1000.0, "Efficiency heat": 0.9}),
            _resource("9", "CHP", 3, **{"Maximum power": 200.0, "Efficiency heat": 0.35,
                                        "Efficiency electricity": 0.45, "Flexibility range": 0.1}),
            _resource("20", "WindGenerator", 3, **{"Maximum power": 200.0}),
            _resource("4", "GeoExchange", 3, **{"Maximum power": 100.0, "Efficiency heat": 3.0,
                                                "Flexibility range": 0.1}),
        ],
        # night / day / night: 0 kW, 40 kW, 0 kW, one third of the day each (HOURS steps)
        "PV generation": [{"Resource_Id": "12", **_series([0] * (HOURS // 3) + [40] * (HOURS // 3)
                                                            + [0] * (HOURS // 3))}],
        "Wind generation": [{"Resource_Id": "20", **_series([30.0] * HOURS)}],
        "Boiler": [{"Resource_Id": "10", **_series(flat)}],
        "CHP": [{"Resource_Id": "9", **_series(flat)}],
        "GeoExchange": [{"Resource_Id": "4", **_series(flat)}],
        "Prices": [{"Price": label, **_series(values)} for label, values in prices.items()],
    }


@pytest.fixture
def client(monkeypatch):
    calls = {"build_inputs": 0}

    def fake_build_inputs(*_):
        calls["build_inputs"] += 1
        return make_inputs()

    monkeypatch.setattr(app_module, "build_inputs", fake_build_inputs)
    monkeypatch.setattr(app_module, "save_model_to_excel", lambda **kwargs: None)  # no output files
    c = TestClient(app_module.app)
    c.calls = calls
    return c


@pytest.fixture
def solver_available():
    if not SolverFactory(config.SOLVER).available(exception_flag=False):
        pytest.skip(f"{config.SOLVER} not available")


def call(client, method, path, body=None):
    """GET, or POST with an optional JSON body."""
    if body is None:
        return getattr(client, method)(path)
    return getattr(client, method)(path, json=body)


def optimized(response) -> set:
    """The Resource IDs that appear in the result sheets (the response has no selection field)."""
    return {str(row["Resource"]) for name, rows in response.json()["results"].items()
            if name not in ("Bids", "CEL_Breakdown") for row in rows}


def ev_clusters(response) -> list:
    """The EV cluster IDs in the results, in order."""
    return list(dict.fromkeys(str(row["Resource"]) for row in response.json()["results"].get("EV cluster", [])))


def resource_sheets(response) -> set:
    return set(response.json()["results"]) - {"Bids", "CEL_Breakdown"}


# --- selection -------------------------------------------------------------------------

def test_post_with_types_optimizes_only_those(client, solver_available):
    r = client.post("/optimize", json={"resource_types": ["PV", "CHP"]})
    assert r.status_code == 200, r.text
    assert optimized(r) == {"12", "9"}
    assert resource_sheets(r) == {"PV", "CHP"}


def test_post_resource_ids_plus_cel(client, solver_available):
    r = client.post("/optimize", json={"resource_ids": ["12"], "cel_ids": ["3"]})
    assert r.status_code == 200, r.text
    assert optimized(r) == {"12", "10", "9", "20", "4"}


def test_two_posts_in_a_row_reset_class_registries(client, solver_available):
    first = client.post("/optimize", json={"resource_ids": ["12", "9"]})
    assert first.status_code == 200, first.text
    assert resource_sheets(first) == {"PV", "CHP"}

    second = client.post("/optimize", json={"resource_types": ["Boiler", "WindGenerator"], "cel_ids": [3]})
    assert second.status_code == 200, second.text
    assert optimized(second) == {"10", "20"}
    assert resource_sheets(second) == {"Boiler", "WindGenerator"}
    # registries hold only the second request's resources
    assert Boiler.boiler_ids == ["10"] and Boiler.resource_count == 1
    assert WindGenerator.wind_ids == ["20"] and WindGenerator.resource_count == 1
    assert PV.pv_ids == [] and PV.resource_count == 0
    assert CHP.chp_ids == [] and CHP.resource_count == 0
    assert GeoExchange.Geo_ids == []


@pytest.mark.parametrize("reserves", [0, 1])
def test_boiler_only_selection_solves(client, solver_available, monkeypatch, reserves):
    """
    A Boiler alone gives a square model (as many equalities as variables). With reserves on
    and no selected resource in reserves, U_E == 0, D_E == 0 and U_E == ratio·D_E used to add
    a third, redundant equation per hour: more equalities than variables, which ipopt refuses
    ("too few degrees of freedom", termination 'other' -> HTTP 500).
    """
    monkeypatch.setattr(app_module, "SYSTEM_RESERVES_PARTICIPATION", reserves)
    monkeypatch.setattr(save_results, "SYSTEM_RESERVES_PARTICIPATION", reserves)
    r = client.post("/optimize", json={"resource_types": ["Boiler"]})
    assert r.status_code == 200, r.text
    assert optimized(r) == {"10"}
    # the Boiler profile fixes the biomass input: 24 h x 100 kWh x 0.04 €/kWh = 96 €
    assert r.json()["cost"] == pytest.approx(24 * 100 * 0.04, rel=1e-6)


def test_post_empty_body_and_no_body_select_all_like_get(client, solver_available):
    get = client.get("/optimize")
    empty = client.post("/optimize", json={})
    no_body = client.post("/optimize")
    for r in (get, empty, no_body):
        assert r.status_code == 200, r.text
    assert optimized(empty) == optimized(no_body) == {"12", "10", "9", "20", "4"}
    assert empty.json()["cost"] == pytest.approx(get.json()["cost"])
    assert set(get.json()) == {"cost", "cost_breakdown", "run_time", "reserves", "results"}


# --- 422 -------------------------------------------------------------------------------

@pytest.mark.parametrize("body, detail", [
    ({"resource_ids": ["999"]}, "unknown resource_ids: ['999']"),
    ({"resource_types": ["Nuclear"]}, "unknown resource_types: ['Nuclear']"),
    ({"cel_ids": ["77"]}, "unknown cel_ids: ['77']"),
    ({"resource_types": ["PV"], "cel_ids": ["3"]}, "selection matched no resources"),
    ({"resource_types": ["ElectricVehicle"]}, "selection matched no resources"),
])
def test_invalid_selection_is_422(client, body, detail):
    r = client.post("/optimize", json=body)
    assert r.status_code == 422
    assert detail in r.json()["detail"]["message"]


@pytest.mark.parametrize("body", [
    {"cel_ids": []}, {"resource_ids": "12"}, {"resource_ids": [True]}, {"resource_id": ["12"]}, [1, 2],
])
def test_wrong_body_shape_is_422(client, body):
    r = client.post("/optimize", json=body)
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], list)  # FastAPI's own validation error format, unchanged
    assert client.calls["build_inputs"] == 0  # rejected before touching the database


def test_selection_with_powerflow_is_422(client, monkeypatch):
    monkeypatch.setattr(app_module, "POWERFLOW", 1)
    r = client.post("/optimize", json={"cel_ids": ["3"]})
    assert r.status_code == 422
    assert r.json()["detail"] == {"message": "resource selection is not supported with POWERFLOW=1"}
    assert client.calls["build_inputs"] == 0


# --- 503 -------------------------------------------------------------------------------

@pytest.fixture
def db_down(monkeypatch):
    def broken_build_inputs(*_):
        raise DatabaseLoadingError("Failed to load Energy resources from the database: timeout expired")

    monkeypatch.setattr(app_module, "build_inputs", broken_build_inputs)
    monkeypatch.setattr(app_module, "call_datafev", lambda req: {"cluster_forecasts": []})
    return TestClient(app_module.app)


def test_unreachable_database_is_one_503_after_one_connection_attempt(monkeypatch):
    """Real build_inputs and get_connection, only psycopg2.connect fails: 503, and no retry per table."""
    import psycopg2
    import utils.db_loader as db_loader
    attempts = []

    def unreachable(**kwargs):
        attempts.append(kwargs["connect_timeout"])
        raise psycopg2.OperationalError('connection to server at "db.example" failed: timeout expired')

    monkeypatch.setattr(db_loader.psycopg2, "connect", unreachable)
    r = TestClient(app_module.app).get("/optimize")
    assert r.status_code == 503
    assert r.json()["detail"] == {
        "message": 'Cannot connect to the database: connection to server at "db.example" failed: timeout expired'}
    assert attempts == [10]


@pytest.mark.parametrize("method, path, body", [
    ("get", "/optimize", None),
    ("post", "/optimize", None),
    ("post", "/optimize", {"ev": {"cel_id": 3}}),  # datafev branch
])
def test_database_error_is_503(db_down, method, path, body):
    r = call(db_down, method, path, body)
    assert r.status_code == 503
    assert r.json()["detail"] == {
        "message": "Failed to load Energy resources from the database: timeout expired"}


# --- 502 -------------------------------------------------------------------------------

def test_datafev_unreachable_is_502(client, monkeypatch):

    def unreachable(*args, **kwargs):
        raise app_module.httpx.ConnectError("connection refused")

    monkeypatch.setattr(app_module.httpx, "post", unreachable)
    r = client.post("/optimize", json={"ev": {"cel_id": 3}})
    assert r.status_code == 502
    assert r.json()["detail"] == {
        "message": f"datafev call failed at {app_module.DATAFEV_URL}: ConnectError: connection refused"}
    assert client.calls["build_inputs"] == 0


def test_datafev_invalid_url_is_502(client, monkeypatch):
    """httpx.InvalidURL (here a non-numeric port) is not an httpx.HTTPError: still a 502, not a 500."""
    monkeypatch.setattr(app_module, "DATAFEV_URL", "http://datafev.test:abc")
    r = client.post("/optimize", json={"ev": {"cel_id": 3}})
    assert r.status_code == 502
    assert r.json()["detail"]["message"].startswith(
        "datafev call failed at http://datafev.test:abc: InvalidURL")
    assert client.calls["build_inputs"] == 0


def test_datafev_url_unset_is_503(client, monkeypatch):
    """A missing DATAFEV_URL is this server's configuration problem: 503, and datafev is not called."""
    monkeypatch.setattr(app_module, "DATAFEV_URL", "")
    monkeypatch.setattr(app_module.httpx, "post", lambda *a, **k: pytest.fail("datafev must not be called"))
    r = client.post("/optimize", json={"ev": {"cel_id": 3}})
    assert r.status_code == 503
    assert "DATAFEV_URL" in r.json()["detail"]["message"]
    assert client.calls["build_inputs"] == 0


@pytest.mark.parametrize("raw, expected", [
    ("https://datafev.example.org:8000/", "https://datafev.example.org:8000"),
    ("  http://10.0.0.5:8000  ", "http://10.0.0.5:8000"),
    ("", ""),
    ("   ", ""),
    (None, ""),
])
def test_datafev_url_from_env(monkeypatch, raw, expected):
    if raw is None:
        monkeypatch.delenv("DATAFEV_URL", raising=False)
    else:
        monkeypatch.setenv("DATAFEV_URL", raw)
    assert app_module.datafev_url_from_env() == expected


# --- error mapping (422 / 500) ---------------------------------------------------------

ENDPOINTS = [
    ("get", "/optimize", None),
    ("post", "/optimize", None),
    ("post", "/optimize", {"ev": {"cel_id": 3}}),  # datafev branch (stubbed)
]


@pytest.fixture
def endpoint_client(client, monkeypatch):
    monkeypatch.setattr(app_module, "call_datafev", lambda req: {"cluster_forecasts": []})
    return client


@pytest.mark.parametrize("method, path, body", ENDPOINTS)
def test_resource_reading_error_is_422_naming_the_resource(endpoint_client, monkeypatch, method, path, body):

    def inputs_with_broken_boiler(*_):
        inputs = make_inputs()
        boiler = next(r for r in inputs["Energy resources"] if r["Resource_Id"] == "10")
        del boiler["Efficiency heat"]
        return inputs

    monkeypatch.setattr(app_module, "build_inputs", inputs_with_broken_boiler)
    r = call(endpoint_client, method, path, body)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {
        "message": "Error initialising resource 10: Missing fields for Boiler resource 10: ['efficiency_heat']"}


def _failing_solve(termination, status):
    def run_centralized_optimization(**kwargs):
        raise OptimizationError(f"Model did not converge. Solver status: {status}, Termination: {termination}",
                                termination_condition=termination, solver_status=status)
    return run_centralized_optimization


@pytest.mark.parametrize("method, path, body", ENDPOINTS)
@pytest.mark.parametrize("termination", [
    TerminationCondition.infeasible, TerminationCondition.infeasibleOrUnbounded,
    "locallyInfeasible",  # not in Pyomo's legacy enum; the newer solver interface reports it
])
def test_infeasible_model_is_422(endpoint_client, monkeypatch, method, path, body, termination):
    monkeypatch.setattr(app_module, "run_centralized_optimization",
                        _failing_solve(termination, SolverStatus.warning))
    r = call(endpoint_client, method, path, body)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {
        "message": f"Model did not converge. Solver status: warning, Termination: {termination}",
        "termination_condition": str(termination),
        "solver_status": "warning",
    }


@pytest.mark.parametrize("method, path, body", ENDPOINTS)
@pytest.mark.parametrize("termination, status, expected", [
    (TerminationCondition.maxIterations, SolverStatus.warning, ("maxIterations", "warning")),
    (TerminationCondition.other, SolverStatus.error, ("other", "error")),
    (None, None, (None, None)),  # solver did not return results (e.g. not found)
])
def test_other_optimization_error_is_500_with_hint(endpoint_client, monkeypatch, method, path, body,
                                                   termination, status, expected):
    monkeypatch.setattr(app_module, "run_centralized_optimization", _failing_solve(termination, status))
    r = call(endpoint_client, method, path, body)
    assert r.status_code == 500, r.text
    detail = r.json()["detail"]
    assert detail["message"].startswith("Model did not converge.")
    assert (detail["termination_condition"], detail["solver_status"]) == expected
    assert detail["hint"] == "This can be caused by an infeasible resource selection."


def test_optimization_error_releases_the_lock(endpoint_client, monkeypatch, solver_available):
    """A failed solve must not leave the optimization lock held: the next request still runs."""
    monkeypatch.setattr(app_module, "run_centralized_optimization",
                        _failing_solve(TerminationCondition.infeasible, SolverStatus.warning))
    assert endpoint_client.get("/optimize").status_code == 422
    monkeypatch.undo()
    monkeypatch.setattr(app_module, "build_inputs", make_inputs)
    monkeypatch.setattr(app_module, "save_model_to_excel", lambda **kwargs: None)
    assert endpoint_client.get("/optimize").status_code == 200


# --- EV clusters from datafev ----------------------------------------------------------

def _forecast(clusters: dict, req, steps=None) -> dict:
    """
    A datafev response for the window of `req`: {cluster_id: (power, upward, downward)}, constant
    over the steps `steps` (default: every step from planning_start to planning_end).
    """
    start = datetime.fromisoformat(req.planning_start)
    step = timedelta(minutes=req.time_step_minutes)
    if steps is None:
        steps = range((datetime.fromisoformat(req.planning_end) - start) // step + 1)
    return {"cluster_forecasts": [
        {"cluster_id": cid, "timestamp": str(start + t * step), "cluster_power_kW": power,
         "upward_capability_kW": up, "downward_capability_kW": down, "connected_evs": 3}
        for cid, (power, up, down) in clusters.items() for t in steps
    ]}


@pytest.fixture
def ev_client(client, monkeypatch):
    """datafev stubbed with two clusters; datafev requests recorded in ev_client.datafev."""
    requests = []

    def fake_call_datafev(req):
        requests.append(req)
        return _forecast({"C1": (20.0, 8.0, 4.0), "C2": (10.0, 4.0, 2.0)}, req)  # upward = 2 x downward

    monkeypatch.setattr(app_module, "call_datafev", fake_call_datafev)
    client.datafev = requests
    return client


def test_ev_creates_one_electric_vehicle_per_cluster(ev_client, solver_available):
    r = ev_client.post("/optimize", json={"ev": {"cel_id": 7}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"cost", "cost_breakdown", "run_time", "reserves", "results"}  # no selection, EV or datafev fields
    assert optimized(r) == {"12", "10", "9", "20", "4", "C1", "C2"}  # no filter: all DB resources + EVs
    assert ev_clusters(r) == ["C1", "C2"]
    assert "EV cluster" in resource_sheets(r)
    assert ElectricVehicle.ev_ids == ["C1", "C2"] and ElectricVehicle.resource_count == 2


def test_ev_cluster_objects_get_profiles_node_cel_and_reserves(ev_client, monkeypatch, solver_available):
    created = []
    real_init = ElectricVehicle.__init__

    def recording_init(self, *args, **kwargs):
        real_init(self, *args, **kwargs)
        created.append(self)

    monkeypatch.setattr(ElectricVehicle, "__init__", recording_init)
    r = ev_client.post("/optimize", json={"resource_types": ["PV"], "ev": {"cel_id": 7}})
    assert r.status_code == 200, r.text
    c1, c2 = created
    assert (c1.resource_id_original, c1.resource_node, c1.resource_cel) == ("C1", config.EV_DATAFEV_NODE, "7")
    assert c1.resource_reserves_participation == 1
    assert c1.profile_cluster_power == [20.0] * HOURS
    assert c1.profile_upward == [8.0] * HOURS
    assert c1.profile_downward == [4.0] * HOURS
    assert c2.profile_cluster_power == [10.0] * HOURS


def test_ev_adds_to_the_selection(ev_client, solver_available):
    r = ev_client.post("/optimize", json={"resource_types": ["PV"], "ev": {"cel_id": 3}})
    assert r.status_code == 200, r.text
    assert optimized(r) == {"12", "C1", "C2"}
    assert ev_clusters(r) == ["C1", "C2"]
    assert resource_sheets(r) == {"PV", "EV cluster"}
    ev_rows = r.json()["results"]["EV cluster"]
    assert {row["Resource"] for row in ev_rows} == {"C1", "C2"}
    assert {row["ResourceCel"] for row in ev_rows} == {"3"}  # CELs are strings, as in the DB


def test_ev_window_is_sent_to_datafev_without_cel(ev_client, monkeypatch):
    sent = {}

    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"cluster_forecasts": []}

    def fake_post(url, json, timeout):
        sent.update(json)
        return Response()

    monkeypatch.setattr(app_module, "call_datafev", REAL_CALL_DATAFEV)  # undo the ev_client stub
    monkeypatch.setattr(app_module.httpx, "post", fake_post)
    window = {"planning_start": "2022-01-08 07:00:00", "planning_end": "2022-01-08 13:00:00",
              "time_step_minutes": 15}
    ev_client.post("/optimize", json={"ev": {"cel_id": 3, **window}})
    assert sent == window


def test_without_ev_datafev_is_not_called(ev_client, solver_available):
    r = ev_client.post("/optimize", json={"resource_types": ["PV"]})
    assert r.status_code == 200, r.text
    assert ev_client.datafev == []
    assert ev_clusters(r) == []


def test_ev_request_alone_turns_evs_on(ev_client, monkeypatch, solver_available):
    """"ev" alone decides: datafev is called, its clusters are in the results, no setting needed."""
    assert not hasattr(config, "EV_PARTICIPATION")
    args = []
    monkeypatch.setattr(app_module, "build_inputs", lambda *a: args.append(a) or make_inputs())
    r = ev_client.post("/optimize", json={"ev": {"cel_id": 7}})
    assert r.status_code == 200, r.text
    assert len(ev_client.datafev) == 1  # datafev called
    assert ev_clusters(r) == ["C1", "C2"]
    assert "EV cluster" in resource_sheets(r)
    assert args == [(app_module.default_target_date(),)]  # only the date: no EV flag for the database


@pytest.mark.parametrize("method, body", [("get", None), ("post", None), ("post", {"cel_ids": [3, 4]})])
def test_without_ev_there_are_no_evs(client, monkeypatch, solver_available, method, body):
    """No "ev": datafev is not called and the run has no EV clusters."""
    monkeypatch.setattr(app_module, "call_datafev", lambda req: pytest.fail("datafev must not be called"))
    r = call(client, method, "/optimize", body)
    assert r.status_code == 200, r.text
    assert ev_clusters(r) == []
    assert "EV cluster" not in resource_sheets(r)
    assert r.json()["cost_breakdown"]["ev"] == 0


def test_ev_with_powerflow_is_422(ev_client, monkeypatch):
    """Checked before datafev and the database."""
    monkeypatch.setattr(app_module, "POWERFLOW", 1)
    monkeypatch.setattr(app_module.httpx, "post", lambda *a, **k: pytest.fail("datafev must not be called"))
    r = ev_client.post("/optimize", json={"ev": {"cel_id": 3}})
    assert r.status_code == 422
    assert r.json()["detail"] == {"message": "EV clusters are not supported with POWERFLOW=1"}
    assert ev_client.datafev == [] and ev_client.calls["build_inputs"] == 0


@pytest.mark.parametrize("ev", [{}, {"cel_id": None}, {"cel_id": 3, "node": "2"}, []])
def test_wrong_ev_shape_is_422(ev_client, ev):
    r = ev_client.post("/optimize", json={"ev": ev})
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], list)  # FastAPI's own validation error format
    assert ev_client.datafev == [] and ev_client.calls["build_inputs"] == 0


def test_datafev_steps_without_evs_are_zero(ev_client, monkeypatch, solver_available):
    """datafev only returns the steps where EVs are connected: the other steps are 0.0 kW."""
    connected = range(28, 48)  # 07:00-11:45 at 15 minutes
    if HOURS == 24:
        connected = range(7, 12)
    monkeypatch.setattr(app_module, "call_datafev",
                        lambda req: _forecast({"C1": (20.0, 8.0, 4.0)}, req, steps=connected))
    created = []
    real_init = ElectricVehicle.__init__

    def recording_init(self, *args, **kwargs):
        real_init(self, *args, **kwargs)
        created.append(self)

    monkeypatch.setattr(ElectricVehicle, "__init__", recording_init)
    r = ev_client.post("/optimize", json={"resource_types": ["PV"], "ev": {"cel_id": 3}})
    assert r.status_code == 200, r.text
    (c1,) = created
    assert c1.profile_cluster_power == [20.0 if t in connected else 0.0 for t in range(HOURS)]
    assert c1.profile_upward == [8.0 if t in connected else 0.0 for t in range(HOURS)]
    assert c1.profile_downward == [4.0 if t in connected else 0.0 for t in range(HOURS)]


def test_partial_planning_window_is_422(ev_client, monkeypatch):
    """The grid is the planning window: 07:00-13:00 is 25 steps, which is not a day."""
    monkeypatch.setattr(app_module, "call_datafev", lambda req: _forecast({"C1": (20.0, 5.0, 4.0)}, req))
    day = app_module.default_target_date().isoformat()
    r = ev_client.post("/optimize", json={"ev": {
        "cel_id": 3, "planning_start": f"{day} 07:00:00", "planning_end": f"{day} 13:00:00",
        "time_step_minutes": 15}})
    assert r.status_code == 422
    assert r.json()["detail"]["message"] == (
        f"Error initialising resource C1: 'profile_downward': found 25 time steps, "
        f"expected BIDDING_TIME={HOURS}")


def test_window_not_on_the_step_grid_is_422_before_datafev(ev_client):
    day = app_module.default_target_date().isoformat()
    r = ev_client.post("/optimize", json={"ev": {
        "cel_id": 3, "planning_start": f"{day} 00:00:00", "planning_end": f"{day} 23:50:00",
        "time_step_minutes": 15}})
    assert r.status_code == 422
    assert r.json()["detail"]["message"].startswith("invalid ev window: planning_end")
    assert ev_client.datafev == []


@pytest.mark.parametrize("step", [60, 5, 30])
def test_time_step_other_than_bidding_time_is_422_before_datafev(ev_client, step):
    """Only (24 * 60) // BIDDING_TIME minutes gives BIDDING_TIME steps a day: others fail at once."""
    if step == (24 * 60) // HOURS:
        pytest.skip("that step is the default for this BIDDING_TIME")
    r = ev_client.post("/optimize", json={"ev": {"cel_id": 3, "time_step_minutes": step}})
    assert r.status_code == 422
    assert r.json()["detail"] == {"message": (
        f"ev.time_step_minutes={step} does not match BIDDING_TIME={HOURS}: "
        f"use {(24 * 60) // HOURS} (the default)")}
    assert ev_client.datafev == [] and ev_client.calls["build_inputs"] == 0


def test_datafev_timestamp_that_is_not_a_date_is_502(ev_client, monkeypatch):
    def bad(req):
        forecast = _forecast({"C1": (20.0, 5.0, 4.0)}, req)
        forecast["cluster_forecasts"][0]["timestamp"] = "step 0"
        return forecast
    monkeypatch.setattr(app_module, "call_datafev", bad)
    r = ev_client.post("/optimize", json={"ev": {"cel_id": 3}})
    assert r.status_code == 502
    assert "ValueError" in r.json()["detail"]["message"]


def test_ev_reserves_are_fixed_to_the_capabilities_outside_the_ratio(ev_client, monkeypatch, solver_available):
    """
    EV clusters are fixed inputs: their reserves ARE the datafev capabilities, even when these break
    the up/down ratio (5 up vs 4 down, ratio 2). The ratio relates only the optimized portfolio
    (here the CHP), which satisfies U = 2·D on its own; the totals U_E / D_E include the EVs.
    The ratio is given in the request, so the test does not depend on config.py.
    """
    monkeypatch.setattr(app_module, "build_inputs", inputs_with_reserve_prices)
    monkeypatch.setattr(app_module, "call_datafev", lambda req: _forecast({"C1": (20.0, 5.0, 4.0)}, req))
    r = ev_client.post("/optimize", json={"resource_types": ["CHP"], "ev": {"cel_id": 3},
                                          "reserves": {"mode": "reserves", "ratio": 2}})
    assert r.status_code == 200, r.text
    results = r.json()["results"]
    for row in results["EV cluster"]:
        ev = (row["Electricity Output (kW)"], row["Upward Reserve (kW)"], row["Downward Reserve (kW)"])
        assert ev == (20.0, 5.0, 4.0)
    chp = {row["Hour"]: row for row in results["CHP"]}
    assert any(row["D_CHP_E (kW)"] > 1e-3 for row in chp.values())  # the portfolio offers reserves
    for t, bid in enumerate(results["Bids"]):
        up, down = chp[t + 1]["U_CHP_E (kW)"], chp[t + 1]["D_CHP_E (kW)"]
        assert up == pytest.approx(2 * down, abs=3 * ROUNDING)  # portfolio only
        assert bid["U_E"] == pytest.approx(up + 5.0, abs=2 * ROUNDING)  # totals include the EV
        assert bid["D_E"] == pytest.approx(down + 4.0, abs=2 * ROUNDING)


# --- EV clusters are fixed inputs ----------------------------------------------------------

IC = config.INTERVAL_COMPENSATION
EV_SHEETS = ("EV cluster", "Bids", "CEL_Breakdown")
# ev_client's clusters: C1 (20, 8, 4) + C2 (10, 4, 2) -> per step P = 30, U = 12, D = 6 kW


def _ev_share(mode) -> float:
    """The EV clusters' cost by hand, with the inputs_with_reserve_prices prices (see bidding.py)."""
    p, u, d = 30.0, 12.0, 6.0
    energy = 0.10 * p * IC
    band = 0.03 * u + 0.01 * d                        # revenue
    activation = (0.05 * 0.4 * d - 0.2 * 0.3 * u) * IC  # downward a cost, upward revenue
    per_step = {"none": energy, "reserves": energy - band + activation}[mode]
    return HOURS * per_step


def _assert_same_rows(a: list, b: list, tol=1e-4):
    assert len(a) == len(b)
    for row_a, row_b in zip(a, b):
        assert row_a.keys() == row_b.keys()
        for key in row_a:
            if isinstance(row_a[key], (int, float)) and isinstance(row_b[key], (int, float)):
                assert row_a[key] == pytest.approx(row_b[key], abs=tol), key
            else:
                assert row_a[key] == row_b[key], key


@pytest.mark.parametrize("mode", ["reserves", "none"])
def test_evs_do_not_change_the_portfolio_and_cost_differs_by_their_share(ev_client, monkeypatch,
                                                                         solver_available, mode):
    """
    The same request with and without "ev": every other resource is dispatched and offers reserves
    exactly as without EVs; the totals and the cost grow by the EV constants only.
    """
    set_config_reserves(monkeypatch, "none")
    monkeypatch.setattr(app_module, "build_inputs", inputs_with_reserve_prices)
    reserves = {"mode": mode} if mode == "none" else {"mode": mode, "ratio": 2}
    without = ev_client.post("/optimize", json={"reserves": reserves})
    with_ev = ev_client.post("/optimize", json={"reserves": reserves, "ev": {"cel_id": 3}})
    assert without.status_code == with_ev.status_code == 200, (without.text, with_ev.text)
    a, b = without.json(), with_ev.json()

    assert set(b["results"]) - set(a["results"]) == {"EV cluster"}
    for sheet in a["results"]:
        if sheet not in EV_SHEETS:
            _assert_same_rows(a["results"][sheet], b["results"][sheet])
    if mode != "none":
        assert any(bid["D_E"] > 1e-3 for bid in a["results"]["Bids"])  # the CHP offers reserves

    for bid_a, bid_b in zip(a["results"]["Bids"], b["results"]["Bids"]):
        assert bid_b["P_E"] == pytest.approx(bid_a["P_E"] + 30.0, abs=1e-4)  # charging = consumption
        if mode == "none":
            assert bid_b["U_E"] is None and bid_b["D_E"] is None
        else:
            assert bid_b["U_E"] == pytest.approx(bid_a["U_E"] + 12.0, abs=1e-4)
            assert bid_b["D_E"] == pytest.approx(bid_a["D_E"] + 6.0, abs=1e-4)

    share = _ev_share(mode)
    assert a["cost_breakdown"] == {"portfolio": a["cost"], "ev": 0}
    assert b["cost_breakdown"]["ev"] == pytest.approx(share, abs=ROUNDING)
    assert b["cost"] - a["cost"] == pytest.approx(share, abs=1e-4)
    assert b["cost_breakdown"]["portfolio"] == pytest.approx(a["cost"], abs=1e-4)
    assert b["cost_breakdown"]["portfolio"] + b["cost_breakdown"]["ev"] == pytest.approx(b["cost"],
                                                                                         abs=3 * ROUNDING)
    cel_rows = b["results"]["CEL_Breakdown"]
    assert sum(row["P_bidding_cel"] for row in cel_rows) == pytest.approx(b["cost"], abs=rounding_tol(cel_rows))


def test_mode_none_ev_clusters_offer_no_reserves(ev_client, monkeypatch, solver_available):
    set_config_reserves(monkeypatch, "reserves", ratio=2)
    r = ev_client.post("/optimize", json={"ev": {"cel_id": 3}, "reserves": {"mode": "none"}})
    assert r.status_code == 200, r.text
    rows = r.json()["results"]["EV cluster"]
    assert {row["Resource"] for row in rows} == {"C1", "C2"}
    assert all(row["Upward Reserve (kW)"] == 0 and row["Downward Reserve (kW)"] == 0 for row in rows)
    assert sum(row["Electricity Output (kW)"] for row in rows) == pytest.approx(30.0 * HOURS)


def test_ratio_null_keeps_the_ev_constants(ev_client, monkeypatch, solver_available):
    """Without a ratio the EV clusters are the same constants, and their cost is the same."""
    set_config_reserves(monkeypatch, "none")
    monkeypatch.setattr(app_module, "build_inputs", inputs_with_reserve_prices)
    ratio_2 = ev_client.post("/optimize", json={"ev": {"cel_id": 3}, "reserves": {"mode": "reserves", "ratio": 2}})
    null = ev_client.post("/optimize", json={"ev": {"cel_id": 3}, "reserves": {"mode": "reserves", "ratio": None}})
    assert ratio_2.status_code == null.status_code == 200, (ratio_2.text, null.text)
    assert ratio_2.json()["results"]["EV cluster"] == null.json()["results"]["EV cluster"]
    assert null.json()["cost_breakdown"]["ev"] == ratio_2.json()["cost_breakdown"]["ev"]
    assert null.json()["cost_breakdown"]["ev"] == pytest.approx(_ev_share("reserves"), abs=ROUNDING)


# Ratio 2 with no optimized resource offering reserves: the portfolio side is 0 == 2·0, the EV
# clusters (8 up / 4 down, 4 up / 2 down, and 5 up / 4 down which breaks the ratio) are outside it.
END_TO_END_CLUSTERS = {"C1": (20.0, 8.0, 4.0), "C2": (10.0, 4.0, 2.0), "C3": (6.0, 5.0, 4.0)}
# The model's cost is the ipopt objective, solved to tol / constr_viol_tol 1e-3 (optimization_model.py):
# with only constants in the bids ipopt can stop ~1e-4 per step short of the exact value. The EV share
# is computed from the constants, so "portfolio" (cost - ev) carries that solver error.
SOLVER_COST_TOL = 1e-3 * HOURS


@pytest.mark.parametrize("mode", ["reserves"])
def test_only_ev_clusters_from_datafev_solve(monkeypatch, solver_available, mode):
    """
    Only EV clusters, ratio 2. Through the pipeline: the API needs at least one database resource
    in the selection (select_resources), so a request cannot have datafev clusters alone.
    """
    monkeypatch.setattr(app_module, "save_model_to_excel", lambda **kwargs: None)
    inputs = make_inputs()
    inputs["Energy resources"] = []
    ev = app_module.EvRequest(cel_id=3)
    app_module.add_ev_clusters(inputs, _forecast(END_TO_END_CLUSTERS, ev), ev)
    body = app_module.run_optimization_pipeline(inputs, app_module.ReserveSettings(mode, 2))

    assert set(body["results"]) == {"EV cluster", "Bids", "CEL_Breakdown"}
    for bid in body["results"]["Bids"]:
        assert (bid["P_E"], bid["U_E"], bid["D_E"]) == (36.0, 17.0, 10.0)
    assert body["cost_breakdown"]["ev"] == pytest.approx(HOURS * 36.0 * 0.10 * IC, abs=ROUNDING)  # exact
    assert body["cost_breakdown"]["portfolio"] == pytest.approx(0, abs=SOLVER_COST_TOL)
    assert body["cost_breakdown"]["ev"] == pytest.approx(body["cost"], abs=SOLVER_COST_TOL)


@pytest.mark.parametrize("mode", ["reserves"])
def test_ev_clusters_plus_one_boiler_solve(ev_client, monkeypatch, solver_available, mode):
    monkeypatch.setattr(app_module, "call_datafev", lambda req: _forecast(END_TO_END_CLUSTERS, req))
    r = ev_client.post("/optimize", json={"resource_ids": ["10"], "ev": {"cel_id": 3},
                                          "reserves": {"mode": mode, "ratio": 2}})
    assert r.status_code == 200, r.text
    results = r.json()["results"]
    assert set(results) == {"Boiler", "EV cluster", "Bids", "CEL_Breakdown"}
    for bid in results["Bids"]:
        assert (bid["P_E"], bid["U_E"], bid["D_E"]) == (36.0, 17.0, 10.0)  # the boiler burns biomass
    boiler_cost = HOURS * 100 * 0.04 * IC  # 100 kW heat load, biomass price 0.04
    ev_cost = HOURS * 36.0 * 0.10 * IC  # reserve prices are 0 in make_inputs
    assert r.json()["cost_breakdown"]["ev"] == pytest.approx(ev_cost, abs=ROUNDING)
    assert r.json()["cost_breakdown"]["portfolio"] == pytest.approx(boiler_cost, abs=SOLVER_COST_TOL)


@pytest.mark.parametrize("mode", ["reserves"])
def test_loads_with_ratio_and_ev_clusters_solve(ev_client, monkeypatch, solver_available, mode):
    """
    Loads are in the model's resource list but are not Resource subclasses: the ratio and the cost
    split must handle them (a load is part of the portfolio and offers no reserves).
    """
    def inputs(*_):
        data = inputs_with_reserve_prices()
        data["Energy resources"].append(_resource("30", "ElectricalLoad", 3))
        data["Electrical loads"].append({"Resource_Id": "30", **_series([50.0] * HOURS)})
        return data

    monkeypatch.setattr(app_module, "build_inputs", inputs)
    without_load = inputs_with_reserve_prices()  # same inputs, no load
    r = ev_client.post("/optimize", json={"ev": {"cel_id": 3}, "reserves": {"mode": mode, "ratio": 2}})
    assert r.status_code == 200, r.text
    monkeypatch.setattr(app_module, "build_inputs", lambda *_: without_load)
    base = ev_client.post("/optimize", json={"ev": {"cel_id": 3}, "reserves": {"mode": mode, "ratio": 2}})
    assert base.status_code == 200, base.text

    # the load's energy is in the portfolio, the EV share does not change
    assert r.json()["cost_breakdown"]["ev"] == base.json()["cost_breakdown"]["ev"]
    load_cost = HOURS * 50.0 * 0.10 * IC
    assert r.json()["cost_breakdown"]["portfolio"] == pytest.approx(
        base.json()["cost_breakdown"]["portfolio"] + load_cost, abs=1e-3)


# --- every series must have BIDDING_TIME steps (no resampling) ---------------------------

def test_hourly_profile_with_bidding_time_96_is_422(client, monkeypatch):
    """PV comes in hourly (24 steps) with BIDDING_TIME = 96: rejected, not resampled."""
    monkeypatch.setattr(app_module, "BIDDING_TIME", 96)

    def mixed_inputs(*_):
        inputs = make_inputs()
        inputs["PV generation"] = [{"Resource_Id": "12", **_series([0] * 8 + [40] * 8 + [0] * 8)}]
        inputs["Wind generation"] = [{"Resource_Id": "20", **_series([30.0] * 96)}]
        return inputs

    monkeypatch.setattr(app_module, "build_inputs", mixed_inputs)
    r = client.post("/optimize", json={"resource_types": ["PV", "WindGenerator"]})
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {"message": (
        "Error initialising resource 12: 'profile': found 24 time steps, expected BIDDING_TIME=96")}


def test_quarter_hour_price_with_bidding_time_24_is_422(client, monkeypatch):
    """Every resource series has 24 steps but the Energy price has 96, with BIDDING_TIME = 24."""
    monkeypatch.setattr(app_module, "BIDDING_TIME", 24)

    def inputs_with_96_step_price(*_):
        inputs = _hourly(make_inputs())
        energy = next(p for p in inputs["Prices"] if p["Price"] == "Energy")
        energy.update(_series([0.10] * 96))
        return inputs

    monkeypatch.setattr(app_module, "build_inputs", inputs_with_96_step_price)
    r = client.post("/optimize", json={"resource_types": ["PV"]})
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {"message": "price 'Energy': found 96 time steps, expected BIDDING_TIME=24"}


def test_incomplete_profile_is_422_naming_the_resource(client, monkeypatch):
    def inputs_with_short_wind(*_):
        inputs = make_inputs()
        inputs["Wind generation"] = [{"Resource_Id": "20", **_series([30.0] * 57)}]
        return inputs

    monkeypatch.setattr(app_module, "build_inputs", inputs_with_short_wind)
    r = client.post("/optimize", json={"resource_ids": ["20"]})
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {"message": (
        f"Error initialising resource 20: 'profile': found 57 time steps, expected BIDDING_TIME={HOURS}")}


def test_incomplete_profile_of_a_resource_not_optimized_is_ignored(client, monkeypatch, solver_available):
    def inputs_with_short_wind(*_):
        inputs = make_inputs()
        inputs["Wind generation"] = [{"Resource_Id": "20", **_series([30.0] * 57)}]
        return inputs

    monkeypatch.setattr(app_module, "build_inputs", inputs_with_short_wind)
    r = client.post("/optimize", json={"resource_types": ["PV"]})
    assert r.status_code == 200, r.text


def test_incomplete_price_is_422_naming_the_price(client, monkeypatch):
    def inputs_with_short_price(*_):
        inputs = make_inputs()
        energy = next(p for p in inputs["Prices"] if p["Price"] == "Energy")
        for i in range(57, HOURS):
            del energy[str(i)]
        return inputs

    monkeypatch.setattr(app_module, "build_inputs", inputs_with_short_price)
    r = client.post("/optimize", json={"resource_types": ["PV"]})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["message"].startswith("price 'Energy': found 57 time steps")


# --- target date -----------------------------------------------------------------------

import datetime as dt


def _dated_inputs(target_date, **changes):
    """make_inputs() with the metadata build_inputs(target_date) adds."""
    inputs = make_inputs()
    inputs["Target date"] = target_date.isoformat()
    inputs["Load errors"] = {}
    inputs.update(changes)
    return inputs


@pytest.fixture
def dated_client(client, monkeypatch):
    """Records the target date build_inputs receives; tomorrow (UTC) is pinned to 2030-01-02."""
    dates = []

    def fake_build_inputs(target_date, *_):
        dates.append(target_date)
        return _dated_inputs(target_date)

    monkeypatch.setattr(app_module, "build_inputs", fake_build_inputs)
    monkeypatch.setattr(app_module, "default_target_date", lambda: dt.date(2030, 1, 2))
    client.dates = dates
    return client


def test_date_is_passed_to_build_inputs(dated_client, solver_available):
    r = dated_client.post("/optimize", json={"resource_types": ["PV"], "date": "2026-03-01"})
    assert r.status_code == 200, r.text
    assert dated_client.dates == [dt.date(2026, 3, 1)]


def test_default_date_is_tomorrow_utc(dated_client, solver_available):
    assert dated_client.post("/optimize", json={"resource_types": ["PV"]}).status_code == 200
    assert dated_client.get("/optimize").status_code == 200
    assert dated_client.dates == [dt.date(2030, 1, 2)] * 2


def test_bad_date_is_422(dated_client):
    r = dated_client.post("/optimize", json={"date": "tomorrow"})
    assert r.status_code == 422
    assert dated_client.dates == []


def test_ev_window_defaults_to_the_target_date(dated_client, monkeypatch, solver_available):
    sent = []
    monkeypatch.setattr(app_module, "call_datafev", lambda req: sent.append(req) or {"cluster_forecasts": []})
    r = dated_client.post("/optimize", json={"date": "2026-03-01", "resource_types": ["PV"], "ev": {"cel_id": 3}})
    assert r.status_code == 200, r.text
    assert (sent[0].planning_start, sent[0].planning_end) == ("2026-03-01 00:00:00", "2026-03-01 23:45:00")
    assert dated_client.dates == [dt.date(2026, 3, 1)]


def test_explicit_ev_window_sets_the_target_date(dated_client, monkeypatch, solver_available):
    monkeypatch.setattr(app_module, "call_datafev", lambda req: {"cluster_forecasts": []})
    r = dated_client.post("/optimize", json={"ev": {
        "cel_id": 3, "planning_start": "2022-01-08 00:00:00", "planning_end": "2022-01-08 23:45:00"}})
    assert r.status_code == 200, r.text
    assert dated_client.dates == [dt.date(2022, 1, 8)]


def test_ev_window_on_another_day_is_422(dated_client, monkeypatch):
    monkeypatch.setattr(app_module, "call_datafev", lambda req: pytest.fail("datafev must not be called"))
    r = dated_client.post("/optimize", json={"date": "2026-03-01",
                                             "ev": {"cel_id": 3, "planning_start": "2026-03-02 00:00:00"}})
    assert r.status_code == 422
    assert r.json()["detail"] == {"message": "ev.planning_start is on 2026-03-02, but the target date is "
                                             "2026-03-01: all series must be for the same day"}
    assert dated_client.dates == []


def test_default_datafev_window_is_tomorrow_utc(monkeypatch):
    monkeypatch.setattr(app_module, "default_target_date", lambda: dt.date(2030, 1, 2))
    req = app_module.ForecastRequest()
    assert (req.planning_start, req.planning_end) == ("2030-01-02 00:00:00", "2030-01-02 23:45:00")


def test_series_with_no_rows_on_the_date_is_422(dated_client, monkeypatch):
    monkeypatch.setattr(app_module, "build_inputs",
                        lambda target_date, *_: _dated_inputs(target_date, **{"PV generation": []}))
    r = dated_client.post("/optimize", json={"resource_types": ["PV"], "date": "2026-03-01"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {
        "message": "Error initialising resource 12: no 'PV generation' data on 2026-03-01 (UTC)"}


def test_failed_load_reports_the_original_exception(dated_client, monkeypatch):
    monkeypatch.setattr(app_module, "build_inputs", lambda target_date, *_: _dated_inputs(
        target_date, **{"PV generation": [], "Load errors": {"PV generation": "OperationalError: timeout expired"}}))
    r = dated_client.post("/optimize", json={"resource_types": ["PV"]})
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {"message": "Error initialising resource 12: 'PV generation' could not be "
                                             "loaded from the database: OperationalError: timeout expired"}


def test_prices_with_no_rows_on_the_date_are_422(dated_client, monkeypatch):
    labels_only = [{"Price": p["Price"]} for p in make_inputs()["Prices"]]
    monkeypatch.setattr(app_module, "build_inputs",
                        lambda target_date, *_: _dated_inputs(target_date, Prices=labels_only))
    r = dated_client.post("/optimize", json={"resource_types": ["PV"], "date": "2026-03-01"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {"message": "no 'Prices' data on 2026-03-01 (UTC) (price 'Energy')"}


def test_price_validation_error_is_422(dated_client, monkeypatch):
    without_gas = [p for p in make_inputs()["Prices"] if p["Price"] != "Gas"]
    monkeypatch.setattr(app_module, "build_inputs",
                        lambda target_date, *_: _dated_inputs(target_date, Prices=without_gas))
    r = dated_client.post("/optimize", json={"resource_types": ["PV"]})
    assert r.status_code == 422, r.text
    assert "Gas" in r.json()["detail"]["message"]


def test_cel_breakdown_costs_add_up_to_the_model_cost(client, solver_available):
    """Every resource is in a CEL, so the per-CEL bids must sum to the objective (INTERVAL_COMPENSATION included)."""
    r = client.post("/optimize", json={})
    assert r.status_code == 200, r.text
    cel_rows = r.json()["results"]["CEL_Breakdown"]
    assert sum(row["P_bidding_cel"] for row in cel_rows) == pytest.approx(r.json()["cost"], abs=rounding_tol(cel_rows))
    bids = r.json()["results"]["Bids"]
    for t, bid in enumerate(bids):
        rows_t = [row for row in cel_rows if row["Hour"] == t + 1]
        assert sum(row["P_bidding_electricity_cel"] for row in rows_t) == pytest.approx(bid["P_electricity(€)"], abs=rounding_tol(rows_t))
        assert sum(row["P_bidding_gas_cel"] for row in rows_t) == pytest.approx(bid["P_gas(€)"], abs=rounding_tol(rows_t))
        assert sum(row["P_bidding_biomass_cel"] for row in rows_t) == pytest.approx(bid["P_biomass(€)"], abs=rounding_tol(rows_t))


def inputs_with_reserve_prices(*_):
    """make_inputs() with the CHP in reserves, different up/down band prices and non-zero activation."""
    inputs = make_inputs()
    chp = next(r for r in inputs["Energy resources"] if r["Resource_Id"] == "9")
    chp["Reserves participation"] = 1
    values = {"Secondary band up": 0.03, "Secondary band down": 0.01, "Upward activation": 0.2,
              "Downward activation": 0.05, "Ratio up": 0.3, "Ratio down": 0.4}
    for price in inputs["Prices"]:
        if price["Price"] in values:
            price.update(_series([values[price["Price"]]] * HOURS))
    return inputs


def set_config_reserves(monkeypatch, mode="none", ratio=2):
    """The config.py reserve settings as services.app sees them (the API defaults)."""
    monkeypatch.setattr(app_module, "SYSTEM_RESERVES_PARTICIPATION", int(mode == "reserves"))
    monkeypatch.setattr(app_module, "RATIO_UPWARD_DOWNWARD_RESERVE", ratio)


@pytest.mark.parametrize("mode", ["reserves"])
@pytest.mark.parametrize("source", ["config", "request"])
def test_cel_breakdown_reserve_costs_match_the_model(client, monkeypatch, solver_available, mode, source):
    """
    Different up/down band prices and non-zero activation: per-CEL reserve bids sum to the model's.
    save_results is not patched: the mode must reach it from the request / app, not from config.py.
    """
    set_config_reserves(monkeypatch, mode if source == "config" else "none")
    body = {} if source == "config" else {"reserves": {"mode": mode}}

    monkeypatch.setattr(app_module, "build_inputs", inputs_with_reserve_prices)
    r = client.post("/optimize", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["reserves"] == {"mode": mode, "ratio": 2}
    cel_rows = r.json()["results"]["CEL_Breakdown"]
    bids = r.json()["results"]["Bids"]
    assert any(abs(bid["U_E"]) > 1e-3 or abs(bid["D_E"]) > 1e-3 for bid in bids)  # reserves are offered
    for t, bid in enumerate(bids):
        rows_t = [row for row in cel_rows if row["Hour"] == t + 1]
        assert sum(row["P_bidding_reserves_cel"] for row in rows_t) == pytest.approx(bid["P_reserves(€)"], abs=rounding_tol(rows_t))
    assert sum(row["P_bidding_cel"] for row in cel_rows) == pytest.approx(r.json()["cost"], abs=rounding_tol(cel_rows))


# --- reserve settings per request ("reserves": mode, ratio) -------------------------------

from pyomo.environ import ConcreteModel, ConstraintList, NonNegativeReals, Var

from project.helper.reserves import validate_reserves_config
from project.optimization.bidding import Bidding


class _Reserves:
    """A resource whose reserve outputs are the given getters (step -> variable or number)."""
    def __init__(self, up, down, fixed_input=False):
        self.up, self.down, self.fixed_input = up, down, fixed_input

    def get_upward_reserve_output(self, model, t):
        return self.up(model, t)

    def get_downward_reserve_output(self, model, t):
        return self.down(model, t)


def _market_constraints(ratio, resources=None, steps=4) -> list:
    """
    The constraints Bidding.create_constraints_market adds for `ratio`. By default one portfolio
    resource with free reserve variables m.U[t] / m.D[t].
    """
    m = ConcreteModel()
    m.c1 = ConstraintList()
    m.U = Var(range(steps), domain=NonNegativeReals)
    m.D = Var(range(steps), domain=NonNegativeReals)
    if resources is None:
        resources = [_Reserves(lambda m, t: m.U[t], lambda m, t: m.D[t])]
    Bidding(prices={}, bidding_time=steps, system_reserves_participation=1,
            resources=resources, ratio_upward_downward_reserve=ratio).create_constraints_market(m)
    return list(m.c1.values())


def test_ratio_none_adds_no_up_down_constraint():
    assert _market_constraints(None) == []


def test_ratio_adds_one_up_down_constraint_per_step():
    constraints = _market_constraints(1.5)
    assert len(constraints) == 4
    assert all(str(c.expr) == f"U[{t}]  ==  1.5*D[{t}]" for t, c in enumerate(constraints))


def test_ratio_leaves_out_fixed_inputs():
    """An EV cluster (fixed_input) with 5 up / 4 down is not part of U = ratio·D."""
    ev = _Reserves(lambda m, t: 5.0, lambda m, t: 4.0, fixed_input=True)
    portfolio = _Reserves(lambda m, t: m.U[t], lambda m, t: m.D[t])
    constraints = _market_constraints(2, [ev, portfolio])
    assert [str(c.expr) for c in constraints] == [f"U[{t}]  ==  2*D[{t}]" for t in range(4)]


@pytest.mark.parametrize("resources", [
    [],  # no portfolio resource: 0 == ratio·0
    [_Reserves(lambda m, t: 0, lambda m, t: 0)],  # a portfolio resource out of reserves (getters return 0)
    [_Reserves(lambda m, t: 5.0, lambda m, t: 4.0, fixed_input=True)],  # only fixed inputs
    [_Reserves(lambda m, t: 4.0, lambda m, t: 2.0)],  # constant and satisfied (4 == 2·2)
])
def test_satisfied_constant_ratio_adds_no_constraint(resources):
    assert _market_constraints(2, resources) == []


def test_unsatisfied_constant_ratio_is_kept_and_infeasible(solver_available):
    """A constant portfolio that breaks the ratio is not dropped: the solver reports it infeasible."""
    from pyomo.environ import Objective
    constraints = _market_constraints(2, [_Reserves(lambda m, t: 5.0, lambda m, t: 4.0)], steps=1)
    assert len(constraints) == 1
    model = constraints[0].model()
    model.obj = Objective(expr=model.U[0])
    result = SolverFactory(config.SOLVER).solve(model, load_solutions=False)
    assert result.solver.termination_condition == TerminationCondition.infeasible


@pytest.mark.parametrize("config_mode, config_ratio, body, expected", [
    # no "reserves" (GET, or a body without it): config.py
    ("none", 2, None, ("none", None)),
    ("reserves", 2, None, ("reserves", 2)),
    ("reserves", None, None, ("reserves", None)),  # config ratio None: no relation
    # ratio omitted -> config; explicit null -> no relation; a number -> that number
    ("reserves", 2, {}, ("reserves", 2)),
    ("reserves", 2, {"ratio": None}, ("reserves", None)),
    ("reserves", 2, {"ratio": 1.5}, ("reserves", 1.5)),
    ("reserves", None, {"ratio": 3}, ("reserves", 3)),
    # mode from the request, ratio from config
    ("none", 2, {"mode": "reserves"}, ("reserves", 2)),
    ("none", None, {"mode": "reserves"}, ("reserves", None)),
    # mode "none": no reserve market, so no ratio (the config ratio is not reported)
    ("reserves", 2, {"mode": "none"}, ("none", None)),
])
def test_resolve_reserves(monkeypatch, config_mode, config_ratio, body, expected):
    set_config_reserves(monkeypatch, config_mode, config_ratio)
    req = None if body is None else app_module.ReservesRequest(**body)
    settings = app_module.resolve_reserves(req)
    assert (settings.mode, settings.ratio) == expected


@pytest.mark.parametrize("config_mode, body", [
    ("reserves", {"mode": "none", "ratio": 2}),
    ("reserves", {"mode": "none", "ratio": None}),  # explicit null counts as setting it
    ("none", {"ratio": 2}),  # mode "none" resolved from config.py
    ("none", {"ratio": None}),
])
def test_ratio_with_mode_none_is_422(client, monkeypatch, config_mode, body):
    set_config_reserves(monkeypatch, config_mode)
    r = client.post("/optimize", json={"reserves": body})
    assert r.status_code == 422
    assert r.json()["detail"]["message"].startswith("reserves.ratio cannot be set when the reserve mode is 'none'")
    assert client.calls["build_inputs"] == 0  # rejected before the database


@pytest.mark.parametrize("reserves", [
    {"mode": "both"}, {"mode": None}, {"ratio": 0}, {"ratio": -1}, {"ratio": "2"}, {"ratio": True},
    {"ratio": [2]}, {"participants": ["12"]},
])
def test_invalid_reserves_field_is_422(client, reserves):
    r = client.post("/optimize", json={"reserves": {"mode": "reserves", **reserves}})
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], list)  # FastAPI's own validation format
    assert client.calls["build_inputs"] == 0


@pytest.mark.parametrize("ratio", [None, 2, 0.5, 1])
def test_valid_config_ratio(ratio):
    validate_reserves_config(ratio)


@pytest.mark.parametrize("ratio", [0, -1, True, "2", float("nan"), float("inf")])
def test_invalid_config_ratio_raises(ratio):
    with pytest.raises(ValueError):
        validate_reserves_config(ratio)


@pytest.mark.parametrize("reserves", [{"mode": "flexibility"}, {"mode": "flexibility", "ratio": 2},
                                      {"mode": "flexibility", "ratio": None}])
def test_flexibility_mode_is_422(client, reserves):
    """The flexibility market was removed: a clear message, in FastAPI's validation format."""
    r = client.post("/optimize", json={"reserves": reserves})
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert isinstance(detail, list)
    assert any(err["loc"][-1] == "mode" and "flexibility market is no longer supported" in err["msg"]
               for err in detail), detail
    assert client.calls["build_inputs"] == 0  # rejected before the database


def test_no_flexibility_in_config():
    assert not hasattr(config, "SYSTEM_FLEXIBILITY_PARTICIPATION")
    assert not [name for name in vars(config) if "FLEXIBILITY" in name]


def _up_down(response) -> list:
    return [(bid["U_E"], bid["D_E"]) for bid in response.json()["results"]["Bids"]]


@pytest.mark.parametrize("mode", ["reserves"])
def test_ratio_null_removes_the_up_down_relation(client, monkeypatch, solver_available, mode):
    """
    The CHP offers both directions. With the config ratio 2, U = 2·D in every step; with
    "ratio": null nothing couples them and the optimum breaks U = 2·D.
    """
    set_config_reserves(monkeypatch, "none", ratio=2)
    monkeypatch.setattr(app_module, "build_inputs", inputs_with_reserve_prices)

    omitted = client.post("/optimize", json={"reserves": {"mode": mode}})
    null = client.post("/optimize", json={"reserves": {"mode": mode, "ratio": None}})
    assert omitted.status_code == null.status_code == 200, (omitted.text, null.text)
    assert omitted.json()["reserves"] == {"mode": mode, "ratio": 2}
    assert null.json()["reserves"] == {"mode": mode, "ratio": None}

    for up, down in _up_down(omitted):
        assert up == pytest.approx(2 * down, abs=3 * ROUNDING)
    assert any(abs(up - 2 * down) > 1e-3 for up, down in _up_down(null))
    assert any(down > 1e-3 for _, down in _up_down(null))  # reserves are still offered

    # In general, removing the constraint can only lower the cost or leave it equal (a relaxation;
    # equal e.g. when nobody participates, or when the optimum already has U = ratio·D).
    cost_omitted, cost_null = omitted.json()["cost"], null.json()["cost"]
    assert cost_null <= cost_omitted + 1e-6
    # Strictly lower for THIS dataset only: the CHP can offer 4.5 kW each way, ratio 2 caps D at
    # 2.25 kW, and the downward band earns more than its activation costs (0.01 > 0.05·0.4·0.25
    # €/kW per step), so the extra 2.25 kW of D lowers the cost. Not a general property.
    assert cost_null < cost_omitted - 1e-6


def test_explicit_ratio_is_applied(client, monkeypatch, solver_available):
    set_config_reserves(monkeypatch, "reserves", ratio=2)
    monkeypatch.setattr(app_module, "build_inputs", inputs_with_reserve_prices)
    r = client.post("/optimize", json={"reserves": {"ratio": 1}})
    assert r.status_code == 200, r.text
    assert r.json()["reserves"] == {"mode": "reserves", "ratio": 1}
    assert any(down > 1e-3 for _, down in _up_down(r))
    for up, down in _up_down(r):
        assert up == pytest.approx(down, abs=2 * ROUNDING)


def test_mode_none_overrides_config_reserves(client, monkeypatch, solver_available):
    """Config has reserves on; "mode": "none" builds the model without them (no U_E / D_E)."""
    set_config_reserves(monkeypatch, "reserves", ratio=2)
    monkeypatch.setattr(app_module, "build_inputs", inputs_with_reserve_prices)
    r = client.post("/optimize", json={"reserves": {"mode": "none"}})
    assert r.status_code == 200, r.text
    assert r.json()["reserves"] == {"mode": "none", "ratio": None}
    bids = r.json()["results"]["Bids"]
    assert all(bid["U_E"] is None and bid["D_E"] is None and bid["P_reserves(€)"] == 0 for bid in bids)
    assert all(row["P_bidding_reserves_cel"] == 0 for row in r.json()["results"]["CEL_Breakdown"])


def test_ratio_null_with_no_reserve_participant_solves(client, monkeypatch, solver_available):
    """Reserves on, nobody participates (U_E, D_E fixed to 0), no ratio: still a solvable model."""
    set_config_reserves(monkeypatch, "none")
    r = client.post("/optimize", json={"resource_types": ["Boiler"], "reserves": {"mode": "reserves", "ratio": None}})
    assert r.status_code == 200, r.text
    assert r.json()["cost"] == pytest.approx(24 * 100 * 0.04, rel=1e-6)


@pytest.mark.parametrize("config_mode, config_ratio, expected", [
    ("none", 2, {"mode": "none", "ratio": None}),
    ("reserves", 2, {"mode": "reserves", "ratio": 2}),
    ("reserves", None, {"mode": "reserves", "ratio": None}),
])
@pytest.mark.parametrize("method, path, body", [
    ("get", "/optimize", None),
    ("post", "/optimize", None),
    ("post", "/optimize", {"resource_types": ["Boiler"]}),
    ("post", "/optimize", {"ev": {"cel_id": 3}}),  # datafev branch (stubbed)
])
def test_every_endpoint_echoes_the_config_reserve_settings(client, monkeypatch, solver_available,
                                                           config_mode, config_ratio, expected,
                                                           method, path, body):
    set_config_reserves(monkeypatch, config_mode, config_ratio)
    monkeypatch.setattr(app_module, "call_datafev", lambda req: {"cluster_forecasts": []})
    r = call(client, method, path, body)
    assert r.status_code == 200, r.text
    assert list(r.json()) == ["cost", "cost_breakdown", "run_time", "reserves", "results"]
    assert r.json()["reserves"] == expected
    # no EV cluster in these runs (the stubbed datafev returns none): all of the cost is the portfolio's
    assert r.json()["cost_breakdown"] == {"portfolio": r.json()["cost"], "ev": 0}


# --- BIDDING_TIME = 24 with EV clusters --------------------------------------------------

import project.optimization.bidding as bidding_module
import project.resources_models.resources_battery as battery_module


def _hourly(inputs: dict) -> dict:
    """make_inputs() with every series cut to 24 steps (constant series: same values)."""
    for rows in inputs.values():
        if isinstance(rows, list):
            for row in rows:
                for key in [k for k in row if str(k).isdigit() and int(k) >= 24]:
                    del row[key]
    return inputs


@pytest.fixture
def hourly_ev_client(ev_client, monkeypatch):
    """BIDDING_TIME = 24, database series in 24 steps, EVs enabled, datafev stub recording requests."""
    monkeypatch.setattr(app_module, "BIDDING_TIME", 24)
    monkeypatch.setattr(save_results, "BIDDING_TIME", 24)
    for module in (bidding_module, battery_module, save_results):
        monkeypatch.setattr(module, "INTERVAL_COMPENSATION", 1.0)
    monkeypatch.setattr(app_module, "build_inputs", lambda *_: _hourly(make_inputs()))
    created = []
    real_init = ElectricVehicle.__init__

    def recording_init(self, *args, **kwargs):
        real_init(self, *args, **kwargs)
        created.append(self)

    monkeypatch.setattr(ElectricVehicle, "__init__", recording_init)
    ev_client.created = created
    return ev_client


def test_bidding_time_24_default_ev_window_is_hourly(hourly_ev_client, solver_available):
    r = hourly_ev_client.post("/optimize", json={"resource_types": ["PV"], "date": "2026-03-01",
                                                 "ev": {"cel_id": 3}})
    assert r.status_code == 200, r.text
    (sent,) = hourly_ev_client.datafev
    assert (sent.planning_start, sent.planning_end, sent.time_step_minutes) == (
        "2026-03-01 00:00:00", "2026-03-01 23:00:00", 60)
    c1 = hourly_ev_client.created[0]
    assert c1.profile_cluster_power == [20.0] * 24 and c1.profile_upward == [8.0] * 24


def test_bidding_time_24_with_15_minute_evs_is_422_before_datafev(hourly_ev_client, monkeypatch):
    """15-minute EV forecasts with BIDDING_TIME = 24: rejected before datafev, not resampled."""
    monkeypatch.setattr(app_module, "call_datafev", lambda req: pytest.fail("datafev must not be called"))
    r = hourly_ev_client.post("/optimize", json={"resource_types": ["PV"], "date": "2026-03-01",
                                                 "ev": {"cel_id": 3, "time_step_minutes": 15}})
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {"message": (
        "ev.time_step_minutes=15 does not match BIDDING_TIME=24: use 60 (the default)")}
    assert hourly_ev_client.created == []


# --- exported results: solver noise removed ----------------------------------------------

from types import SimpleNamespace

import pandas as pd

NOISY = {"Hour": [1, 2, 3, 4, 5], "Resource": ["A", "A", "A", "A", "A"],
         "P (kW)": [3.9e-13, 699.99991, -2e-7, -0.0004, 12.34567],
         "Mixed": [1e-9, "n/a", None, 1.23456, 7]}
CLEAN = {"Hour": [1, 2, 3, 4, 5], "Resource": ["A"] * 5,
         "P (kW)": [0.0, 700.0, 0.0, 0.0, 12.346],
         "Mixed": [0.0, "n/a", None, 1.235, 7]}


def test_clean_number():
    assert save_results.clean_number(3.9e-13) == 0.0
    assert save_results.clean_number(699.99991) == 700.0
    assert save_results.clean_number(-9.9e-7) == 0.0
    assert save_results.clean_number(2.5e-6) == 0.0  # above the tolerance, but rounds to 0.000
    assert str(save_results.clean_number(-0.0004)) == "0.0"  # not -0.0
    assert save_results.clean_number(1.0000004) == 1.0
    assert save_results.clean_number(7) == 7 and save_results.clean_number(True) is True
    assert save_results.clean_number(None) is None and save_results.clean_number("x") == "x"


def test_clean_results_keeps_int_columns_and_nan():
    df = save_results.clean_results(pd.DataFrame(NOISY | {"Hour": [1, 2, 3, 4, 5], "Q": [float("nan")] * 5}))
    assert df["Hour"].dtype == "int64"
    assert df["P (kW)"].tolist() == CLEAN["P (kW)"]
    assert [str(v) for v in df["P (kW)"]] == ["0.0", "700.0", "0.0", "0.0", "12.346"]  # no -0.0
    assert df["Q"].isna().all()


def test_cleaning_does_not_touch_the_input():
    df = pd.DataFrame(NOISY)
    save_results.clean_results(df)
    assert df["P (kW)"].tolist() == NOISY["P (kW)"]


def test_api_json_results_are_cleaned(monkeypatch):
    monkeypatch.setattr(save_results, "build_resource_dataframes",
                        lambda *_: {"PV": pd.DataFrame(NOISY), "Bids": pd.DataFrame({"Hour": [1], "x": [-3e-9]})})
    out = save_results.model_results_to_json(None, [], {})
    assert out["PV"] == [dict(zip(CLEAN, row)) for row in zip(*CLEAN.values())]
    assert out["Bids"] == [{"Hour": 1, "x": 0.0}]


def test_api_cost_and_run_time_are_cleaned(client, monkeypatch, solver_available):
    real_run = app_module.run_centralized_optimization

    def noisy_run(**kwargs):
        results, cost, run_time, resources, powerflow = real_run(**kwargs)
        return results, cost + 4e-7, 1.23456789, resources, powerflow

    monkeypatch.setattr(app_module, "run_centralized_optimization", noisy_run)
    r = client.post("/optimize", json={"resource_types": ["PV"]})
    assert r.status_code == 200, r.text
    assert r.json()["run_time"] == 1.235
    assert r.json()["cost"] == round(r.json()["cost"], 3)
    for rows in r.json()["results"].values():
        for row in rows:
            for v in row.values():
                if isinstance(v, float):
                    assert v == round(v, 3) and (v == 0.0 or abs(v) >= 1e-3)


def test_excel_results_are_cleaned(tmp_path, monkeypatch):
    monkeypatch.setattr(save_results, "_build_bids_rows",
                        lambda *_: ([{"Hour": 1, "P_electricity(€)": 699.99991}], [{"Hour": 1, "Cel": 3, "c": 3.9e-13}]))
    pv = SimpleNamespace(type="PV", save_results=lambda model: pd.DataFrame(NOISY))
    path = tmp_path / "out.xlsx"
    save_results.save_model_to_excel(model=SimpleNamespace(), resources=[pv], file_name=str(path), prices={})
    sheets = pd.read_excel(path, sheet_name=None)
    assert sheets["PV"]["P (kW)"].tolist() == CLEAN["P (kW)"]
    assert sheets["Bids_TOTAL"]["P_electricity(€)"].tolist() == [700.0]
    assert sheets["CEL_Breakdown"]["c"].tolist() == [0.0]


# --- one CEL block per CEL, EV clusters included -------------------------------------------

@pytest.fixture
def str_cel_ev_client(ev_client, monkeypatch):
    """DB resources with string CELs ("3", "4"), as the database returns them."""
    def inputs(*_):
        data = make_inputs()
        for row in data["Energy resources"]:
            row["Cel"] = str(row["Cel"])
        return data

    monkeypatch.setattr(app_module, "build_inputs", inputs)
    return ev_client


@pytest.mark.parametrize("cel_id", [3, "3"])
def test_ev_clusters_join_the_cel_of_the_db_resources(str_cel_ev_client, solver_available, cel_id):
    r = str_cel_ev_client.post("/optimize", json={"ev": {"cel_id": cel_id}})
    assert r.status_code == 200, r.text
    results = r.json()["results"]
    cel_rows = results["CEL_Breakdown"]
    assert [row["CEL"] for row in cel_rows] == ["3"] * HOURS + ["4"] * HOURS  # one block per CEL

    assert {row["ResourceCel"] for row in results["EV cluster"]} == {"3"}

    ev_power = {}
    for row in results["EV cluster"]:
        ev_power[row["Hour"]] = ev_power.get(row["Hour"], 0.0) + row["Electricity Output (kW)"]
    assert all(p == pytest.approx(30.0) for p in ev_power.values())  # C1 20 + C2 10

    # The same run without EVs gives the DB resources' part of CEL 3 (EV power is fixed, so it
    # does not change their dispatch): with EVs, CEL 3 = that + both clusters
    without_ev = str_cel_ev_client.post("/optimize", json={}).json()["results"]["CEL_Breakdown"]
    db_part = {row["Hour"]: row["P_E_cel"] for row in without_ev if row["CEL"] == "3"}
    for row in cel_rows:
        if row["CEL"] == "3":
            assert row["P_E_cel"] == pytest.approx(db_part[row["Hour"]] + ev_power[row["Hour"]], abs=4 * ROUNDING)
    assert sum(row["P_bidding_cel"] for row in cel_rows) == pytest.approx(r.json()["cost"],
                                                                         abs=rounding_tol(cel_rows))


def test_cel_without_db_resources_is_an_ev_only_cel(str_cel_ev_client, solver_available):
    r = str_cel_ev_client.post("/optimize", json={"ev": {"cel_id": 99}})
    assert r.status_code == 200, r.text
    cel_rows = r.json()["results"]["CEL_Breakdown"]
    assert [row["CEL"] for row in cel_rows] == ["3"] * HOURS + ["4"] * HOURS + ["99"] * HOURS
    ev_only = [row for row in cel_rows if row["CEL"] == "99"]
    assert all(row["P_E_cel"] == pytest.approx(30.0) for row in ev_only)  # only the two clusters


@pytest.mark.parametrize("cel, expected", [(3, "3"), ("3", "3"), (" 3 ", "3"), (3.0, "3"), ("CEL-A", "CEL-A"),
                                           (None, None), (float("nan"), None), ("", None), (3.5, "3.5")])
def test_clean_cel(cel, expected):
    assert json_loader.clean_cel(cel) == expected


@pytest.mark.parametrize("cel_id", ["", "  ", 3.0, None, True])
def test_bad_ev_cel_id_is_422(ev_client, cel_id):
    r = ev_client.post("/optimize", json={"ev": {"cel_id": cel_id}})
    assert r.status_code == 422
    assert ev_client.datafev == []


# --- result sheet of a hydrogen storage ----------------------------------------------------

from project.resources_models.resources_hydrogenstorage import HydrogenStorage


def test_hydrogen_storage_results_go_to_the_hydrogen_storage_sheet(tmp_path, monkeypatch):
    monkeypatch.setattr(HydrogenStorage, "hydrogen_ids", [])
    monkeypatch.setattr(HydrogenStorage, "resource_count", 0)
    tank = HydrogenStorage("H1", 0, "2", "3", 0, 0, 2, max_capacity=100.0, min_capacity=0.0,
                           initial_SOC=0.5, max_power=10.0, efficiency_ch=0.9, efficiency_dis=0.9)
    assert tank.type == "HydrogenStorage"
    monkeypatch.setattr(tank, "save_results", lambda model: pd.DataFrame({"Resource": ["H1"], "Hour": [1]}))
    monkeypatch.setattr(save_results, "_build_bids_rows", lambda *_: ([], []))

    sheets = save_results.build_resource_dataframes(None, [tank], {}, 2)
    assert "HydrogenStorage" in sheets and "Battery" not in sheets

    path = tmp_path / "out.xlsx"
    save_results.save_model_to_excel(model=SimpleNamespace(), resources=[tank], file_name=str(path), prices={})
    excel_sheets = pd.read_excel(path, sheet_name=None)
    assert "HydrogenStorage" in excel_sheets and "Battery" not in excel_sheets
