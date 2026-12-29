"""
Extend a Solomon layout with extra stores, growing its road network instead of rebuilding it.

Each new store:
  1. is drawn by the --placement rule, then rounded to a whole-number grid point as in Solomon:
       random  anywhere inside the base layout's bounding box (R layouts);
       near    NEAR_M metres (default 50-100) in a random direction from a random existing
               customer, original or added, so clusters grow (C layouts);
       mixed   a coin flip between the two for each store (RC layouts);
     two new stores may land on the same grid point (co-located customers);
  2. is kept only if, placed in every city, it and the new road to it are on land
     (no bridges or fords: every ~100 m point of the road must be above WATER_M);
  3. joins the network by one new road to the nearest existing node (original or new).

The base network is never changed, so the result is the base MST plus one spur per store: a tree,
but not the MST of all the points. It is saved as an edge list (processed/mst/<name>_mst.txt) and the
pipeline uses it as given rather than running Prim again.

Demand and time window come from a random "donor": an original Solomon customer of the same benchmark
(also when extending an extended layout, so rounds do not drift), so each
benchmark keeps its own character (r101 tight, r104 mostly unconstrained):
  - demand: the donor's;
  - a donor whose window spans the whole horizon (ready 0) gives (0, latest feasible due);
  - otherwise the donor's window width, placed uniformly where the store is reachable from the
    depot and the vehicle can still return before the depot closes (Solomon time: 1 unit = 1 min).
  - service time: the donor's (10 for R and RC, 90 for C1).

Usage, from dataprep/:
  PYTHONPATH=src python -m ev_vrptw_dataprep.extend --base r101 \
      --benchmarks r101 r104 r105 r204 r205 r208 --add 100 --seed 1
  PYTHONPATH=src python -m ev_vrptw_dataprep.extend --base c107 --benchmarks c107 c108 c109 \
      --placement near
  PYTHONPATH=src python -m ev_vrptw_dataprep.extend --base rc101 \
      --benchmarks rc101 rc104 rc105 rc107 rc201 rc204 rc207 --placement mixed
writes raw/extended/<benchmark>_<customers>.csv and processed/mst/<benchmark>_<customers>_mst.txt;
then run the pipeline on the new names (e.g. --benchmarks r101_200) for the city files.
"""
import argparse
import math
import os
import sys

import numpy as np
import pandas as pd

from .config import Paths, SUBSTEP_INTERVAL, metres_per_unit
from .dem import dem_path_for
import rasterio
from rasterio.transform import rowcol
from rasterio.windows import from_bounds
from .geometry import prim_mst, sample_edge, xy_to_latlon
from .pipeline import load_cities, load_solomon, raw_instance_path, read_roads, read_tree, ring_network_path
from .ring import read_network, read_roads_file, road_lines, write_network

WATER_M  = 1.5    # below this the DEM is water (as for the city points in cities.csv)
NEAR_M   = (50, 100)   # metres from an existing customer, for --placement near / mixed
RAW_COLS = ["CUST_NO.", "XCOORD.", "YCOORD.", "DEMAND", "READY_TIME", "DUE_DATE", "SERVICE_TIME"]


def base_network(benchmark, paths):
    """Sites and tree edges of a benchmark: its saved tree if it has one, else Prim's MST."""
    df    = load_solomon(raw_instance_path(benchmark, paths))
    edges = read_tree(benchmark, paths)
    if edges is None:
        edges = [(u, v) for u, v, _ in prim_mst(df[["x", "y"]].values.astype(float))]
    return df, edges


def city_dems(cities, paths, margin_deg=0.1):
    """Each city's DEM cropped to its surroundings, read once: (city row, band, transform, nodata)."""
    dems = []
    for city in cities.itertuples(index=False):
        with rasterio.open(dem_path_for(paths.dem_dir, city.city)) as src:
            window = from_bounds(city.longitude - 2 * margin_deg, city.latitude - margin_deg,
                                 city.longitude + 2 * margin_deg, city.latitude + margin_deg, src.transform)
            window = window.round_offsets().round_lengths()
            dems.append((city, src.read(1, window=window), src.window_transform(window), src.nodata))
    return dems


