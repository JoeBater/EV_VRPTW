#include <iostream>
#include <string>
#include <vector>

#include "Instance.hpp"
#include "LNS.hpp"
#include "ProjectPaths.hpp"

#include "exp0.hpp"
#include "exp1.hpp"
#include "exp2.hpp"

static void usage()
{
    std::cout << "usage: ev_vrptw [--exp 0|0a|1|1a|1b|1c|2] [--bench NAME]... [--iterations N] [--random-start] [--detailed] [--year YYYY] [--start-hour H] [--no-regen] [--network mst|ring] [--path fastest|shortest] [--ring-speed KMH] [--reserve FRACTION] [--city NAME]... [--scenarios K] [--reliability R] [--phase 1|2|3] [--data DIR] [--results DIR]\n"
              << "  --exp        0 = solve the flatland baselines on the MST (default); 0a = on the complete graph;\n"
              << "               re-simulate the MST baselines in every city with\n"
              << "               1a = terrain only, 1b = weather only (every day), 1c = both; 1 = all three\n"
              << "               2 = re-plan each baseline per city for terrain and weather, judge on every day\n"
              << "  --bench      only this benchmark (repeatable; default all)\n"
              << "  --city       exp 2: only this city (repeatable; default all)\n"
              << "  --scenarios  exp 2: representative days a year-long plan is scored on (default 12)\n"
              << "  --reliability exp 2: share of good days recovery aims for (default 0.95)\n"
              << "  --phase      exp 2: 1 = F+, T, W, TW and recovery (default); 2 = monthly TW; 3 = perfect forecast\n"
              << "  --iterations LNS iterations per benchmark, for exp 0 (default 250000); per plan for exp 2 (default 20000)\n"
              << "  --random-start exp 0/0a: start from a random assignment, not a published or smaller solution\n"
              << "  --detailed   exp 1: also write per-minute route logs (~100 MB per city per benchmark)\n"
              << "  --start-hour clock hour of minute 0, for the weather (default 0 = midnight)\n"
              << "  --no-regen   disable regenerative braking\n"
              << "  --network    mst = the tree (default); ring = the tree plus a ring road (results in flatland_<scale>_ring)\n"
              << "  --path       with loops, a van takes the fastest path (default) or the shortest\n"
              << "  --ring-speed km/h on the ring road and its links (default " << Route::arterialSpeed() << ")\n"
              << "  --reserve  battery charge a van must keep, as a fraction (default " << Route::socReserve() << ");\n"
              << "               the search penalises routes below it, exp1 counts them\n"
              << "  --year     weather year (default " << paths::weatherYear() << ")\n"
              << "  --data     data root    (default " << paths::dataRoot().string() << ")\n"
              << "  --results  results root (default " << paths::resultsRoot().string() << ")\n";
}

int main(int argc, char* argv[])
{
    std::string experiment = "0";
    bool detailed = false;
    bool randomStart = false;
    int iterations = 250000;
    bool iterationsGiven = false;
    std::vector<std::string> only;
    Exp2Options exp2Options;

    for (int i = 1; i < argc; i++) {
        std::string arg = argv[i];
        if ((arg == "--data" || arg == "--results" || arg == "--exp" || arg == "--year" || arg == "--start-hour" ||
             arg == "--bench" || arg == "--iterations" || arg == "--network" || arg == "--path" ||
             arg == "--ring-speed" || arg == "--reserve" || arg == "--city" || arg == "--scenarios" ||
             arg == "--reliability" || arg == "--phase") && i + 1 < argc) {
            std::string value = argv[++i];
            if (arg == "--data")    paths::setDataRoot(value);
            if (arg == "--results") paths::setResultsRoot(value);
            if (arg == "--exp")     experiment = value;
            if (arg == "--year")    paths::setWeatherYear(std::stoi(value));
            if (arg == "--start-hour") Route::setDayStartHour(std::stoi(value));
            if (arg == "--bench")   only.push_back(value);
            if (arg == "--iterations") { iterations = std::stoi(value); iterationsGiven = true; }
            if (arg == "--city")    exp2Options.cities.push_back(value);
            if (arg == "--scenarios") exp2Options.scenarios = std::stoi(value);
            if (arg == "--reliability") exp2Options.reliability = std::stod(value);
            if (arg == "--phase")   exp2Options.phase = std::stoi(value);
            if (arg == "--network") {
                if (value != "mst" && value != "ring") { usage(); return 1; }
                paths::setRing(value == "ring");
            }
            if (arg == "--path") {
                if (value != "fastest" && value != "shortest") { usage(); return 1; }
                Instance::setFastestPath(value == "fastest");
            }
            if (arg == "--ring-speed") Route::setArterialSpeed(std::stod(value));
            if (arg == "--reserve") Route::setSocReserve(std::stod(value));
        } else if (arg == "--random-start") {
            randomStart = true;
        } else if (arg == "--detailed") {
            detailed = true;
        } else if (arg == "--no-regen") {
            Route::setRegenBraking(false);
        } else {
            usage();
            return arg == "--help" || arg == "-h" ? 0 : 1;
        }
    }

    std::cout << "data:    " << paths::dataRoot().string() << "\n"
              << "results: " << paths::resultsRoot().string() << "\n"
              << "weather: " << paths::weatherYear() << "\n"
              << "regen:   " << (Route::regenBraking() ? "on" : "off") << "\n"
              << "start:   " << Route::dayStartHour() << ":00\n"
              << "network: " << (paths::ring() ? "ring" : "mst")
              << (paths::ring() ? std::string(", ") + (Instance::FASTEST_PATH ? "fastest" : "shortest") +
                                  " paths, ring " + std::to_string((int)Route::arterialSpeed()) + " km/h" : "") << "\n";

    if (experiment == "0") {
        exp0 experiment0(only, iterations, false, randomStart);
    } else if (experiment == "0a") {
        exp0 experiment0a(only, iterations, true, randomStart);
    } else if (experiment == "1") {
        for (const char* mode : {"1a", "1b", "1c"}) exp1 experiment1(mode, only, detailed);
    } else if (experiment == "1a" || experiment == "1b" || experiment == "1c") {
        exp1 experiment1(experiment, only, detailed);
    } else if (experiment == "2") {
        exp2Options.benchmarks = only;
        if (iterationsGiven) exp2Options.iterations = iterations;
        class exp2 experiment2(exp2Options);   // "class": exp2 is also std::exp2
    } else {
        usage();
        return 1;
    }

	return 0;
}
