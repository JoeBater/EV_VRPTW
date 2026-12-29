# dataprep

Python pipeline that builds the solver's inputs: Solomon VRPTW benchmarks placed in real
UK cities, with terrain from the Copernicus 30 m digital elevation model.

## What it does

For each **city × scale × benchmark**:

1. **DEM**: downloads the Copernicus GLO-30 tiles that cover the city from the public AWS
   bucket (`copernicus-dem-30m`, no credentials needed) and merges them into
   `data/dem/<City>/<City>_dem.tif`. Tiles are cached, so this only happens once per city.
2. **Scale**: maps Solomon's 100 × 100 grid onto a `scale` km square (scale 5 → 1 unit = 50 m).
3. **Geolocate**: places the **depot on the city's point in `data/raw/cities.csv`** (the
   centre, or nearby for coastal and river cities; see [Known DEM issues](#known-dem-issues)) and
   converts every site to latitude and longitude.
4. **MST**: builds a Prim minimum spanning tree over the sites. Vehicles travel along it.
5. **Elevation**: looks up the elevation of every site, and of points every 100 m along each
   MST edge, giving the terrain profile the solver drives over.

Plus, once per **benchmark**:

6. **Short paths**: the intermediate MST nodes for every pair of sites. A uniform scale and a
   move onto a city don't change the MST, so one file serves every city and scale (this is
   checked in `tests/`).

## Outputs

| Output | Path | Read by | Committed |
|---|---|---|---|
| Instance | `data/processed/instances/<City>/<City>_<scale>_<benchmark>.csv` | solver | sample cities |
| Short paths | `data/processed/short_paths/<benchmark>_short_paths.txt` | solver (`MST`) | yes |
| Edge profiles | `data/processed/edge_profiles/<City>_<scale>_<benchmark>.csv` | solver (`MST`) | sample cities |
| Edge samples | `data/processed/edge_samples/<City>_<scale>_<benchmark>_edge_samples.json` | analysis | no |
| MST plot | `data/processed/plots/<City>_<scale>_<benchmark>_mst.png` | you | no |
| Ring plot (`--network ring`) | `data/processed/plots/<City>_<scale>_<benchmark>_ring.png`: the tree plus the ring road and junctions | you | no |
| DEM cache | `data/dem/<City>/` | pipeline | no |

Instance columns: `id,x,y,demand,ready_time,due_time,service_time,scaled_x,scaled_y,lat,lon,elevation`.
Short-path lines: `from to: step step …` (0-based site indices, with the endpoints excluded).
Edge-profile rows: `start,end,length,dz`, one per ~100 m segment of each MST edge, in order
from `start` to `end` (the solver walks them in reverse, with `dz` negated, for `end` → `start`).

## Usage

From `dataprep/`, with numpy, pandas, rasterio, boto3 and matplotlib installed:

```bash
# Everything: all cities in cities.csv, all benchmarks in data/raw/solomon, 5 km grid
PYTHONPATH=src python -m ev_vrptw_dataprep

# Just the committed sample cities
PYTHONPATH=src python -m ev_vrptw_dataprep --cities Bath Cambridge

# Selected benchmarks, both grid sizes, plot every instance
PYTHONPATH=src python -m ev_vrptw_dataprep --benchmarks r101 c107 --scales 5 10 --plots all
```

Or install it, which also adds an `ev-vrptw-dataprep` command:

```bash
pip install -e ".[dev]"
ev-vrptw-dataprep --cities Bath Cambridge
```

