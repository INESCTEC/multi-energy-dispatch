# Decisions

Short record of design decisions: what was decided and why. Newest first. Details of the current
behaviour are in [README.md](README.md).

---

## 2026-12-02 — EVs only from datafev

The database path for EVs (`cluster_forecast`, `ElectricVehicle` rows) and `EV_PARTICIPATION` are removed: a request's `"ev"` alone adds EV clusters, from datafev. `ElectricVehicle` rows in the resources table are ignored with a warning.

---

## 2026-12-02 — `POST /optimize_with_forecast` removed

Removed (unused; the project is in development): its fields (`cel_id`, `planning_start`, `planning_end`, `time_step_minutes`) now go under `"ev"` in `POST /optimize`.

---

## 2026-11-30 — Fix sign of upward activation to match the original formulation

*Commit `8859e57`.*

**Decision.** The reserve term of the objective follows the original formulation

```
f = λE·E·Δt − λB·(U + D) + (λD,E·φD·D − λU,E·φU·U)·Δt
```

Band (up and down) is revenue, downward activation is a cost, and **upward activation is revenue**.
The code added both activation terms as costs (since the first commit, `2d0311f`); the upward
activation term now has a minus sign.
The change is the same in `Bidding.aggregate_all_bids` (`bidding.py`, the objective) and
`_step_costs` (`save_results.py`, the reported cost columns, `CEL_Breakdown` and
`cost_breakdown`). `tests/test_reserve_cost_sign.py` checks the sign of each of the four terms
with hand-computed numbers.

**Reason.** The code did not match the model's formulation. With positive activation prices and
ratios (as in the database), every kW of upward reserve was charged its activation price instead
of earning it, so upward reserve was undervalued. Only runs in the reserves market with upward
reserve are affected; mode `"none"` and the energy terms are unchanged.

---

## 2026-11-30 — Flexibility market removed

*Commit `58ce3df`.*

**Decision.** Only two reserve options remain: no reserves, or the reserves market (band and
activation). The flexibility market (band only, `SYSTEM_FLEXIBILITY_PARTICIPATION`,
`reserves.mode: "flexibility"`) is removed from `config.py`, the Excel run and the API.
- `reserves.mode` accepts `"reserves"` or `"none"`.
- `"flexibility"` returns 422 in FastAPI's validation format, with a message saying the market is
  no longer supported.
- `RATIO_UPWARD_DOWNWARD_RESERVE` / `reserves.ratio` now apply only to the reserves market.
- `flexibility_range` (a per-resource cap on reserve) and the `flex_*` / `acti_flex_*` price
  columns stay. Despite their names, the reserves market uses them.

**Reason.** The project requirements changed: the flexibility market is no longer needed. The
results of the remaining modes did not change: responses for reserves (ratio 2 and `null`), none,
and reserves with EV clusters were identical before and after.

---

## 2026-11-30 — EV clusters are fixed inputs, excluded from the up/down ratio; `cost_breakdown`

*Commit `7ea13ae`. Replaces "EV capabilities as upper limits" from commit
`092ece0`.*

**Decision.**
- An EV cluster's power, upward and downward reserve are datafev's values, as given. Before, the
  capabilities were upper limits that the optimizer could use partly. Now the model has no EV variables (`ElectricVehicle.fixed_input`).
- The clusters count in every total, bid and cost, but not in `U = ratio × D`, which relates only
  the optimized resources.
- The response has `cost_breakdown`: `ev` is the clusters' share of `cost`, priced with the same
  formulas as the model, and `portfolio` = `cost` − `ev`.

**Reason.** The clusters' values are forecasts from datafev, not decisions of this optimizer.
- Their reserves are given, not offered under the ratio. Forcing given constants into
  `U = ratio × D` makes the model infeasible whenever they do not follow the ratio (e.g. 5 kW up
  and 4 kW down with ratio 2) and nothing else can compensate.
- Kept outside the ratio, the clusters do not change how the other resources are dispatched, and
  `cost_breakdown` shows what the portfolio itself costs.

---

## 2026-11-30 — Reserve settings per request; `ratio: null` means no up/down relation

*Commit `a0c9aa1`.*

**Decision.**
- `POST /optimize` accepts `"reserves": {"mode": ..., "ratio": ...}`, which overrides
  `config.py` for that request, field by field: a field that is left out keeps the config value.
- `RATIO_UPWARD_DOWNWARD_RESERVE` (and `reserves.ratio`) can be `None` / `null`: no relation
  between upward and downward reserve, so the constraint is not added. Before, the ratio was
  always applied.
- Setting a ratio with mode `"none"` is a 422.
- Every endpoint echoes the settings it used in the response field `reserves`.
- An invalid ratio in `config.py` stops the Excel run and the API at start
  (`validate_reserves_config`).

**Reason.** `config.py` is inside the Docker image, so changing the market or the ratio in it
means rebuilding the image; the override lets a caller choose them per request. An explicit
`null` and an omitted field mean different things, so a request can turn the relation off even
when `config.py` sets one. Echoing the settings makes every
response self-describing.

---

## 2026-11-30 — Fail fast when datafev or the database cannot be reached

*Commit `1de9851`.*

**Decision.**
- datafev: 10 s to connect, then up to 300 s for the answer (before: 300 s for everything). An
  unreachable or failing datafev returns 502.
- Database: `connect_timeout` of 10 s. The first failed connection stops the request with 503
  (`"Cannot connect to the database: ..."`) instead of every following load waiting for the same
  timeout. A refused connection or wrong credentials fail at once. Other load errors still only
  warn (e.g. a missing optional table).

**Reason.** Without a connect timeout, an unreachable host (e.g. a remote server behind a firewall)
blocks for the operating system's TCP timeout, often minutes, and the database loads repeated it
once per table. datafev can legitimately take minutes to compute, so only the connection is
limited, not the answer.

---

## 2026-11-30 — `DATAFEV_URL` has no default; remote datafev is the normal setup

*Commit `1de9851`.*

**Decision.** The datafev address comes only from the `DATAFEV_URL` environment variable (`.env`
or `docker run -e`). The old default `http://datafev-flex:8000` (the datafev container on the same
Docker network) is removed.
- If it is unset, EV requests return 503 (`"datafev is not configured: ..."`), and a warning is
  logged at startup. Requests without EVs work.
- A trailing `/` is ignored.
- The datafev container on the same Docker network is documented only as a local development
  setup.

**Reason.** In deployments datafev runs on a remote server, and the container-name default only
worked when the app was on datafev's local Docker network. Without a default, a missing address is
reported as such (503 at request time, a warning at startup) rather than as a failed connection.
