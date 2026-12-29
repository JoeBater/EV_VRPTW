#pragma once

#include <vector>
#include <tuple>
#include <iostream>
#include <cstddef>
#include <bits/stdc++.h>

#include <random>

#include "MST.hpp"
#include "StepResult.hpp"
#include "LegResult.hpp"
#include "SoCEntry.hpp"

using namespace std;

class Route {

    private:
        int route_number;
        vector<int> r;
        
        int is_feasible;
        vector<int> distances;
        vector<double> slopes;
        vector<int> speeds;
        
        int total_distance;
        vector<int> arrival_times;
        int depot_departure_time;
        vector<int> departure_times;
        vector<int> late_flags;
        vector<int> lateness_per_stop;
        vector<int> earliness_per_stop;
        int total_late;
        vector<int> loadings;
        int max_loading;
        
        
    
        vector<double> soc_summary;
        std::vector<SoCEntry> soc_detail;
        double min_soc = 1.0;   // lowest charge at any minute of the last simulation
        
        double hvacDrawKW(double temp);
        
        
        double lateness_penalty_multiplier = 1000.0;  // penalty for being late
        double lateness_util = 0.0; // or "feature utility" if you generalize
        
        
        
        int CAPACITY = 200; // capacity of the truck
        double capacity_penalty_multiplier = 1000.0;  // penalty for exceeding capacity
        double capacity_util = 0.0; // or "feature utility" if you generalize
        
        static constexpr double LOAD_KG_CONV = 5.0;
        const double FULL_BATTERY_KWH = 40.0;
        
        const bool USE_ACCELERATION_IMPULSE = true;
        const bool OPTIMISE_DEPOT_DEPARTURE = true;
        
        // e-bike settings
        //const double FULL_BATTERY_KWH = 0.5;
        //const double ENERGY_PER_KM_KWH = 0.1;
        const double ENERGY_PER_KM_KWH = 0.4;
        const double BASE_SOC = ENERGY_PER_KM_KWH / 1000.0 / FULL_BATTERY_KWH;
        inline static bool REGEN_BRAKING = true; // switched off with main.cpp --no-regen
        inline static int DAY_START_HOUR = 0;    // clock hour of minute 0, for weather (main.cpp --start-hour)
        inline static bool RECORD_DETAIL = true; // per-minute soc_detail; the search turns it off
        inline static double SOC_RESERVE = 0.2;     // charge a van should keep in hand (main.cpp --reserve)
        inline static double ARTERIAL_SPEED = 60.0; // km/h on arterial roads (ring road; main.cpp --ring-speed)
        // Stop-and-go only at visited stores: a van pulls away (one acceleration impulse) when it
        // leaves a stop, ramps over the first and last STOP_RAMP_M metres of each leg at half
        // speed, and drives through every node it is not visiting. The pre-2026-12-29 model
        // charged an impulse at every node passed and had no ramps (PASS_IMPULSE = true,
        // STOP_RAMP_M = 0); the setters exist to reproduce it in checks.
        inline static bool PASS_IMPULSE = false;
        inline static double STOP_RAMP_M = 40.0;

        // terrain: gravity on each ~100 m segment of the MST edges
        const double VAN_MASS_KG = 2500.0;      // e.g. eSprinter, empty
        const double GRAVITY = 9.81;
        const double J_PER_KWH = 3.6e6;
        const double DRIVE_EFFICIENCY = 0.9;    // battery -> wheel
        const double REGEN_EFFICIENCY = 0.6;    // wheel -> battery, braking
        const double MAX_GRADE = 0.25;          // the DEM is a surface model (buildings, trees)

        int sum(const vector<int>& vec) ;
        double sum(const vector<double>& vec) ;
        void print_vector(const vector<int>& vec);
        void twoOptSwap(size_t i, size_t k);

        tuple<int, int> getSimulationTimeHoursMins(int t);
        
        double getHourlyTemperature(int timestamp, vector<double> temperatures);
        double getHourlyRainfall(int timestamp, vector<double> rainfall);
        double temperatureFactor(double temp);
        double loadFactor(int load);
        std::pair<double, double> speedAndFactor(double distance);
        double speedFactor(double speed);
        double speedModifier(double slope, double rain_intensity, int load_kg);
        double computeAccelerationImpulse(double load_kg, double target_speed_kmh);
        int adjustedServiceTime(int base_minutes, double rainfall_mm_per_hr);
        
        
        int depart_depot_time = 0;
        int return_to_depot_time;
        
