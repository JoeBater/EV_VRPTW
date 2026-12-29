import argparse
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from .config import Paths, SUBSTEP_INTERVAL, metres_per_unit
from .dem import dem_path_for, ensure_dem
from .elevation import diagnose_dem, extract_elevations
from .geometry import (all_pairs_short_paths, compute_horizontal_distances,
                       compute_slopes, prim_mst, sample_edge, xy_to_latlon)
from .ring import read_network, read_roads_file, ring_kept, ring_road, write_network
from .writers import (write_edge_profiles, write_edge_samples, write_scaled_instance,
                      write_short_paths)

# ============================================================
# INPUTS
# ============================================================

def load_solomon(instance_path):
    """Load a raw Solomon CSV and keep the standard columns only."""
    df = pd.read_csv(instance_path)
    df.columns = df.columns.str.strip().str.lower()

    df = df[['cust_no.', 'xcoord.', 'ycoord.', 'demand',
             'ready_time', 'due_date', 'service_time']].copy()
    df.columns = ['id', 'x', 'y', 'demand',
                  'ready_time', 'due_time', 'service_time']
    # Some source files store integers as floats (e.g. "1.0"). Coordinates may be fractional (stores
    # on a road, from extend.py --on-road); they stay int when all are whole, as in Solomon.
    df = df.astype(float)
    for c in df.columns:
        if c not in ("x", "y") or (df[c] == df[c].round()).all():
            df[c] = df[c].astype(int)
    return df


def load_cities(cities_file, names=None):
    cities = pd.read_csv(cities_file)
    if names:
        missing = set(names) - set(cities["city"])
        if missing:
            raise SystemExit(f"Unknown cities: {sorted(missing)}")
        cities = cities[cities["city"].isin(names)]
    return cities.reset_index(drop=True)


def list_benchmarks(paths):
    """Solomon benchmarks first, then extended layouts (raw/extended, from extend.py)."""
    return (sorted(p.stem for p in Path(paths.instances_dir).glob("*.csv"))
            + sorted(p.stem for p in Path(paths.extended_dir).glob("*.csv")))


def raw_instance_path(benchmark, paths):
    """raw/solomon/<benchmark>.csv, or raw/extended/<benchmark>.csv for an extended layout."""
    solomon = paths.instances_dir / f"{benchmark}.csv"
    return solomon if solomon.exists() else paths.extended_dir / f"{benchmark}.csv"


def read_tree(benchmark, paths):
    """
    The saved network of an extended layout, as (u, v) edges, or None for a Solomon
    benchmark, whose network is Prim's MST. An extended network is the base MST plus
    spurs, not the MST of all its sites, so it must never be rebuilt with Prim.
    """
    path = paths.mst_dir / f"{benchmark}_mst.txt"
    if not path.exists():
        return None
    with open(path) as f:
        return [tuple(map(int, line.split())) for line in f
                if line.strip() and not line.startswith(("#", "R "))]


def read_roads(benchmark, paths):
    """The original roads split by added stores, {(u0, v0): [s1, s2, ...]} (empty if none)."""
    return read_roads_file(paths.mst_dir / f"{benchmark}_mst.txt")


def network(df, coordinates, benchmark, paths):
    """Tree edges (u, v, length) over the given coordinates: the saved tree, else Prim."""
    edges = read_tree(benchmark, paths)
    if edges is None:
        return prim_mst(coordinates)
    assert len(edges) == len(df) - 1, f"{benchmark}: {len(edges)} edges for {len(df)} sites"
    return [(u, v, float(np.hypot(*(coordinates[u] - coordinates[v])))) for u, v in edges]

def tree_edges(benchmark, paths):
    """The benchmark's tree as (u, v) pairs: its saved tree, else Prim's MST on the grid."""
    edges = read_tree(benchmark, paths)
    if edges is not None:
        return edges
    df = load_solomon(raw_instance_path(benchmark, paths))
    return [(u, v) for u, v, _ in prim_mst(df[["x", "y"]].values.astype(float))]


def ring_network_path(benchmark, paths):
    return paths.network_dir / f"{benchmark}_ring.txt"


def generate_ring_network(benchmark, paths):
    """The tree plus a ring road (ring.py), in grid units: one file per benchmark, any city or scale."""
    df    = load_solomon(raw_instance_path(benchmark, paths))
    tree  = tree_edges(benchmark, paths)
    junctions, ring_edges, spur_edges = ring_road(df[["x", "y"]].values.astype(float))
    os.makedirs(paths.network_dir, exist_ok=True)
    output_path = ring_network_path(benchmark, paths)
    write_network(tree, junctions, ring_edges, spur_edges, len(df), output_path)
    return output_path

# ============================================================
# SHORT PATHS
# ============================================================