def on_land(points_xy, depot_xy, dems, unit):
    """True if every grid point (x, y) is above WATER_M in every city (same pixel rule as extract_elevations)."""
    xy = np.asarray(points_xy, dtype=float) * unit
    dx, dy = depot_xy[0] * unit, depot_xy[1] * unit
    for city, band, transform, nodata in dems:
        lat, lon = xy_to_latlon(xy[:, 0], xy[:, 1], city.latitude, city.longitude, dx, dy)
        rows, cols = rowcol(transform, np.atleast_1d(lon), np.atleast_1d(lat))
        rows, cols = np.asarray(rows), np.asarray(cols)
        if ((rows < 0) | (rows >= band.shape[0]) | (cols < 0) | (cols >= band.shape[1])).any():
            return False
        z = band[rows, cols].astype(float)
        if (nodata is not None and (z == nodata).any()) or (z < WATER_M).any():
            return False
    return True


def draw_point(coords, lo, hi, placement, unit, rng, near_m=NEAR_M):
    """One candidate grid point by the placement rule (see the module docstring)."""
    if placement == "mixed":
        placement = "random" if rng.random() < 0.5 else "near"
    if placement == "random":
        return np.array([rng.integers(lo[0], hi[0] + 1), rng.integers(lo[1], hi[1] + 1)], dtype=float)
    anchor = coords[rng.integers(1, len(coords))]            # any customer, original or added; not the depot
    r      = rng.uniform(*near_m) / unit
    angle  = rng.uniform(0, 2 * np.pi)
    p      = np.round(anchor + r * np.array([np.cos(angle), np.sin(angle)]))
    return np.clip(p, 0, 100)                                  # stay on Solomon's 100 x 100 grid


def grow_layout(base, base_edges, add, dems, scale, rng, placement="random", max_draws=100_000):
    """Add `add` stores; returns their (x, y), the new edges and the number of draws rejected."""
    unit     = metres_per_unit(scale)
    coords   = base[["x", "y"]].to_numpy(dtype=float)
    depot    = coords[0]
    lo, hi   = coords[1:].min(axis=0).astype(int), coords[1:].max(axis=0).astype(int)
    new_xy, new_edges, rejected = [], [], 0
    while len(new_xy) < add:
        if rejected > max_draws:
            raise RuntimeError(f"gave up after {rejected} draws on water")
        p = draw_point(coords, lo, hi, placement, unit, rng)
        nearest = int(np.argmin(np.hypot(*(coords - p).T)))      # lowest index on ties
        road = [np.array(s) / unit for s in sample_edge(coords[nearest] * unit, p * unit, SUBSTEP_INTERVAL)]
        if not on_land(road, depot, dems, unit):                  # road includes the store itself
            rejected += 1
            continue
        new_edges.append((nearest, len(coords)))
        coords = np.vstack([coords, p])
        new_xy.append(p)
    return np.array(new_xy, dtype=int), new_edges, rejected


def new_customers(benchmark_df, xy, rng, donors):
    """Demand and time window for each new store, from random donors (the original Solomon customers)."""
    depot  = benchmark_df.iloc[0]
    horizon = int(depot.due_time)
    rows = []
    for x, y in xy:
        donor = donors.iloc[rng.integers(len(donors))]
        t   = math.hypot(x - depot.x, y - depot.y)
        lo  = math.ceil(t)                                   # earliest arrival
        service = int(donor.service_time)
        hi  = math.floor(horizon - t - service)              # latest service start that still gets home
        if donor.ready_time == 0:                            # whole-horizon window
            ready, due = 0, hi
        else:
            width = min(int(donor.due_time - donor.ready_time), hi - lo)
            ready = int(rng.integers(lo, hi - width + 1))
            due   = ready + width
        assert ready + service <= due, (x, y, ready, due)
        rows.append(dict(x=x, y=y, demand=int(donor.demand),
                         ready_time=ready, due_time=due, service_time=service))
    return pd.DataFrame(rows)


def grid_text(v):
    """A grid coordinate as text: whole numbers as in Solomon ("12"), else up to 4 decimals."""
    v = float(v)
    return str(int(v)) if v == round(v) else f"{v:.4f}".rstrip("0").rstrip(".")


def write_raw(df, path):
    out = df[["id", "x", "y", "demand", "ready_time", "due_time", "service_time"]].copy()
    out["x"], out["y"] = out["x"].map(grid_text), out["y"].map(grid_text)
    out.columns = RAW_COLS
    out.to_csv(path, index=False)
    print(f"  Written: {path}")


def write_tree(edges, path, roads=None):
    with open(path, "w") as f:
        f.write("# MST edges: u v (0-based sites, depot = 0)\n")
        f.writelines(f"{u} {v}\n" for u, v in edges)
        if roads:
            f.write("# R u0 v0 : s1 s2 ...   stores along the original road u0-v0, in order from u0\n")
            f.writelines(road_lines(roads))
    print(f"  Written: {path}")


