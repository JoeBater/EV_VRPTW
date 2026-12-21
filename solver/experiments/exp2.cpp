#include "exp2.hpp"

#include <algorithm>
#include <chrono>
#include <fstream>
#include <map>
#include <set>
#include <sstream>

#include "Benchmarks.hpp"
#include "ProjectPaths.hpp"

// exp2: does planning with a more realistic model avoid failures, and at what cost?
//
// For each benchmark and city, starting from the flatland baseline (exp0) with its fleet, it
// re-plans under each model with the same extra iterations and seed:
//   F0   the flatland baseline itself (not re-planned)
//   F+   control: flatland again (flat terrain, 20 C, no rain), +N iterations
//   T    the city's terrain, flatland weather
//   W    flat terrain, scored across K representative days of the city's weather
//   TW   the city's terrain, scored across the same K days
// Every plan is then judged under the city's terrain and real weather on all 365 days.
// Recovery: a model whose plan has fewer good days than the target (no stop more than 5 min
// late, no van below the battery reserve) re-plans with 1, 2 ... more vans.
// Phase 2: TWm, one TW plan per month, scored on that month's days, judged on that month.
// Phase 3: PF, a perfect forecast: one plan per representative day, planned for that day.
//
// Representative days: the city's 365 days in exp1c (the baseline under terrain and weather),
// ranked worst first by minutes late, then lowest charge. The 2 worst days are kept (weight 1
// day each) and the rest split into K-2 equal bands, each represented by its middle day and
// weighted by its size.
//
// Writes results/solutions/exp2_<scale>[_ring]/<benchmark>/<city>/:
//   plan_<id>.txt         each plan (route_log format)
//   exp2_days.csv         the representative days and weights
//   exp2_eval.csv         one row per plan and day of the year
//   exp2_plans.csv        one row per plan: distance, vans, solve time, how it differs from F0
//   *_monthly.csv, *_pf.csv  the same for phases 2 and 3

