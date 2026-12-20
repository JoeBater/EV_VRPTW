#pragma once

#include <vector>
#include <string>
#include <fstream>
#include <sstream>
#include <iterator>
#include <iostream>
#include <cmath>
#include <cstdlib>

#include "StoreData.hpp"
#include "Route.hpp"
#include "MST.hpp"

using namespace std;

// One day's hourly weather (24 values each), for simulating a plan on that day
struct DayWeather {
    int month = 0, day = 0;
    vector<double> temperatures, rainfall;
};

class Instance
{
public:
    Instance(string instanceFile, string spanningTreeFile, string weatherFile, int vc, int nr,
             string edgeProfileFile = "");
    ~Instance();

    void readInstanceFile(string filename);

    // How a van picks its path between two sites when the network has loops (a ring road):
    // fastest (least minutes, no load, no rain, this city's grades) or shortest (metres).
    // On a tree there is only one path either way.
    inline static bool FASTEST_PATH = true;
    static void setFastestPath(bool on) { FASTEST_PATH = on; }
    // Re-choose every path on the current terrain (after flattenCity, paths are for flat roads)
    void computePaths();
    // Metres from i to j along the chosen network path, sites only (the search's distances)
    const vector<vector<int>>& getNetworkDistance() const { return networkDistance; }
    
    int LATE_PENALTY = 1000;
    void setLatePenalty(int p) { LATE_PENALTY = p; }
    
    
    
    void setVerbosity(int v);
    int getVerbosity();
    void setDebug(int d);
    int getDebug();
    
    int getInstanceDataSize();
    std::vector<StoreData> getInstanceData() const;
    void displayInstanceData();
    void displayDistanceMatrix();
    vector<vector<int>> getDistanceMatrix();
    const vector<vector<int>>& getDistanceMatrix() const;
    int getDistance(int s1, int s2);
    
    vector<vector<double>> getSlopeMatrix();
    const vector<vector<double>>& getSlopeMatrix() const;
    void flattenCity();
    // Drop the spanning tree: every leg i -> j is driven directly (Euclidean, as in Solomon),
    // using the slope matrix (flat after flattenCity). Flatland only; there are no terrain
    // profiles for complete-graph edges.
    void useCompleteGraph();
    double getElevation(int s1);
    double getSlope(int s1, int s2);
    
    MST getSpanningTree();
    const MST getSpanningTree() const;
    
    // Simulates one route (calculateRoutes() does them all)
    void simulate(Route& route);
    // Minutes to drive i -> j, no load and no rain, unrounded: the search's estimate of travel time
    vector<vector<double>> travelMinutes();
    
    vector<int> getReadyTimes();
    const vector<int>& getReadyTimes() const;
    vector<int> getDueTimes();
    const vector<int>& getDueTimes() const;
    vector<int> getServiceTimes();
    const vector<int>& getServiceTimes() const;
    int getServiceTimeSite(int s);
    vector<int> getDemands();
    const vector<int>& getDemands() const;
    const vector<double>& getTemperatures() const;
    const vector<double>& getRainfall() const;
    int getVehicleCapacity();
    const int& getVehicleCapacity() const;
    
    void readSpanningTree(string filename);
    void readEdgeProfiles(string filename);
    void readWeatherFile(string filename);
    void displayWeatherData();
    
    struct WeatherData {
                int month;
                int day;
                int hour;
                double temp_C;  // in Celsius
                double rain_mm;
            };
    void getTodaysWeather(int mm, int dd);
    void getMonthAverageWeather(int mm);
    void flattenWeather(double tt);

    void setVehicleCapacity(int c);
    int estimateNumRoutes();
    void initializeRoutes(int nr); // ...
    void initializeRoutesCapacityConstrained(int nr); // ...
    void heuristicallySeedRoutes(int nr);
    void setRoutes(std::vector<Route> rtes); 
    void displayRoutes();
    int getTotalDistance();
    int getTotalLate();
    int getTotalTardiness();  // minutes late, summed over all stops and depot returns
    const std::vector<int>& getLateFlags(int routeIndex) const {
        return routes[routeIndex].getLateFlags();
    }

    const std::vector<int>& getLatenessPerStop(int routeIndex) const {
        return routes[routeIndex].getLatenessPerStop();
    }
    const std::vector<int>& getEarlinessPerStop(int routeIndex) const {
        return routes[routeIndex].getEarlinessPerStop();
    }
    int getTotalOverload();
    // routes whose charge drops below Route::socReserve() at some minute of the last simulation
    int getRoutesBelowReserve() const;
    
    void readRoutesFromFile(string filename);
    void writeRoutesToFile(string filename);
        
    void logDetailedRoutes(string filename);
    
    vector<Route>& getRoutes();
    const vector<Route>& getRoutes() const;
    
    bool checkAllStoresVisitedOnce();
    void calculateRoutes();

    // --- planning across several days (exp2) ---
    // The weather of one day of the year (quietly; getTodaysWeather also sets it as current)
    DayWeather dayWeather(int month, int day) const;
    // The current weather as a DayWeather (e.g. after flattenWeather), or set it
    DayWeather currentWeather() const;
    void setWeather(const DayWeather& w) { temperatures = w.temperatures; rainfall = w.rainfall; }
    // Days the search scores each route on, with weights (normalised to sum to 1). With none
    // set, the search uses the current weather only, as before.
    void setScenarios(const vector<DayWeather>& days, const vector<double>& weights);
    void clearScenarios() { scenarios.clear(); scenarioWeights.clear(); }
    const vector<DayWeather>& getScenarios() const { return scenarios; }
    const vector<double>& getScenarioWeights() const { return scenarioWeights; }
    // Simulate one route under the current weather, or under the given day's
    void simulate(Route& route, const DayWeather& weather);
    // Metres climbed (positive dz only) along the path from a to b
    double legAscent(int a, int b) const;
    // Offer k more vehicles: empty routes the search may use
    void addEmptyRoutes(int k);
    
private:
    
    int VERBOSE = 1;
    int DEBUG = 1;
    int LOGGING = 1;
    
    vector<StoreData> instanceData;
    vector<StoreData> junctionData;   // ring-road junctions: network nodes after the sites, never stops
    vector<vector<int>> networkDistance;
    void readJunctionFile(string filename);
    MST spanning_tree;
    vector<vector<int>> distanceMatrix; // distance matrix between customers
    vector<vector<double>> slopeMatrix; // distance matrix between customers
    void generateDistanceMatrix();
    void generateSlopeMatrix();
    
    int vehicle_capacity;
    
    vector<int> demands; // vector of demands for each customer
    void setDemands();   // function to initialise demands vector

    vector<int> ready_times; // vector of ready times 
    void setReadyTimes();    // ...
    
    vector<int> due_times; // vector of due times
    void setDueTimes();    // ... 

    vector<int> service_times; // vector of service times
    void setServiceTimes();    // ...

    vector<int> late_penalties;
    void setLatePenalties();
    vector<int> getLatePenalties();
    
    vector<Route> routes;    // vector of routes for each vehicle
    //bool checkAllStoresVisitedOnce();
    int improvements = 0;
    
    double extractScaleNumber(const std::string& filename);
            
    vector<WeatherData> weatherData; // weather data for the city
    vector<double> temperatures;
    vector<double> rainfall;
    vector<DayWeather> scenarios;
    vector<double> scenarioWeights;
    
    int adaptiveScoreTrend(vector<int> scores);
    
    const int twoOptSearchLimit = 200;
};


