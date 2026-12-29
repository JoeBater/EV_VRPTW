"""Road lines, and the interpolated layouts (extend.py --interpolate: 600i, 800i, 1000i)."""
import numpy as np
import pandas as pd
import pytest

from ev_vrptw_dataprep.config import Paths, metres_per_unit
from ev_vrptw_dataprep.pipeline import load_solomon, read_roads, read_tree, ring_network_path
from ev_vrptw_dataprep.ring import read_network, read_roads_file, ring_kept

PATHS = Paths.default()
UNIT = metres_per_unit(5)
NAMES = sorted(p.stem for p in PATHS.extended_dir.glob("*.csv"))
INTERP = [n for n in NAMES if n.endswith("i")]
DENSE = [n for n in NAMES if not n.endswith("i") and int(n.split("_")[1]) >= 600]
GAP_M, ON_ROAD, NEW = 5.0, 100, 200


def _previous(name):
    root, size = name.split("_")
    size = int(size.rstrip("i"))
    return f"{root}_400" if size == 600 else f"{root}_{size - NEW}i"


def _coords(name):
    return load_solomon(PATHS.extended_dir / f"{name}.csv")[["x", "y"]].to_numpy(dtype=float)


def _path(edges, a, b):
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


def _check_roads(name, base_edges, edges, roads, coords):
    """Each road line is a base road the layout split: the tree path between its ends, in order along it."""
    present = {frozenset(e) for e in edges}
    split = {frozenset(e) for e in base_edges} - present
    assert {frozenset(k) for k in roads} == split, f"{name}: road lines and split roads differ"
    for (u0, v0), stores in roads.items():
        assert _path(edges, u0, v0) == [u0] + stores + [v0]
        A, B = coords[u0], coords[v0]
        d = (B - A) / np.hypot(*(B - A))
        along = [float(np.dot(coords[s] - A, d)) for s in stores]
        assert all(abs(np.cross(d, coords[s] - A)) < 1e-3 for s in stores)
        assert along == sorted(along) and 0 < along[0] and along[-1] < np.hypot(*(B - A))


# ---- the first expansion set: road lines added afterwards (extend.py --add-roads 400)

@pytest.mark.skipif(not DENSE, reason="no 600-1000 instances generated")
@pytest.mark.parametrize("name", DENSE)
def test_dense_road_lines(name):
    base = f"{name.split('_')[0]}_400"
    roads = read_roads(name, PATHS)
    _check_roads(name, read_tree(base, PATHS), read_tree(name, PATHS), roads, _coords(name))
    if ring_network_path(name, PATHS).exists():
        assert read_roads_file(ring_network_path(name, PATHS)) == roads


# ---- the interpolated set

@pytest.mark.skipif(not INTERP, reason="no interpolated instances generated")
@pytest.mark.parametrize("name", INTERP)
def test_interp_keeps_previous_sites(name):
    ext = load_solomon(PATHS.extended_dir / f"{name}.csv")
    prev = load_solomon(PATHS.extended_dir / f"{_previous(name)}.csv")
    assert len(ext) == len(prev) + NEW
    assert np.array_equal(ext.iloc[:len(prev)].to_numpy(dtype=float), prev.to_numpy(dtype=float))
    assert list(ext.id) == list(range(1, len(ext) + 1))


@pytest.mark.skipif(not INTERP, reason="no interpolated instances generated")
@pytest.mark.parametrize("name", INTERP)
def test_interp_stores_on_roads(name):
    """Every road of the 400 is kept or split; the new stores lie on roads, 5 m from any other node on it."""
    root = name.split("_")[0]
    coords, nb = _coords(name), len(_coords(_previous(name)))
    edges, roads = read_tree(name, PATHS), read_roads(name, PATHS)
    assert len(edges) == len(coords) - 1
    _check_roads(name, read_tree(f"{root}_400", PATHS), edges, roads, coords)
    on_road = {s for stores in roads.values() for s in stores}
    assert set(range(nb, nb + ON_ROAD)) <= on_road
    for (u0, v0), stores in roads.items():
        A, B = coords[u0], coords[v0]
        at = [0.0] + [float(np.hypot(*(coords[s] - A))) for s in stores] + [float(np.hypot(*(B - A)))]
        assert min(np.diff(at)) * UNIT >= GAP_M - 0.01