    public:
        static void setRegenBraking(bool on) { REGEN_BRAKING = on; }
        static bool regenBraking() { return REGEN_BRAKING; }
        static void setDayStartHour(int h) { DAY_START_HOUR = h; }
        static int dayStartHour() { return DAY_START_HOUR; }
        // Off: simulate without the per-minute log (getSoCDetail() is then empty); every
        // other result is the same. The LNS turns it off while searching.
        static void setRecordDetail(bool on) { RECORD_DETAIL = on; }
        static bool recordDetail() { return RECORD_DETAIL; }
        // speed multiplier for a load (1 empty, down to 0.8 from 80 units up)
        static double loadSpeedFactor(int load);
        static double loadKg(int load) { return load * LOAD_KG_CONV; }
        double batteryKWh() const { return FULL_BATTERY_KWH; }
        int getDepotDepartureTime() const { return depot_departure_time; }
        static void setSocReserve(double fraction) { SOC_RESERVE = fraction; }
        static double socReserve() { return SOC_RESERVE; }
        static void setArterialSpeed(double kmh) { ARTERIAL_SPEED = kmh; }
        static double arterialSpeed() { return ARTERIAL_SPEED; }
        static void setPassImpulse(bool on) { PASS_IMPULSE = on; }
        static void setStopRamp(double metres) { STOP_RAMP_M = metres; }
        static double stopRamp() { return STOP_RAMP_M; }
        // km/h on the network edge a -> b before slope, rain and load: the arterial speed, or a
        // town road's band by the length of its road (the whole original road when the edge is a
        // piece of one split by added stores)
        double notionalSpeed(int a, int b, double step_dist, const MST& spanning_tree,
                             const vector<vector<int>>& distanceMatrix);
        // minutes along the single network edge a -> b, no load and no rain, unrounded
        double edgeMinutes(int a, int b, const vector<vector<int>>& distanceMatrix,
                           const vector<vector<double>>& slopeMatrix, const MST& spanning_tree);
        // minutes from -> to with no load and no rain, unrounded (the search's estimate)
        double legMinutes(int from, int to, const vector<vector<int>>& distanceMatrix,
                          const vector<vector<double>>& slopeMatrix, const MST& spanning_tree);

        Route(); // default constructor - empty route
        ~Route();
        Route(vector<int> r); // constructor to initialize the route with a vector of integers
        Route(int tp, int lp, int dp); // constructor to initialize the route
        Route(const Route& other) ; // copy constructor
            
        int size();
        
        void setRouteNumber(int nr);
        int getRouteNumber(){return route_number; }
        
        
        void calculateRoute(
            const vector<vector<int>>& distanceMatrix, 
            const vector<vector<double>>& slopeMatrix, 
            const MST& spanning_tree,
            const vector<int>& readyTimes, 
            const vector<int>& dueTimes, 
            const vector<int>& serviceTimes, 
            const int& capacity, 
            const vector<int>& demands,
            const vector<double>& temperatures,
            const vector<double>& rainfall);
        
        
        
        double costRoute(
            const vector<vector<int>>& distanceMatrix, 
            const vector<vector<double>>& slopeMatrix, 
            const MST& spanning_tree,
            const vector<int>& readyTimes, 
            const vector<int>& dueTimes, 
            const vector<int>& serviceTimes, 
            const int& capacity, 
            const vector<int>& demands,
            const vector<double>& temperatures,
            const vector<double>& rainfall);
        
        /*
        void simulateRouteTimeline(const vector<vector<int>>& distanceMatrix, 
            const vector<vector<double>>& slopeMatrix, 
            const mst& spanning_tree,
            const vector<int>& readyTimes, 
            const vector<int>& dueTimes, 
            const vector<int>& serviceTimes, 
            const int& capacity, 
            const vector<int>& demands,
            const vector<double>& temperatures,
            const vector<double>& rainfall);
        */
        