def solomon_names(paths):
    return {p.stem for p in paths.instances_dir.glob("*.csv")}


def extend(base, benchmarks, add, seed, paths, scale=5, city_names=None, placement="random"):
    cities = load_cities(paths.cities_file, city_names)
    base_df, base_edges = base_network(base, paths)
    # A later round seeded like the first would replay its draws and land on the same points, so it
    # is seeded with the base size too. The first round (Solomon base) keeps the plain seed.
    rng    = np.random.default_rng(seed if base in solomon_names(paths) else [seed, len(base_df) - 1])
    for b in benchmarks:                                    # they must share the base's layout
        other = load_solomon(raw_instance_path(b, paths))
        if not np.array_equal(other[["x", "y"]].values, base_df[["x", "y"]].values):
            raise SystemExit(f"{b} does not share {base}'s layout")

    xy, new_edges, rejected = grow_layout(base_df, base_edges, add, city_dems(cities, paths), scale, rng,
                                          placement)
    edges = base_edges + new_edges
    total = len(base_df) - 1 + add
    print(f"{base}: added {add} stores, placement {placement} "
          f"({rejected} draws rejected for water) -> {total} customers")

    os.makedirs(paths.extended_dir, exist_ok=True)
    os.makedirs(paths.mst_dir, exist_ok=True)
    for b in benchmarks:
        df  = load_solomon(raw_instance_path(b, paths))
        # donors are always the original Solomon customers, so repeated rounds don't drift
        solomon = load_solomon(paths.instances_dir / f"{b.split('_')[0]}.csv")
        new = new_customers(df, xy, rng, solomon.iloc[1:])
        new.insert(0, "id", range(len(df) + 1, len(df) + 1 + len(new)))
        name = f"{b.split('_')[0]}_{total}"
        write_raw(pd.concat([df, new], ignore_index=True), paths.extended_dir / f"{name}.csv")
        write_tree(edges, paths.mst_dir / f"{name}_mst.txt")


# ============================================================
# DENSIFY: stores on existing roads, and repeat customers (the 600 round)
# ============================================================

def road_checkpoints(coords, edges, dems, unit):
    """
    The interior ~100 m elevation checkpoints of the tree's roads (sample_edge, as the pipeline draws
    them), in grid units, on land in every city: (edge index, fraction along u -> v, x, y).
    """
    depot = coords[0]
    checkpoints = []
    for k, (u, v) in enumerate(edges):
        A, B = coords[u] * unit, coords[v] * unit
        if np.hypot(*(B - A)) == 0:
            continue
        samples = sample_edge(A, B, SUBSTEP_INTERVAL)
        steps = len(samples) - 1
        for i in range(1, steps):
            checkpoints.append((k, i / steps, samples[i][0] / unit, samples[i][1] / unit))
    return [q for q in checkpoints if on_land([(q[2], q[3])], depot, dems, unit)]


def split_edges(edges, stops, first_id):
    """
    Replace each edge that has new stops on it by a chain u - s1 - s2 - ... - v, in order along it.
    stops: (edge index, fraction) per new store, numbered first_id, first_id + 1, ... in that order.
    """
    on_edge = {}
    for j, (k, t) in enumerate(stops):
        on_edge.setdefault(k, []).append((t, first_id + j))
    out = []
    for k, (u, v) in enumerate(edges):
        chain = [u] + [s for _, s in sorted(on_edge.get(k, []))] + [v]
        out += list(zip(chain[:-1], chain[1:]))
    return out


def inherit_ring(base, name, tree, n_base, n, paths, roads=None):
    """The base layout's ring (same junctions, ring and spur roads) around the new tree; never rebuilt."""
    junctions, edges = read_network(ring_network_path(base, paths))
    shift = n - n_base
    ids = sorted(junctions)
    assert ids == list(range(n_base, n_base + len(ids))), f"{base}: junction ids must follow the sites"
    move = lambda s: s + shift if s >= n_base else s
    arterial = [(move(u), move(v)) for u, v, c in edges if c == "arterial"]
    os.makedirs(paths.network_dir, exist_ok=True)
    write_network(tree, [junctions[i] for i in ids], arterial, [], n, ring_network_path(name, paths),
                  kept_from=base, roads=roads)