def generate_short_paths(benchmark, paths):
    """
    All-pairs MST paths for a benchmark.

    The MST depends only on the relative positions of the sites, so a uniform
    scale and a translation onto a city leave it unchanged: one file per
    benchmark serves every city and scale.
    """
    df          = load_solomon(raw_instance_path(benchmark, paths))
    coordinates = df[['x', 'y']].values.astype(float)
    mst         = prim_mst(coordinates)

    os.makedirs(paths.short_paths_dir, exist_ok=True)
    output_path = paths.short_paths_dir / f"{benchmark}_short_paths.txt"
    write_short_paths(all_pairs_short_paths(mst, len(df)), output_path)
    return output_path

# ============================================================
# INSTANCES
# ============================================================

def along_road(p, A, B):
    """Distance of point p along the road A -> B (its projection), in the same units."""
    d = np.asarray(B, dtype=float) - np.asarray(A, dtype=float)
    return float(np.dot(np.asarray(p, dtype=float) - A, d) / np.hypot(*d))


def road_profile(A, B):
    """The road's ~100 m samples, exactly as an unsplit edge A -> B is sampled, and their distances along it."""
    samples = sample_edge(A, B, SUBSTEP_INTERVAL)
    length  = float(np.hypot(*(np.asarray(B, dtype=float) - A)))
    steps   = len(samples) - 1
    return {"samples": samples, "along": [length * i / steps for i in range(steps + 1)], "length": length}


def road_pieces(roads, coordinates, tree):
    """
    For each tree edge (u, v) that is a piece of a split road: the road it belongs to, its sample points
    (its two ends, with the road's own samples in between) and their distances along the road. Both
    directions are keyed, and the samples run from u to v.
    """
    pieces = {}
    for (u0, v0), stores in roads.items():
        A, B  = coordinates[u0], coordinates[v0]
        road  = road_profile(A, B)
        chain = [u0] + list(stores) + [v0]
        at    = [0.0] + [along_road(coordinates[s], A, B) for s in stores] + [road["length"]]
        assert all(a < b for a, b in zip(at[:-1], at[1:])), f"road {u0}-{v0}: stores out of order"
        point = lambda d: tuple(A + (B - A) * (d / road["length"]))
        for a, b, da, db in zip(chain[:-1], chain[1:], at[:-1], at[1:]):
            assert frozenset((a, b)) in tree, f"road {u0}-{v0}: {a}-{b} is not a tree edge"
            inside = [(d, p) for d, p in zip(road["along"], road["samples"]) if da + 1e-6 < d < db - 1e-6]
            along  = [da] + [d for d, _ in inside] + [db]
            pts    = [point(da)] + [p for _, p in inside] + [point(db)]
            pieces[(a, b)] = {"road": (u0, v0), "samples": pts, "along": along}
            pieces[(b, a)] = {"road": (u0, v0), "samples": pts[::-1], "along": along[::-1]}
    return pieces