Options: `--cities`, `--benchmarks`, `--scales` (km, default 5), `--plots none|first|all`
(default `first`: one image per run; `all` draws every instance), `--network mst|ring` (default
`mst`; see [Ring road](#ring-road)), `--diagnose` (DEM sanity check on the first instance), and `--data-dir`
(or the `$EV_VRPTW_DATA` environment variable) to use a data root outside the repo.

Two sample cities with all 16 benchmarks take about 10 seconds once the DEMs are cached.

## Extended instances

`extend.py` grows a Solomon layout with extra stores while keeping its road network:

```bash
PYTHONPATH=src python -m ev_vrptw_dataprep.extend --base r101     --benchmarks r101 r104 r105 r204 r205 r208 --add 100 --seed 1
PYTHONPATH=src python -m ev_vrptw_dataprep --benchmarks r101_200 r104_200 r105_200 r204_200 r205_200 r208_200
```

```bash
PYTHONPATH=src python -m ev_vrptw_dataprep.extend --base c107 --benchmarks c107 c108 c109 --placement near
PYTHONPATH=src python -m ev_vrptw_dataprep.extend --base rc101 \
    --benchmarks rc101 rc104 rc105 rc107 rc201 rc204 rc207 --placement mixed
```

How each new store is placed:
- It is drawn by the `--placement` rule, then rounded to a whole-number grid point:
  - `random` (R): anywhere in the base layout's bounding box;
  - `near` (C): 50–100 m (up to ~112 m after rounding) in a random direction from a random existing
    customer, original or added, so the clusters grow;
  - `mixed` (RC): a coin flip between the two for each store.
- It is kept only if it **and its new road** are on land (above 1.5 m) in **every** city. Roads may not
  cross water: no bridges or fords.
- It joins the nearest existing node (original or new) by one road.

The result is the base MST plus one spur per store. It is a tree, but not the MST of all the sites, so it
is saved as an edge list in `data/processed/mst/<name>_mst.txt`. The pipeline uses that list instead of
running Prim again, and the solver walks paths on it.

Later rounds extend an extended layout, keeping its network, so each size contains the one before:

```bash
PYTHONPATH=src python -m ev_vrptw_dataprep.extend --base r101_200 \
    --benchmarks r101_200 r104_200 r105_200 r204_200 r205_200 r208_200 --add 200    # -> r101_400 ...
```

A later round is seeded with the seed and the base size: the plain seed would replay the first round's
draws and put new stores on the same points.

All benchmarks sharing a layout get the same new stores. Each gets its own demands and windows, copied
from a random donor customer of that benchmark:
- the donor's demand;
- a whole-horizon window if the donor has one, else the donor's window width, placed where the store is
  reachable and the vehicle can still return before the depot closes;
- the donor's service time (10 for R and RC, 90 for C).

New stores are numbered after the originals (sites 101+), so the first 101 rows and the original edge
profiles are unchanged. Stores may share a site (co-located customers).

Outputs: the raw instances in `data/raw/extended/<benchmark>_<customers>.csv` (for example `r101_200`) and
the trees in `data/processed/mst/`. The pipeline then writes the city files
`instances/<City>/<City>_5_r101_200.csv` and `edge_profiles/<City>_5_r101_200.csv`.

### 600, 800 and 1000 stores: stores on existing roads and repeat customers

The 600 round adds no new roads. It fills in the 400 layout instead:

```bash
PYTHONPATH=src python -m ev_vrptw_dataprep.extend --base r101_400 \
    --benchmarks r101_400 r104_400 r105_400 r204_400 r205_400 r208_400 --on-road 100 --repeat 100 --seed 1
# likewise --base c107_400 (c107 c108 c109) and --base rc101_400 (rc101 ... rc207)
```

- **Stores on roads (sites 401–500 for R and RC).**
  - Each sits on an interior ~100 m elevation checkpoint of a 400 tree road: a point the pipeline already samples, so its terrain is known.
  - Checkpoints are drawn without replacement and must be on land in every city.
  - A store splits its road: u–v becomes u–s–v, or a chain if several stores share a road. Every road stays exactly where it was.
- **If a layout has too few checkpoints, it uses them all and the rest become repeat customers.**
  - The road network never grows.
  - The C layouts' 400 roads are short and have only 79 checkpoints, so C gets 79 stores on roads (sites 401–479) and 121 repeat customers (480–600).
  - R and RC get 100 of each.
- **Repeat customers (sites 501–600 for R and RC; 480–600 for C).**
  - Each is a second customer at a different existing store, joined to it by a road of length 0.
  - Its demand, service time and window come from a random donor, as above. The window may overlap the first customer's.
- **Ring roads are left alone.** No store is placed on one.
  - Each 600 ring network (`network/<benchmark>_600_ring.txt`) is the 400's ring, with the same junctions, ring and spurs, around the 600 tree. Junction ids are shifted to follow the sites.
  - The file starts `# ring kept from <base>`, and the pipeline never regenerates such a file.
- **Coordinates can be fractional.** Stores on roads have grid coordinates with up to 4 decimals in the raw file. The city files' `scaled_x`/`scaled_y` are whole metres, as before.
  - Each split road is re-sampled at ~100 m as usual, so its sample points can shift slightly.
- The first 401 rows are the 400 file's, unchanged. Then run the pipeline on the new names, for example `--benchmarks r101_600`, with `--network mst` and `--network ring`.

**800 stores** repeat the round on the 600 layouts (`--base r101_600 --benchmarks r101_600 ... --on-road 100 --repeat 100 --seed 1`, and likewise for c107_600 and rc101_600):
- Checkpoints come from the 600 tree, whose split roads are re-sampled. Each split loses about one checkpoint, so fewer are left:

  | Family | Stores at checkpoints | Repeat customers |
  |---|---|---|
  | R | 84 (all) | 116 |
  | C | 0 (its split roads are all under 200 m) | 200 |
  | RC | 100 of 143 | 100 |

- Repeat customers are drawn from all 600 earlier sites, so some join a point that already has two customers or more. In c107_800 up to 8 customers share one point.
- The ring is the 600's, which is the 400's, again with junction ids shifted. The first 601 rows are the 600 file's.

**1000 stores** repeat it once more on the 800 layouts (`--base r101_800 ...`):
- Only RC has checkpoints left. R and C have none, so their 200 new customers are all repeats.

  | Family | Stores at checkpoints | Repeat customers |
  |---|---|---|
  | R | 0 | 200 |
  | C | 0 | 200 |
  | RC | 43 (all) | 157 |

- Customers now share points heavily. r101_1000 has 1000 customers at 566 points (up to 7 at one), c107_1000 has 415 points (up to 10 at one), and rc101_1000 has 625 points (up to 7).
- Any further round would add only repeat customers.

**Road lines (added 2026-12-28).** Splitting a road changed its speed in the solver, which sets speed
by edge length: a 5.5 km road at 55 km/h became two 35 km/h pieces. Each split layout's tree file and
kept ring now end with road lines, `R u0 v0 : s1 s2 ...`: the stores along the original 400 road u0–v0,
in order from u0. The solver gives every piece the whole road's speed. The pipeline samples the whole
road, as for the 400, and cuts each piece's profile from it, so the pieces add up to the road's length
and climb exactly. It also reads each store's elevation off that profile. Sites, windows and edges are
unchanged. To add the lines to layouts grown by `--on-road`:

```bash
PYTHONPATH=src python -m ev_vrptw_dataprep.extend --add-roads 400 --benchmarks r101_600 r101_800 r101_1000 ...
```

### 600i, 800i and 1000i stores: stores anywhere on a road

A second, parallel set grown from the same 400s. It avoids the two problems of the checkpoint rounds:
checkpoints run out, and splitting a road changed its speed.

```bash
PYTHONPATH=src python -m ev_vrptw_dataprep.extend --interpolate --base r101_400 \
    --benchmarks r101_400 r104_400 r105_400 r204_400 r205_400 r208_400 --on-road 100 --repeat 100 --seed 1
# then --base r101_600i --benchmarks r101_600i ..., and --base r101_800i ...; likewise c107 and rc101
```

- **Stores on roads (the first 100 new sites of each round).**
  - Each is a random point on a road: the road is chosen by length, then the point uniformly along it.
    So stores are spread evenly over the network's length, and they never run out.
  - A road is an edge of the 400 tree with non-zero length. It keeps its identity in later rounds, however
    many stores it gains. Ring and spur roads are never used.
  - Each store must be at least 5 m from any other node on the same road: its ends and its other stores.
  - Both ~100 m samples around the point must be on land in every city.
  - Raw coordinates are exact, written to 4 decimals.
- **Repeat customers (the other 100):** as in the checkpoint rounds.
- **Roads keep their speed and their profile.**
  - Each split road gets a road line, as above.
  - Each store's elevation is interpolated along the road's existing ~100 m profile. There are no new
    DEM lookups.
- **Ring:** kept from the 400, with ids shifted, and the road lines copied in.
- Names end in `i`, for interpolated (`r101_600i`). Each round's first rows are the previous round's
  file. The seed stream is separate from the checkpoint rounds'.
- With seed 1, each round rejected 3–22 draws for being within 5 m of another node, and none for water.

## Ring road

`ring.py` adds a ring road outside a layout's sites, so vans can go round town instead of only
through it along the tree:

- bearings from the depot are split into 12 arcs of 30°, from east, anticlockwise;
- in each arc with sites, the site farthest from the depot gets a **junction** 5 grid units
  (250 m at 5 km) further out on the same bearing, joined to it by a spur;
- the junctions are joined in bearing order into a closed ring.

Junctions have no demand and are never stops; their ids follow the sites (`n … n+J-1`). Ring and
spur edges are **arterial** roads, which the solver drives at their own speed; the tree's edges are
**town** roads. The ring is not checked for crossing tree edges: it is a bypass on its own level.

```bash
PYTHONPATH=src python -m ev_vrptw_dataprep --benchmarks r101 c107 --network ring --plots all
```

This leaves the site CSVs alone and writes, per benchmark, `network/<benchmark>_ring.txt` (grid units,
any city: `J id x y` junctions, then `E u v town|arterial` edges with the tree's first), and per city
`instances/<City>/<City>_5_<benchmark>_ring_junctions.csv` (same columns as the instance),
`edge_profiles/<City>_5_<benchmark>_ring.csv` (every edge, tree and ring) and the plot
`plots/<City>_5_<benchmark>_ring.png`.

## Weather

```bash
PYTHONPATH=src python -m ev_vrptw_dataprep.weather --cities Bath Cambridge
```

Downloads hourly data per city and calendar year (default **2022–2025**) from the
[Open-Meteo archive API](https://open-meteo.com/en/docs/historical-weather-api) to
`data/weather/open-meteo/<year>/<City>-weather-<year>.csv`. It's free and needs no key.
Existing files are kept unless you pass `--force`. Other options: `--years` and `--data-dir`.

Columns, all in UTC: `month,day,hour,temperature_2m,dew_point_2m,rain,wind_speed_10m,wind_direction_10m,wind_gusts_10m,is_day`.
The solver reads month, day, hour, temperature and rain by position.

> **Note:** these files replace the originals, which had two different layouts. Compared
> with the original 2024 file, rain and wind are identical, but temperature and dew point are
> consistently about 0.6 °C lower. That reflects today's API; no request option tried
> reproduced the old values. Results from before the switch may differ slightly.

## Tests

```bash
python -m pytest
```

## Layout

```
dataprep/
├── pyproject.toml
├── src/ev_vrptw_dataprep/
│   ├── config.py       paths (relative to the repo) and constants
│   ├── dem.py          Copernicus tile lookup, download, merge
│   ├── geometry.py     Prim MST, MST routes, edge sampling, xy→lat/lon, slopes
│   ├── elevation.py    DEM sampling and diagnostics
│   ├── writers.py      CSV / short-path / JSON writers
│   ├── plots.py        MST and elevation plot
│   ├── pipeline.py     generate_instance, generate_short_paths, CLI
│   ├── extend.py       add stores to a layout, growing its network
│   ├── ring.py         ring road around a layout: junctions, arterial edges
│   └── weather.py      Open-Meteo download, CLI
├── notebooks/
│   ├── copernicus-elevation-model.ipynb   original notebook this package came from
│   ├── time-window-feasibility.ipynb      can every customer be served inside its window?
│   └── mst-elevation-profile.ipynb        the MST coloured by elevation; sagittal view between two sites
└── tests/
```

## Known DEM issues

Copernicus GLO-30 is a radar surface model, not bare earth. Not fixed yet:

- **Artefact pits.** Radar DSMs can read several metres too low between tall buildings.
  Cardiff r105 site 96 (51.4788, −3.1753) sits in a ~200 × 70 m pit at −7 m where the ground
  is ~10 m, so trips through it pay a false ~17 m climb. A despike (replace pixels well below
  their neighbourhood median) would fill these; a wider median would also cut roof and tree
  noise, which is most of the slope signal in flat cities such as Cambridge.
- **Buildings read as terrain.** Worst in central London: its r105 mean grade is 4.0%
  (same as Bristol or Glasgow) where the ground is mostly 1–2%, and the highest sites
  (Soho, St James's, Bloomsbury at 40–46 m) are on rooftops ~20 m above the street.
- **Water is flattened to ~0–1 m**, so a site on a river, dock or the sea gets a false drop
  and climb from its banks. To avoid this, **the city points in `cities.csv` are not all city
  centres**: each coastal or river city is moved by the smallest shift (250 m steps) that puts
  every site and every 100 m road sample of every scale-5 benchmark above 1.5 m. Liverpool
  moved ~6.5 km to Alder Hey Children's Hospital (it had 39 of 101 r105 sites in the Mersey);
  Derry, Plymouth, Southampton, London, Belfast, Glasgow, Inverness, Newcastle, Cardiff,
  Aberystwyth and Lancaster moved 0.5–2.6 km (before: up to 18% of sites on water, in Derry).
  The other cities had nothing on water. A new city or benchmark layout needs the same check.

## Backlog

- [ ] **Switch to a bare-earth DEM: [FABDEM](https://doi.org/10.5523/bris.s5hqmjcdj8yo2ibzi9b4ew3sn)**
  (Copernicus GLO-30 with buildings and trees removed; same 30 m grid and 1° tiles; free
  for research, CC BY-NC-SA 4.0). It would fix the rooftop and tree noise and probably the
  artefact pits above, making a separate despike unnecessary. A major change: every city's
  instances and edge profiles, including the committed Bath and Cambridge ones, would be
  regenerated, and results compared before and after.

## Changes from the original notebook

- Paths are relative to the repo (or `--data-dir`) instead of hard-coded under `C:/Users/...`.
- **`scale` is now applied.** The notebook always used 50 m per unit, so its `_10` files were
  copies of the `_5` files.
- Short paths are written once per benchmark instead of once per city and scale.
- The DEM is read once per city instead of once per MST edge, which takes runs from about
  an hour to seconds.
- Integer columns are written as integers (some raw Solomon files store them as `1.0`).

Otherwise the outputs were checked against the notebook's: all 30 Bath and Cambridge
scale-5 instances match to within 1e-9, and the short paths are byte-identical.

