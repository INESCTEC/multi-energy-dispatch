"""
Output file names (utils.output_selector.get_output_names, used by the Excel run and the API):
every reserve mode x power flow x network combination writes its own files.
"""
from itertools import product

import pytest

from utils.output_selector import get_output_names

MODES = {"reserves": 1, "none": 0}
NETWORKS = {"none": (0, 0), "distribution": (1, 0), "transmission": (0, 1), "both": (1, 1)}


def _names(mode, powerflow, network):
    reserves = MODES[mode]
    distribution, transmission = NETWORKS[network]
    return get_output_names(system_reserves=reserves,
                            distribution=distribution, transmission=transmission, powerflow=powerflow)


# Power flow needs a network: with none, powerflow 1 is the same run as powerflow 0 (checked below)
COMBINATIONS = [(mode, powerflow, network) for mode, powerflow, network in product(MODES, (0, 1), NETWORKS)
                if not (powerflow and network == "none")]


def test_every_combination_has_its_own_files():
    names = {combo: _names(*combo) for combo in COMBINATIONS}
    main = [str(m) for m, _ in names.values()]
    debug = [str(d) for _, d in names.values()]
    assert len(set(main)) == len(COMBINATIONS), [c for c in COMBINATIONS if main.count(str(names[c][0])) > 1]
    assert len(set(debug)) == len(COMBINATIONS), [c for c in COMBINATIONS if debug.count(str(names[c][1])) > 1]
    assert not set(main) & set(debug)  # a debugging file never overwrites a main file


@pytest.mark.parametrize("mode", MODES)
def test_powerflow_without_network_uses_the_no_powerflow_files(mode):
    assert _names(mode, 1, "none") == _names(mode, 0, "none")


@pytest.mark.parametrize("combo", COMBINATIONS)
def test_names_follow_the_reserve_mode(combo):
    mode = combo[0]
    main, debug = (p.name for p in _names(*combo))
    for name in (main, debug):
        assert name.endswith(".xlsx")
        assert "flexibility" not in name  # the flexibility market was removed
        assert ("no_reserves" in name) == (mode == "none")
    assert debug.endswith("_debugging.xlsx") and not main.endswith("_debugging.xlsx")
