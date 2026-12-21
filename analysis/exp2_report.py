"""Summarise exp2: the value of re-planning (P2), reliability by season (P3) and cost (P4).

Reads results/solutions/exp2_<scale>[_ring]/<benchmark>/<city>/exp2_eval.csv and exp2_plans.csv
and writes tables to results/exp2[_ring]/:

  models.csv       per benchmark and model, averaged over cities: distance, vans, good days,
                   failures by severity, energy, and the extra vans recovery needed
  regret.csv       per benchmark and model, against TW (best year-long model): extra failures
  differences.csv  how much each plan differs from F0, with the F+ control for comparison
  seasons.csv      per model and season: median / 90th / 95th percentile kWh, lowest charge,
                   failure frequency by severity
  costs.csv        £ per successful delivery per model, at the reliability target

Usage (from the repo root):  python -m analysis.exp2_report [--ring|--mst] [--reliability 0.95]
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from analysis.costs import CostParams, cost_per_delivery, day_ahead_swap, day_costs

BASE_MODELS = ["F0", "F+", "T", "W", "TW"]
SEASONS = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
           6: "summer", 7: "summer", 8: "summer", 9: "autumn", 10: "autumn", 11: "autumn"}


def load(root: Path):
    evals, plans = [], []
    for f in sorted(root.glob("*/*/exp2_eval.csv")):
        evals.append(pd.read_csv(f))
        plans.append(pd.read_csv(f.with_name("exp2_plans.csv")))
    if not evals:
        raise SystemExit(f"no exp2 results under {root}")
    e = pd.concat(evals, ignore_index=True)
    e["season"] = e["month"].map(SEASONS)
    e["late_band"] = pd.cut(e["worst_late_min"], [-1, 0, 5, 30, np.inf],
                            labels=["on time", "1-5 min", "5-30 min", ">30 min"])
    return e, pd.concat(plans, ignore_index=True)


def load_phase(root: Path, suffix: str):
    """Phase 2/3 rows (exp2_eval_<suffix>.csv), or None if that phase has not been run."""
    files = sorted(root.glob(f"*/*/exp2_eval_{suffix}.csv"))
    if not files:
        return None
    e = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    e["season"] = e["month"].map(SEASONS)
    e["late_band"] = pd.cut(e["worst_late_min"], [-1, 0, 5, 30, np.inf],
                            labels=["on time", "1-5 min", "5-30 min", ">30 min"])
    return e


def scenario_days(root: Path) -> pd.DataFrame:
    rows = []
    for f in sorted(root.glob("*/*/exp2_days.csv")):
        d = pd.read_csv(f)
        d["benchmark"], d["city"] = f.parent.parent.name, f.parent.name
        rows.append(d)
    return pd.concat(rows, ignore_index=True)


def failure_shares(g: pd.DataFrame) -> pd.Series:
    return pd.Series({
        "good_share": g["good"].mean(),
        "late_1_5": (g["late_band"] == "1-5 min").mean(),
        "late_5_30": (g["late_band"] == "5-30 min").mean(),
        "late_over_30": (g["late_band"] == ">30 min").mean(),
        "below_reserve": (g["below_reserve_routes"] > 0).mean(),
        "depleted": (g["depleted_routes"] > 0).mean(),
    })


def recovery(plans: pd.DataFrame, target: float) -> pd.DataFrame:
    """Extra vans each model needed to reach the target share of good days (NaN: not reached)."""
    p = plans.copy()
    p["share"] = p["good_days"] / p["judged_days"]
    rows = []
    for (b, c, model), g in p.groupby(["benchmark", "city", "model"]):
        ok = g[g["share"] >= target]
        rows.append({"benchmark": b, "city": c, "model": model,
                     "extra_vans": ok["extra_vans"].min() if len(ok) else np.nan})
    return pd.DataFrame(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    net = ap.add_mutually_exclusive_group()
    net.add_argument("--ring", action="store_true", default=True)
    net.add_argument("--mst", action="store_true")
    ap.add_argument("--reliability", type=float, default=0.95)
    ap.add_argument("--results", default="results")
    a = ap.parse_args(argv)
    suffix = "" if a.mst else "_ring"
    root = Path(a.results) / "solutions" / f"exp2_5{suffix}"
    out = Path(a.results) / f"exp2{suffix}"
    out.mkdir(parents=True, exist_ok=True)

    e, plans = load(root)
    e = day_costs(e)
    base = e[e["plan"].isin(BASE_MODELS)]

    # P2: models, averaged over cities
    fail = base.groupby(["benchmark", "plan"]).apply(failure_shares, include_groups=False)
    energy = base.groupby(["benchmark", "plan"]).agg(kwh_median=("kwh", "median"), routes=("routes", "mean"),
                                                     distance_km=("distance_m", lambda s: s.mean() / 1000))
    rec = recovery(plans[plans["model"].isin(["F0", "T", "TW"])], a.reliability)
    rec_s = rec.groupby(["benchmark", "model"]).agg(
        recovery_vans_mean=("extra_vans", "mean"),
        cities_not_recovered=("extra_vans", lambda s: int(s.isna().sum())))
    rec_s.index = rec_s.index.set_names(["benchmark", "plan"])
    models = fail.join(energy).join(rec_s)
    models.to_csv(out / "models.csv")

    # regret against TW, per benchmark
    tw = models.xs("TW", level="plan")
    regret = models[["good_share", "late_5_30", "late_over_30", "below_reserve", "depleted", "distance_km"]].copy()
    for col in regret.columns:
        regret[col] = regret[col] - tw[col].reindex(regret.index.get_level_values(0)).values
    regret.to_csv(out / "regret.csv")

    # how much plans differ from F0 (F+ is the control: what extra search alone changes)
    diffs = plans[plans["extra_vans"] == 0].groupby(["benchmark", "plan"])[
        ["pairs_changed", "stores_moved", "arcs_kept", "load_climb_kgm"]].mean()
    diffs.to_csv(out / "differences.csv")

    # P3: seasons
    seasons = base.groupby(["plan", "season"]).apply(lambda g: pd.concat([
        pd.Series({"kwh_median": g["kwh"].median(), "kwh_p90": g["kwh"].quantile(0.9),
                   "kwh_p95": g["kwh"].quantile(0.95), "min_soc_median": g["min_soc"].median(),
                   "min_soc_p5": g["min_soc"].quantile(0.05)}),
        failure_shares(g)]), include_groups=False)
    seasons.to_csv(out / "seasons.csv")

    # P4: £ per successful delivery, for each model's cheapest variant that reaches the target,
    # and a day-ahead swap to the recovery plan on the days the base plan fails
    stores = {b: int(b[b.find("_") + 1:]) if "_" in b else 100 for b in e["benchmark"].unique()}
    rows = []
    for (b, c), g in e.groupby(["benchmark", "city"]):
        for model in ["F0", "T", "TW"]:
            variants = [model] + sorted([p for p in g["plan"].unique() if p.startswith(model + "+")],
                                        key=lambda s: int(s.split("+")[1]))
            chosen = None
            for v in variants:
                days = g[g["plan"] == v]
                if days["good"].mean() >= a.reliability:
                    chosen = v
                    break
            fixed = g[g["plan"] == (chosen or variants[-1])]
            row = {"benchmark": b, "city": c, "model": model, "plan_used": chosen or variants[-1],
                   "reaches_target": chosen is not None,
                   "gbp_per_delivery": cost_per_delivery(fixed, stores[b]),
                   "gbp_per_day": fixed["cost_total"].mean()}
            if len(variants) > 1:
                swap = day_ahead_swap(g[g["plan"] == model], g[g["plan"] == variants[-1]])
                row["swap_gbp_per_delivery"] = cost_per_delivery(swap, stores[b])
                row["swap_days"] = int(swap["swapped"].sum())
                row["swap_good_share"] = swap["good"].mean()
            rows.append(row)
    costs = pd.DataFrame(rows)
    costs.to_csv(out / "costs.csv", index=False)

    # phase 2: monthly plans against the year-long TW
    monthly = load_phase(root, "monthly")
    if monthly is not None:
        monthly = day_costs(monthly)
        monthly["plan"] = "TWm"
        both = pd.concat([e[e["plan"].isin(["F0", "TW"])], monthly], ignore_index=True)
        m = both.groupby(["benchmark", "plan"]).apply(failure_shares, include_groups=False).join(
            both.groupby(["benchmark", "plan"]).agg(
                routes=("routes", "mean"), distance_km=("distance_m", lambda s: s.mean() / 1000),
                kwh_median=("kwh", "median"), gbp_per_day=("cost_total", "mean")))
        m["gbp_per_delivery"] = [cost_per_delivery(g, stores[b])
                                 for (b, _), g in both.groupby(["benchmark", "plan"])]
        m.to_csv(out / "monthly.csv")
        print("Phase 2, monthly plans (TWm) against F0 and TW:")
        print(m.round(3).to_string(), "\n")

    # phase 3: perfect forecast against every plan on the same scenario days
    pf = load_phase(root, "pf")
    if pf is not None:
        pf = day_costs(pf)
        pf["plan"] = "PF"
        key = ["benchmark", "city", "month", "day"]
        days = scenario_days(root)
        others = [e]
        if monthly is not None:
            others.append(monthly)
        same = pd.concat(others, ignore_index=True).merge(pf[key].drop_duplicates(), on=key)
        same = same[same["plan"].isin(BASE_MODELS + ["TWm"])]
        f = pd.concat([same, pf], ignore_index=True).merge(days, on=key, how="left")

        def summary(g):
            w = g["weight_days"]
            return pd.Series({
                "days": len(g),
                "good_share": g["good"].mean(),
                "good_share_weighted": np.average(g["good"], weights=w),
                "worst_late_mean": g["worst_late_min"].mean(),
                "below_reserve": (g["below_reserve_routes"] > 0).mean(),
                "routes": g["routes"].mean(),
                "distance_km": g["distance_m"].mean() / 1000,
                "gbp_per_day_weighted": np.average(g["cost_total"], weights=w),
            })
        fc = f.groupby(["benchmark", "plan"]).apply(summary, include_groups=False)
        fc.to_csv(out / "forecast.csv")
        print("Phase 3, perfect forecast (PF) against the other plans on the same scenario days:")
        print(fc.round(3).to_string(), "\n")

    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 20)
    print(f"{len(e['city'].unique())} cities, {len(e['benchmark'].unique())} benchmarks -> {out}\n")
    print(models.round(3).to_string(), "\n")
    print(costs.groupby(["benchmark", "model"])[["gbp_per_delivery", "reaches_target"]].mean().round(3).to_string())
    print(f"\nCost parameters (placeholders): {CostParams()}")


if __name__ == "__main__":
    main()
