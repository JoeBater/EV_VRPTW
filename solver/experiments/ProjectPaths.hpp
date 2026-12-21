#pragma once

#include <cstdlib>
#include <filesystem>
#include <iostream>
#include <string>

// Locations of the solver's inputs (data/) and outputs (results/).
//
// Resolution order for each root:
//   1. set explicitly (main.cpp --data / --results)
//   2. environment variable EV_VRPTW_DATA / EV_VRPTW_RESULTS
//   3. compile-time default from CMake: <repo>/data, <repo>/results

#ifndef EV_VRPTW_DEFAULT_DATA_DIR
#define EV_VRPTW_DEFAULT_DATA_DIR "data"
#endif
#ifndef EV_VRPTW_DEFAULT_RESULTS_DIR
#define EV_VRPTW_DEFAULT_RESULTS_DIR "results"
#endif

namespace paths {

namespace fs = std::filesystem;

inline std::string& dataOverride()    { static std::string s; return s; }
inline std::string& resultsOverride() { static std::string s; return s; }
inline int& weatherYearSetting()       { static int y = 2024; return y; }
inline bool& ringSetting()             { static bool r = false; return r; }

inline void setDataRoot(const std::string& d)    { dataOverride() = d; }
inline void setResultsRoot(const std::string& r) { resultsOverride() = r; }
inline void setWeatherYear(int y)                { weatherYearSetting() = y; }
inline int  weatherYear()                        { return weatherYearSetting(); }
// main.cpp --network ring: the tree plus a ring road (dataprep --network ring)
inline void setRing(bool on)                     { ringSetting() = on; }
inline bool ring()                               { return ringSetting(); }

inline fs::path resolveRoot(const std::string& override, const char* envVar, const char* fallback)
{
    if (!override.empty()) return override;
    if (const char* env = std::getenv(envVar)) return env;
    return fallback;
}

inline fs::path dataRoot()    { return resolveRoot(dataOverride(),    "EV_VRPTW_DATA",    EV_VRPTW_DEFAULT_DATA_DIR); }
inline fs::path resultsRoot() { return resolveRoot(resultsOverride(), "EV_VRPTW_RESULTS", EV_VRPTW_DEFAULT_RESULTS_DIR); }

// ---- inputs (produced by dataprep/) ----

inline std::string instanceFile(const std::string& city, int scale, const std::string& benchmark)
{
    return (dataRoot() / "processed" / "instances" / city /
            (city + "_" + std::to_string(scale) + "_" + benchmark + ".csv")).string();
}

// The MST paths: every pair listed (short_paths/, the Solomon benchmarks) or, where there is
// no such file, just the tree's edges (mst/; for large instances), which MST walks itself
inline std::string shortPathsFile(const std::string& benchmark)
{
    if (ring()) return (dataRoot() / "processed" / "network" / (benchmark + "_ring.txt")).string();
    fs::path listed = dataRoot() / "processed" / "short_paths" / (benchmark + "_short_paths.txt");
    fs::path tree   = dataRoot() / "processed" / "mst" / (benchmark + "_mst.txt");
    return (fs::exists(listed) || !fs::exists(tree) ? listed : tree).string();
}

// ~100 m terrain profile along each MST edge; optional - without it the solver
// uses one slope per edge from the site elevations
inline std::string edgeProfileFile(const std::string& city, int scale, const std::string& benchmark)
{
    std::string file = (dataRoot() / "processed" / "edge_profiles" /
                        (city + "_" + std::to_string(scale) + "_" + benchmark + (ring() ? "_ring" : "") + ".csv")).string();
    if (!fs::exists(file)) {
        std::cerr << "no edge profile (using site-to-site slopes): " << file << "\n";
        return "";
    }
    return file;
}

// Hourly weather for the selected year (main.cpp --year, default 2024)
inline std::string weatherFile(const std::string& city)
{
    std::string year = std::to_string(weatherYear());
    return (dataRoot() / "weather" / "open-meteo" / year / (city + "-weather-" + year + ".csv")).string();
}

// True if every input for (city, scale, benchmark) exists; reports what is missing.
inline bool inputsExist(const std::string& city, int scale, const std::string& benchmark)
{
    bool ok = true;
    for (const auto& f : {instanceFile(city, scale, benchmark), shortPathsFile(benchmark), weatherFile(city)}) {
        if (!fs::exists(f)) {
            std::cerr << "missing input: " << f << "\n";
            ok = false;
        }
    }
    return ok;
}

// ---- outputs ----

// solutions/flatland_<scale>, or flatland_<scale>_ring on the ring network
inline std::string flatlandDir(int scale)
{
    return "solutions/flatland_" + std::to_string(scale) + (ring() ? "_ring" : "");
}

// solutions/exp2_<scale>, or exp2_<scale>_ring on the ring network
inline std::string exp2Dir(int scale)
{
    return "solutions/exp2_" + std::to_string(scale) + (ring() ? "_ring" : "");
}

// results/<sub>/, created if needed, returned with a trailing separator
inline std::string resultsDir(const fs::path& sub)
{
    fs::path dir = resultsRoot() / sub;
    fs::create_directories(dir);
    return dir.string() + "/";
}

} // namespace paths