def densify(base, benchmarks, on_road, repeat, seed, paths, scale=5, city_names=None):
    """
    Add `on_road` stores at checkpoints on the base tree's roads (each splits its road; no new road is
    built) and `repeat` customers at existing stores (a zero-length road to the store). A layout with
    fewer checkpoints than `on_road` uses them all and makes up the rest with repeat customers, so the
    road network never grows. The ring of each benchmark is kept.
    """
    cities = load_cities(paths.cities_file, city_names)
    base_df, base_edges = base_network(base, paths)
    rng    = np.random.default_rng([seed, len(base_df) - 1])
    for b in benchmarks:
        other = load_solomon(raw_instance_path(b, paths))
        if not np.array_equal(other[["x", "y"]].values, base_df[["x", "y"]].values):
            raise SystemExit(f"{b} does not share {base}'s layout")

    unit   = metres_per_unit(scale)
    coords = base_df[["x", "y"]].to_numpy(dtype=float)
    n_base = len(coords)
    checkpoints = road_checkpoints(coords, base_edges, city_dems(cities, paths), unit)
    if len(checkpoints) >= on_road:
        chosen = [checkpoints[i] for i in rng.choice(len(checkpoints), on_road, replace=False)]
    else:                                                      # too few: all of them, then repeats
        chosen = [checkpoints[i] for i in rng.permutation(len(checkpoints))]
        repeat += on_road - len(chosen)
        on_road = len(chosen)
    stores = rng.choice(np.arange(1, n_base), repeat, replace=False)

    tree  = split_edges(base_edges, [(k, t) for k, t, _, _ in chosen], n_base)
    tree += [(int(s), n_base + on_road + j) for j, s in enumerate(stores)]
    xy    = np.array([(x, y) for _, _, x, y in chosen] + [tuple(coords[s]) for s in stores])
    total = n_base - 1 + on_road + repeat
    assert len(tree) == total
    print(f"{base}: {on_road} stores at road checkpoints (of {len(checkpoints)}), "
          f"{repeat} repeat customers -> {total} customers")

    os.makedirs(paths.extended_dir, exist_ok=True)
    os.makedirs(paths.mst_dir, exist_ok=True)
    for b in benchmarks:
        df  = load_solomon(raw_instance_path(b, paths))
        solomon = load_solomon(paths.instances_dir / f"{b.split('_')[0]}.csv")
        new = new_customers(df, xy, rng, solomon.iloc[1:])
        new.insert(0, "id", range(len(df) + 1, len(df) + 1 + len(new)))
        name = f"{b.split('_')[0]}_{total}"
        write_raw(pd.concat([df, new], ignore_index=True), paths.extended_dir / f"{name}.csv")
        write_tree(tree, paths.mst_dir / f"{name}_mst.txt")
        if ring_network_path(b, paths).exists():
            inherit_ring(b, name, tree, n_base, total + 1, paths)


# ============================================================
# ROADS: which tree edges are pieces of one original road
# ============================================================

def tree_path(edges, a, b):
    """The nodes on the tree path a -> b, ends included."""
    adjacent = {}
    for u, v in edges:
        adjacent.setdefault(u, []).append(v)
        adjacent.setdefault(v, []).append(u)
    parent, queue = {a: None}, [a]
    for x in queue:
        for y in adjacent.get(x, []):
            if y not in parent:
                parent[y] = x
                queue.append(y)
    path = [b]
    while path[-1] != a:
        path.append(parent[path[-1]])
    return path[::-1]


def replace_roads(path, roads):
    """Rewrite a tree or network file's road lines (everything else is kept as it is)."""
    with open(path) as f:
        lines = [l for l in f if not l.startswith(("R ", "# R "))]
    with open(path, "w") as f:
        f.writelines(lines)
        if roads:
            f.write("# R u0 v0 : s1 s2 ...   stores along the original road u0-v0, in order from u0\n")
            f.writelines(road_lines(roads))
    print(f"  Written: {path}")


