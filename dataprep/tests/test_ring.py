"""The ring road (ring.py): one junction per occupied arc, outside its extreme site, in one loop."""
import math

import numpy as np
import pytest

from ev_vrptw_dataprep.config import Paths
from ev_vrptw_dataprep.pipeline import list_benchmarks, load_solomon, raw_instance_path, tree_edges
from ev_vrptw_dataprep.ring import ARCS, MARGIN, read_network, ring_road, write_network

PATHS = Paths.default()
BENCHMARKS = list_benchmarks(PATHS) if PATHS.instances_dir.exists() else []


def arc_of(offset):
    bearing = math.atan2(offset[1], offset[0]) % (2 * math.pi)
    return min(int(bearing / (2 * math.pi / ARCS)), ARCS - 1)


def connected(n_nodes, edges):
    adjacent = {i: set() for i in range(n_nodes)}
    for u, v in edges:
        adjacent[u].add(v)
        adjacent[v].add(u)
    seen, stack = {0}, [0]
    while stack:
        for v in adjacent[stack.pop()] - seen:
            seen.add(v)
            stack.append(v)
    return len(seen) == n_nodes


def test_square_layout():
    # depot in the middle, one site on each axis: four arcs, four junctions, a 4-cycle
    xy = np.array([[50, 50], [90, 50], [50, 90], [10, 50], [50, 10], [60, 52]], dtype=float)
    junctions, ring, spurs = ring_road(xy)
    assert len(junctions) == 4
    assert sorted(s for s, _ in spurs) == [1, 2, 3, 4]       # site 5 is not extreme in its arc
    assert junctions[0] == pytest.approx([90 + MARGIN, 50])
    assert ring == [(6, 7), (7, 8), (8, 9), (9, 6)]


def test_small_rings():
    assert ring_road(np.array([[0, 0], [10, 0]], dtype=float))[1] == []
    assert ring_road(np.array([[0, 0], [10, 0], [-10, 0]], dtype=float))[1] == [(3, 4)]


def test_round_trip(tmp_path):
    xy = np.array([[50, 50], [90, 50], [50, 90], [10, 50]], dtype=float)
    junctions, ring, spurs = ring_road(xy)
    path = tmp_path / "net.txt"
    write_network([(0, 1), (0, 2), (0, 3)], junctions, ring, spurs, len(xy), path)
    read_junctions, edges = read_network(path)
    assert sorted(read_junctions) == [4, 5, 6]
    assert [(u, v) for u, v, c in edges if c == "town"] == [(0, 1), (0, 2), (0, 3)]
    assert len([e for e in edges if e[2] == "arterial"]) == 6


@pytest.mark.skipif(not BENCHMARKS, reason="no benchmark instances")
@pytest.mark.parametrize("benchmark", BENCHMARKS)
def test_benchmark_ring(benchmark):
    xy = load_solomon(raw_instance_path(benchmark, PATHS))[["x", "y"]].values.astype(float)
    n = len(xy)
    junctions, ring, spurs = ring_road(xy)
    offsets = xy - xy[0]
    radius = np.hypot(offsets[:, 0], offsets[:, 1])

    # one junction per occupied arc, each beyond the farthest site of its arc
    occupied = {arc_of(offsets[s]) for s in range(1, n) if radius[s] > 0}
    assert len(junctions) == len(occupied)
    for (site, j), position in zip(spurs, junctions):
        arc = arc_of(offsets[site])
        assert radius[site] == max(radius[s] for s in range(1, n) if arc_of(offsets[s]) == arc)
        assert np.hypot(*(position - xy[0])) == pytest.approx(radius[site] + MARGIN)
        assert j >= n

    # the ring is one closed loop through every junction
    J = len(junctions)
    if J >= 3:
        assert len(ring) == J
        degree = {}
        for u, v in ring:
            degree[u] = degree.get(u, 0) + 1
            degree[v] = degree.get(v, 0) + 1
        assert set(degree) == set(range(n, n + J)) and set(degree.values()) == {2}

    # the tree is unchanged and the whole network is connected
    tree = tree_edges(benchmark, PATHS)
    assert len(tree) == n - 1
    assert connected(n + J, tree + ring + spurs)
