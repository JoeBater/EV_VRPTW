"""Extended layouts (extend.py) keep their base intact and stay a feasible tree."""
import math

import numpy as np
import pytest

from ev_vrptw_dataprep.config import Paths, SUBSTEP_INTERVAL, metres_per_unit
from ev_vrptw_dataprep.geometry import prim_mst, sample_edge
from ev_vrptw_dataprep.pipeline import load_solomon, read_tree, ring_network_path
from ev_vrptw_dataprep.ring import read_network, ring_kept

PATHS = Paths.default()
ALL_EXTENDED = sorted(p.stem for p in PATHS.extended_dir.glob("*.csv"))
EXTENDED = [n for n in ALL_EXTENDED if not n.endswith("i")]      # 600i...: test_interpolate.py
DENSE    = [n for n in EXTENDED if int(n.split("_")[1]) >= 600]   # stores on roads + repeat customers
SPURRED  = [n for n in EXTENDED if n not in DENSE]       # one new road per new store


@pytest.mark.skipif(not SPURRED, reason="no extended instances generated")
@pytest.mark.parametrize("name", SPURRED)
def test_extended_instance(name):
    base_name = name.split("_")[0]
    ext  = load_solomon(PATHS.extended_dir / f"{name}.csv")
    base = load_solomon(PATHS.instances_dir / f"{base_name}.csv")
    n_base = len(base)

    # the base sites are untouched and the new ones numbered after them
    assert ext.iloc[:n_base].equals(base)
    assert list(ext.id) == list(range(1, len(ext) + 1))

    # the network is the base MST plus one spur per new store, and a single tree
    edges = read_tree(name, PATHS)
    assert len(edges) == len(ext) - 1
    base_mst = {frozenset((u, v)) for u, v, _ in prim_mst(base[["x", "y"]].values.astype(float))}
    assert base_mst <= {frozenset(e) for e in edges}
    seen = set(range(n_base))
    for u, v in edges[n_base - 1:]:          # spurs, in the order the stores were added
        assert u in seen and v == len(seen)
        seen.add(v)


@pytest.mark.skipif(not ALL_EXTENDED, reason="no extended instances generated")
@pytest.mark.parametrize("name", ALL_EXTENDED)
def test_new_windows_feasible(name):
    """Every new store can be served inside its window and the vehicle can get home."""
    ext    = load_solomon(PATHS.extended_dir / f"{name}.csv")
    n_base = len(load_solomon(PATHS.instances_dir / f"{name.split('_')[0]}.csv"))
    depot  = ext.iloc[0]
    for s in ext.iloc[n_base:].itertuples():
        t = math.hypot(s.x - depot.x, s.y - depot.y)
        start = max(t, s.ready_time)
        assert s.ready_time + s.service_time <= s.due_time
        assert start + s.service_time <= s.due_time
        assert start + s.service_time + t <= depot.due_time


NESTED = [n for n in EXTENDED if (PATHS.extended_dir / f"{n.split('_')[0]}_{int(n.split('_')[1]) // 2}.csv").exists()
          and n.split("_")[1] != "200" and n not in DENSE]


@pytest.mark.skipif(not NESTED, reason="no nested extended instances generated")
@pytest.mark.parametrize("name", NESTED)
def test_extension_contains_previous_round(name):
    """e.g. r101_400 starts with all of r101_200, sites and roads."""
    root, size = name.split("_")
    previous = f"{root}_{int(size) // 2}"
    ext, prev = (load_solomon(PATHS.extended_dir / f"{n}.csv") for n in (name, previous))
    assert ext.iloc[:len(prev)].equals(prev)
    assert read_tree(name, PATHS)[:len(prev) - 1] == read_tree(previous, PATHS)


# ---- the 600 and 800 rounds: stores at the previous tree's checkpoints, repeat customers, the ring kept
# 100 + 100, except where a layout has too few checkpoints: then all of them, and more repeats.

NEW, ON_ROAD = 200, 100


def _dense(name):
    """(instance, previous round's instance, tree, previous tree, sites in the previous round)."""
    root, size = name.split("_")
    previous = f"{root}_{int(size) - NEW}"
    ext, prev = (load_solomon(PATHS.extended_dir / f"{n}.csv") for n in (name, previous))
    return ext, prev, read_tree(name, PATHS), read_tree(previous, PATHS), len(prev)


def _repeats(tree, nb):
    """Repeat customers: the trailing edges (existing site, new site), numbered after the road stores."""
    out = []
    for u, v in reversed(tree):
        if not (u < nb <= v):
            break
        out.append((u, v))
    return out[::-1]


@pytest.mark.skipif(not DENSE, reason="no 600 or 800 instances generated")
@pytest.mark.parametrize("name", DENSE)
def test_dense_keeps_previous_sites(name):
    ext, prev, _, _, nb = _dense(name)
    assert len(ext) == nb + NEW
    assert np.array_equal(ext.iloc[:nb].values, prev.values)
    assert list(ext.id) == list(range(1, len(ext) + 1))


