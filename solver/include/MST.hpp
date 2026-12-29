#pragma once

#include <fstream>
#include <sstream>
#include <unordered_map>
#include <vector>
#include <string>
#include <iostream>

using namespace std;

// One ~100 m piece of an MST edge's terrain profile (from dataprep edge_profiles/)
struct EdgeSegment {
    double length;  // metres
    double dz;      // metres climbed (negative = descent)
};

struct pair_hash {
    std::size_t operator()(const std::pair<int, int>& p) const {
        return std::hash<int>{}(p.first) ^ (std::hash<int>{}(p.second) << 1);
    }
};

// The road network the vans drive on. Three file formats, told apart line by line:
//   "from to: s1 s2 ..."  one precomputed tree path per pair (Solomon *_short_paths.txt)
//   "u v"                 one tree edge per line (*_mst.txt); paths walked on the tree
//   "J id x y" / "E u v class"   a network with loops, e.g. tree plus ring road
//                         (network/*_ring.txt): junction nodes after the sites, and edges of
//                         class town or arterial. Paths come from setPaths (Instance runs
//                         Dijkstra), so getSteps may pass through junctions.
// Any of the edge formats may also carry road lines:
//   "R u0 v0 : s1 s2 ..." the stores added along the original road u0-v0 (dataprep extend.py),
//                         in order from u0. The road is the chain u0-s1-...-v0; each piece
//                         keeps the road's speed, set by the whole road's length.
class MST
{

public:
    MST();
    MST(string filename);
    ~MST();

    void setName(string n);
    string getName();
    
    void clear();
    void readSpanningTree(string filename);
    std::vector<int> getSteps(int from, int to) const;

    // network format only (empty otherwise)
    bool hasLoops() const { return !network_edges.empty(); }
    const std::vector<int>& junctionIds() const { return junctions; }
    struct Edge { int u, v; bool arterial; };
    const std::vector<Edge>& edges() const { return network_edges; }
    bool isArterial(int from, int to) const;
    // the original road (u0, v0) the edge from-to is a piece of, or nullptr if it is a whole road
    const std::pair<int, int>* roadOf(int from, int to) const;
    size_t roadCount() const { return road_count; }
    int nodeCount() const { return node_count; }
    // shortest paths by the given weight w[a][b] (minutes or metres; < 0 = no edge),
    // stored as next hops for getSteps
    void setPaths(const std::vector<std::vector<double>>& w);

    // Terrain profile along each MST edge, both directions. Without one, the
    // solver falls back to a single uniform slope between the two sites.
    void readEdgeProfiles(string filename);
    const std::vector<EdgeSegment>* getSegments(int from, int to) const;  // nullptr if none
    void flattenProfiles();
    size_t profileCount() const { return profiles.size() / 2; }

private:
    string name;
    std::unordered_map<std::pair<int, int>, std::vector<int>, pair_hash> steps;
    // tree format (*_mst.txt): the tree rooted at the depot, paths found on demand
    std::vector<int> parent, depth;
    // network format: edges, junctions, and next hop from a toward b on the chosen path
    std::vector<Edge> network_edges;
    std::vector<int> junctions;
    std::vector<std::vector<int>> next_hop;
    std::unordered_map<std::pair<int, int>, bool, pair_hash> arterial;
    std::unordered_map<std::pair<int, int>, std::pair<int, int>, pair_hash> road_of;
    size_t road_count = 0;
    int node_count = 0;
    void buildTree(const std::vector<std::pair<int, int>>& edges);
    std::unordered_map<std::pair<int, int>, std::vector<EdgeSegment>, pair_hash> profiles;
};

