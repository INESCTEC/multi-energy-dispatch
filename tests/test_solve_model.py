"""
solve_model: success on optimal/locallyOptimal, and OptimizationError carrying the
termination condition otherwise (so callers can tell an infeasible model apart). Solver options:
Ipopt's only for Ipopt, none for HiGHS.
"""
import pytest
from pyomo.environ import (ConcreteModel, Constraint, Objective, SolverFactory, TerminationCondition,
                           NonNegativeReals, Var, minimize)

import project.optimization.optimization_model as om
from project.helper.exceptions import OptimizationError


def _require_ipopt():
    if not SolverFactory("ipopt").available(exception_flag=False):
        pytest.skip("ipopt not available")


def make_model(feasible: bool = True, solver: str = "ipopt") -> om.OptimizationModel:
    """OptimizationModel around a tiny LP (objective named `value`, as solve_model expects)."""
    m = ConcreteModel()
    m.x = Var(domain=NonNegativeReals)
    m.lower = Constraint(expr=m.x >= 2)
    if not feasible:
        m.upper = Constraint(expr=m.x <= 1)
    m.value = Objective(expr=m.x, sense=minimize)
    opt = om.OptimizationModel.__new__(om.OptimizationModel)  # skip the full constructor
    opt.model, opt.solver = m, solver
    return opt


@pytest.fixture(autouse=True)
def no_discrete(monkeypatch):
    monkeypatch.setattr(om, "ENFORCE_DISCRETE", False)


def test_optimal_solution_is_loaded():
    _require_ipopt()
    opt = make_model()
    model, cost, _ = opt.solve_model()
    assert cost == pytest.approx(2, abs=1e-4)
    assert model.x.value == pytest.approx(2, abs=1e-4)


def test_infeasible_raises_with_termination_condition():
    _require_ipopt()
    opt = make_model(feasible=False)
    with pytest.raises(OptimizationError) as exc:
        opt.solve_model()
    assert exc.value.termination_condition == TerminationCondition.infeasible
    assert opt.model.x.value is None  # failed solution is not loaded into the model


def test_locally_optimal_is_success(monkeypatch):
    _require_ipopt()
    real_factory = om.SolverFactory

    class LocallyOptimalSolver:
        """Real ipopt solve, reported as locallyOptimal."""
        def __init__(self, name):
            self._solver = real_factory(name)
            self.options = self._solver.options

        def solve(self, model, **kwargs):
            results = self._solver.solve(model, **kwargs)
            results.solver.termination_condition = TerminationCondition.locallyOptimal
            return results

    monkeypatch.setattr(om, "SolverFactory", LocallyOptimalSolver)
    model, cost, _ = make_model().solve_model()
    assert cost == pytest.approx(2, abs=1e-4)
    assert model.x.value == pytest.approx(2, abs=1e-4)


def test_solver_exception_has_no_termination_condition(monkeypatch):
    class BrokenSolver:
        options = {}

        def solve(self, model, **kwargs):
            raise RuntimeError("solver executable not found")

    monkeypatch.setattr(om, "SolverFactory", lambda name: BrokenSolver())
    with pytest.raises(OptimizationError) as exc:
        make_model().solve_model()
    assert exc.value.termination_condition is None
    assert isinstance(exc.value.__cause__, RuntimeError)


# --- solver options --------------------------------------------------------------------

@pytest.mark.parametrize("name", ["ipopt", "Ipopt", " ipopt "])
def test_ipopt_gets_its_options(name):
    assert om.solver_options(name) == om.IPOPT_OPTIONS
    assert om.solver_options(name, warm_start=True) == {**om.IPOPT_OPTIONS, **om.IPOPT_WARM_START_OPTIONS}


@pytest.mark.parametrize("warm_start", [False, True])
@pytest.mark.parametrize("name", ["highs", "appsi_highs", "glpk"])
def test_other_solvers_get_no_options(name, warm_start):
    assert om.solver_options(name, warm_start) == {}


@pytest.mark.parametrize("name, expected", [("highs", {}), ("ipopt", om.IPOPT_OPTIONS)])
def test_solve_model_sets_only_that_solvers_options(monkeypatch, name, expected):
    created = []

    class RecordingSolver:
        def __init__(self, solver_name):
            self.options = {}
            created.append(self)

        def solve(self, model, **kwargs):
            raise RuntimeError("stop after the options are set")

    monkeypatch.setattr(om, "SolverFactory", RecordingSolver)
    with pytest.raises(OptimizationError):
        make_model(solver=name).solve_model()
    assert created[0].options == expected


def test_highs_solves_with_its_own_defaults():
    if not SolverFactory("highs").available(exception_flag=False):
        pytest.skip("highs not available")
    model, cost, _ = make_model(solver="highs").solve_model()
    assert cost == pytest.approx(2)
    assert model.x.value == pytest.approx(2)
