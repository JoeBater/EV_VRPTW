#pragma once

#include <vector>
#include <string>

#include "Instance.hpp"
#include "Route.hpp"
#include "SolutionScore.hpp"
#include "LNS.hpp"

using namespace::std;

struct Exp2Options {
    std::vector<std::string> benchmarks;  // empty = all
    std::vector<std::string> cities;      // empty = all
    int iterations = 20000;               // extra LNS iterations per plan, the same for every model
    int scenarios = 12;                   // representative days the year-long plans are scored on
    int monthScenarios = 4;               // days per month for the monthly plans (phase 2)
    double reliability = 0.95;            // share of good days the recovery loop aims for
    int maxExtraVans = 3;                 // recovery: vans to offer beyond the baseline's
    int phase = 1;                        // 1 = F+/T/W/TW + recovery, 2 = monthly TW, 3 = perfect forecast
};

// Re-plans each flatland baseline for a city's terrain and weather, and judges every plan under
// the city's real conditions on every day of the year. See the README (exp2).
class exp2
{
public:
    explicit exp2(const Exp2Options& options);
    ~exp2();
};
