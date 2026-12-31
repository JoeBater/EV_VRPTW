# solver

The C++17 EV-VRPTW solver.

## Layout

```
solver/
├── include/        Public headers for the core library
├── src/            Core library sources (built as ev_vrptw_core)
└── experiments/    Experiment drivers and main.cpp (built as ev_vrptw)
```

### Core library (`ev_vrptw_core`)

| Component | Role |
|---|---|
| `Instance` | Loads an instance (customers, demands, time windows, coordinates, elevation), the short-path file and the weather file. Builds the distance and slope matrices and holds the current set of routes. Also writes route and detailed logs. |
| `Route` | One vehicle route. Simulates the route over time (arrival, service and departure times, lateness, loading) and its energy use per minute (see [Energy model](#energy-model)). |
| `MST` | The road network and the path between each pair of sites: read per pair from a `*_short_paths.txt` file, walked on the tree read from a `*_mst.txt` edge list, or, for a network with loops (`*_ring.txt`, tree plus ring road), chosen by Dijkstra over junctions and classed edges (town or arterial). |
| `LNS` | Adaptive Large Neighbourhood Search (see [Search](#search)). |
| `*.hpp` structs | Small value types: `SoCEntry`, `LegResult`, `StepResult`, `MinuteResult`, `SolutionScore`, `StoreData`, `StoreCount`, `Quadrant`. |

### Experiments (`ev_vrptw`)

- `exp0`: the **flatland baseline**, the closest thing to the academic VRPTW. Solves every
  benchmark with LNS on flat terrain at a constant 20 °C with no rain. The site layout is the
  same in every city, so it uses the Cambridge inputs, flattened. Legs are driven along the
  minimum spanning tree (MST), the network all later experiments use.
- `exp0a`: the same, on the **complete graph** (every leg driven directly, Euclidean, as in
  Solomon), to measure how much moving to the MST alone changes the solutions. Each solution is
  also re-simulated on the flat MST (the `mst_*` summary columns). Terrain is never put on the
  complete graph.
- `exp1`: re-simulates each exp0 baseline, without re-optimising, in every city, to separate
  what terrain and weather each do to it:
  - `1a` the city's terrain, flatland weather (one run per city)
  - `1b` the city's weather on every day of the year, flat terrain
  - `1c` terrain and weather, every day of the year

  Each writes one row per city and day: lateness, depleted routes (charge below 0 at any
  minute), lowest and mean final charge, `feasible` (nothing late, nothing depleted), and
  `below_reserve_routes` (routes whose charge drops below the battery reserve, `--reserve`). A
  `flatland` row re-simulates the baseline itself as the reference.

#### exp1 results by size (December 2026)

Run on 2026-12-30 under the current vehicle model (stop and pull away only at visited stores, 40 m at
half speed at each end of a leg). They cover all 16 benchmarks at 100, 200, 400, 600i, 800i and 1000i
stores, on both networks and in all 20 cities; 1b and 1c cover all 365 days of 2024. A day is
**feasible** if no stop is late at all and no van runs flat. That is stricter than exp2's *good day*,
which allows up to 5 minutes' lateness.

**Feasible days** (tree / ring):

| Mode | 100 | 200 | 400 | 600i | 800i | 1000i |
|---|---|---|---|---|---|---|
| 1a terrain | 69.1% / 63.1% | 63.1% / 64.4% | 52.2% / 41.6% | 55.0% / 46.6% | 34.4% / 35.6% | 27.2% / 47.2% |
| 1b weather | 81.8% / 82.3% | 77.8% / 79.5% | 70.3% / 66.4% | 68.1% / 69.8% | 66.6% / 65.9% | 63.7% / 68.8% |
| 1c terrain and weather | 59.0% / 54.4% | 48.5% / 52.8% | 37.1% / 27.7% | 37.1% / 33.4% | 24.9% / 24.5% | 17.4% / 32.3% |

**Days with a van below the 20% reserve** (1c, tree / ring): 3.0% / 2.1% at 100, 2.1% / 2.2% at 400,
0.4% / 0.2% at 600i and almost none from 800i up. Terrain alone (1a) never takes a van below it.

- **Flatland plans get more fragile as stores are added, and terrain drives it.**
  - From 100 to 1000i stores, terrain-only feasibility falls by about 40 points on the tree; weather-only
    by about 18.
  - Each van makes more stops in a tighter schedule, so the minutes added by hills push a stop past its
    window.
- **The failures stay small.** On a failing 1c day the median is 1–2 late stops and 2–3 minutes' total
  lateness, 1% of stops at 100 and 0.2% at 1000i.
- **Battery is not the constraint.** A van runs flat on 149 of about 1.4 million city-days, all in 1c at
  100–400 stores, and none at 600i and above. The lowest charge on a 1c day averages 62–67%.
- **The ring is noisy against the tree.** It is 4–9 points worse at 400 and 600i in 1c, but 15 points
  better at 1000i. Most of the swing is in the six 2-series benchmarks, each with long routes: in 1c their
  tree share goes 64%, 56%, 40%, 38%, 10%, 17% with size, while the 1-series falls more steadily (56% to 18%).

**Against the previous vehicle model.** The previous model charged a stop and start at every node a van passed
and had no 40 m ramps. Its exp1 results are archived in `results/solutions/archive_2026-12-28_pre_stop_model/`.
At 100–400 stores the instances are the same, so the two can be compared directly:

| 1c feasible (tree / ring) | 100 | 200 | 400 |
|---|---|---|---|
| previous model | 63.3% / 75.2% | 50.3% / 59.4% | 50.6% / 49.3% |
| current model | 59.0% / 54.4% | 48.5% / 52.8% | 37.1% / 27.7% |

- **The battery is better off.**
  - Days with a van below the reserve roughly halve (1c at 400: 4.0% / 4.7% → 2.1% / 2.2%).
  - Days with a van running flat fall from 621 to 149.
  - Mean lowest charge in 1c rises from 61% to 64%.
- **Time windows are held less often**, by 13–23 points under terrain (1a and 1c) at 400 stores.
  - The 40 m slow-down and pull-away add about 10 s per stop at 25 km/h. With Solomon's tight windows, that
    eats the little slack the plans had.
  - The previous model's plans, re-simulated under the current model, are late even on a flat 20 °C day:
    only 23 of 96 stay on time, and 1c feasibility at 400 falls to 0% on the tree.
  - Re-solved plans absorb the ramps on the flat (all 96 are clean) but are left with less slack for hills.

- `exp2`: **re-planning for terrain and weather**. For each benchmark and city, starting from the
  flatland baseline with its fleet, re-plans under each model with the same extra iterations and
  seed, then judges every plan under the city's terrain and real weather on all 365 days:
  - `F0` the baseline itself; `F+` a control, flatland again for the same iterations (what extra
    search alone changes);
  - `T` the city's terrain, flatland weather;
  - `W` flat terrain, and `TW` the city's terrain, each scored across the year's weather: the
    search's cost is the weighted mean over K representative days (default 12: the 2 worst days of
    the baseline in exp1c, plus the middle day of K-2 equal bands of the rest, weighted by size).
  - Recovery: a model with fewer than 95% good days (no stop more than 5 min late, no van below
    the battery reserve) re-plans with 1, 2, 3 more vans (`F0+1`, `TW+2`, ...).
  - `--phase 2`: `TWm`, one TW plan per month on 4 of that month's days, judged on that month.
    `--phase 3`: `PF`, a perfect forecast, one plan per representative day, judged on that day.

  Writes `solutions/exp2_<scale>[_ring]/<benchmark>/<city>/`: `plan_<id>.txt`, `exp2_days.csv`
  (the representative days), `exp2_eval.csv` (one row per plan and day: lateness, worst lateness,
  stops over 5 min late, depleted and below-reserve routes, lowest charge, kWh, driver-minutes,
  `feasible`, `good`) and `exp2_plans.csv` (one row per plan: vans, distance, solve seconds, good
  days, and how it differs from F0: store pairs regrouped, stores moved van, arcs kept, load ×
  climb). `python -m analysis.exp2_report` (from the repo root) summarises them, with the cost
  model in `analysis/costs.py`.

#### exp2 results (ring network, December 2026)

> **Previous vehicle model.** These numbers come from the model in use until 2026-12-28, which charged a
> stop and start at every node a van passed and had no 40 m ramps (see [Energy model](#energy-model)).
> The 600–1000 rows are on the first expansion set (stores on 100 m checkpoints), since archived in
> `data/archive/stores_100m/`; the re-runs use the interpolated 600i–1000i set instead. They will be
> replaced after the re-runs; the old results are archived in
> `results/solutions/archive_2026-12-28_pre_stop_model/`.

Phase 1 on all 96 benchmarks (100 to 1000 stores) × 20 cities, 20,000 iterations per plan. Phases 2 and 3 were run on a
pilot of 8 benchmarks with 100 stores (c107, r101, r204, r205, r208, rc105, rc201, rc204). A
**good day** has no stop more than 5 minutes late and no van below the 20% reserve.

**Share of good days**, averaged over benchmarks and cities:

| Stores | F0 | F+ | T | W | TW |
|---|---|---|---|---|---|
| 100 | 92.7% | 92.5% | 92.7% | 96.4% | **97.4%** |
| 200 | 91.3% | 91.3% | 91.4% | 95.4% | **96.6%** |
| 400 | 90.8% | 90.5% | 90.8% | 93.5% | **95.3%** |
| 600 | 93.2% | 93.2% | 93.2% | 94.4% | **95.4%** |
| 800 | 93.5% | 93.4% | 93.6% | 94.3% | **95.1%** |
| 1000 | 92.1% | 92.1% | 92.3% | 93.6% | **94.6%** |

- **Weather is what matters.**
  - Extra search on flatland (F+) gains nothing, and planning for hills alone (T) almost nothing.
  - Weather alone (W) gets most of the gain, and adding hills (TW) adds 1–2 points more.
- **TW cuts days with a van below the reserve from about 4.6% to 1.6%** at 100–400 stores. From 600 up the
  larger fleets mean shorter routes, and those days are already rarer (1–2% for F0, under 1% for TW).
  - Days 5–30 minutes late fall by between a third and two thirds.
  - The cost is 0.5–1.5% more distance, at about the same energy, at every size.
- **Long-route layouts gain most.**
  - R2 at 400 stores: 76% → 92% good days.
  - RC2 at 400 stores: 91% → 97%.
- **C1 at 400 stores barely moves** (89.5% → 90.1%), so it was re-run at 100,000 iterations for every model
  (2 h of search per city, against 28 min). The tables here use 20,000 throughout.
  - With more search, TW reaches 91.4% good days and days 5–30 minutes late drop from 10.0% to 8.2%.
  - Pairs reaching 95% good days within 3 extra vans rise from 8% to 35% for TW, and stay at 3% for F0 and T.
  - So the budget was part of the problem at this size.
  - c109_400 does not move at either budget. Every model returns the baseline almost unchanged: the search
    never leaves its starting plan, so a fixed iteration count is not enough here.

**City–benchmark pairs reaching 95% good days with up to 3 extra vans:**

| Stores | F0 | T | TW |
|---|---|---|---|
| 100 | 76% | 72% | 98% |
| 200 | 64% | 65% | 93% |
| 400 | 53% | 50% | 73% |
| 600 | 53% | 55% | 76% |
| 800 | 54% | 56% | 71% |
| 1000 | 48% | 51% | 71% |

**From 600 stores up, re-planning gains about half as much** (TW over F0: +1.6 to +2.5 points, against
+4.7 to +5.3 at 100–400).
- **C1 gains nothing:** TW equals F0 (about 88.5%) at 600, 800 and 1000. Every model returns the baseline
  almost unchanged, as c109_400 did.
- **R1 and RC1** are already at about 98%. **R2 and RC2** still gain 6–7 points (R2 at 600: 87% → 95%).
- **Late days grow with size, and TW removes fewer of them.** Days 5–30 minutes late go from 2.7% → 0.9%
  (F0 → TW) at 100 stores to 5.9% → 4.6% at 1000.
- **The likely cause is the fixed budget.** 20,000 iterations is 20–33 per customer at 600–1000 stores,
  against 200 at 100. More search helped C1 at 400, so the next test is to re-run the larger sizes with more
  iterations.
- **Search time grows steeply.** A whole city job (every plan, with recovery) at 1000 stores takes 15–65 min
  for R1 and RC1, about 45 min for C1, and 3½–5 h for R2 and RC2. All 960 jobs at 600–1000 stores took about
  52 h on 18 cores.

Flatland plans often cannot be rescued by adding vans. On c107 the lateness comes from rain lengthening
stops, which only a plan that sees the weather avoids.

**Monthly plans (phase 2) and a perfect forecast (phase 3), on the pilot.**
- Twelve monthly TW plans are no better than one TW plan for the year.
  - Better on 5 of the 8 benchmarks, worse on 3.
  - Distance and cost are within 1%.
  - Each monthly plan sees only 4 days, so it guards less well against the worst ones.
- On each city's 12 representative days, weighted by the share of the year each stands for, the year-long TW
  plan comes within 2 points of a perfect forecast on 7 of 8 benchmarks.
- The exception is r204: even a perfect forecast fails about 14% of days there, because its 2 vans are too few.
  That is a fleet-size problem, not a planning one.

**Plans differ even under the same model.** On r204 in Bath the F+ control alone moved 12% of stores to
another van. Read the plan-difference measures against F+, not as absolute values.

**Cost per successful delivery**, using the placeholder rates in `analysis/costs.py`:
- 100 stores: TW is cheapest (£13.49 against £13.95 for F0).
- 200 and 400 stores: about equal.

These figures are not meaningful until the rates are agreed.

`main.cpp` picks which experiment to run. For now an experiment runs from its class constructor.
The benchmarks, their fleets and the cities are listed in `experiments/Benchmarks.hpp`. Each
benchmark is solved with Solomon's capacity (200, or 1000 for r2/rc2), offering its best-known
vehicle count. The fleet is an upper bound: the LNS can leave vehicles at the depot, and the
summary's `vehicles` column counts the routes used. Travel here is far faster than Solomon's one
unit per minute, so the windows are loose and fewer vehicles often suffice (r101: 8, not 19). If the
flatland solution has late stops, overload or a van below the battery reserve, exp0 offers another vehicle and solves again (up to 5
extra), so every baseline is clean. Matching Solomon's optimum is not the aim.

exp0 and exp0a warm-start from the published solutions in `results/solomon_solutions/<benchmark>.txt`
(SINTEF format, `Route 1 : 5 3 7 ...`; SINTEF customer k is solver index k, depot 0). The
first attempt uses the published routes and fleet; the LNS returns the best solution it has seen,
so a baseline is never worse than its start. Extra-vehicle attempts start from a random assignment.
The summary's `start` column says which (`solomon` or `random`). Every published solution is
feasible in this model on the flat complete graph, at exactly Solomon's distance × 50 m,
because travel here is never slower than Solomon's one unit per minute.

The extended benchmarks (`<benchmark>_200`, `_400`, and the interpolated `_600i`, `_800i`, `_1000i`,
from dataprep `extend.py`; each size contains the one before) have no published solutions. They warm-start from the previous size's baseline
(`r101` for `r101_200`, `r101_200` for `r101_400`):
- its routes are kept as they are;
- the stores added since are split by angle around the depot into extra vehicles;
- the fleet starts at the previous fleet scaled by size, and each attempt adds ~10% more, up to
  5 more attempts.

The start file is `extended_start.txt` and the `start` column names the previous benchmark. So run
the sizes in order: 100, 200, 400, 600i, 800i, then 1000i (`r101_400` for `r101_600i`, `r101_600i` for
`r101_800i`). The first 600–1000 set (`_600`, `_800`, `_1000`, stores on 100 m checkpoints) was retired on
2026-12-29 and is no longer a benchmark; its files are in `data/archive/stores_100m/`.

## Building

From the repository root:

```bash
cmake --preset release      # or: debug
cmake --build --preset release
```

The executable is written to `build/<preset>/solver/ev_vrptw(.exe)`.
`compile_commands.json` is exported for clangd (the root `.clangd` points at `build/release`).

Without presets:

```bash
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build
```

## Running

```bash
./build/release/solver/ev_vrptw                  # exp0: solve all flatland baselines (about 1 min each at 100 stores)
./build/release/solver/ev_vrptw --bench r105     # just one (repeatable); --iterations N to change the LNS budget
./build/release/solver/ev_vrptw --exp 0a         # the same on the complete graph
./build/release/solver/ev_vrptw --bench c107 --random-start   # ignore published/smaller solutions (tests the search)
./build/release/solver/ev_vrptw --exp 1          # exp1a, 1b and 1c (~2 min in all); or --exp 1a|1b|1c
./build/release/solver/ev_vrptw --exp 1c --detailed   # also write per-minute route logs (~100 MB per city and benchmark)
./build/release/solver/ev_vrptw --year 2023   # weather year (default 2024; 2022–2025 available)
./build/release/solver/ev_vrptw --exp 0 --no-regen   # regen braking off; logs go to <City>_noregen/
./build/release/solver/ev_vrptw --exp 0 --start-hour 8   # minute 0 = 08:00 for the weather (default midnight); logs go to <City>_start08/
./build/release/solver/ev_vrptw --network ring  # tree plus ring road (dataprep --network ring); results in flatland_<scale>_ring/
./build/release/solver/ev_vrptw --network ring --path shortest --ring-speed 40   # shortest paths; ring at 40 km/h (default fastest, 60)
./build/release/solver/ev_vrptw --reserve 0.3   # vans must keep 30% charge (default 20%)
./build/release/solver/ev_vrptw --exp 2 --network ring --bench r204 --city Bath   # re-plan one benchmark in one city
./build/release/solver/ev_vrptw --exp 2 --network ring --phase 2   # monthly plans (after phase 1)
./build/release/solver/ev_vrptw --help
```

Inputs are read from `<repo>/data` and outputs written to `<repo>/results`. CMake bakes these
paths in, so the executable works from any directory. To use other locations, pass
`--data DIR` / `--results DIR`, or set `EV_VRPTW_DATA` / `EV_VRPTW_RESULTS`.
All file paths are built in `experiments/ProjectPaths.hpp`.

Cities whose inputs are missing are skipped with a message. Only Bath and Cambridge are
committed; generate the others with `dataprep/`.

| Output | Path (under `results/`) |
|---|---|
| Baseline summary (exp0), one row per fleet tried; `clean = 1` marks the baseline | `solutions/flatland_<scale>/baseline_summary.csv` |
| Complete-graph baselines (exp0a), same layout plus `mst_*` columns | `solutions/complete_<scale>/` |
| Baseline solution (exp0) | `solutions/flatland_<scale>/<benchmark>/route_log.txt` |
| Baseline flatland simulation and LNS progress (exp0) | `solutions/flatland_<scale>/<benchmark>/detailed_route_log.csv`, `searchProgress.csv` |
| Re-simulation summary (exp1a/b/c), one row per city and day | `solutions/flatland_<scale>/<benchmark>/exp1<a\|b\|c>[_noregen][_startHH].csv` |
| Re-simulation per-minute logs (`--detailed`) | `solutions/flatland_<scale>/<benchmark>/<City>[_noregen][_startHH]_<mode>/detailed_route_log[_<month>_<day>].csv` |
| Route snapshots (optional) | the `videoDir` passed to `LNS`: `new/<it>.txt`, `best/<it>.txt` |

## Inputs

| File | Format |
|---|---|
| Instance CSV `data/processed/instances/<City>/<City>_<scale>_<benchmark>.csv` | `id,x,y,demand,ready_time,due_time,service_time,scaled_x,scaled_y,lat,lon,elevation` (first row is the depot; read by column position) |
| Short paths `data/processed/short_paths/<benchmark>_short_paths.txt` | One line per pair, `from to: <steps>`; lines starting with `#` are ignored |
| Ring network `data/processed/network/<benchmark>_ring.txt` (`--network ring`) | `J id x y` junctions (ids after the sites), then `E u v town\|arterial` edges. The junctions' positions and elevations per city are in `instances/<City>/<City>_<scale>_<benchmark>_ring_junctions.csv`, the profiles of every edge in `edge_profiles/<City>_<scale>_<benchmark>_ring.csv` |
| MST `data/processed/mst/<benchmark>_mst.txt` | Used when there is no short-paths file. One tree edge per line, `u v` (0-based, depot 0); the path between two sites is found on the tree. Same paths as the short-paths format, which grows with the square of the sites (~400 MB at 1000) |
| Weather CSV `data/weather/open-meteo/<year>/<City>-weather-<year>.csv` | Open-Meteo hourly data: `month,day,hour,temperature_2m,dew_point_2m,rain,...` |

## TODO

- [x] Replace hard-coded `C:/Users/...` paths with a data root and an output root
- [ ] Choose the experiment and its parameters from the command line or a config file, not constructors
- [ ] Tidy: remove `using namespace std` from headers and `<bits/stdc++.h>` from `Route.hpp`
- [ ] Add tests (e.g. a small instance with a known route cost)
- [x] 600-, 800- and 1000-store instances (dataprep `extend.py --on-road 100 --repeat 100`): sizes added to
  `experiments/Benchmarks.hpp`, and exp0 run on both networks, each size warm-started from the previous one. All 96
  baselines are clean on their first fleet; a 1000-store benchmark takes about 2 h at 250,000 iterations. Raw grid
  coordinates can now be fractional; the solver reads only the whole-metre `scaled_x/scaled_y`.
- [x] exp1 on the 600-, 800- and 1000-store baselines, on both networks (see
  [exp1 results by size](#exp1-results-by-size-december-2026)).
- [x] exp2 phase 1 on the 600-, 800- and 1000-store benchmarks (see
  [exp2 results](#exp2-results-ring-network-december-2026)).
- [ ] Re-run exp2 at 600i–1000i stores with more iterations, to test whether the budget limits re-planning there.
- [x] **Stop-and-go only at visited stores** (2026-12-28). The impulse at every passed node is gone, 40 m
  ramps are added at each visited stop, and split roads keep their speed (road lines). See
  [Energy model](#energy-model). The old-model results are archived.
- [ ] **Re-run everything under the new vehicle model**, on both networks, at 100–400 stores and on the
  interpolated 600i–1000i set (the first 600–1000 set is archived):
  - [x] exp0 and exp0a (2026-12-29). All 240 baselines are clean; only rc104_400 needed a second fleet
    size (35 vans), on the ring and the complete graph. Against the previous model, distance is within
    0.3% and fleets within 3 vans per size.
  - [x] exp1 (2026-12-30; see [exp1 results by size](#exp1-results-by-size-december-2026)).
  - [ ] exp2 phase 1 on all sizes, with phases 2 and 3 on the pilot; then rewrite its results section.
- [x] **exp0a searched with tree distances.** Since the fastest-path change of 2026-12-19, `useCompleteGraph()`
  cleared the tree but kept the search's `networkDistance` from it, so exp0a optimised tree distances while
  driving the complete graph (5–16% longer). Fixed on 2026-12-29; the archived exp0a results predate the bug.
- [x] **Strengthen the LNS before exp2** (see [Search](#search)).
- [x] **Loading rule was off by one stop.** The leg into stop *i* (counting from 0) carried the total
  less the demands of stops 1..*i*, not 0..*i*-1: the next stop's demand had been dropped instead of the
  last one's. Fixed on 2026-11-23; it changes speed and energy slightly, so results from before differ.
- [x] **The search estimated distances in a straight line.** Insertion detours, relatedness and the
  route-distance estimate used the Euclidean site matrix, while the exact simulation walks the network
  (2–3.5× longer). It now uses metres along each leg's network path. Fixed on 2026-12-19 (ring-road
  branch); from a random start at 20,000 iterations r101 went 83.7 → 80.1 km, r205 91.6 → 88.0 km,
  so the MST baselines should be re-solved.
- [x] Ring road: solve exp0 on `--network ring` for every benchmark (dataprep `--network ring` first), then exp1.
- [x] **Battery reserve in the search.** The objective ignored charge, so the LNS could not steer away
  from vans running low. It now penalises any route whose charge drops below a reserve (20%,
  `--reserve`), and exp0 counts such a plan as not clean. Added 2026-12-20. No flatland baseline uses
  more than ~55% of the battery, so the existing baselines satisfy it; the reserve shapes the search
  where routes get long (a random start on r205 now ends elsewhere), and binds in earnest once routes
  are planned for terrain and weather (exp2).
- [ ] Energy-minimising variant of the objective (an experiment of its own, not the default).
- [x] exp2 phase 1 (F+, T, W, TW, recovery), with the analysis in `analysis/`. Added 2026-12-20.
- [x] exp2 phases 2 (monthly plans) and 3 (perfect forecast) on the pilot; phase 1 on all 48 benchmarks.
  Done 2026-12-22; see [exp2 results](#exp2-results-ring-network-december-2026).
- [x] exp2 C1 at 400 stores at 100,000 iterations (done 2026-12-22). The gain grows, so the budget matters
  at 400 stores. `exp2_5_ring/c10[789]_400` now holds the 100,000-iteration runs; the 20,000-iteration runs
  are in `results/solutions/archive_2026-12-22_exp2_c1_400_20k`.
- [ ] Scale the exp2 iteration budget with size, and re-run the 400-store benchmarks.
- [ ] c109_400: the search does not leave the baseline at 100,000 iterations. Try larger destroy sizes or
  a restart from a perturbed plan.
- [ ] Agree the cost parameters in `analysis/costs.py` (placeholders).
- [ ] P5 sensitivity (exp3): terrain profile vs one slope per edge, regen on/off, weather vs
  reference, MST vs complete graph: which simplifications change the chosen plan, and at what
  computation cost.
- [ ] P6 model confidence: compare the Copernicus surface model with a bare-earth DEM (e.g. FABDEM),
  check cumulative ascent against credible profiles; sweep energy parameters (mass, regen
  efficiency, auxiliary draw, battery size).

## Search

`LNS` is an adaptive large neighbourhood search (after Ropke & Pisinger, 2006). Each iteration:

1. **Destroy**: removes *q* stores, *q* drawn from [min(0.1n, 30), min(0.4n, 60)] for *n* stores, by one of
   - random;
   - worst: the biggest detours (and late stops);
   - related (Shaw): close in space, service time and demand;
   - a whole route, the shortest of three, so a vehicle can be freed;
   - late stops and stores related to them.
2. **Repair**: reinserts them by greedy, regret-2 or regret-3 insertion, each with or without noise.
   Positions are costed with an *estimate*: metres and travel minutes along each leg's network path
   (not straight-line), with no rain, slowed by
   the load as in `Route`, and the slack each route has before its windows. It respects capacity,
   time windows and the battery reserve through the cost; charge is estimated from the extra metres
   at the rate (charge per metre) the route used in its last full simulation.
3. **Evaluate**: only the routes that changed are re-simulated, in full, without the per-minute log.
   That exact cost decides: distance, plus 10,000 per late stop and 100 per minute late, 10,000 per
   unit over capacity, and 10,000 per route whose charge drops below the **battery reserve** (20%,
   `--reserve`) plus 100 per percentage point below it. The reserve is a near-hard constraint, as a
   fleet keeps charge in hand for detours and weather; energy itself is not minimised.
4. **Accept** by simulated annealing (a 5% worse solution starts at a 50% chance, cooling to 0.2% of
   that); the best solution seen is kept.

Operators are chosen by weights that adapt every 100 iterations to how often each finds new best,
better or accepted solutions. At the end the best solution is polished route by route (2-opt and
moving 1-3 consecutive stops), keeping only moves the full simulation confirms. The random seed is
fixed, so a run is reproducible.

Against the previous search (pure descent with schedule-blind repairs), from a random start, 20,000 iterations:

| Benchmark | Previous | Now | Previous exp0 baseline (published start, 250,000 iterations) |
|---|---|---|---|
| c107 | 355.7 km, 11 vehicles, 60 s | 76.8 km, 10 vehicles, 4 s | 77.1 km, 10 vehicles |
| r101 | 127.8 km, 19, 27 s | 83.7 km, 8, 4 s | 122.0 km, 19 |
| rc105 | 253.3 km, 13, 32 s | 104.3 km, 11, 3 s | 150.8 km, 13 |
| r205 | 177.3 km, 3, 28 s | 91.6 km, 3, 7 s | 112.6 km, 3 |

On the flat complete graph, c107 reaches 41.47 km in 3,000 iterations from a random start; Solomon's
optimum is 41.45 km (828.94 units).

## Energy model

Each leg is walked as a chain of terrain segments: the ~100 m profile of every MST edge it
uses (`data/processed/edge_profiles/`), or one uniform slope per edge from the site
elevations when a city has no profile file. Time and energy follow the distance actually
covered; only the arrival at a site is rounded up to a whole minute.

On each piece of road of length *d* and grade *g* (clamped to ±25%, because the Copernicus
DEM is a surface model that includes buildings and trees):

- **Level-road energy**: `0.4 kWh/km × d`, scaled by temperature, speed band and load.
- **Gravity** at the wheel: `m·g·(g·d)`, with *m* = 2,500 kg van + 5 kg per unit of load.
  Climbing draws it from the battery through a 0.9-efficient drivetrain. Descending first
  offsets the level-road losses; any surplus is regenerated at 0.6 efficiency (halved above
  2 mm/h of rain), or lost to the friction brakes with `--no-regen`.
- **Acceleration**: `½·m·v²` once per leg, when the van pulls away from the stop it has just left.
- **Parked**: HVAC draw, by temperature band, while waiting or serving.

**Stops.** A van stops and pulls away only at the stores it visits (and the depot). It drives past
every other store and junction at the road's speed, with no extra impulse. It ramps up over the
first 40 m of each leg and brakes over the last 40 m, both at half the road's speed (the average of a
uniform acceleration from, or deceleration to, standstill). A leg shorter than 80 m ramps over each
half. Braking recovers nothing beyond the gravity regen above. The search's leg-time estimate
(`legMinutes`) includes the ramps. Until 2026-12-28 the model charged the impulse at the start of
**every** edge, so passing a store cost a stop and start, and had no ramps.
`Route::setPassImpulse(true)` and `Route::setStopRamp(0)` reproduce that model; with them the solver
gives byte-identical results to the archived runs.

**Speed** comes from the road's length band (25/35/55 km/h) on town roads, or the arterial speed on the
ring road and its links (60 km/h, `--ring-speed`), slowed by gradient, rain and load. A road split by
added stores keeps the band of its whole length. The tree and ring files list such roads as
`R u0 v0 : s1 s2 ...` (the stores along the original road u0–v0, in order), and every piece takes
the speed of u0–v0. Before road lines, a store on a 5.5 km road (55 km/h) split it into two 35 km/h
pieces.

On a network with loops each leg takes the **fastest** path (`--path fastest`, the default): least
minutes with no load and no rain, over this city's grades. Rain and load slow every road alike, so
they do not change the choice. Paths are chosen again whenever the terrain changes (`flattenCity`),
so a flatland baseline uses flat-road paths and a re-simulation in a city uses that city's.
`--path shortest` takes the fewest metres instead. On a tree there is one path either way.
Rain also lengthens each stop: 10% above 2 mm/h, 20% above 8 mm/h.
The constants are in `include/Route.hpp`.
