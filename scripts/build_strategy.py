"""Build the Strategy Explorer's data: every race lap (not just clean ones) and every pit stop,
for the races already in data/laps.csv.gz (except EXCLUDE below), all from FastF1.

    uv run --group data python scripts/build_strategy.py              # races not built yet
    uv run --group data python scripts/build_strategy.py --rebuild    # all races again

Signs in like build_data.py (.streamlit/secrets.toml). Each race is saved to
data/.strategy_parts/ as soon as it's loaded, so a hung or interrupted run loses nothing:
rerun and it carries on. The final files are assembled from the parts.

Outputs
-------
data/race_laps.csv.gz  one row per driver per race lap, every lap FastF1 has (lap 1, in/out
                       laps, safety car laps, slow laps included):
                       track, season, date, driver, team, lap, position, lap_time, s1, s2, s3 (s),
                       compound (FastF1's name: Soft ... Hypersoft, Intermediate, Wet, Unknown),
                       compound_rel (Soft / Medium / Hard for the weekend's three dry compounds,
                       so 2018's absolute names line up with 2019+), stint, tyre_life (laps on the
                       set incl. laps run before the race), fresh_tyre, pit_in, pit_out (FastF1
                       PitInTime / PitOutTime on this lap), track_status (FastF1 codes seen during
                       the lap: 1 green, 2 yellow, 4 SC, 5 red, 6 VSC, 7 VSC ending; read it as text),
                       yellow, sc, vsc, red_flag (the same codes as True / False), is_clean
                       (the lap is in laps.csv.gz), is_accurate (FastF1's IsAccurate)
data/pit_stops.csv     one row per pit stop, from FastF1's PitInTime (in-lap) and the PitOutTime
                       that follows: track, season, driver, stop (1, 2, ...), lap (in-lap number),
                       pit_in_s, pit_out_s (session time, s), pit_lane_s (out - in: time from pit
                       entry to pit exit timing lines, stationary time included), compound_before,
                       compound_after, tyre_change (False when the car went back out on the same set:
                       same compound, tyre life carrying on), under (green / sc / vsc / red: track status on
                       the in-lap), kind (stop; red_flag when the car came in during a red flag)
                       Pit entries with no exit (retired in the pits) and pit-lane starts are not
                       stops; they are flagged in race_laps (pit_in on the last lap / pit_out on lap 1).
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import fastf1
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_data import CACHE, DATA, load_with_wait, sign_in_from_secrets  # noqa: E402
from f1data import TRACKS, compound_name, pick_clean, setup_cache  # noqa: E402

PARTS = DATA / ".strategy_parts"
DRY = ["Hypersoft", "Ultrasoft", "Supersoft", "Soft", "Medium", "Hard", "Superhard"]   # softest first
LAP_COLS = ["track", "season", "date", "driver", "team", "lap", "position", "lap_time", "s1", "s2", "s3",
            "compound", "compound_rel", "stint", "tyre_life", "fresh_tyre", "pit_in", "pit_out",
            "track_status", "is_clean", "is_accurate"]
STOP_COLS = ["track", "season", "driver", "stop", "lap", "pit_in_s", "pit_out_s", "pit_lane_s",
             "compound_before", "compound_after", "tyre_change", "under", "kind"]

# races left out because FastF1's own timing is broken there (checked against Jolpica, 2026-12-04)
EXCLUDE = {
    ("Austria", 2020): "3-5 laps missing mid-race, so pit stops sit 4-10 laps early",
    ("Mexico", 2026): "timing ends at lap 56 of 71",
    ("China", 2018): "tyre data out of step with the pit stops",
    ("Miami", 2025): "no tyre data for laps 1-24",
}

log = logging.getLogger("build_strategy")


def secs(td: pd.Series) -> pd.Series:
    return td.dt.total_seconds().round(3)


def relative_compounds(compounds: pd.Series) -> dict[str, str]:
    """Map a race's dry compounds onto Soft / Medium / Hard. From 2019 FastF1 already reports
    them that way. In 2018 Pirelli brought three of seven named compounds per race; ordered softest
    first they are that weekend's Soft, Medium, Hard. Wet tyres and Unknown keep their names."""
    used = [c for c in DRY if c in set(compounds)]
    rel = {c: c for c in set(compounds)}
    if set(used) <= {"Soft", "Medium", "Hard"}:
        return rel
    names = ["Soft", "Medium", "Hard"] if len(used) == 3 else None
    if names is None:   # only two of the three seen: can't tell which slot is missing
        log.warning("only %s used: compound_rel left as the absolute name", used)
        return rel
    rel.update(dict(zip(used, names)))
    return rel


