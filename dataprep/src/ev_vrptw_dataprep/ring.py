"""
A ring road around a benchmark's sites, added to its tree network.

The tree (Prim's MST, or the base MST plus spurs for an extended layout) gives one path between
any two sites, often through the middle of town. The ring gives an outer way round:

- bearings from the depot are split into arcs (12 of 30 degrees, starting east, anticlockwise);
- in each arc that has sites, the site farthest from the depot is the arc's extreme site;
- a junction (a node with no demand, never visited as a stop) sits on the same bearing as the
  extreme site, `margin` grid units further out, joined to it by a spur;
- the junctions are joined in bearing order into a closed ring.

Ring and spur edges are 'arterial' roads; the tree's edges are 'town' roads. The solver gives
arterial roads their own speed. Ring edges are not checked for crossing tree edges: the ring is
treated as a bypass on its own level.

Junction ids follow the sites: n .. n+J-1 for n sites. The network is written as
processed/network/<benchmark>_ring.txt:

    J id x y          a junction, in Solomon grid units
    E u v class       an edge, class town or arterial; the tree's edges come first
"""
import math

import numpy as np

ARCS = 12
MARGIN = 5.0   # grid units beyond the extreme site (250 m at the 5 km scale)


def ring_road(coordinates, arcs=ARCS, margin=MARGIN):
    """
    Junction positions and the ring and spur edges for sites at `coordinates` (depot first).

    Returns (junctions, ring_edges, spur_edges): junctions is a (J, 2) array; ring edges join
    junction ids (n + i), spur edges are (extreme site, junction id).
    """
    coordinates = np.asarray(coordinates, dtype=float)
    n = len(coordinates)
    offsets = coordinates - coordinates[0]
    radius = np.hypot(offsets[:, 0], offsets[:, 1])
    bearing = np.mod(np.arctan2(offsets[:, 1], offsets[:, 0]), 2 * math.pi)
    arc = np.minimum((bearing / (2 * math.pi / arcs)).astype(int), arcs - 1)

    junctions, spur_edges = [], []
    for k in range(arcs):
        sites = [s for s in range(1, n) if arc[s] == k and radius[s] > 0]
        if not sites:
            continue
        extreme = max(sites, key=lambda s: (radius[s], -s))   # ties: lowest id
        out = offsets[extreme] / radius[extreme]
        junctions.append(coordinates[0] + out * (radius[extreme] + margin))
        spur_edges.append((extreme, n + len(junctions) - 1))

    J = len(junctions)
    if J >= 3:
        ring_edges = [(n + i, n + (i + 1) % J) for i in range(J)]
    elif J == 2:
        ring_edges = [(n, n + 1)]
    else:
        ring_edges = []
    return np.array(junctions).reshape(-1, 2), ring_edges, spur_edges


KEPT = "# ring kept from "   # header of a network whose ring was copied from a base layout


def road_lines(roads):
    """Text of the road lines: "R u0 v0 : s1 s2 ..." per original road u0-v0 split by added stores,
    the stores in order from u0. The solver gives every piece the whole road's speed."""
    return [f"R {u0} {v0} : {' '.join(map(str, stores))}\n" for (u0, v0), stores in roads.items()]


def read_roads_file(path):
    """{(u0, v0): [s1, s2, ...]} from the road lines of a tree or network file (empty if none)."""
    roads = {}
    if not path.exists():
        return roads
    with open(path) as f:
        for line in f:
            if line.startswith("R "):
                ends, stores = line[2:].split(":")
                u0, v0 = map(int, ends.split())
                roads[(u0, v0)] = [int(s) for s in stores.split()]
    return roads


def write_network(tree_edges, junctions, ring_edges, spur_edges, n, output_path, kept_from=None, roads=None):
    """The tree plus ring, in the J/E format the solver reads. kept_from: the base layout whose ring
    this is (extend.py --on-road); the pipeline then never regenerates it. roads: road lines, as in
    the tree file."""
    with open(output_path, "w") as f:
        f.write("# Road network: tree plus ring road (dataprep ring.py)\n")
        if kept_from:
            f.write(f"{KEPT}{kept_from}\n")
        f.write("# J id x y      junction, Solomon grid units; ids follow the sites\n")
        f.write("# E u v class   edge, class town or arterial\n")
        for i, (x, y) in enumerate(junctions):
            f.write(f"J {n + i} {x:.3f} {y:.3f}\n")
        for u, v in tree_edges:
            f.write(f"E {u} {v} town\n")
        for u, v in ring_edges + spur_edges:
            f.write(f"E {u} {v} arterial\n")
        if roads:
            f.write("# R u0 v0 : s1 s2 ...   stores along the original road u0-v0, in order from u0\n")
            f.writelines(road_lines(roads))
    print(f"  Written: {output_path}")


def read_network(path):
    """(junctions {id: (x, y)}, edges [(u, v, class)]) from a network file."""
    junctions, edges = {}, []
    with open(path) as f:
        for line in f:
            parts = line.split()
            if not parts or parts[0].startswith("#"):
                continue
            if parts[0] == "J":
                junctions[int(parts[1])] = (float(parts[2]), float(parts[3]))
            elif parts[0] == "E":
                edges.append((int(parts[1]), int(parts[2]), parts[3]))
    return junctions, edges


def ring_kept(path):
    """True if the network file at path has a ring copied from a base layout (not to be rebuilt)."""
    try:
        with open(path) as f:
            return any(line.startswith(KEPT) for line in f if line.startswith("#"))
    except FileNotFoundError:
        return False
