# EV_VRPTW

An **Electric-Vehicle Vehicle Routing Problem with Time Windows** solver, built on the
Solomon VRPTW benchmarks but placed in real UK cities so that terrain and weather affect
the vehicles' energy use.

Each benchmark instance is mapped onto a city's geography (latitude, longitude, elevation),
and routes are simulated against hourly weather data. Battery state-of-charge along each
route depends on:

- **Terrain**: gravity (m·g·Δh) over a ~100 m elevation profile of every road edge, with
  regenerative braking recovering part of the energy on descents
- **Load**: payload mass changes as deliveries are made
- **Speed and acceleration**: the speed profile for each leg length, plus acceleration impulses
- **Weather**: HVAC draw that depends on temperature; rain affects speed and service times

A van stops and pulls away only at the stores it visits, ramping over 40 m at each end of a leg.

Solutions are found with **Large Neighbourhood Search** (destroy/repair plus 2-opt), with
penalties for late arrival, exceeding capacity and running below a 20% battery reserve.

## Findings so far

> exp1 below is under the current vehicle model (a van stops only at the stores it visits, with 40 m at half
> speed at each end of a leg), at 100–400 stores and on the interpolated 600i–1000i set. The exp2 findings
> still come from the previous model, which charged a stop and start at every node a van passed; exp2 is
> being re-run.

- **Flatland plans struggle in real cities.** Baselines solved on flat ground at 20 °C, then re-simulated
  in 20 UK cities over a year of real weather (exp1), miss time windows on a substantial share of days.
- **They get more fragile as stores are added, mostly because of terrain.** With terrain and weather
  together, the share of days with nothing late falls from 54–59% at 100 stores to 17–32% at 1000. Each
  failure stays small, though: typically 1–2 stops a few minutes late.
- **Time windows, not the battery, are the constraint.** A van runs flat on 149 of 1.4 million city-days
  (none from 600 stores up), and drops below the 20% reserve on 2–3% of days at 100–400 stores and almost
  never above.
- **Stopping costs time more than charge.** Against the previous model, dropping the stop and start at stores
  a van only passes saves about 13% of charge per km and halves the days below the reserve. The 40 m slow-down
  and pull-away at each visited store add about 10 s per stop, though, and with tight windows that costs
  13–23 points of on-time days under terrain at 400 stores.
- **Planning for the weather fixes most of it** (exp2, previous model).
  - Plans scored across a year of the city's weather raise the share of good days from 91–93% to 95–97%
    at 100–400 stores.
  - Days with a van below the reserve fall from about 4.6% to 1.6%.
  - The cost is about 1% more distance.
- **At 600–1000 stores re-planning gained about half as much** (+1.6 to +2.5 points, to about 95%, on the
  archived first set). The clustered C1 layouts did not move at all. At 20,000 iterations the search averages
  only 20–33 per customer at these sizes, so the budget is the likely limit.
- **Terrain alone and extra search change almost nothing** (exp2).
- **One plan for the year is enough** (exp2). It comes close to a plan made with a perfect forecast of each
  day, and monthly plans do no better.

Details in [solver/README.md](solver/README.md#exp1-results-by-size-december-2026) (exp1 by size) and
[solver/README.md](solver/README.md#exp2-results-ring-network-december-2026) (exp2).

## Repository layout

```
EV_VRPTW/
├── solver/         C++ solver: problem model, energy model, LNS, experiment drivers
├── dataprep/       Python pipeline that builds the city-mapped instances and weather inputs
├── data/           Input data (mostly not committed; see data/README.md)
├── results/        Run outputs (git-ignored)
├── docs/           Write-ups and figures
├── CMakeLists.txt
└── CMakePresets.json
```

Each folder has its own README with details.

## Quick start (solver)

Requirements: CMake ≥ 3.20, a C++17 compiler (tested with MinGW-w64 g++ 14), and Ninja.

```bash
cmake --preset release
cmake --build --preset release
./build/release/solver/ev_vrptw
```

There is also a `debug` preset. See [solver/README.md](solver/README.md).

The Bath and Cambridge sample data is committed, so this runs straight after cloning.
Outputs go to `results/`.

## Data

Input data comes from the Solomon benchmarks, geocoding and elevation lookups, and
Open-Meteo hourly weather. See [data/README.md](data/README.md) for the expected layout
and [dataprep/README.md](dataprep/README.md) for how the inputs are generated.

## License

MIT. See [LICENSE](LICENSE).