def generate_instance(
    city_name:     str,
    depot_lat:     float,
    depot_lon:     float,
    scale:         int,
    benchmark:     str,
    paths:         Paths,
    visualise:     bool = True,
    run_diagnosis: bool = False,
    network_kind:  str  = "mst",
):
    print(f"\n{'='*60}")
    print(f"  {city_name} | {benchmark} | scale={scale}")
    print(f"{'='*60}")

    # --- paths ---
    # a ring network keeps the site CSV and writes its own profiles, samples, junctions and plot
    ring              = network_kind == "ring"
    stem              = f"{city_name}_{scale}_{benchmark}"
    tag               = "_ring" if ring else ""
    instance_path     = raw_instance_path(benchmark, paths)
    scaled_csv        = paths.city_instances_dir(city_name) / f"{stem}.csv"
    junctions_csv     = paths.city_instances_dir(city_name) / f"{stem}_ring_junctions.csv"
    edge_samples_file = paths.edge_samples_dir / f"{stem}{tag}_edge_samples.json"
    edge_profile_file = paths.edge_profiles_dir / f"{stem}{tag}.csv"
    png_path          = paths.plots_dir / f"{stem}{'_ring' if ring else '_mst'}.png"
    dem_path          = dem_path_for(paths.dem_dir, city_name)

    for d in (paths.city_instances_dir(city_name), paths.edge_samples_dir, paths.edge_profiles_dir):
        os.makedirs(d, exist_ok=True)

    # --- 1. Load and normalise raw Solomon instance ---
    if not os.path.exists(instance_path):
        print(f"  SKIPPING: instance not found: {instance_path}")
        return

    df = load_solomon(instance_path)

    unit = metres_per_unit(scale)
    df["scaled_x"] = (df["x"] * unit).round().astype(int)   # whole metres, as the solver reads them
    df["scaled_y"] = (df["y"] * unit).round().astype(int)
    # positions, roads and elevations use the exact point (a store on a road sits on its checkpoint);
    # only the written scaled_x/scaled_y are rounded. Whole-number sites are unaffected.
    coordinates    = np.column_stack([df["x"] * unit, df["y"] * unit]).astype(float)
    n              = len(df)

    # Depot is always site 0
    depot_x = coordinates[0][0]
    depot_y = coordinates[0][1]
    print(f"  Loaded {n} sites | depot scaled: ({depot_x:.1f}, {depot_y:.1f})")

    # --- 2. MST ---
    mst = network(df, coordinates, benchmark, paths)
    print(f"  MST: {len(mst)} edges")

    # --- 2b. Ring road: junctions after the sites, arterial edges after the tree's ---
    junctions = None
    arterial  = []
    if ring:
        network_path = ring_network_path(benchmark, paths)
        if not network_path.exists():
            generate_ring_network(benchmark, paths)
        junction_xy, edges = read_network(network_path)
        tree = {frozenset((u, v)) for u, v, _ in mst}
        assert {frozenset((u, v)) for u, v, c in edges if c == "town"} == tree, \
            f"{benchmark}: the ring network's tree differs from the instance's"
        ids = sorted(junction_xy)
        assert ids == list(range(n, n + len(ids))), f"{benchmark}: junction ids must follow the sites"
        junctions = pd.DataFrame({
            "id": [i + 1 for i in ids],
            "x": [junction_xy[i][0] for i in ids], "y": [junction_xy[i][1] for i in ids],
            "demand": 0, "ready_time": 0, "due_time": int(df["due_time"].iloc[0]), "service_time": 0,
        })
        junctions["scaled_x"] = (junctions["x"] * unit).round().astype(int)
        junctions["scaled_y"] = (junctions["y"] * unit).round().astype(int)
        coordinates = np.vstack([coordinates, junctions[["scaled_x", "scaled_y"]].values]).astype(float)
        arterial = [(u, v, float(np.hypot(*(coordinates[u] - coordinates[v]))))
                    for u, v, c in edges if c == "arterial"]
        mst = mst + arterial
        print(f"  Ring: {len(ids)} junctions, {len(arterial)} arterial edges")

    # --- 3. Per-site lat/lon + substep sampling ---
    site_latlons = [
        xy_to_latlon(x, y, depot_lat, depot_lon, depot_x, depot_y)
        for x, y in coordinates
    ]
    df["lat"] = [ll[0] for ll in site_latlons[:n]]
    df["lon"] = [ll[1] for ll in site_latlons[:n]]
    if junctions is not None:
        junctions["lat"] = [ll[0] for ll in site_latlons[n:]]
        junctions["lon"] = [ll[1] for ll in site_latlons[n:]]

    # Roads split by added stores (R lines): each piece is cut from the whole road's ~100 m samples,
    # so the pieces add up to the original road's length and climb, and each store's elevation is
    # interpolated along the road rather than looked up in the DEM.
    roads  = read_roads(benchmark, paths)
    pieces = road_pieces(roads, coordinates, {frozenset((u, v)) for u, v, _ in mst})

    edge_samples = []
    for u, v, _ in mst:
        A, B    = coordinates[u], coordinates[v]
        piece   = pieces.get((u, v))
        samples = piece["samples"] if piece else sample_edge(A, B, SUBSTEP_INTERVAL)
        latlon_samples = [
            xy_to_latlon(x, y, depot_lat, depot_lon, depot_x, depot_y)
            for x, y in samples
        ]
        edge_samples.append({
            "start":          int(u),
            "end":            int(v),
            "samples":        [(float(x), float(y)) for x, y in samples],
            "latlon_samples": [(float(la), float(lo)) for la, lo in latlon_samples],
        })
        if piece:
            edge_samples[-1]["piece"] = piece
    print(f"  Substep sampling: {len(edge_samples)} edges")

    # --- 4. Elevation ---
    if not os.path.exists(dem_path):
        print(f"  WARNING: DEM not found at {dem_path} — elevations skipped")
        df["elevation"] = np.nan
        if junctions is not None:
            junctions["elevation"] = np.nan
    else:
        if run_diagnosis:
            diagnose_dem(city_name, depot_lat, depot_lon, edge_samples, dem_path)

        # Per-site elevation
        site_elevations = np.asarray(extract_elevations(dem_path, site_latlons), dtype=float)
        road_profiles = {}   # (u0, v0) -> (distances along the road, DEM elevations), read once
        for (u0, v0), stores in roads.items():
            road = road_profile(coordinates[u0], coordinates[v0])
            elevations = np.asarray(extract_elevations(dem_path, [
                xy_to_latlon(x, y, depot_lat, depot_lon, depot_x, depot_y) for x, y in road["samples"]]), dtype=float)
            road_profiles[(u0, v0)] = (road["along"], elevations)
            for s in stores:
                site_elevations[s] = np.interp(along_road(coordinates[s], coordinates[u0], coordinates[v0]),
                                               road["along"], elevations)
        df["elevation"] = site_elevations[:n]
        if junctions is not None:
            junctions["elevation"] = site_elevations[n:]
        print(f"  Site elevation range: "
              f"{np.nanmin(site_elevations):.1f}m – "
              f"{np.nanmax(site_elevations):.1f}m")

        # Per-substep elevation, distances, slopes
        for edge in edge_samples:
            if "piece" in edge:
                along, road_elevations = road_profiles[edge["piece"]["road"]]
                elevations = np.interp(edge.pop("piece")["along"], along, road_elevations).tolist()
            else:
                elevations     = extract_elevations(dem_path,
                                                    edge["latlon_samples"])
            edge["elevations"] = elevations
            edge["distances"]  = compute_horizontal_distances(edge["samples"])
            edge["slopes"]     = compute_slopes(elevations, edge["distances"])
        print(f"  Substep elevations extracted")

    # --- 5. Write outputs ---
    if ring:
        write_scaled_instance(junctions, junctions_csv)
    else:
        write_scaled_instance(df, scaled_csv)
    write_edge_samples(edge_samples, edge_samples_file)
    if "elevations" in edge_samples[0]:
        write_edge_profiles(edge_samples, edge_profile_file)

    # --- 6. Visualise ---
    if visualise:
        from .plots import visualise_instance
        os.makedirs(paths.plots_dir, exist_ok=True)
        visualise_instance(city_name, benchmark, scale,
                           coordinates, mst, edge_samples, png_path,
                           arterial=arterial, n_sites=n)

    print(f"  Done.")