def add_roads(name, base, paths):
    """
    Road lines for a layout grown by --on-road from `base` (e.g. r101_800 from r101_400): every road of
    the base tree that the layout has split is the tree path between its two ends, through the stores
    placed on it. Adds them to the layout's tree file and kept ring; sites and edges are unchanged.
    """
    base_edges = read_tree(base, paths)
    edges      = read_tree(name, paths)
    n_base     = len(base_edges) + 1
    coords     = load_solomon(raw_instance_path(name, paths))[["x", "y"]].to_numpy(dtype=float)
    present    = {frozenset(e) for e in edges}
    roads = {}
    for u0, v0 in base_edges:
        if frozenset((u0, v0)) in present:
            continue
        stores = tree_path(edges, u0, v0)[1:-1]
        A, B   = coords[u0], coords[v0]
        d      = (B - A) / np.hypot(*(B - A))
        for s in stores:
            assert s >= n_base, f"{name}: road {u0}-{v0} passes the base site {s}"
            assert abs(np.cross(d, coords[s] - A)) < 1e-3, f"{name}: store {s} is off road {u0}-{v0}"
        roads[(u0, v0)] = stores
    replace_roads(paths.mst_dir / f"{name}_mst.txt", roads)
    if ring_network_path(name, paths).exists():
        replace_roads(ring_network_path(name, paths), roads)
    print(f"{name}: {len(roads)} roads split by {sum(map(len, roads.values()))} stores")
    return roads


# ============================================================
# INTERPOLATE: stores anywhere on a road, and repeat customers (the 600i round)
# ============================================================

def road_list(coords, edges, roads):
    """
    The layout's roads as (u0, v0, [(metres along, store), ...]): each split road once with its stores,
    every other tree edge of non-zero length as a road with none (zero-length edges join repeat customers).
    """
    pieces = set()
    out = []
    for (u0, v0), stores in roads.items():
        chain = [u0] + list(stores) + [v0]
        pieces |= {frozenset(p) for p in zip(chain[:-1], chain[1:])}
        A, d = coords[u0], coords[v0] - coords[u0]
        out.append((u0, v0, [(float(np.dot(coords[s] - A, d) / np.hypot(*d)), s) for s in stores]))
    for u, v in edges:
        if frozenset((u, v)) not in pieces and np.hypot(*(coords[v] - coords[u])) > 0:
            out.append((u, v, []))
    return out