@pytest.mark.skipif(not DENSE, reason="no 600 or 800 instances generated")
@pytest.mark.parametrize("name", DENSE)
def test_dense_stores_split_existing_roads(name):
    """Each previous road is kept, or replaced by a chain of on-road stores lying on it, in order."""
    ext, _, tree, prev_tree, nb = _dense(name)
    xy   = ext[["x", "y"]].to_numpy(dtype=float)
    n_road = NEW - len(_repeats(tree, nb))
    assert 0 <= n_road <= ON_ROAD
    road = range(nb, nb + n_road)
    assert len(tree) == len(ext) - 1
    adj = {i: set() for i in range(len(ext))}
    for u, v in tree:
        adj[u].add(v)
        adj[v].add(u)
    assert all(len(adj[s]) == 2 for s in road)             # on-road stores only sit inside a chain

    edges, used = {frozenset(e) for e in tree}, []
    unit = metres_per_unit(5)
    for u, v in prev_tree:
        if frozenset((u, v)) in edges:
            continue
        A, B = xy[u], xy[v]
        L = np.hypot(*(B - A))
        steps = len(sample_edge(A * unit, B * unit, SUBSTEP_INTERVAL)) - 1
        # the chain from u that ends at v (roads can overlap on a line, so a store on a shorter
        # road can also lie on this one: follow each chain rather than test positions)
        chain = next(c for c in (_chain(adj, u, s, road) for s in adj[u] if s in road) if c[-1] == v)[:-1]
        t_prev = 0.0
        for node in chain:
            t = np.dot(xy[node] - A, B - A) / L ** 2
            assert _on(xy[node], A, B) and t > t_prev
            assert abs(t * steps - round(t * steps)) < 1e-3             # at a checkpoint
            used.append(node)
            t_prev = t
    assert sorted(used) == list(road)
    if n_road < ON_ROAD:                              # short of checkpoints: every one is used
        checkpoints = sum(len(sample_edge(xy[u] * unit, xy[v] * unit, SUBSTEP_INTERVAL)) - 2
                          for u, v in prev_tree if np.hypot(*(xy[v] - xy[u])) > 0)
        assert n_road == checkpoints


def _chain(adj, u, first, road):
    """Nodes from `first` along on-road stores (degree 2) to the next original site, inclusive."""
    out, prev, node = [], u, first
    while node in road:
        out.append(node)
        prev, node = node, next(s for s in adj[node] if s != prev)
    return out + [node]


def _on(p, A, B, tol=1e-3):
    """p lies on segment AB (grid units; coordinates are written to 4 decimals)."""
    d = B - A
    t = np.dot(p - A, d) / np.dot(d, d)
    return 0 < t < 1 and np.hypot(*(A + t * d - p)) < tol


@pytest.mark.skipif(not DENSE, reason="no 600 or 800 instances generated")
@pytest.mark.parametrize("name", DENSE)
def test_dense_repeat_customers(name):
    ext, _, tree, _, nb = _dense(name)
    xy = ext[["x", "y"]].to_numpy(dtype=float)
    repeats = _repeats(tree, nb)
    stores = [u for u, _ in repeats]
    assert len(repeats) >= NEW - ON_ROAD
    assert [v for _, v in repeats] == list(range(len(ext) - len(repeats), len(ext)))
    assert len(set(stores)) == len(repeats) and all(1 <= s < nb for s in stores)
    assert all(np.array_equal(xy[u], xy[v]) for u, v in repeats)


@pytest.mark.skipif(not DENSE, reason="no 600 or 800 instances generated")
@pytest.mark.parametrize("name", DENSE)
def test_dense_keeps_ring(name):
    """The ring is the previous round's: same junctions and arterial roads (ids shifted), the new tree."""
    root, size = name.split("_")
    path, prev_path = ring_network_path(name, PATHS), ring_network_path(f"{root}_{int(size) - NEW}", PATHS)
    if not prev_path.exists():
        pytest.skip("no previous ring")
    assert ring_kept(path) and ring_kept(prev_path) == (int(size) > 600)
    nb = len(load_solomon(PATHS.extended_dir / f"{root}_{int(size) - NEW}.csv"))
    junctions, edges = read_network(path)
    prev_junctions, prev_edges = read_network(prev_path)
    shift = NEW
    assert junctions == {i + shift: xy for i, xy in prev_junctions.items()}
    move = lambda s: s + shift if s >= nb else s
    assert [(u, v) for u, v, c in edges if c == "arterial"] == \
           [(move(u), move(v)) for u, v, c in prev_edges if c == "arterial"]
    assert [(u, v) for u, v, c in edges if c == "town"] == read_tree(name, PATHS)