@pytest.mark.skipif(not INTERP, reason="no interpolated instances generated")
@pytest.mark.parametrize("name", INTERP)
def test_interp_repeat_customers(name):
    coords, nb = _coords(name), len(_coords(_previous(name)))
    repeats = read_tree(name, PATHS)[-(NEW - ON_ROAD):]
    assert [v for _, v in repeats] == list(range(nb + ON_ROAD, nb + NEW))
    assert len({u for u, _ in repeats}) == NEW - ON_ROAD and all(1 <= u < nb for u, _ in repeats)
    assert all(np.array_equal(coords[u], coords[v]) for u, v in repeats)


@pytest.mark.skipif(not INTERP, reason="no interpolated instances generated")
@pytest.mark.parametrize("name", INTERP)
def test_interp_keeps_ring(name):
    path = ring_network_path(name, PATHS)
    if not path.exists():
        pytest.skip("no ring")
    base = ring_network_path(_previous(name), PATHS)
    junctions, edges = read_network(path)
    base_junctions, base_edges = read_network(base)
    shift = NEW
    assert [junctions[i + shift] for i in sorted(base_junctions)] == [base_junctions[i] for i in sorted(base_junctions)]
    arterial = sorted((u, v) for u, v, c in edges if c == "arterial")
    n_prev = len(_coords(_previous(name)))
    move = lambda s: s + shift if s >= n_prev else s
    assert arterial == sorted((move(u), move(v)) for u, v, c in base_edges if c == "arterial")
    assert {frozenset((u, v)) for u, v, c in edges if c == "town"} == {frozenset(e) for e in read_tree(name, PATHS)}
    assert ring_kept(path) and read_roads_file(path) == read_roads(name, PATHS)


# ---- profiles: the pieces of a split road add up to the road, stores sit on its profile

def _profile(city, name):
    f = PATHS.edge_profiles_dir / f"{city}_5_{name}.csv"
    return pd.read_csv(f) if f.exists() else None


def _road(prof, u, v):
    """(lengths, dz) of edge u -> v from a profile table, either direction."""
    rows = prof[(prof.start == u) & (prof.end == v)]
    if len(rows):
        return rows.length.to_numpy(), rows.dz.to_numpy()
    rows = prof[(prof.start == v) & (prof.end == u)]
    return rows.length.to_numpy()[::-1], -rows.dz.to_numpy()[::-1]


PROFILED = [(c, n) for n in INTERP + DENSE for c in ("Bath", "Cambridge")] + \
           [(c, n) for n in ("r101_1000i", "c107_1000i", "rc201_800i", "rc101_1000") for c in
            ("Aberystwyth", "Glasgow", "Inverness", "London", "Plymouth")]


@pytest.mark.parametrize("city,name", PROFILED)
def test_split_roads_keep_their_profile(city, name):
    prof, base = _profile(city, name), _profile(city, f"{name.split('_')[0]}_400")
    if prof is None or base is None:
        pytest.skip("no profiles")
    sites = pd.read_csv(PATHS.city_instances_dir(city) / f"{city}_5_{name}.csv")
    for (u0, v0), stores in read_roads(name, PATHS).items():
        length, dz = _road(base, u0, v0)
        chain = [u0] + stores + [v0]
        pieces = [_road(prof, a, b) for a, b in zip(chain[:-1], chain[1:])]
        assert sum(p[0].sum() for p in pieces) == pytest.approx(length.sum(), abs=0.05)
        assert sum(p[1].sum() for p in pieces) == pytest.approx(dz.sum(), abs=0.01)
        rise = sum(np.clip(p[1], 0, None).sum() for p in pieces)
        assert rise == pytest.approx(np.clip(dz, 0, None).sum(), abs=0.01)
        # each store's elevation is the road's profile at its distance along
        z0 = sites.elevation[u0]
        at = np.concatenate([[0.0], np.cumsum(length)])
        heights = np.concatenate([[z0], z0 + np.cumsum(dz)])
        done = 0.0
        for s, p in zip(stores, pieces):
            done += p[0].sum()
            assert sites.elevation[s] == pytest.approx(np.interp(done, at, heights), abs=0.02)