# ============================================================
# RUN
# ============================================================

def parse_args(argv=None):
    p = argparse.ArgumentParser(
        prog="ev-vrptw-dataprep",
        description="Build city-mapped, terrain-aware instances from Solomon benchmarks.")
    p.add_argument("--cities", nargs="+",
                   help="cities to generate (default: all in cities.csv)")
    p.add_argument("--benchmarks", nargs="+",
                   help="benchmarks to generate (default: all in data/raw/solomon)")
    p.add_argument("--scales", nargs="+", type=int, default=[5],
                   help="grid size in km (default: 5)")
    p.add_argument("--plots", choices=["none", "first", "all"], default="first",
                   help="which instances to plot (default: first)")
    p.add_argument("--network", choices=["mst", "ring"], default="mst",
                   help="road network: the tree alone, or the tree plus a ring road (default: mst)")
    p.add_argument("--diagnose", action="store_true",
                   help="print DEM diagnostics for the first instance")
    p.add_argument("--data-dir", type=Path,
                   help="data root (default: <repo>/data or $EV_VRPTW_DATA)")
    return p.parse_args(argv)


def main(argv=None):
    # Windows consoles default to cp1252, which can't print the log's arrows/dashes
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    args  = parse_args(argv)
    paths = Paths.default()
    if args.data_dir:
        os.environ["EV_VRPTW_DATA"] = str(args.data_dir)
        paths = Paths.default()

    cities     = load_cities(paths.cities_file, args.cities)
    benchmarks = args.benchmarks or list_benchmarks(paths)

    # Step 1: ensure all DEMs present and covering the right area
    print("="*60)
    print("STEP 1: DEM acquisition")
    print("="*60)
    for _, city in cities.iterrows():
        ensure_dem(paths.dem_dir, city["city"], city["latitude"], city["longitude"])

    # Step 2: short paths, one per benchmark
    print("\n" + "="*60)
    print("STEP 2: Short paths")
    print("="*60)
    for benchmark in benchmarks:
        if args.network == "ring":
            if ring_kept(ring_network_path(benchmark, paths)):   # a 600 layout keeps its base's ring
                print(f"  {benchmark}: ring kept from its base, not regenerated")
            else:
                generate_ring_network(benchmark, paths)
        elif read_tree(benchmark, paths) is None:   # an extended layout has its tree file instead
            generate_short_paths(benchmark, paths)

    # Step 3: generate all instances
    # First instance gets diagnosis + visualisation as a sanity check
    print("\n" + "="*60)
    print("STEP 3: Instance generation")
    print("="*60)
    first = True
    for _, city in cities.iterrows():
        for scale in args.scales:
            for benchmark in benchmarks:
                generate_instance(
                    city_name     = city["city"],
                    depot_lat     = city["latitude"],
                    depot_lon     = city["longitude"],
                    scale         = scale,
                    benchmark     = benchmark,
                    paths         = paths,
                    visualise     = args.plots == "all" or (args.plots == "first" and first),
                    run_diagnosis = args.diagnose and first,
                    network_kind  = args.network,
                )
                first = False


if __name__ == "__main__":
    main()
