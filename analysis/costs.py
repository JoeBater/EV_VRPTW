"""Operational cost model for exp2 plans (review priority 4).

A modest model, not total cost of ownership: what a day of deliveries costs to run, so planning
strategies can be compared on a common basis. Every figure is a placeholder to be agreed; change
them in CostParams (or pass your own) and re-run the report.
"""
from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class CostParams:
    van_day: float = 45.0             # £ per van per working day it is on the fleet (lease, insurance)
    van_hire_day: float = 90.0        # £ for a van hired for one day only (day-ahead recovery)
    driver_hour: float = 18.0         # £ per driver-hour, on-costs included
    electricity_kwh: float = 0.30     # £ per kWh charged at the depot
    rapid_kwh: float = 0.75           # £ per kWh at a public rapid charger (top-up when below reserve)
    topup_minutes: float = 30.0       # driver time lost to a top-up
    topup_kwh: float = 8.0            # kWh added by a top-up (20% of a 40 kWh battery)
    late_stop: float = 25.0           # £ per stop more than 5 min late (failed or rearranged delivery)


def day_costs(eval_df: pd.DataFrame, p: CostParams = CostParams()) -> pd.DataFrame:
    """Adds per-day cost columns to exp2_eval rows. vans = routes the plan uses (the fleet that day)."""
    d = eval_df.copy()
    d["cost_vans"] = d["routes"] * p.van_day
    d["cost_driver"] = d["driver_min"] / 60.0 * p.driver_hour
    d["cost_energy"] = d["kwh"] * p.electricity_kwh
    d["cost_topup"] = d["below_reserve_routes"] * (p.topup_minutes / 60.0 * p.driver_hour + p.topup_kwh * p.rapid_kwh)
    d["cost_late"] = d["stops_late_over_5"] * p.late_stop
    d["cost_total"] = d[["cost_vans", "cost_driver", "cost_energy", "cost_topup", "cost_late"]].sum(axis=1)
    return d


def cost_per_delivery(days: pd.DataFrame, stores: int) -> float:
    """£ per successful delivery (stops no more than 5 min late) over the given days."""
    delivered = (stores - days["stops_late_over_5"]).sum()
    return days["cost_total"].sum() / delivered if delivered > 0 else float("nan")


def day_ahead_swap(base: pd.DataFrame, backup: pd.DataFrame, p: CostParams = CostParams()) -> pd.DataFrame:
    """Run the base plan, but on days it would fail switch to the backup plan (more vans), hiring
    the extra vans for the day. Needs a day-ahead forecast good enough to know which days fail."""
    b = base.set_index(["month", "day"])
    k = backup.set_index(["month", "day"]).reindex(b.index)
    swap = b["good"] == 0
    out = b.copy()
    out.loc[swap] = k.loc[swap]
    extra = (k["routes"] - b["routes"]).clip(lower=0)
    out.loc[swap, "cost_total"] = (k.loc[swap, "cost_total"] - extra[swap] * p.van_day
                                   + extra[swap] * p.van_hire_day)
    out["swapped"] = swap.astype(int)
    return out.reset_index()