def interpolate(base, benchmarks, on_road, repeat, seed, paths, scale=5, city_names=None,
                min_gap_m=5.0, suffix="i"):
    """
    Add `on_road` stores at random points on the base layout's roads (uniform along their total length),
    each at least min_gap_m from any other node on the same road and between two ~100 m samples that are
    on land in every city, and `repeat` customers at existing stores. A store splits its road but the
    road keeps its identity (an R line), so the solver keeps its speed; the pipeline interpolates the
    store's elevation along the road. The ring of each benchmark is kept. Writes <root>_<total><suffix>.
    """
    cities = load_cities(paths.cities_file, city_names)
    base_df, base_edges = base_network(base, paths)
    rng    = np.random.default_rng([seed, len(base_df) - 1, 1])     # its own stream, apart from densify's
    for b in benchmarks:
        other = load_solomon(raw_instance_path(b, paths))
        if not np.array_equal(other[["x", "y"]].values, base_df[["x", "y"]].values):
            raise SystemExit(f"{b} does not share {base}'s layout")

    unit   = metres_per_unit(scale)
    coords = base_df[["x", "y"]].to_numpy(dtype=float)
    n_base = len(coords)
    depot  = coords[0]
    dems   = city_dems(cities, paths)
    roads  = road_list(coords, base_edges, read_roads(base, paths))
    length = np.array([np.hypot(*(coords[v] - coords[u])) * unit for u, v, _ in roads])
    land   = {}                                                     # road -> land flag per ~100 m sample

    def dry(k, d):
        if k not in land:
            u, v, _ = roads[k]
            samples = sample_edge(coords[u] * unit, coords[v] * unit, SUBSTEP_INTERVAL)
            land[k] = [on_land([(x / unit, y / unit)], depot, dems, unit) for x, y in samples]
        steps = len(land[k]) - 1
        i = min(int(d / length[k] * steps), steps - 1)
        return land[k][i] and land[k][i + 1]

    added, rejected = [], {"gap": 0, "water": 0}
    taken = {k: [0.0, length[k]] + [d * unit for d, _ in r[2]] for k, r in enumerate(roads)}
    while len(added) < on_road:
        k = int(rng.choice(len(roads), p=length / length.sum()))
        d = float(rng.random()) * length[k]
        if min(abs(d - x) for x in taken[k]) < min_gap_m:
            rejected["gap"] += 1
            continue
        if not dry(k, d):
            rejected["water"] += 1
            continue
        taken[k].append(d)
        added.append((k, d))
    stores = rng.choice(np.arange(1, n_base), repeat, replace=False)

    # new stores n_base, n_base + 1, ... in the order drawn; the roads they split, with all their stores
    split = {k: [(d, s) for d, s in roads[k][2]] for k in range(len(roads))}
    for j, (k, d) in enumerate(added):
        split[k].append((d / unit, n_base + j))
    new_roads, chains = {}, {}
    for k, (u, v, _) in enumerate(roads):
        if split[k]:
            new_roads[(u, v)] = [s for _, s in sorted(split[k])]
            chain = [u] + new_roads[(u, v)] + [v]
            chains[k] = list(zip(chain[:-1], chain[1:]))
    piece_of = {}
    for k, (u, v, old) in enumerate(roads):
        chain = [u] + [s for _, s in sorted(old)] + [v]
        for p in zip(chain[:-1], chain[1:]):
            piece_of[frozenset(p)] = k
    tree, done = [], set()
    for e in base_edges:
        k = piece_of.get(frozenset(e))
        if k is None or k not in chains:
            tree.append(tuple(e))
        elif k not in done:
            tree += chains[k]
            done.add(k)
    tree += [(int(s), n_base + on_road + j) for j, s in enumerate(stores)]

    xy = []
    for k, d in added:
        u, v, _ = roads[k]
        xy.append(tuple(coords[u] + (coords[v] - coords[u]) * (d / length[k])))
    xy    = np.array(xy + [tuple(coords[s]) for s in stores])
    total = n_base - 1 + on_road + repeat
    assert len(tree) == total
    print(f"{base}: {on_road} stores on {len(roads)} roads ({rejected['gap']} draws too close, "
          f"{rejected['water']} on water), {repeat} repeat customers -> {total} customers")

    os.makedirs(paths.extended_dir, exist_ok=True)
    os.makedirs(paths.mst_dir, exist_ok=True)
    for b in benchmarks:
        df  = load_solomon(raw_instance_path(b, paths))
        solomon = load_solomon(paths.instances_dir / f"{b.split('_')[0]}.csv")
        new = new_customers(df, xy, rng, solomon.iloc[1:])
        new.insert(0, "id", range(len(df) + 1, len(df) + 1 + len(new)))
        name = f"{b.split('_')[0]}_{total}{suffix}"
        write_raw(pd.concat([df, new], ignore_index=True), paths.extended_dir / f"{name}.csv")
        write_tree(tree, paths.mst_dir / f"{name}_mst.txt", new_roads)
        if ring_network_path(b, paths).exists():
            inherit_ring(b, name, tree, n_base, total + 1, paths, new_roads)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="ev-vrptw-extend", description=__doc__.split("\n\n")[0])
    p.add_argument("--base", help="benchmark whose layout and network to extend")
    p.add_argument("--benchmarks", nargs="+", required=True,
                   help="benchmarks sharing that layout; each gets its own demands and windows")
    p.add_argument("--add", type=int, default=100, help="stores to add (default 100)")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--placement", choices=["random", "near", "mixed"], default="random",
                   help="random (R), near an existing customer (C), or a coin flip per store (RC)")
    p.add_argument("--cities", nargs="+", help="cities that must be dry (default: all)")
    p.add_argument("--on-road", type=int, default=0,
                   help="instead of --add: stores at points on the base tree's roads (with --repeat)")
    p.add_argument("--repeat", type=int, default=0,
                   help="instead of --add: repeat customers at existing stores (with --on-road)")
    p.add_argument("--interpolate", action="store_true",
                   help="with --on-road/--repeat: stores anywhere on a road (5 m apart), written as <name>i")
    p.add_argument("--add-roads", metavar="SIZE", type=int,
                   help="add road lines to the --benchmarks layouts, grown by --on-road from their SIZE-store "
                        "layout (e.g. --add-roads 400 --benchmarks r101_600 r101_800)")
    args = p.parse_args(argv)
    if args.add_roads:
        for b in args.benchmarks:
            add_roads(b, f"{b.split('_')[0]}_{args.add_roads}", Paths.default())
        return
    if not args.base:
        p.error("--base is required")
    if args.interpolate:
        interpolate(args.base, args.benchmarks, args.on_road, args.repeat, args.seed, Paths.default(),
                    city_names=args.cities)
        return
    if args.on_road or args.repeat:
        densify(args.base, args.benchmarks, args.on_road, args.repeat, args.seed, Paths.default(),
                city_names=args.cities)
        return
    extend(args.base, args.benchmarks, args.add, args.seed, Paths.default(), city_names=args.cities,
           placement=args.placement)


if __name__ == "__main__":
    main()