namespace {

const int DAYS_IN_MONTH[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
const double FLAT_TEMPERATURE_C = 20.0;
const int LATE_TOLERANCE_MIN = 5;   // a stop later than this makes a bad day

using Plan = std::vector<std::vector<int>>;

struct DayRecord { int month, day; double tardiness, minSoc; };

struct DayResult {
    int routes = 0, distance = 0, late = 0, tardiness = 0, worstLate = 0, lateOver = 0;
    int depleted = 0, belowReserve = 0;
    double minSoc = 1.0, kwh = 0.0, driverMinutes = 0.0;
    bool feasible() const { return late == 0 && depleted == 0; }
    bool good() const { return worstLate <= LATE_TOLERANCE_MIN && belowReserve == 0; }
};

DayWeather flatWeather()
{
    DayWeather w;
    w.temperatures.assign(24, FLAT_TEMPERATURE_C);
    w.rainfall.assign(24, 0.0);
    return w;
}

Plan planOf(const Instance& instance)
{
    Plan p;
    for (const Route& r : instance.getRoutes())
        if (!r.getRoute().empty()) p.push_back(r.getRoute());
    return p;
}

void writePlan(const Plan& plan, const string& file)
{
    std::ofstream out(file);
    for (size_t r = 0; r < plan.size(); r++) {
        out << r << " :";
        for (int c : plan[r]) out << " " << c;
        out << "\n";
    }
}

// exp1c rows for one city: (month, day, minutes late, lowest charge)
std::vector<DayRecord> readExp1c(const string& file, const string& city)
{
    std::vector<DayRecord> days;
    std::ifstream in(file);
    string line;
    std::getline(in, line);   // header: benchmark,mode,city,month,day,routes,distance_m,late_stops,tardiness_min,depleted_routes,min_soc,...
    while (std::getline(in, line)) {
        std::vector<string> f;
        std::stringstream ss(line);
        string cell;
        while (std::getline(ss, cell, ',')) f.push_back(cell);
        if (f.size() < 11 || f[2] != city) continue;
        days.push_back({std::stoi(f[3]), std::stoi(f[4]), std::stod(f[8]), std::stod(f[10])});
    }
    return days;
}

// K representative days from a list (worst first after sorting), with weights in days
std::vector<std::pair<DayRecord, double>> representativeDays(std::vector<DayRecord> days, int k)
{
    std::sort(days.begin(), days.end(), [](const DayRecord& a, const DayRecord& b) {
        if (a.tardiness != b.tardiness) return a.tardiness > b.tardiness;
        return a.minSoc < b.minSoc;
    });
    std::vector<std::pair<DayRecord, double>> chosen;
    if (days.empty() || k <= 0) return chosen;
    int worst = std::min<int>(k >= 4 ? 2 : 1, days.size());
    for (int i = 0; i < worst; i++) chosen.push_back({days[i], 1.0});
    int rest = days.size() - worst, bands = std::min(k - worst, rest);
    for (int b = 0; b < bands; b++) {
        int from = worst + rest * b / bands, to = worst + rest * (b + 1) / bands;
        chosen.push_back({days[(from + to) / 2], (double)(to - from)});
    }
    return chosen;
}

// load (kg) x metres climbed, summed over every leg of the plan, on this instance's terrain
double loadClimb(const Instance& instance, const Plan& plan, const std::vector<int>& demand)
{
    double total = 0.0;
    for (const auto& route : plan) {
        int load = 0;
        for (int c : route) load += demand[c];
        int prev = 0;
        for (int c : route) {
            total += Route::loadKg(load) * instance.legAscent(prev, c);
            load -= demand[c];
            prev = c;
        }
        total += Route::loadKg(load) * instance.legAscent(prev, 0);
    }
    return total;
}

struct PlanDiff { double pairsChanged = 0.0, storesMoved = 0.0, arcsKept = 1.0; };

// How plan b differs from plan a: share of store pairs whose same-van status changes; share
// of stores on a different van once vans are matched by shared stores; share of a's
// consecutive-stop arcs (depot included) that b keeps
PlanDiff difference(const Plan& a, const Plan& b, int sites)
{
    PlanDiff d;
    std::vector<int> va(sites, -1), vb(sites, -1);
    for (size_t r = 0; r < a.size(); r++) for (int c : a[r]) va[c] = r;
    for (size_t r = 0; r < b.size(); r++) for (int c : b[r]) vb[c] = r;
    long pairs = 0, changed = 0;
    for (int i = 1; i < sites; i++)
        for (int j = i + 1; j < sites; j++) {
            pairs++;
            if ((va[i] == va[j]) != (vb[i] == vb[j])) changed++;
        }
    d.pairsChanged = pairs ? (double)changed / pairs : 0.0;

    // greedy matching of vans by the most shared stores
    std::vector<std::tuple<int, int, int>> overlap;   // (shared, route in a, route in b)
    for (size_t i = 0; i < a.size(); i++)
        for (size_t j = 0; j < b.size(); j++) {
            int shared = 0;
            for (int c : a[i]) shared += vb[c] == (int)j;
            if (shared > 0) overlap.push_back({shared, i, j});
        }
    std::sort(overlap.rbegin(), overlap.rend());
    std::vector<char> usedA(a.size(), 0), usedB(b.size(), 0);
    int kept = 0;
    for (auto [shared, i, j] : overlap) {
        if (usedA[i] || usedB[j]) continue;
        usedA[i] = usedB[j] = 1;
        kept += shared;
    }
    d.storesMoved = sites > 1 ? 1.0 - (double)kept / (sites - 1) : 0.0;

    std::set<std::pair<int, int>> arcsB;
    for (const auto& route : b) {
        int prev = 0;
        for (int c : route) { arcsB.insert({prev, c}); prev = c; }
        arcsB.insert({prev, 0});
    }
    int arcs = 0, same = 0;
    for (const auto& route : a) {
        int prev = 0;
        for (int c : route) { arcs++; same += arcsB.count({prev, c}); prev = c; }
        arcs++;
        same += arcsB.count({prev, 0});
    }
    d.arcsKept = arcs ? (double)same / arcs : 1.0;
    return d;
}

DayResult judgeDay(Instance& instance)
{
    DayResult d;
    instance.calculateRoutes();
    d.distance = instance.getTotalDistance();
    d.late = instance.getTotalLate();
    d.tardiness = instance.getTotalTardiness();
    for (const Route& r : instance.getRoutes()) {
        if (r.getRoute().empty()) continue;
        d.routes++;
        for (int m : r.getLatenessPerStop()) {
            d.worstLate = std::max(d.worstLate, m);
            d.lateOver += m > LATE_TOLERANCE_MIN;
        }
        double low = r.getMinSoC();
        d.minSoc = std::min(d.minSoc, low);
        d.depleted += low < 0.0;
        d.belowReserve += low < Route::socReserve();
        Route copy = r;
        d.kwh += (1.0 - copy.getFinalSoC()) * r.batteryKWh();
        d.driverMinutes += r.getEndTime() - r.getDepotDepartureTime();
    }
    return d;
}

} // namespace

exp2::exp2(const Exp2Options& o)
{
    const int scale = 5;
    bool recordDetail = Route::recordDetail();
    Route::setRecordDetail(false);   // judging needs no per-minute logs

    for (const Benchmark& b : benchmarks()) {
        if (!o.benchmarks.empty() && std::find(o.benchmarks.begin(), o.benchmarks.end(), b.name) == o.benchmarks.end()) continue;

        string flatDir = paths::resultsDir(paths::flatlandDir(scale) + "/" + b.name);
        string baselineFile = flatDir + "route_log.txt";
        string exp1cFile = flatDir + "exp1c.csv";
        if (!std::filesystem::exists(baselineFile) || !std::filesystem::exists(exp1cFile)) {
            cerr << "skipping " << b.name << ": needs " << baselineFile << " and exp1c.csv (run exp0 and exp1)" << endl;
            continue;
        }

        for (const string& city : cities()) {
            if (!o.cities.empty() && std::find(o.cities.begin(), o.cities.end(), city) == o.cities.end()) continue;
            if (!paths::inputsExist(city, scale, b.name)) {
                cerr << "skipping " << city << " (generate inputs with dataprep)" << endl;
                continue;
            }
            string dir = paths::resultsDir(paths::exp2Dir(scale) + "/" + b.name + "/" + city);
            cout << "== exp2 phase " << o.phase << ": " << b.name << " in " << city << endl;

            // terrain: the city's, or flat; the baseline's routes as the start
            auto load = [&](bool terrain, const string& startFile) {
                Instance* instance = new Instance(paths::instanceFile(city, scale, b.name),
                                                  paths::shortPathsFile(b.name),
                                                  paths::weatherFile(city),
                                                  b.capacity, b.vehicles,
                                                  paths::edgeProfileFile(city, scale, b.name));
                instance->setVerbosity(0);
                instance->setDebug(0);
                if (!terrain) instance->flattenCity();
                instance->setWeather(flatWeather());
                instance->readRoutesFromFile(startFile);
                return instance;
            };

            Instance* judge = load(true, baselineFile);   // the city's terrain, every day's weather
            std::vector<DayWeather> year;
            for (int m = 1; m <= 12; m++)
                for (int d = 1; d <= DAYS_IN_MONTH[m - 1]; d++) year.push_back(judge->dayWeather(m, d));
            std::vector<int> demand = judge->getDemands();
            int sites = judge->getInstanceDataSize();
            Plan f0 = planOf(*judge);

            auto representative = [&](std::vector<DayRecord> days, int k) {
                std::vector<DayWeather> weather;
                std::vector<double> weights;
                for (auto& [rec, w] : representativeDays(days, k)) {
                    weather.push_back(judge->dayWeather(rec.month, rec.day));
                    weights.push_back(w);
                }
                return std::make_pair(weather, weights);
            };
            std::vector<DayRecord> cityDays = readExp1c(exp1cFile, city);
            auto [scenarioDays, scenarioWeights] = representative(cityDays, o.scenarios);
            {
                std::ofstream out(dir + "exp2_days.csv");
                out << "month,day,weight_days\n";
                for (size_t k = 0; k < scenarioDays.size(); k++)
                    out << scenarioDays[k].month << "," << scenarioDays[k].day << "," << scenarioWeights[k] << "\n";
            }

            // Plan under a model from a start, offering extra vans; returns the plan and seconds
            auto solve = [&](const string& id, bool terrain, const std::vector<DayWeather>& days,
                             const std::vector<double>& weights, const DayWeather& weather,
                             const string& startFile, int extraVans) {
                Instance* instance = load(terrain, startFile);
                instance->setWeather(weather);
                if (extraVans > 0) instance->addEmptyRoutes(extraVans);
                if (!days.empty()) instance->setScenarios(days, weights);
                instance->calculateRoutes();
                auto start = std::chrono::steady_clock::now();
                {
                    LNS optimizer(instance, dir + "progress_" + id + ".csv");
                    optimizer.runLargeNeighbourSearch(o.iterations);
                }
                double seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
                Plan plan = planOf(*instance);
                delete instance;
                writePlan(plan, dir + "plan_" + id + ".txt");
                return std::make_pair(plan, seconds);
            };

            // Judge a plan on the given days of the year (indices into year)
            auto judgePlan = [&](const string& id, const Plan& plan, const std::vector<int>& dayIndex,
                                 std::ofstream& out, int& goodDays) {
                writePlan(plan, dir + "plan_" + id + ".txt");
                judge->readRoutesFromFile(dir + "plan_" + id + ".txt");
                goodDays = 0;
                for (int i : dayIndex) {
                    judge->setWeather(year[i]);
                    DayResult d = judgeDay(*judge);
                    goodDays += d.good();
                    out << b.name << "," << city << "," << id << "," << year[i].month << "," << year[i].day << ","
                        << d.routes << "," << d.distance << "," << d.late << "," << d.tardiness << ","
                        << d.worstLate << "," << d.lateOver << "," << d.depleted << "," << d.belowReserve << ","
                        << d.minSoc << "," << d.kwh << "," << d.driverMinutes << ","
                        << (d.feasible() ? 1 : 0) << "," << (d.good() ? 1 : 0) << "\n";
                }
                out.flush();
            };
            auto evalHeader = [](std::ofstream& out) {
                out << "benchmark,city,plan,month,day,routes,distance_m,late_stops,tardiness_min,worst_late_min,"
                       "stops_late_over_5,depleted_routes,below_reserve_routes,min_soc,kwh,driver_min,feasible,good\n";
            };
            auto plansHeader = [](std::ofstream& out) {
                out << "benchmark,city,plan,model,extra_vans,vans,distance_m,iterations,scenario_days,seconds,"
                       "good_days,judged_days,pairs_changed,stores_moved,arcs_kept,load_climb_kgm\n";
            };
            auto planRow = [&](std::ofstream& out, const string& id, const string& model, int extra, const Plan& plan,
                               int iterations, int scenarioCount, double seconds, int good, int judged) {
                PlanDiff d = difference(f0, plan, sites);
                int distance = 0;
                judge->readRoutesFromFile(dir + "plan_" + id + ".txt");
                judge->setWeather(flatWeather());
                judge->calculateRoutes();
                distance = judge->getTotalDistance();
                out << b.name << "," << city << "," << id << "," << model << "," << extra << "," << plan.size() << ","
                    << distance << "," << iterations << "," << scenarioCount << "," << seconds << ","
                    << good << "," << judged << "," << d.pairsChanged << "," << d.storesMoved << ","
                    << d.arcsKept << "," << loadClimb(*judge, plan, demand) << "\n";
                out.flush();
            };

            std::vector<int> allDays(year.size());
            for (size_t i = 0; i < year.size(); i++) allDays[i] = i;
            std::vector<DayWeather> none;
            std::vector<double> noWeights;

            if (o.phase == 1) {
                std::ofstream eval(dir + "exp2_eval.csv"), plans(dir + "exp2_plans.csv");
                evalHeader(eval);
                plansHeader(plans);

                struct Model { string id; bool terrain; bool weather; };
                const std::vector<Model> models = {{"F+", false, false}, {"T", true, false},
                                                   {"W", false, true}, {"TW", true, true}};
                std::map<string, Plan> planned;
                std::map<string, int> good;

                int g = 0;
                judgePlan("F0", f0, allDays, eval, g);
                good["F0"] = g;
                planRow(plans, "F0", "F0", 0, f0, 0, 0, 0.0, g, year.size());

                for (const Model& m : models) {
                    auto [plan, seconds] = solve(m.id, m.terrain, m.weather ? scenarioDays : none,
                                                 m.weather ? scenarioWeights : noWeights, flatWeather(),
                                                 baselineFile, 0);
                    judgePlan(m.id, plan, allDays, eval, g);
                    planned[m.id] = plan;
                    good[m.id] = g;
                    planRow(plans, m.id, m.id, 0, plan, o.iterations, m.weather ? scenarioDays.size() : 1,
                            seconds, g, year.size());
                    cout << b.name << " " << city << " " << m.id << ": " << plan.size() << " vans, good on "
                         << g << "/" << year.size() << " days (" << (int)seconds << " s)" << endl;
                }

                // recovery: re-plan with more vans until the target share of good days
                const std::vector<Model> recover = {{"F0", false, false}, {"T", true, false}, {"TW", true, true}};
                for (const Model& m : recover) {
                    if (good[m.id] >= o.reliability * year.size()) continue;
                    string startFile = dir + "plan_" + m.id + ".txt";
                    for (int extra = 1; extra <= o.maxExtraVans; extra++) {
                        string id = m.id + "+" + std::to_string(extra);
                        auto [plan, seconds] = solve(id, m.terrain, m.weather ? scenarioDays : none,
                                                     m.weather ? scenarioWeights : noWeights, flatWeather(),
                                                     startFile, extra);
                        judgePlan(id, plan, allDays, eval, g);
                        planRow(plans, id, m.id, extra, plan, o.iterations, m.weather ? scenarioDays.size() : 1,
                                seconds, g, year.size());
                        cout << b.name << " " << city << " " << id << ": " << plan.size() << " vans, good on "
                             << g << "/" << year.size() << " days" << endl;
                        if (g >= o.reliability * year.size()) break;
                    }
                }
            } else if (o.phase == 2) {
                // one TW plan per month, scored on that month's representative days
                std::ofstream eval(dir + "exp2_eval_monthly.csv"), plans(dir + "exp2_plans_monthly.csv");
                evalHeader(eval);
                plansHeader(plans);
                int first = 0;
                for (int m = 1; m <= 12; m++) {
                    std::vector<DayRecord> monthDays;
                    for (const DayRecord& d : cityDays) if (d.month == m) monthDays.push_back(d);
                    auto [days, weights] = representative(monthDays, o.monthScenarios);
                    string id = "TWm" + std::to_string(m);
                    auto [plan, seconds] = solve(id, true, days, weights, flatWeather(), baselineFile, 0);
                    std::vector<int> index;
                    for (int d = 0; d < DAYS_IN_MONTH[m - 1]; d++) index.push_back(first + d);
                    first += DAYS_IN_MONTH[m - 1];
                    int g = 0;
                    judgePlan(id, plan, index, eval, g);
                    planRow(plans, id, "TWm", 0, plan, o.iterations, days.size(), seconds, g, index.size());
                    cout << b.name << " " << city << " " << id << ": good on " << g << "/" << index.size() << " days" << endl;
                }
            } else if (o.phase == 3) {
                // perfect forecast on each representative day: plan for that day, judge on it
                std::ofstream eval(dir + "exp2_eval_pf.csv"), plans(dir + "exp2_plans_pf.csv");
                evalHeader(eval);
                plansHeader(plans);
                for (const DayWeather& w : scenarioDays) {
                    string id = "PF_" + std::to_string(w.month) + "_" + std::to_string(w.day);
                    auto [plan, seconds] = solve(id, true, none, noWeights, w, baselineFile, 0);
                    int index = 0;
                    for (int m = 1; m < w.month; m++) index += DAYS_IN_MONTH[m - 1];
                    index += w.day - 1;
                    int g = 0;
                    judgePlan(id, plan, {index}, eval, g);
                    planRow(plans, id, "PF", 0, plan, o.iterations, 1, seconds, g, 1);
                }
            }
            delete judge;
        }
    }
    Route::setRecordDetail(recordDetail);
}

exp2::~exp2()
{
}
