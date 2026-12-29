# Archived: the first 600-, 800- and 1000-store set (stores on 100 m checkpoints)

Retired on 2026-12-29 and replaced by the interpolated set (`_600i`, `_800i`, `_1000i`; see
[dataprep/README.md](../../../dataprep/README.md)). Kept so the earlier results can be traced back.

**Why it was retired**
- **The checkpoints ran out.** Stores could only go on the pipeline's ~100 m elevation checkpoints. C had none
  left at 800, and R and C had none at 1000, so later rounds were almost all repeat customers.
- **Splitting a road changed its speed**, because the solver sets speed by edge length. Road lines (below)
  fixed that afterwards, but the interpolated set avoids both problems from the start.

**What is here.** The same layout as `data/`: the raw instances (`raw/extended/`), trees (`processed/mst/`),
kept rings (`processed/network/`), and the Bath and Cambridge city files. The other cities' files and the
plots and edge samples are kept locally only, as for the live sets. The solver no longer lists these
benchmarks (`solver/experiments/Benchmarks.hpp`). Their exp0, exp1 and exp2 results, all under the previous
vehicle model, are archived locally in `results/solutions/archive_2026-12-28_pre_stop_model/`.

## How it was made


The 600 round adds no new roads. It fills in the 400 layout instead:

```bash
cd dataprep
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

**Road lines (added 2026-12-28, PR #6).** Splitting a road changed its speed in the solver, which sets speed
by edge length: a 5.5 km road at 55 km/h became two 35 km/h pieces. Each split layout's tree file and
kept ring now end with road lines, `R u0 v0 : s1 s2 ...`: the stores along the original 400 road u0–v0,
in order from u0. The solver gives every piece the whole road's speed. The pipeline samples the whole
road, as for the 400, and cuts each piece's profile from it, so the pieces add up to the road's length
and climb exactly. It also reads each store's elevation off that profile. Sites, windows and edges are
unchanged. To add the lines to layouts grown by `--on-road`:

```bash
PYTHONPATH=src python -m ev_vrptw_dataprep.extend --add-roads 400 --benchmarks r101_600 r101_800 r101_1000 ...
```