        void simulateRouteTimelineMST(const vector<vector<int>>& distanceMatrix, 
            const vector<vector<double>>& slopeMatrix, 
            const MST& spanning_tree,
            const vector<int>& readyTimes, 
            const vector<int>& dueTimes, 
            const vector<int>& serviceTimes, 
            const int& capacity, 
            const vector<int>& demands,
            const vector<double>& temperatures,
            const vector<double>& rainfall);
            
        /*
        double costRoute(
            const vector<vector<int>>& distanceMatrix,
            const vector<vector<double>>& slopeMatrix,
            const mst& spanning_tree,
            const vector<int>& ready_times,
            const vector<int>& due_times,
            const vector<int>& service_times,
            int vehicle_capacity,
            const vector<int>& demands,
            const vector<double>& temperatures,
            const vector<double>& rainfall,
            const vector<int>& proposedRoute  // <- new param
        ) const;
        */
        
        /*
        double costRouteAdaptive(
            const vector<vector<int>>& distanceMatrix,
            const vector<vector<double>>& slopeMatrix,
            const mst& spanning_tree,
            const vector<int>& readyTimes,
            const vector<int>& dueTimes,
            const vector<int>& serviceTimes,
            const int& capacity,
            const vector<int>& demands,
            const vector<double>& temperatures,
            const vector<double>& rainfall,
            double w_distance,
            double w_lateness,
            double w_capacity);
        

    */
    
        vector<SoCEntry> getSoCDetail() const;
        // lowest charge (fraction of a full battery) at any minute of the last simulation,
        // kept even when the per-minute detail is off
        double getMinSoC() const { return min_soc; }
        
        int getCapacity();
        int getRouteFeasibility() const;
        
        Route& operator=(const Route& other) ; // assignment operator
        void setRoute(const vector<int>& new_route) ; // set the route
        vector<int> getRoute() const;
        vector<int>& getRoute();
        
        int getRoute(int s) const;
        int& getRoute(int s);
                
        int getTotalLoad() const;
        int getTotalDistance() const;
        int getEndTime() const;
        
        double hillclimbRoute(const vector<vector<int>>& distanceMatrix, 
            const vector<vector<double>>& slopeMatrix, 
            const MST& spanning_tree,
            const vector<int>& readyTimes, 
            const vector<int>& dueTimes, 
            const vector<int>& serviceTimes, 
            const int& capacity, 
            const vector<int>& demands,
            const vector<double>& temperatures,
            const vector<double>& rainfall,
            double w_distance, 
            double w_lateness, 
            double w_capacity);
        
        double twoOptSearch(const vector<vector<int>>& distanceMatrix,
            const vector<vector<double>>& slopeMatrix,
            const MST& spanning_tree,
            const vector<int>& readyTimes,
            const vector<int>& dueTimes,
            const vector<int>& serviceTimes,
            const int& capacity,
            const vector<int>& demands,
            const vector<double>& temperatures,
            const vector<double>& rainfall,
            bool shuffle_order,
            int max_no_improvement);
                        
        void display();
        void display() const;
        string getStr();
        int addStore(int store) ;
        int addStore(int store, int position) ;
        int removeStore(int store) ;
            
        double getDistance();
        double getFinalSoC();
        void logDetailedRoute(const string& filename,
            const vector<vector<int>>& distanceMatrix, 
            const vector<vector<double>>& slopeMatrix, 
            const MST& spanning_tree,
            const vector<int>& readyTimes, 
            const vector<int>& dueTimes, 
            const vector<int>& serviceTimes,
            const vector<int>& demands,
            const vector<double>& temperatures,
            const vector<double>& rainfall);
            
        int getTotalLoad();
        int getTotalLate();
        const std::vector<int>& getLateFlags() const { return late_flags; }
        const std::vector<int>& getLatenessPerStop() const { return lateness_per_stop; }
        const std::vector<int>& getEarlinessPerStop() const { return earliness_per_stop; }
        
        void setLatenessPenaltyMultiplier(double lpm);
        double getLatenessPenaltyMultiplier();
        
        void setCapacityPenaltyMultiplier(double cpm);
        double getCapacityPenaltyMultiplier();
};