def tyre_changed(compound_in, life_in, stint_in, compound_out, life_out, stint_out) -> bool:
    """Were the tyres changed at a stop? FastF1 starts a new Stint at almost every pit stop, even when the
    car went back out on the same set (e.g. a safety-car stop or a drive-through). The same set shows up as
    the same compound with its tyre life carrying on (out-lap life = in-lap life + 1); with no tyre life,
    as the same compound and the same stint."""
    if compound_in != compound_out:
        return True
    if pd.notna(life_in) and pd.notna(life_out):
        return int(life_out) != int(life_in) + 1
    return stint_in != stint_out


def race_tables(session, track: str, season: int, date: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    laps = session.laps
    clean = pick_clean(session)
    teams = session.results.set_index("Abbreviation")["TeamName"] if len(session.results) else pd.Series(dtype=str)

    out = pd.DataFrame({
        "track": track, "season": season, "date": date,
        "driver": laps.Driver.values,
        "team": laps.Team.fillna(laps.Driver.map(teams)).values,
        "lap": laps.LapNumber.astype(int).values,
        "position": laps.Position.values,
        "lap_time": secs(laps.LapTime).values,
        "s1": secs(laps.Sector1Time).values, "s2": secs(laps.Sector2Time).values,
        "s3": secs(laps.Sector3Time).values,
        "compound": laps.Compound.map(compound_name).values,
        "stint": laps.Stint.values,
        "tyre_life": laps.TyreLife.values,
        "fresh_tyre": laps.FreshTyre.values,
        "pit_in": laps.PitInTime.notna().values,
        "pit_out": laps.PitOutTime.notna().values,
        "track_status": laps.TrackStatus.fillna("").astype(str).values,
        "is_clean": laps.index.isin(clean.index),
        "is_accurate": laps.IsAccurate.values,
    })
    out["compound_rel"] = out.compound.map(relative_compounds(out.compound))
    out = out.sort_values(["driver", "lap"], ignore_index=True)

    # pit stops: an in-lap (PitInTime) followed by that driver's next lap with a PitOutTime
    stops = []
    raw = laps.sort_values(["Driver", "LapNumber"])
    for drv, d in raw.groupby("Driver", sort=False):
        d = d.reset_index(drop=True)
        for i in np.flatnonzero(d.PitInTime.notna().to_numpy()):
            if i + 1 >= len(d) or pd.isna(d.PitOutTime.iloc[i + 1]):
                continue   # went into the pits and didn't come out: a retirement, not a stop
            inlap, outlap = d.iloc[i], d.iloc[i + 1]
            status = str(inlap.TrackStatus or "")
            under = "red" if "5" in status else "sc" if "4" in status else "vsc" if ("6" in status or "7" in status) else "green"
            before, after = compound_name(inlap.Compound), compound_name(outlap.Compound)
            stops.append({
                "track": track, "season": season, "driver": drv, "lap": int(inlap.LapNumber),
                "pit_in_s": inlap.PitInTime.total_seconds(), "pit_out_s": outlap.PitOutTime.total_seconds(),
                "compound_before": before, "compound_after": after,
                "tyre_change": tyre_changed(before, inlap.TyreLife, inlap.Stint, after, outlap.TyreLife, outlap.Stint),
                "under": under, "kind": "red_flag" if under == "red" else "stop",
            })
    stops = pd.DataFrame(stops, columns=[c for c in STOP_COLS if c != "stop"])
    if len(stops):
        stops["pit_lane_s"] = (stops.pit_out_s - stops.pit_in_s).round(3)
        stops["pit_in_s"] = stops.pit_in_s.round(3)
        stops["pit_out_s"] = stops.pit_out_s.round(3)
        stops = stops.sort_values(["driver", "lap"], ignore_index=True)
        stops["stop"] = stops.groupby("driver").cumcount() + 1
    return out[LAP_COLS], stops.reindex(columns=STOP_COLS)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rebuild", action="store_true", help="rebuild races already in data/.strategy_parts")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    log.setLevel(logging.INFO)
    logging.getLogger("build_data").setLevel(logging.INFO)
    fastf1.set_log_level("ERROR")
    setup_cache(CACHE)

    # the races the app already has laps for; double-header seasons use the first race (as laps.csv.gz)
    have = pd.read_csv(DATA / "laps.csv.gz", usecols=["track", "season"]).drop_duplicates()
    grid = pd.read_csv(DATA / "grid_results.csv", usecols=["track", "season", "date"])
    races = (grid.merge(have).groupby(["track", "season"], as_index=False).date.min()
             .sort_values(["season", "date"], ascending=[False, True], ignore_index=True))
    races = races[[(t, s) not in EXCLUDE for t, s in zip(races.track, races.season)]].reset_index(drop=True)

    PARTS.mkdir(parents=True, exist_ok=True)
    sign_in_from_secrets()
    for r in races.itertuples():
        part = PARTS / f"{r.track}_{r.season}"
        if part.with_suffix(".laps.pkl").exists() and not args.rebuild:
            continue
        try:
            laps, stops = race_tables(load_with_wait(r.season, r.date), r.track, r.season, r.date)
        except Exception as exc:
            log.warning("strategy %s %s: %s", r.track, r.season, exc)
            continue
        stops.to_pickle(part.with_suffix(".stops.pkl"))
        laps.to_pickle(part.with_suffix(".laps.pkl"))   # written last: marks the race as done
        log.info("strategy %s %s: %d laps, %d stops", r.track, r.season, len(laps), len(stops))

    # assemble, in the app's track order, newest season first
    laps, stops = [], []
    for r in races.itertuples():
        part = PARTS / f"{r.track}_{r.season}"
        if part.with_suffix(".laps.pkl").exists():
            laps.append(pd.read_pickle(part.with_suffix(".laps.pkl")))
            stops.append(pd.read_pickle(part.with_suffix(".stops.pkl")))
    laps, stops = pd.concat(laps, ignore_index=True), pd.concat([s for s in stops if len(s)], ignore_index=True)
    # re-derive tyre_change from the laps (in-lap and out-lap compound / tyre life), so parts saved by older
    # versions of this script follow the current rule
    key = ["track", "season", "driver", "lap"]
    cols = key + ["compound", "tyre_life", "stint"]
    inlap = stops[key].merge(laps[cols], on=key, how="left")
    outlap = stops[key].assign(lap=stops.lap + 1).merge(laps[cols], on=key, how="left")
    stops["tyre_change"] = [tyre_changed(*v) for v in zip(inlap.compound, inlap.tyre_life, inlap.stint,
                                                          outlap.compound, outlap.tyre_life, outlap.stint)]

    def ordered(df, keys):
        df = df.assign(order=df.track.map(TRACKS.index))
        return df.sort_values(["order", "season", *keys], ascending=[True, False, *[True] * len(keys)],
                              kind="stable").drop(columns="order")

    laps = ordered(laps, ["driver", "lap"])
    ts = laps.track_status.fillna("").astype(str)
    flags = {"yellow": ts.str.contains("2"), "sc": ts.str.contains("4"),
             "vsc": ts.str.contains("6|7"), "red_flag": ts.str.contains("5")}
    at = laps.columns.get_loc("track_status") + 1
    for i, (name, col) in enumerate(flags.items()):
        laps.insert(at + i, name, col)
    laps["position"] = laps.position.astype("Int64")
    laps["stint"] = laps.stint.astype("Int64")
    laps["tyre_life"] = laps.tyre_life.astype("Int64")
    laps.to_csv(DATA / "race_laps.csv.gz", index=False, compression={"method": "gzip", "mtime": 0})
    ordered(stops, ["driver", "stop"]).to_csv(DATA / "pit_stops.csv", index=False)
    built = set(map(tuple, laps[["track", "season"]].drop_duplicates().to_numpy()))
    missing = [f"{t} {s}" for t, s in races[["track", "season"]].itertuples(index=False) if (t, s) not in built]
    print(f"\nrace_laps: {len(built)} races, {len(laps):,} laps "
          f"({(DATA / 'race_laps.csv.gz').stat().st_size / 1e6:.1f} MB); pit_stops: {len(stops):,} stops")
    if missing:
        print("Not built:", ", ".join(missing))
    print("Excluded:", "; ".join(f"{t} {s} ({why})" for (t, s), why in EXCLUDE.items()))


if __name__ == "__main__":
    main()
