"""F1 Circuit Explorer: Streamlit prototype covering every circuit on the 2026 F1 calendar.

All data comes from FastF1, pre-built into ./data by scripts/build_data.py: grid
history, track outlines and every clean race lap since 2018 (data/laps.csv.gz). The
app itself never calls FastF1, so it needs no credentials and no network access.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from f1data import COMPOUNDS, TRACK_LABEL, TRACKS

st.set_page_config(page_title="F1 Circuit Explorer", page_icon="🏁", layout="wide")

DATA = Path(__file__).parent / "data"
GRID_SLOTS = 22
GRID_H = 360            # grid chart height (px); the sorted list beside it is sized to match
METRICS = {"win": "Win %", "podium": "Podium %", "finish": "Avg finish"}
SECTORS = {0: "Full lap", 1: "Sector 1", 2: "Sector 2", 3: "Sector 3"}

# palette (validated categorical slots + one-hue blue ramp)
BLUE, ORANGE, F1_RED = "#2a78d6", "#eb6834", "#e10600"
SEQ_LO, SEQ_HI = (205, 226, 251), (13, 54, 107)
# High-contrast sector colors (matching F1 official style, distinct from the red start/finish marker)
SECTOR_COLORS = {
    1: "#FF4D8D",  # Pink / Magenta (Sector 1)
    2: "#F5C518",  # Yellow (Sector 2)
    3: "#38BDF8",  # Sky Blue (Sector 3)
}
ASPHALT, PAINT, MUTED = "#3b3b39", "#f4f4f0", "#898781"
GAIN, LOSS = "#1a9e5c", "#d93a2b"   # faster / slower than the field
# one colour per compared driver: violet + teal stay clear of the tyre (red/yellow/white), sector (pink/yellow/
# sky blue) and field (blue) colours in both themes; more than two curves gets too busy
DRIVER_COLORS = ["#8b5cf6", "#14b8a6"]
MAX_DRIVERS = len(DRIVER_COLORS)
MIN_CURVE_LAPS = 15      # fewer field laps than this on a tyre: bars only, no smoothed curve

HELP = {
    "grid": "A map of the starting grid. Each slot is coloured by how drivers starting there "
            "have done at this track (win %, podium % or average finish; pick one under the map). "
            "Darker = better. The small +/− in each slot's corner is how many places the slot moves "
            "when the grid is sorted by that metric (ties keep grid order; blank = no change). "
            "Drivers picked in the top bar get an outline and name tag on the slot they started from "
            "in the selected season. Click a slot to see its details.",
    "segment": "The track is split into its three official timing sectors. Click a sector on the "
               "map, or use the segment and tyre selector, to update the charts below.",
    "dist": "Bars and the blue curve show every clean race lap for the selected season. "
            f"Pick up to {MAX_DRIVERS} drivers in the top bar to overlay their own curves, each in its own "
            "colour; left of the field = faster. The tyre filter keeps only laps on that compound (for the "
            "field and the drivers). Harder tyres are often run later in the race on less fuel, so they can "
            "look quicker than softer ones.",
    "strategy": "Tyre strategy at this track, from every race lap and FastF1's pit-stop timing. The season in the "
                "top bar is the focused year for tyre wear and driver stints; the KPI boxes cover every season. Pit stops "
                "count racing stops incl. drive-through / stop-go penalties, not red-flag stops. "
                "Highlight a tyre to pick it out in all three charts.",
    "composition": "Share of each season's clean race laps run on each compound. 2018's named compounds (Hypersoft … "
                   "Hard) are mapped to each weekend's Soft / Medium / Hard so seasons compare like for like. Click a "
                   "colour to highlight that tyre everywhere; click it again to clear.",
    "wear": "How much slower each lap on a set of tyres is than that set's first 3 laps (0 s), against the set's "
            "tyre life (laps it has run, including any before the race), per compound, for the focused year. "
            "Stints are split into two curves inside each panel: coloured = sets fitted after a pit stop (real tyre "
            "wear; rated once at least 5 stints contribute) and grey = sets from the race start. Uses green-flag laps only (no lap 1, pit in/out laps, or laps "
            "under a safety car, VSC, yellow or red flag) within 107 % of the driver's own best lap of the race. "
            "The fuel slider adds back the fuel-burn gain per lap (default 0.03 s/lap; set it to 0 for raw "
            "stopwatch times). Lines show the median where at least 3 cars reached that tyre life; picked drivers appear as "
            "markers (filled = after a stop, hollow = race start).",
    "stints": "Each driver's stints in the focused year, in finishing order. A stint ends at every pit stop, "
              "including stops under a red flag (red diamond), even when the car went back out on the same tyres. Click a "
              "driver's bar to add or remove them from the comparison.",
}

# the sticky top bar needs a solid background in the active theme
PAGE_BG = "#0e1117" if st.context.theme.type == "dark" else "#ffffff"

st.markdown(
    f"""
    <style>
      .block-container {{ padding-top: 2.2rem; max-width: 1250px; }}
      /* top bar (track / season / drivers) stays in view while the page scrolls */
      div[data-testid="stLayoutWrapper"]:has(> .st-key-navbar), .st-key-navbar {{
        position: sticky; top: 3.75rem; z-index: 990; }}
      .st-key-navbar {{ background: var(--f1-page-bg, {PAGE_BG}); padding: 0.35rem 0 0.6rem;
        border-bottom: 3px solid {F1_RED}; }}
      h1.title {{ font-size: 1.9rem; margin: 0; }}
      .rule {{ border-top: 3px solid {F1_RED}; margin: 0.2rem 0 0.6rem; }}
      div[data-testid="stMetricValue"] {{ font-size: 1.6rem; }}
      .st-key-gap_faster div[data-testid="stMetricValue"] {{ color: {GAIN}; font-size: 1.35rem; }}
      .st-key-gap_slower div[data-testid="stMetricValue"] {{ color: {LOSS}; font-size: 1.35rem; }}
    </style>
    """,
    unsafe_allow_html=True,
)


# --------------------------------------------------------------------------- data
# st.cache_data keys on a function's own code and arguments only. Streamlit Cloud updates the code of the
# running app after a push, so cached data and results could outlive a change to a data file or a
# constant (P21/P22 showed "no race" after GRID_SLOTS went from 20 to 22). Clear the caches whenever
# the app code or any data file changes.
@st.cache_resource
def _cache_state() -> dict:
    return {"version": None}


def _source_version() -> tuple:
    here = Path(__file__).parent
    code = tuple((p.name, hashlib.sha1(p.read_bytes()).hexdigest()) for p in (Path(__file__), here / "f1data.py"))
    data = tuple((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in sorted(DATA.glob("*.csv*")))
    return code + data


_state, _version = _cache_state(), _source_version()
if _state["version"] != _version:
    if _state["version"] is not None:
        st.cache_data.clear()
    _state["version"] = _version


@st.cache_data
def load_data():
    names = ("grid_results", "track_map", "race_drivers")
    laps = pd.read_csv(DATA / "laps.csv.gz")
    return (*(pd.read_csv(DATA / f"{name}.csv") for name in names), laps)


GRID, TRACK_MAP, RACE_DRIVERS, LAPS = load_data()


@st.cache_data
def race_laps(track: str, season: int) -> pd.DataFrame:
    """Every clean lap of one race (pre-built)."""
    return LAPS[(LAPS.track == track) & (LAPS.season == season)].reset_index(drop=True)


@st.cache_data
def segment_laps(track: str, season: int, tyre: str = "All") -> pd.DataFrame:
    """The race's clean laps, optionally only those on one tyre compound."""
    laps = race_laps(track, season)
    return laps if tyre == "All" else laps[laps.compound == tyre].reset_index(drop=True)


def field_bins(track: str, season: int, metric: str, tyre: str = "All") -> tuple[np.ndarray, np.ndarray]:
    """The field's clean laps for one race as (time, weight); every lap counts once."""
    t = segment_laps(track, season, tyre)[metric].to_numpy(float)
    return t, np.ones_like(t)


def field_stat(track: str, season: int, metric: str, stat: str, tyre: str = "All") -> float:
    t = segment_laps(track, season, tyre)[metric]
    if t.empty:
        return np.nan
    return float(t.median() if stat == "median" else t.min())


def weighted_percentile(values: np.ndarray, weights: np.ndarray, q: list[float]) -> np.ndarray:
    order = np.argsort(values)
    cum = np.cumsum(weights[order]) / weights.sum() * 100
    return np.interp(q, cum, values[order])


@st.cache_data
def grid_stats(track: str, slots: int = GRID_SLOTS) -> pd.DataFrame:
    # `slots` is an argument (not just the global) so it is part of the cache key: st.cache_data only
    # hashes a function's code and arguments, so a running server kept serving 20-slot results (P21/P22
    # "no race") after GRID_SLOTS went from 20 to 22
    g = GRID[(GRID.track == track) & (GRID.grid.between(1, slots))]
    stats = g.groupby("grid").agg(
        races=("position", "size"),
        win=("position", lambda p: (p == 1).mean()),
        podium=("position", lambda p: (p <= 3).mean()),
        finish=("position", "mean"),
    )
    return stats.reindex(range(1, slots + 1))


def fmt_metric(metric: str, v: float) -> str:
    if pd.isna(v):
        return "–"
    return f"P{v:.1f}" if metric == "finish" else f"{v:.0%}"


def fmt_time(s: float, lap: bool) -> str:
    if pd.isna(s):
        return "–"
    if lap:
        return f"{int(s // 60)}:{s % 60:06.3f}"
    return f"{s:.3f}s"


def seq_color(t: float) -> str:
    t = float(np.clip(t, 0, 1))
    r, g, b = (round(lo + (hi - lo) * t) for lo, hi in zip(SEQ_LO, SEQ_HI))
    return f"rgb({r},{g},{b})"


def kde(values: np.ndarray, xs: np.ndarray, weights: np.ndarray | None = None) -> np.ndarray:
    """Gaussian KDE (Silverman bandwidth), returned as a density. `weights` lets binned data
    (bin time, lap count) stand in for the individual laps."""
    w = np.ones_like(values, dtype=float) if weights is None else np.asarray(weights, dtype=float)
    keep = ~np.isnan(values)
    values, w = values[keep], w[keep]
    n = w.sum()
    if n < 2:
        return np.zeros_like(xs)
    mean = (values * w).sum() / n
    std = np.sqrt((w * (values - mean) ** 2).sum() / n)
    bw = 1.06 * std * n ** (-1 / 5) or 0.05
    z = (xs[:, None] - values[None, :]) / bw
    return (w * np.exp(-0.5 * z**2)).sum(axis=1) / (n * bw * np.sqrt(2 * np.pi))


# --------------------------------------------------------------------------- strategy data
TYRE_ORDER = ["Soft", "Medium", "Hard", "Intermediate", "Wet", "Unknown"]
_DARK = st.context.theme.type == "dark"
TYRE_COLORS = {"Soft": "#e8402e", "Medium": "#f5c518", "Hard": "#f0f0ec" if _DARK else "#dcdbd4",
               "Intermediate": "#2fa84f", "Wet": "#2a78d6", "Unknown": "#55554f" if _DARK else "#a3a29b"}
TYRE_EDGE = "rgba(0,0,0,0)" if _DARK else "#8a8983"   # outline so the pale Hard tyre shows on a light page
HARD_LINE = "#f0f0ec" if _DARK else "#6f6e68"         # Hard wear curve: white on dark, grey on light
TYRE_LETTER = {"Soft": "S", "Medium": "M", "Hard": "H", "Intermediate": "I", "Wet": "W", "Unknown": "?"}
# races scripts/build_strategy.py leaves out (FastF1's own timing is broken there)
STRATEGY_EXCLUDED = {
    ("Austria", 2020): "laps are missing from the timing feed, so its pit stops sit on the wrong laps",
    ("Mexico", 2026): "the timing feed ends at lap 56 of 71",
    ("China", 2018): "the tyre data is out of step with the pit stops",
    ("Miami", 2025): "the timing feed has no tyre data for laps 1–24",
}


@st.cache_data
def load_strategy():
    laps = pd.read_csv(DATA / "race_laps.csv.gz", dtype={"track_status": str})
    return laps, pd.read_csv(DATA / "pit_stops.csv")


SLAPS, SSTOPS = load_strategy()


def _stint_compound(c: pd.Series) -> str:
    known = c[c != "Unknown"]
    return known.mode().iloc[0] if len(known) else "Unknown"


@st.cache_data
def strategy_tables(track: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Every race lap at one track with two numbers from FastF1's pit stops: `pstint`, the stint (a new one after
    every pit stop, red-flag stops included, whether or not the tyres were changed), and `tset`, the set of tyres
    (a new one only after a stop where the tyres were changed). Plus one row per stint."""
    laps = SLAPS[SLAPS.track == track].copy()
    stops = SSTOPS[SSTOPS.track == track]
    for col, st_ in (("pstint", stops), ("tset", stops[stops.tyre_change])):
        cuts = {k: np.sort(v.to_numpy()) for k, v in st_.groupby(["season", "driver"]).lap}
        laps[col] = 1
        for key, idx in laps.groupby(["season", "driver"]).groups.items():
            if key in cuts:   # laps after the n-th cut (in-lap) belong to number n + 1
                laps.loc[idx, col] = 1 + np.searchsorted(cuts[key], laps.loc[idx, "lap"].to_numpy(), side="left")
    stints = (laps.groupby(["season", "driver", "pstint"])
              .agg(start=("lap", "min"), end=("lap", "max"), compound=("compound_rel", _stint_compound))
              .reset_index())
    stints["laps"] = stints.end - stints.start + 1
    # did the stint start on fresh tyres? (first stint: yes; later: the stop before it changed tyres)
    changed = {(r.season, r.driver, r.lap): bool(r.tyre_change) for r in stops.itertuples()}
    prev_end = stints.groupby(["season", "driver"]).end.shift()
    stints["new_tyres"] = [True if pd.isna(e) else changed.get((s_, d, int(e)), True)
                           for s_, d, e in zip(stints.season, stints.driver, prev_end)]
    return laps, stints


# laps the wear chart uses: green-flag racing laps within 107 % of the driver's own best of the race. The
# race-wide 107 % cut of the clean laps would drop exactly the slow laps on worn tyres.
WEAR_CUT = 1.07
MIN_WEAR_STINTS = 5   # minimum after-stop stints required to publish a compound's headline wear rate


@st.cache_data
def wear_curves(track: str, season: int, fuel: float) -> dict:
    """Tyre wear per dry compound over the whole life of each set of tyres, split between sets fitted after a
    pit stop (`tset > 1`, real tyre wear) and sets from the race start (`tset == 1`, where opening traffic
    clearing dominates early laps). Every lap is relative to the mean of that set's first 3 usable laps;
    `fuel` s/lap is added back for every lap since the set was fitted (0.0 for raw stopwatch pace)."""
    laps, _ = strategy_tables(track)
    r = laps[(laps.season == season) & laps.compound_rel.isin(["Soft", "Medium", "Hard"])]
    green = (r.lap > 1) & ~r.pit_in & ~r.pit_out & (r.track_status == "1") & r.lap_time.notna() \
        & r.s1.notna() & r.s2.notna() & r.s3.notna() & r.tyre_life.notna()
    r = r[green]
    r = r[r.lap_time <= WEAR_CUT * r.groupby("driver").lap_time.transform("min")]
    # follow each set of tyres (`tset`), not each stint: a stop on the same tyres doesn't restart it
    fitted = laps.groupby(["season", "driver", "tset"]).lap.min().rename("start").reset_index()
    r = r.merge(fitted, on=["season", "driver", "tset"])
    r = r.sort_values(["driver", "tset", "lap"])
    r["life"] = r.tyre_life.astype(int)
    r["t_adj"] = r.lap_time + fuel * (r.lap - r.start)
    g = r.groupby(["driver", "tset"]).t_adj
    r["delta"] = r.t_adj - g.transform(lambda s: s.iloc[:3].mean())
    r = r[g.transform("size") >= 5].copy()     # too few laps on the set to show wear
    r["stint_type"] = np.where(r.tset == 1, "race_start", "after_stop")

    out = {"panels": {}, "drivers": {}}
    for c in ("Soft", "Medium", "Hard"):
        rc = r[r.compound_rel == c]
        panel = {}
        for kind in ("after_stop", "race_start"):
            sub = rc[rc.stint_type == kind]
            n_stints = int(sub[["driver", "tset"]].drop_duplicates().shape[0])
            if len(sub):
                agg = sub.groupby("life").delta.agg(med="median", n="size").reset_index()
                curve = agg[agg.n >= 3]
            else:
                curve = pd.DataFrame(columns=["life", "med", "n"])
            panel[kind] = {"curve": curve, "n_stints": n_stints}
        af = panel["after_stop"]
        panel["slope"] = (
            float(np.polyfit(af["curve"].life, af["curve"].med, 1)[0] * 10)
            if af["n_stints"] >= MIN_WEAR_STINTS and len(af["curve"]) >= 5
            else None
        )
        out["panels"][c] = panel
    out["drivers"] = {
        k: v[["tset", "stint_type", "life", "lap", "delta"]]
        for k, v in r.groupby(["driver", "compound_rel"])
    }
    return out


def wear_headline(panels: dict, season: int, raw: bool) -> str:
    """Short dynamic takeaway summarising rated after-a-stop compound wear for the focused race."""
    rated = [(c, p["slope"], p["after_stop"]["n_stints"])
             for c, p in panels.items() if p["slope"] is not None]
    prefix = "Without fuel correction, after a pit stop" if raw else "After a pit stop"
    if len(rated) >= 2:
        hi_c, hi_s, _ = max(rated, key=lambda x: x[1])
        lo_c, lo_s, _ = min(rated, key=lambda x: x[1])
        if hi_s > 0.15 and lo_s > 0.05 and hi_s / lo_s >= 1.4:
            ratio = hi_s / lo_s
            ratio_txt = f"{ratio:.1f}×" if ratio < 9.5 else f"{ratio:.0f}×"
            return f"{prefix}, {hi_c}s lose {hi_s:.1f} s per 10 laps — {ratio_txt} faster than {lo_c}s."
        if hi_s > 0.15:
            return f"{prefix}, {hi_c}s wear fastest ({hi_s:+.1f} s / 10 laps vs {lo_c}s at {lo_s:+.1f} s)."
        return f"{prefix}, pace stays flat across rated compounds ({hi_c}s {hi_s:+.1f} s, {lo_c}s {lo_s:+.1f} s / 10 laps)."
    if len(rated) == 1:
        c, s, n = rated[0]
        if s > 0.1:
            return f"{prefix}, {c}s lose {s:.1f} s per 10 laps ({n} stints); other compounds had too few post-stop stints to rate."
        return f"{prefix}, {c}s average {s:+.1f} s per 10 laps ({n} stints); other compounds had too few post-stop stints to rate."
    return f"Too few dry post-stop stints (need {MIN_WEAR_STINTS}+) to rate compound wear in {season}."


def is_finisher(status) -> bool:
    s = str(status)
    return s == "Finished" or s == "Lapped" or s.startswith("+")


# races run under a pit-stop rule of their own: kept out of the "standard rules" stop average
# (Qatar: max 18 laps per set of tyres in 2023, 25 in 2025)
RULE_SEASONS = {("Monaco", 2025): "2-stop rule", ("Qatar", 2023): "tyre-life limit",
                ("Qatar", 2025): "tyre-life limit"}


def yr_span(seasons) -> str:
    seasons = sorted(set(int(s) for s in seasons))
    return f"{seasons[0]}" if len(seasons) == 1 else f"{seasons[0]}–{seasons[-1]}"


@st.cache_data
def strategy_kpis(track: str) -> dict:
    """The four KPI boxes, over every season with strategy data at the track."""
    laps, stints = strategy_tables(track)
    dates = laps.groupby("season").date.first()
    # results of the same races (first race of a double-header season, as in the lap data)
    res = GRID[(GRID.track == track) & GRID.season.isin(dates.index) & GRID.date.isin(dates.values)]
    starters = res[~res.status.isin(["Did not start", "Withdrew"])]
    fin = starters[starters.status.map(is_finisher)]
    # racing stops incl. drive-throughs / stop-go penalties; red-flag stops don't count
    n_stops = SSTOPS[(SSTOPS.track == track) & (SSTOPS.kind == "stop")].groupby(["season", "driver"]).size()
    fin = fin.assign(stops=[int(n_stops.get(k, 0)) for k in zip(fin.season, fin.driver)])
    rule = fin.season.map(lambda s: (track, s) in RULE_SEASONS)
    clean = laps[laps.is_clean].compound_rel.value_counts(normalize=True)
    fin_keys = set(zip(fin.season, fin.driver))
    fin_stints = stints[[k in fin_keys for k in zip(stints.season, stints.driver)]]
    return {
        "span": yr_span(dates.index),
        "stops_std": fin.stops[~rule].mean(), "std_span": yr_span(fin.season[~rule]) if (~rule).any() else "",
        "stops_rule": fin.stops[rule].mean() if rule.any() else None,
        "rule_seasons": sorted(set(fin.season[rule])),
        "stops_by_season": fin.groupby("season").stops.mean().to_dict(),
        "tyre": clean.index[0] if len(clean) else "–", "tyre_pct": clean.iloc[0] * 100 if len(clean) else 0,
        "stint_med": fin_stints.laps.median(),
    }


def kpi_card(label: str, value: str, sub: str) -> None:
    with st.container(border=True, height="stretch"):
        st.markdown(f"<div style='color:{MUTED};font-size:0.9rem'>{label}</div>"
                    f"<div style='font-size:1.55rem;font-weight:700;line-height:1.3'>{value}</div>"
                    f"<div style='color:{MUTED};font-size:0.8rem;line-height:1.35'>{sub}</div>",
                    unsafe_allow_html=True)


def stint_figure(track: str, season: int, hl: str, picked: tuple, colors: tuple) -> go.Figure:
    colors = dict(colors)
    laps, stints = strategy_tables(track)
    s = stints[stints.season == season]
    date = laps.loc[laps.season == season, "date"].iloc[0]
    res = GRID[(GRID.track == track) & (GRID.season == season) & (GRID.date == date)].set_index("driver")
    pos = res.position
    order = sorted(s.driver.unique(), key=lambda d: (pos.get(d, 99), d))
    label = {d: f"P{int(pos[d])} {d}" if pd.notna(pos.get(d)) else d for d in order}
    fig = go.Figure()
    for c in TYRE_ORDER:
        sc = s[s.compound == c]
        if sc.empty:
            continue
        fig.add_trace(go.Bar(
            y=sc.driver.map(label), x=sc.laps, base=sc.start - 1, orientation="h", name=c,
            marker=dict(color=TYRE_COLORS[c], line=dict(color=PAGE_BG, width=1.5)),
            opacity=1 if hl in ("All", c) else 0.25,
            text=[TYRE_LETTER[c] if n >= 3 else "" for n in sc.laps], textposition="inside",
            insidetextanchor="middle", textangle=0, constraintext="none", textfont=dict(size=10, color="#fff" if c in ("Soft", "Wet", "Unknown") else "#222"),
            customdata=np.stack([sc.driver, sc.pstint, sc.start, sc.end, sc.laps,
                                 np.where(sc.new_tyres, "new tyres", "same tyres as before")], axis=1),
            hovertemplate=f"<b>%{{customdata[0]}}</b> · stint %{{customdata[1]}} · {c} (%{{customdata[5]}})<br>"
                          "laps %{customdata[2]}–%{customdata[3]} (%{customdata[4]} laps)<br>Click to compare"
                          "<extra></extra>"))
    rf = SSTOPS[(SSTOPS.track == track) & (SSTOPS.season == season) & (SSTOPS.kind == "red_flag")]
    rf = rf[rf.driver.isin(order)]
    if len(rf):
        fig.add_trace(go.Scatter(
            x=rf.lap, y=rf.driver.map(label), mode="markers", name="Red-flag stop",
            marker=dict(symbol="diamond", size=9, color=F1_RED, line=dict(color=PAGE_BG, width=1)),
            customdata=np.stack([rf.driver, rf.lap, rf.compound_before, rf.compound_after,
                                 np.where(rf.tyre_change, "tyres changed", "same tyres")], axis=1),
            hovertemplate="<b>%{customdata[0]}</b> · red flag after lap %{customdata[1]}<br>"
                          "%{customdata[2]} → %{customdata[3]} (%{customdata[4]})<extra></extra>"))
    last = s.groupby("driver").end.max()
    lead = int(last.max())                     # laps the winner completed
    for d in order:
        if d not in res.index:
            continue
        down = lead - int(last[d])
        if not is_finisher(res.status[d]):
            tag = "OUT"
        elif down > 0:                         # classified but lapped: stopped when the leader finished
            tag = f"+{down} lap" + ("s" if down > 1 else "")
        else:
            continue
        fig.add_annotation(x=last[d] + 0.6, y=label[d], text=tag, showarrow=False, xanchor="left",
                           font=dict(size=9, color=MUTED))
    ticks = [label[d] for d in order]
    fig.update_layout(
        height=max(260, 22 * len(order) + 90), margin=dict(l=8, r=8, t=8, b=8), barmode="overlay",
        dragmode=False, clickmode="event+select", legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", bargap=0.25,
        xaxis=dict(title_text="Lap →", range=[0, int(s.end.max()) + 5], showgrid=True),
        yaxis=dict(categoryorder="array", categoryarray=ticks, autorange="reversed", tickmode="array",
                   tickvals=ticks, ticktext=[f"<span style='color:{colors[d]}'><b>{label[d]}</b></span>"
                                             if d in colors else label[d] for d in order]))
    return fig


def no_strategy_msg(track: str, season: int) -> str:
    why = STRATEGY_EXCLUDED.get((track, season))
    return (f"{season} is left out of the strategy data: {why}." if why
            else f"No strategy data for {TRACK_LABEL[track]} {season}.")


def hex_rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{alpha:.3f})"


# --------------------------------------------------------------------------- state
DEFAULTS = {"track": "Monaco", "metric": "win", "grid": 1, "sector": 0, "drivers": [], "season": None,
            "tyre": "All", "hl_tyre": "All", "fuel": 0.03, "show_race_start": True,
            "top10_mode": "fastest", "view": "grid"}
VIEWS = {"grid": "Grid Explorer", "segment": "Segment Explorer", "strategy": "Strategy Explorer"}
for k, v in DEFAULTS.items():
    st.session_state.setdefault(k, list(v) if isinstance(v, list) else v)
st.session_state.setdefault("nonce", 0)          # bump to clear chart click selections
st.session_state.setdefault("strat_nonce", 0)    # same, for the Strategy Explorer charts
# Only the chosen view is drawn, and Streamlit forgets the value of a widget that isn't drawn in a run.
# Saving these back each run keeps every view's settings while another view is showing.
for _k in ("metric", "sector", "tyre", "hl_tyre", "fuel", "show_race_start", "top10_mode"):
    st.session_state[_k] = st.session_state[_k]


def _clicked(chart_key: str):
    """customdata[0] of the clicked point in a plotly chart selection, or None."""
    sel = st.session_state.get(chart_key)
    pts = (sel or {}).get("selection", {}).get("points", []) if sel else []
    if not pts or "customdata" not in pts[0]:
        return None
    cd = pts[0]["customdata"]
    return int(cd[0] if isinstance(cd, (list, tuple)) else cd)


def on_grid_click() -> None:
    gp = _clicked(f"gridmap_{st.session_state.nonce}")
    if gp is not None:
        st.session_state.grid = gp


def on_map_click() -> None:
    s = _clicked(f"trackmap_{st.session_state.track}_{st.session_state.nonce}")
    if s is not None:
        st.session_state.sector = s


def on_sector_change() -> None:
    if st.session_state.sector is None:  # segmented control toggled off -> full lap
        st.session_state.sector = 0


def on_track_change() -> None:
    st.session_state.season = None
    st.session_state.drivers = []
    st.session_state.tyre = "All"
    st.session_state.grid = 1
    st.session_state.sector = 0
    st.session_state.nonce += 1


def _strat_point(prefix: str):
    sel = st.session_state.get(f"{prefix}_{st.session_state.strat_nonce}") or {}
    pts = sel.get("selection", {}).get("points", [])
    return pts[0].get("customdata") if pts else None


def on_tyre_click() -> None:
    cd = _strat_point("tyre_comp")
    if cd:
        c = cd[0]
        st.session_state.hl_tyre = c if c in ("Soft", "Medium", "Hard") and st.session_state.hl_tyre != c else "All"
        st.session_state.strat_nonce += 1


def on_stint_click() -> None:
    cd = _strat_point("stints")
    if cd:
        drv, cur = cd[0], list(st.session_state.drivers)
        if drv in cur:
            cur.remove(drv)                 # click again to deselect
        elif len(cur) < MAX_DRIVERS:
            cur.append(drv)
        else:
            cur = cur[1:] + [drv]           # when full, replace the oldest pick
        st.session_state.drivers = cur
        st.session_state.strat_nonce += 1


PRIMER_TEXT = {
    "English": """
**Grid position**: where a driver starts the race. P1 (*pole position*) is the front of the
grid, earned with the fastest qualifying lap. Cars line up in two staggered columns.

**Win % / Podium %**: share of races won (or finished in the top 3) by drivers who started
from that grid slot at this track.

**Average finish**: mean finishing position from that slot (lower is better). Retirements
count at the position they were classified in.

**Sectors**: every circuit is split into three timed sectors. Comparing sector times
shows where on the lap a driver gains or loses time.

**Clean lap**: a normal racing lap at full speed. A lap doesn't count as clean if it's lap 1,
a pit in or out lap, run under a safety car, virtual safety car (VSC), yellow or red flag,
missing a sector time, or slower than 107% of the race's fastest lap.

**Time distribution**: how lap or sector times are spread across the field, using clean
race laps only.
    """,
    "Español": """
**Posición de salida (Grid position)**: lugar desde el que parte un piloto. P1 (*pole position*)
es el primer puesto de la parrilla, obtenido con la vuelta más rápida en clasificación. Los
coches se alinean en dos columnas escalonadas.

**% de victorias / % de podios (Win % / Podium %)**: porcentaje de carreras ganadas (o
terminadas en el top 3) por pilotos que salieron desde esa posición en este circuito.

**Posición media final (Average finish)**: posición promedio al terminar desde ese puesto
(cuanto más baja, mejor). Los abandonos cuentan según su posición clasificada.

**Sectores (Sectors)**: cada circuito se divide en tres sectores cronometrados. Comparar
los tiempos por sector muestra en qué parte de la vuelta un piloto gana o pierde tiempo.

**Vuelta limpia (Clean lap)**: una vuelta normal de carrera a plena velocidad. No cuenta como
limpia si es la vuelta 1, una vuelta de entrada o salida de boxes, si se corre con coche de
seguridad, coche de seguridad virtual (VSC), bandera amarilla o roja, si le falta un tiempo de
sector, o si es más lenta que el 107 % de la vuelta más rápida de la carrera.

**Distribución de tiempos (Time distribution)**: cómo se distribuyen los tiempos de vuelta
o sector en toda la parrilla, usando solo vueltas limpias.
    """,
    "中文": """
**发车位 (Grid position)**：车手在正赛开始时的起跑位置。P1（*杆位 / pole position*）是
最靠前的位置，由排位赛最快单圈获得。赛车按两列交错排布发车。

**胜率 / 领奖台率 (Win % / Podium %)**：在该赛道从这一发车位起步的车手，最终夺冠（或
进入前三名登上领奖台）的比赛占比。

**平均完赛名次 (Average finish)**：从该发车位起步的平均最终完赛排名（数字越小越好）。
中途退赛的车手按官方最终排位计入。

**赛段 (Sectors)**：每条赛道都被划分为三个计时赛段。对比各赛段用时可以看出车手在单圈
的哪一段拉开或损失了时间。

**干净圈 (Clean lap)**：以正常比赛速度完成的一圈。以下情况不计为干净圈：第 1 圈、进站圈或
出站圈、在安全车、虚拟安全车 (VSC)、黄旗或红旗期间完成的圈、缺少赛段计时的圈，以及比
本场最快圈慢 107% 以上的圈。

**圈速分布 (Time distribution)**：全场车手单圈或赛段用时的分布情况，仅使用干净圈。
    """,
}


@st.dialog("F1 Primer")
def primer() -> None:
    # Default to English; fallback to English if the active pill is clicked again
    lang = st.segmented_control(
        "Language",
        options=list(PRIMER_TEXT.keys()),
        default="English",
        label_visibility="collapsed",
    ) or "English"
    st.markdown(PRIMER_TEXT[lang])


# --------------------------------------------------------------------------- header
h1, h2 = st.columns([5, 1], vertical_alignment="center")
with h1:
    st.markdown("<h1 class='title'>F1 Circuit Explorer</h1>"
                "<div style='color:#898781'>Grid position, sector times &amp; tyre strategy · data via FastF1</div>",
                unsafe_allow_html=True)
with h2:
    if st.button("F1 Primer", type="primary", width="stretch"):
        primer()

# --------------------------------------------------------------------------- top bar (sticky)
# Everything the bar's widgets depend on is worked out before they render (widget state may only be
# set before its widget is drawn in a run).
track = st.session_state.track
nonce = st.session_state.nonce
# seasons with lap timing for this circuit (FastF1 timing starts in 2018)
lap_seasons = sorted(LAPS.loc[LAPS.track == track, "season"].unique().tolist(), reverse=True) or [None]
if st.session_state.season not in lap_seasons:
    st.session_state.season = int(lap_seasons[0])
season = st.session_state.season

rd = RACE_DRIVERS[(RACE_DRIVERS.track == track) & (RACE_DRIVERS.season == season)][["driver", "driver_name", "team"]]
gr = GRID[(GRID.track == track) & (GRID.season == season)]
if not gr.empty:
    gr = gr[gr.date == gr.date.min()][["driver", "driver_name", "team"]].copy()
    team_map = dict(
        gr.merge(rd, on="driver", suffixes=("_g", "_r"))[["team_g", "team_r"]]
        .drop_duplicates()
        .values
    )
    season_team = (
        RACE_DRIVERS[RACE_DRIVERS.season == season]
        .drop_duplicates("driver")
        .set_index("driver")["team"]
        .to_dict()
    )
    gr["team"] = [team_map.get(t, season_team.get(d, t)) for d, t in zip(gr.driver, gr.team)]
driver_opts = (
    pd.concat([rd, gr], ignore_index=True)
    .drop_duplicates("driver", keep="first")
    .sort_values(["team", "driver_name"])
)
labels = {r.driver: f"{r.driver_name} ({r.team})" for r in driver_opts.itertuples()}
names = {r.driver: r.driver_name for r in driver_opts.itertuples()}
# keep only drivers who raced in this season
st.session_state.drivers = [d for d in st.session_state.drivers if d in labels][:MAX_DRIVERS]
drvs = st.session_state.drivers
# each driver keeps their colour while selected, so removing one doesn't recolour the others
kept = {d: c for d, c in st.session_state.get("drv_colors", {}).items() if d in drvs and c in DRIVER_COLORS}
free = [c for c in DRIVER_COLORS if c not in kept.values()]
drv_color = {d: kept[d] if d in kept else free.pop(0) for d in drvs}
st.session_state.drv_colors = drv_color

with st.container(key="navbar"):
    n1, n2, n3 = st.columns([2.2, 0.8, 3.2], vertical_alignment="bottom")
    with n1:
        st.selectbox("Track", TRACKS, key="track", format_func=lambda t: TRACK_LABEL[t],
                     on_change=on_track_change)
    with n2:
        st.selectbox("Season", lap_seasons, key="season")
    with n3:
        st.multiselect(f"Compare drivers (up to {MAX_DRIVERS})", list(labels), key="drivers",
                       format_func=labels.get, max_selections=MAX_DRIVERS, select_all=False,
                       placeholder="Driver Name (Team)", wrap=True)
    st.segmented_control("View", list(VIEWS), key="view", format_func=VIEWS.get, required=True,
                         label_visibility="collapsed", width="stretch")
view = st.session_state.view
# switching views jumps back to the top of the page (the old scroll position may be past the new view's end)
st.html(f"""<script>
if (window.__f1View !== "{view}") {{
  if (window.__f1View !== undefined) (document.querySelector('[data-testid="stMain"]') || document.scrollingElement).scrollTo(0, 0);
  window.__f1View = "{view}";
}}
</script>""", unsafe_allow_javascript=True)
# colour each picked driver's chip to match their curve (chip i is the i-th driver in the list)
st.markdown("<style>" + "".join(
    f".st-key-drivers [data-tag-index='{i}'] {{ background-color: {drv_color[d]} !important; "
    "color: #fff !important; }" for i, d in enumerate(drvs))
    + ".st-key-drivers [data-tag-index] * { color: #fff !important; fill: #fff !important; }</style>",
    unsafe_allow_html=True)

# --------------------------------------------------------------------------- 1. grid explorer
if view == "grid":
    n_slots = 22 if season == 2026 else 20
    stats = grid_stats(track, GRID_SLOTS).reindex(range(1, n_slots + 1))
    seasons_grid = GRID.loc[GRID.track == track, "season"]
    # count races, not seasons: double-headers (Austria 2020/21, Britain 2020) are two races in one season
    n_races_grid = GRID.loc[GRID.track == track, "date"].nunique()
    # where the picked drivers started this race (grid 0 = pit lane, so no slot to mark)
    race_grid = GRID[(GRID.track == track) & (GRID.season == season)]
    # 2020/2021 had two races at some tracks (Austria, Britain); the lap data is from the first of them
    race_dates = sorted(race_grid.date.unique())
    race_grid = race_grid[race_grid.date == race_dates[0]].set_index("driver") if race_dates else race_grid.set_index("driver")
    race_label = (f"{season} race" if len(race_dates) < 2
                  else f"{season} race ({pd.Timestamp(race_dates[0]):%-d %b}, first of {len(race_dates)} here)")
    drv_starts = {d: race_grid.loc[d] for d in drvs if d in race_grid.index}

    # Auto-sync Details slot only when track, season, or picked drivers change (keeps manual clicks unlocked)
    sync_key = (track, season, tuple(drvs))
    if st.session_state.get("_grid_sync_key") != sync_key:
        st.session_state._grid_sync_key = sync_key
        if drvs:
            picked_slot = next(
                (int(drv_starts[d].grid) for d in reversed(drvs)
                 if d in drv_starts and 1 <= int(drv_starts[d].grid) <= n_slots),
                None,
            )
            if picked_slot is not None:
                st.session_state.grid = picked_slot
        else:
            st.session_state.grid = 1
    if st.session_state.grid > n_slots:   # reset selection if switching from 2026 (22 cars) back to 20 cars
        st.session_state.grid = 1

    st.markdown(
        "<span style='font-size:1.65rem;font-weight:700;line-height:1.2'>"
        f"{VIEWS['grid']}</span>",
        unsafe_allow_html=True, help=HELP["grid"], width="content",
    )
    st.markdown("*How much does starting position influence race outcomes?*")
    metric = st.session_state.metric   # the selector itself sits under the grid map


    def metric_places(vals: pd.Series, metric: str) -> dict[int, int]:
        """Each grid slot's place when the slots with data are sorted best first on the metric (higher
        win/podium %, lower avg finish). Ties go to the higher grid slot, so tied slots keep grid order."""
        v = vals.dropna()
        order = sorted(v.index, key=lambda gp: (v[gp] if metric == "finish" else -v[gp], gp))
        return {int(gp): i + 1 for i, gp in enumerate(order)}


    def place_shifts(places: dict[int, int]) -> dict[int, int]:
        """Places gained (+) or lost (−) versus grid order: P2 sorted 1st -> +1, P1 sorted 2nd -> −1.
        Compared with each slot's order among the slots with data, so a slot with no starts shifts nothing."""
        return {gp: i + 1 - places[gp] for i, gp in enumerate(sorted(places))}


    def metric_norm(vals: pd.Series, metric: str):
        """0-1 position on the heatmap ramp for a metric value (1 = best = darkest)."""
        lo, hi = np.nanmin(vals), np.nanmax(vals)
        if metric == "finish":
            return lambda v: (hi - v) / (hi - lo) if hi > lo else 0.5   # lower finish = darker
        return lambda v: v / hi if hi > 0 else 0


    def ramp_text(t: float) -> str:
        """Readable text colour on the heatmap ramp at t."""
        return "#ffffff" if t > 0.45 else "#0b0b0b"


    def grid_figure(stats: pd.DataFrame, metric: str, selected: int,
                    marks: dict[int, tuple[str, str]] | None = None, n_slots: int = 20) -> go.Figure:
        """`marks`: grid slot -> (driver code, colour) for the picked drivers' starting slots."""
        marks = marks or {}
        vals = stats[metric]
        places = metric_places(vals, metric)
        shifts = place_shifts(places)
        norm = metric_norm(vals, metric)

        fig = go.Figure()
        cols = n_slots // 2
        slot_w, slot_h = 0.78, 0.8
        front_x = 0.0
        shapes = [dict(type="rect", x0=-cols - 0.25, x1=front_x + 0.75, y0=-0.62, y1=1.62,
                       fillcolor=ASPHALT, line_width=0, layer="below")]
        # chequered start/finish line
        for i in range(12):
            for j in range(2):
                shapes.append(dict(type="rect", x0=front_x + 0.3 + j * 0.15, x1=front_x + 0.45 + j * 0.15,
                                   y0=-0.55 + i * 0.18, y1=-0.55 + (i + 1) * 0.18, line_width=0, layer="below",
                                   fillcolor=PAINT if (i + j) % 2 == 0 else "#111"))
        shapes.append(dict(type="line", x0=-cols, x1=front_x + 0.2, y0=0.5, y1=0.5, layer="below",
                           line=dict(color="rgba(244,244,240,.35)", width=1.5, dash="dash")))
        xs, ys, texts, colors_txt, custom = [], [], [], [], []
        for gp in range(1, n_slots + 1):
            col, even = (gp - 1) // 2, gp % 2 == 0
            xc = front_x - col - (0.5 if even else 0) - slot_w / 2
            yc = 0 if even else 1
            v, r = vals.get(gp), stats.at[gp, "races"]
            has = not pd.isna(v)
            fill = seq_color(norm(v)) if has else "#5a5a57"
            # painted grid box (front line + side ticks)
            x_front = xc + slot_w / 2 + 0.06
            shapes.append(dict(type="path", layer="below", line=dict(color=PAINT, width=2),
                               path=f"M {x_front - 0.14},{yc + slot_h / 2 + 0.04} L {x_front},{yc + slot_h / 2 + 0.04} "
                                    f"L {x_front},{yc - slot_h / 2 - 0.04} L {x_front - 0.14},{yc - slot_h / 2 - 0.04}"))
            shapes.append(dict(type="rect", x0=xc - slot_w / 2, x1=xc + slot_w / 2, y0=yc - slot_h / 2,
                               y1=yc + slot_h / 2, fillcolor=fill, layer="below",
                               line=dict(color=F1_RED if (gp == selected and gp not in marks) else fill,
                                         width=2 if (gp == selected and gp not in marks) else 0)))
            if gp in marks:   # a picked driver started here: outline just inside the box + name tag below it
                code, c = marks[gp]
                inset = 0.035
                shapes.append(dict(type="rect", x0=xc - slot_w / 2 + inset, x1=xc + slot_w / 2 - inset,
                                   y0=yc - slot_h / 2 + inset, y1=yc + slot_h / 2 - inset, layer="above",
                                   fillcolor="rgba(0,0,0,0)", line=dict(color=c, width=3)))
                shapes.append(dict(type="rect", xref="x", yref="y", layer="above", xsizemode="pixel",
                                   ysizemode="pixel", xanchor=xc, yanchor=yc - slot_h / 2,
                                   x0=-15, x1=15, y0=-2, y1=-16, fillcolor=c, line=dict(width=0)))
                fig.add_annotation(x=xc, y=yc - slot_h / 2, text=f"<b>{code}</b>", showarrow=False,
                                   xanchor="center", yanchor="middle", yshift=-9,
                                   font=dict(size=9, color="#ffffff"))
            txt_color = ramp_text(norm(v)) if has else "#ffffff"
            xs.append(xc); ys.append(yc)
            texts.append(f"<b>P{gp}</b><br>{fmt_metric(metric, v)}")
            colors_txt.append(txt_color)
            shift = shifts.get(gp, 0)
            if shift:   # places gained / lost when sorted on the metric: a small badge in the bottom-right corner
                # sized and offset in pixels from the box corner, so it stays inside however wide the grid is drawn
                label = f"{shift:+d}".replace("-", "−")
                d, inset = 17, 2                       # badge height and gap from the box edges (px)
                w = d if abs(shift) < 10 else d + 5    # a slightly wider oval for two digits
                right, bottom = xc + slot_w / 2, yc - slot_h / 2
                shapes.append(dict(type="circle", xref="x", yref="y", layer="above",
                                   xsizemode="pixel", ysizemode="pixel", xanchor=right, yanchor=bottom,
                                   x0=-inset - w, x1=-inset, y0=inset, y1=inset + d,
                                   fillcolor=GAIN if shift > 0 else LOSS, line=dict(width=0)))
                fig.add_annotation(x=right, y=bottom, text=f"<b>{label}</b>", showarrow=False, xanchor="center",
                                   yanchor="middle", xshift=-inset - w / 2, yshift=inset + d / 2,
                                   font=dict(size=10, color="#ffffff"))
            place = (f"<br>Sorted by {METRICS[metric]}: #{places[gp]}"
                     + (f" ({shift:+d})".replace("-", "−") if shift else "")) if gp in places else ""
            custom.append([gp, fmt_metric("win", stats.at[gp, "win"]), fmt_metric("podium", stats.at[gp, "podium"]),
                           fmt_metric("finish", stats.at[gp, "finish"]), 0 if pd.isna(r) else int(r), place])
        fig.add_trace(go.Scatter(
            x=xs, y=ys, mode="markers+text", text=texts,
            textfont=dict(color=colors_txt, size=11 if n_slots > 20 else 12),
            marker=dict(size=46, symbol="square", color="rgba(0,0,0,0.01)"),
            customdata=custom, showlegend=False,
            hovertemplate="<b>P%{customdata[0]}</b><br>Win: %{customdata[1]}<br>Podium: %{customdata[2]}"
                          "<br>Avg finish: %{customdata[3]}<br>Starts: %{customdata[4]}%{customdata[5]}<extra></extra>",
        ))
        # pole label
        fig.add_annotation(x=front_x - slot_w / 2, y=1 + slot_h / 2 + 0.11, text="POLE", showarrow=False,
                           font=dict(color=PAINT, size=10))
        fig.update_layout(
            shapes=shapes, height=GRID_H, margin=dict(l=4, r=4, t=28, b=4), dragmode=False,
            paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", clickmode="event+select",
            xaxis=dict(visible=False, range=[-cols - 0.3, front_x + 0.8], fixedrange=True),
            yaxis=dict(visible=False, range=[-0.68, 1.68], fixedrange=True),
            title=dict(text="Back of grid  ·····  race direction →  start / finish", x=0.99, xanchor="right",
                       font=dict(size=11, color=MUTED)),
        )
        return fig


    def rank_list_html(stats: pd.DataFrame, metric: str, selected: int, n_slots: int = 20) -> str:
        """Sorted grid slots: length-encoded mini bars for Win/Podium %, dot plot on 1..n_slots for Avg finish."""
        vals = stats[metric]
        norm = metric_norm(vals, metric)
        places = metric_places(vals, metric)
        order = sorted(places, key=places.get) + [gp for gp in range(1, n_slots + 1) if gp not in places]
        row = (GRID_H - 28 - 8) // n_slots
        bar_h = max(6, row - 9)
        rows = []
        for i, gp in enumerate(order, 1):
            v = vals.get(gp)
            has = gp in places
            t = norm(v) if has else 0.0
            fill = seq_color(t) if has else "#5a5a57"
            ring = f"box-shadow:0 0 0 1.5px {F1_RED};" if gp == selected else ""   # picked drivers: grid map only
            if metric == "finish":
                # Dot plot on a true 1..n_slots scale (left = P1 better, right = back of grid)
                pos = max(0.0, min(100.0, (v - 1) / max(n_slots - 1, 1) * 100)) if has else 0.0
                dot_html = (
                    f"<div style='position:absolute;top:50%;left:{pos:.1f}%;width:7px;height:7px;"
                    f"border-radius:50%;background:{fill};transform:translate(-50%,-50%)'></div>"
                    if has else ""
                )
                viz_html = (
                    f"<div style='flex:1;padding:0 4px;display:flex;align-items:center'>"
                    f"<div style='position:relative;width:100%;height:2px;background:rgba(137,135,129,0.28);"
                    f"border-radius:1px'>{dot_html}</div></div>"
                )
            else:
                pct = max(0.0, min(100.0, t * 100)) if has else 0.0
                viz_html = (
                    f"<div style='flex:1;height:{bar_h}px;border-radius:1px;"
                    f"background:rgba(137,135,129,0.18);overflow:hidden'>"
                    f"<div style='width:{pct:.1f}%;height:100%;background:{fill};border-radius:1px'></div></div>"
                )
            rows.append(
                f"<div style='display:flex;align-items:center;gap:4px;height:{row}px'>"
                f"<span style='width:15px;text-align:right;font-size:10px;color:{MUTED}'>{i if has else ''}</span>"
                f"<div style='flex:1;display:flex;align-items:center;gap:5px;height:{row - 2}px;"
                f"padding:0 6px;border-radius:4px;background:rgba(137,135,129,0.10);{ring}'>"
                f"<b style='width:24px;font-size:10.5px;white-space:nowrap'>P{gp}</b>"
                f"{viz_html}"
                f"<span style='width:32px;text-align:right;font-size:10.5px;white-space:nowrap;"
                f"color:{'inherit' if has else MUTED}'>{fmt_metric(metric, v)}</span></div></div>"
            )
        return (f"<div><div style='font-size:10.5px;color:{MUTED};height:32px;line-height:12px;"
                f"padding-top:6px'>Sorted by {METRICS[metric]}</div>" + "".join(rows) + "</div>")


    g_left, g_right = st.columns([1.75, 1])
    with g_left:
        grid_note = " · 22-car grid" if n_slots > 20 else ""
        st.markdown(
            f"**{METRICS[metric]} by starting slot · {track}** · "
            f"**All seasons ({seasons_grid.min()}–{seasons_grid.max()}, {n_races_grid} races)** "
            f"<span style='color:{MUTED}'>· darker = better{grid_note}</span>",
            unsafe_allow_html=True,
        )
        marks = {int(r.grid): (d, drv_color[d]) for d, r in drv_starts.items() if 1 <= r.grid <= n_slots}
        gc, rc = st.columns([3.8, 1.3], gap="small")
        with gc:
            st.plotly_chart(grid_figure(stats, metric, st.session_state.grid, marks, n_slots), key=f"gridmap_{nonce}",
                            on_select=on_grid_click, selection_mode="points", width="stretch",
                            config={"displayModeBar": False})
        with rc:   # the slots sorted best first, with length-encoded mini bars
            st.markdown(rank_list_html(stats, metric, st.session_state.grid, n_slots), unsafe_allow_html=True)
        if drvs:
            def start_note(d: str) -> str:
                dot = f"<span style='color:{drv_color[d]}'>●</span> <b>{names[d]}</b>"
                if d not in drv_starts:
                    return f"{dot}: no {season} result here"
                r = drv_starts[d]
                start = "pit lane" if r.grid == 0 else f"P{int(r.grid)}"
                status = str(r.status)
                finished = status == "Finished" or status == "Lapped" or status.startswith("+")
                end = f"finished P{int(r.position)}" if finished else f"out ({status.lower()}), classified P{int(r.position)}"
                return f"{dot} started {start}, {end}"
            st.markdown(f"<span style='font-size:0.92em'>{race_label}: "
                        + " &nbsp;·&nbsp; ".join(start_note(d) for d in drvs) + "</span>", unsafe_allow_html=True)
        st.segmented_control("Colour the grid by", list(METRICS), key="metric", format_func=METRICS.get,
                             required=True, width="stretch")

    with g_right:
        gp = st.session_state.grid
        row = stats.loc[gp]
        places = metric_places(stats[metric], metric)
        rank = places.get(gp)
        with st.container(border=True):
            st.caption("Details · click a grid slot")
            st.markdown(f"## P{gp} · {track}")
            if pd.isna(row["races"]):
                st.info(f"No race at {track} has started from P{gp} in this data.")
            else:
                st.write(f"Starting P{gp} at {track}, drivers won **{row['win']:.0%}** of races and reached the "
                         f"podium **{row['podium']:.0%}** of the time. Ranked **#{rank}** of {len(places)} "
                         f"slots on {METRICS[metric]}.")
                m1, m2 = st.columns(2)
                m1.metric("Win %", f"{row['win']:.0%}")
                m2.metric("Podium %", f"{row['podium']:.0%}")
                m3, m4 = st.columns(2)
                m3.metric("Avg finish", f"P{row['finish']:.1f}")
                m4.metric("Starts (n)", int(row["races"]))
                winners = GRID[(GRID.track == track) & (GRID.grid == gp) & (GRID.position == 1)]
                if not winners.empty:
                    with st.expander(f"Won from here ({len(winners)})", expanded=False):
                        st.caption(", ".join(f"{r.driver_name} ({r.season})"
                                             for r in winners.sort_values("season").itertuples()))


# --------------------------------------------------------------------------- 2. segment explorer
if view == "segment":
    st.markdown(
        "<span style='font-size:1.65rem;font-weight:700;line-height:1.2'>"
        f"{VIEWS['segment']}</span>",
        unsafe_allow_html=True, help=HELP["segment"], width="content",
    )
    st.markdown("*Where are drivers gaining or losing time?*")

    # tyre filter options: the compounds used in this race, softest first, with lap counts
    race_all = race_laps(track, season)
    tyre_counts = race_all.compound.value_counts()
    tyre_opts = ["All"] + [c for c in COMPOUNDS if c in tyre_counts.index]
    if st.session_state.tyre not in tyre_opts:      # e.g. switched to a race without that compound
        st.session_state.tyre = "All"

    # one selector box: which part of the lap, on which tyre
    with st.container(border=True, key="filters"):
        f1, f2 = st.columns([1, 6], vertical_alignment="center")
        f1.markdown("**Segment**")
        with f2:
            st.segmented_control("Segment", list(SECTORS), key="sector", format_func=SECTORS.get,
                                 selection_mode="single", on_change=on_sector_change,
                                 label_visibility="collapsed", width="stretch")
        f3, f4 = st.columns([1, 6], vertical_alignment="center")
        f3.markdown("**Tyre**")
        with f4:
            st.segmented_control("Tyre", tyre_opts, key="tyre", required=True, width="stretch",
                                 label_visibility="collapsed",
                                 format_func=lambda c: "Inter" if c == "Intermediate" else c)
        st.caption(f"Clean laps per tyre in {season}: "
                   + " · ".join(f"{c} {tyre_counts[c]:,}" for c in tyre_opts[1:]))
        if "Unknown" in tyre_counts.index:
            st.caption("Note: 'Unknown' laps come from missing tyre compound data in the official F1 live-timing feed for this race.")
    sector, tyre = st.session_state.sector or 0, st.session_state.tyre

    col = {0: "lap_time", 1: "s1", 2: "s2", 3: "s3"}[sector]
    is_lap = sector == 0
    tyre_title = "" if tyre == "All" else f" · {tyre} tyres"
    ft, fw = field_bins(track, season, col, tyre)    # the field (on the selected tyre): times + weights
    if not len(ft):
        st.info(f"No lap timing available for {track} {season} yet.")


    def label_spots(track_xy: np.ndarray, pts: np.ndarray, dist: float) -> np.ndarray:
        """Spots for labels just off the track: from each point, step `dist` along the track's
        normal, on whichever side is further from the rest of the circuit."""
        out = []
        for p in pts:
            i = int(np.argmin(((track_xy - p) ** 2).sum(1)))
            tangent = track_xy[(i + 3) % len(track_xy)] - track_xy[(i - 3) % len(track_xy)]
            normal = np.array([-tangent[1], tangent[0]]) / (np.hypot(*tangent) or 1)
            cands = [p + normal * dist, p - normal * dist]
            out.append(max(cands, key=lambda c: np.sqrt(((track_xy - c) ** 2).sum(1)).min()))
        return np.array(out).reshape(-1, 2)


    def track_figure(track: str, sector: int) -> go.Figure:
        tm = TRACK_MAP[TRACK_MAP.track == track]
        fig = go.Figure()
        if tm.empty:
            fig.add_annotation(text="No track outline available", showarrow=False, font=dict(color=MUTED))
            fig.update_layout(height=360, xaxis=dict(visible=False), yaxis=dict(visible=False),
                              paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
            return fig
        loop = pd.concat([tm, tm.head(1)])     # back to the first point, so the outline has no gap at the start line
        fig.add_trace(go.Scatter(x=loop.x, y=loop.y, mode="lines", hoverinfo="skip", showlegend=False,
                                 line=dict(color="rgba(137,135,129,.25)", width=16)))
        for s in (1, 2, 3):
            part = tm[tm.sector == s]
            # include the first point of the next sector so the line has no gap (sector 3 closes the loop)
            nxt = tm[tm.sector == (s % 3) + 1].head(1)
            part = pd.concat([part, nxt])
            on = sector in (0, s)
            fig.add_trace(go.Scatter(
                x=part.x, y=part.y, mode="lines+markers", name=f"Sector {s}",
                line=dict(color=SECTOR_COLORS[s] if on else MUTED, width=9 if sector == s else 5),
                marker=dict(size=10, color="rgba(0,0,0,0.01)"), opacity=1 if on else 0.45,
                customdata=np.full(len(part), s),
                hovertemplate=(f"<b>Sector {s}</b><br>Median: {fmt_time(field_stat(track, season, f's{s}', 'median', tyre), False)}"
                               f"<br>Fastest: {fmt_time(field_stat(track, season, f's{s}', 'fastest', tyre), False)}"
                               "<br>Click to select<extra></extra>"),
            ))
            # Place S1/S2/S3 badge at the sector midpoint, synced with active/dimmed state
            mid = part.iloc[len(part) // 2]
            badge_color = SECTOR_COLORS[s] if on else MUTED
            fig.add_annotation(
                x=mid.x, y=mid.y, text=f"<b>S{s}</b>", showarrow=False,
                font=dict(size=11, color=badge_color),
                bgcolor="rgba(14, 17, 23, 0.85)", bordercolor=badge_color,
                borderwidth=1, borderpad=2, opacity=1 if on else 0.45,
            )
        xy = tm[["x", "y"]].to_numpy(float)
        span = max(np.ptp(xy[:, 0]), np.ptp(xy[:, 1]))
        start = tm.iloc[0]
        fig.add_trace(go.Scatter(x=[start.x], y=[start.y], mode="markers", hoverinfo="skip", showlegend=False,
                                 marker=dict(symbol="square", size=11, color=F1_RED)))
        sx, sy = label_spots(xy, xy[:1], span * 0.03)[0]
        side = "right" if sx < start.x else "left"          # text runs away from the track
        fig.add_annotation(x=sx, y=sy, text="Start / finish", showarrow=False, xanchor=side,
                           font=dict(size=11, color=F1_RED))
        pad = span * 0.1
        x_range = [min(xy[:, 0].min() - pad, sx - span * 0.3 if side == "right" else np.inf),
                   max(xy[:, 0].max() + pad, sx + span * 0.3 if side == "left" else -np.inf)]
        y_range = [xy[:, 1].min() - pad, xy[:, 1].max() + pad]
        fig.update_layout(
            height=420, margin=dict(l=4, r=4, t=4, b=4), dragmode=False, clickmode="event+select",
            paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
            legend=dict(orientation="h", yanchor="bottom", y=0.0, x=0.0, itemclick=False, itemdoubleclick=False),
            xaxis=dict(visible=False, fixedrange=True, range=x_range),
            yaxis=dict(visible=False, fixedrange=True, range=y_range, scaleanchor="x", scaleratio=1),
        )
        return fig


    rl = segment_laps(track, season, tyre)

    m_left, m_right = st.columns([1.35, 1], gap="large")
    with m_left:
        st.markdown(f"**Circuit map · {track}**  <span style='color:{MUTED}'>click a sector</span>",
                    unsafe_allow_html=True)
        st.plotly_chart(track_figure(track, sector), key=f"trackmap_{track}_{nonce}", on_select=on_map_click,
                        selection_mode="points", width="stretch", config={"displayModeBar": False})

    with m_right:
        # Sector spread box plot: driver medians normalized as gap to fastest driver in each sector (0s = fastest)
        sec_gaps, sec_stats = {}, {}
        if not rl.empty:
            drv_meds = rl.groupby("driver")[["s1", "s2", "s3"]].median()
            for s in (1, 2, 3):
                vals = drv_meds[f"s{s}"].dropna()
                if len(vals) >= 2:
                    g = vals - vals.min()
                    q1, med, q3 = np.percentile(g, [25, 50, 75])
                    sec_gaps[s] = g
                    sec_stats[s] = (float(q1), float(med), float(q3), float(q3 - q1), float(g.max()))
        key_sec = max(sec_stats, key=lambda s: sec_stats[s][3]) if sec_stats else None
        key_note = f"Key decider: S{key_sec} (IQR {sec_stats[key_sec][3]:.2f}s)" if key_sec else ""
        st.markdown(f"**Sector spread · {season}{tyre_title}**  <span style='color:{MUTED}'>{key_note}</span>",
                    unsafe_allow_html=True)
        if sec_gaps:
            fig_box = go.Figure()
            max_x = max(st_v[4] for st_v in sec_stats.values())
            hover_x, hover_y, hover_cd = [], [], []
            for s in (1, 2, 3):
                if s not in sec_gaps:
                    continue
                g = sec_gaps[s]
                q1, med, q3, iqr, gmax = sec_stats[s]
                lbl = f"S{s}" + (" ★" if s == key_sec else "")
                on = sector in (0, s)
                fig_box.add_trace(go.Box(
                    x=g.values, y=[lbl] * len(g), orientation="h", name=f"Sector {s}",
                    marker_color=SECTOR_COLORS[s], line=dict(color=SECTOR_COLORS[s], width=1.8),
                    boxpoints="outliers", opacity=1.0 if on else 0.35, showlegend=False,
                    hoverinfo="skip",
                ))
                hover_x.append(med)
                hover_y.append(lbl)
                hover_cd.append([s, med, q1, q3, iqr])
                # Place IQR label directly beneath the center of each box so it isn't mistaken for the max value
                fig_box.add_annotation(
                    x=(q1 + q3) / 2, y=lbl, text=f"IQR {iqr:.2f}s", showarrow=False,
                    xanchor="center", yanchor="top", yshift=-23,
                    font=dict(size=10.5, color=SECTOR_COLORS[s] if on else MUTED),
                )
            # Clean 3-line hover summary (Median, Q1-Q3, IQR) replacing Plotly's 7 noisy default tags
            fig_box.add_trace(go.Scatter(
                x=hover_x, y=hover_y, mode="markers", showlegend=False,
                marker=dict(size=24, color="rgba(0,0,0,0)"),
                customdata=hover_cd,
                hovertemplate=(
                    "<b>Sector %{customdata[0]}</b><br>"
                    "Median: +%{customdata[1]:.3f}s<br>"
                    "Q1 – Q3: +%{customdata[2]:.3f}s – +%{customdata[3]:.3f}s<br>"
                    "IQR (Q3–Q1): <b>%{customdata[4]:.3f}s</b><extra></extra>"
                ),
            ))
            # Overlay picked drivers' median positions as coloured dots
            for d in drvs:
                xs_d, ys_d, cd_d = [], [], []
                for s in (1, 2, 3):
                    if s in sec_gaps and d in sec_gaps[s].index:
                        xs_d.append(float(sec_gaps[s].loc[d]))
                        ys_d.append(f"S{s}" + (" ★" if s == key_sec else ""))
                        cd_d.append(s)
                if xs_d:
                    fig_box.add_trace(go.Scatter(
                        x=xs_d, y=ys_d, mode="markers", name=names.get(d, d),
                        marker=dict(size=9, color=drv_color[d], line=dict(color="#ffffff", width=1.2)),
                        customdata=cd_d,
                        hovertemplate=f"<b>{names.get(d, d)}</b> (S%{{customdata}})<br>+%{{x:.3f}}s to fastest<extra></extra>",
                    ))
            fig_box.update_layout(
                height=360, margin=dict(l=8, r=12, t=8, b=8), dragmode=False,
                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
                xaxis=dict(
                    title_text="Driver median gap to sector fastest (s) →",
                    ticksuffix="s", range=[0, max(max_x * 1.12, 0.2)],
                ),
                yaxis=dict(autorange="reversed", title_text=""),
            )
            st.plotly_chart(fig_box, key="sector_spread_box", width="stretch", config={"displayModeBar": False})
            missing_box = [names.get(d, d) for d in drvs if not any(d in sec_gaps[s].index for s in sec_gaps)]
            if missing_box:
                tyre_desc = "" if tyre == "All" else f" on {tyre} tyres"
                st.caption(f"Not shown (no clean sector laps{tyre_desc} in {season}): {', '.join(missing_box)}.")
        else:
            st.info("Not enough sector data for spread comparison.")

    dtimes = {d: rl.loc[rl.driver == d, col].to_numpy() for d in drvs}
    dtimes = {d: t for d, t in dtimes.items() if len(t)}
    field_median = field_stat(track, season, col, "median", tyre)
    gaps = {d: float(np.median(t) - field_median) for d, t in dtimes.items()}
    k1, k2, k3 = st.columns(3)
    k1.metric(f"{SECTORS[sector]} median", fmt_time(field_median, is_lap))
    k2.metric("Fastest clean lap" if is_lap else "Fastest sector",
              fmt_time(field_stat(track, season, col, "fastest", tyre), is_lap))
    if len(gaps) == 2:
        # 2 drivers: head to head on median pace, value in the faster driver's colour
        d1, d2 = list(gaps)
        diff = gaps[d1] - gaps[d2]                     # < 0: d1 faster
        quick = d1 if diff < 0 else d2
        st.markdown(f"<style>.st-key-gap_h2h div[data-testid='stMetricValue'] {{ color: "
                    f"{drv_color[quick] if round(diff, 3) else 'inherit'}; font-size: 1.35rem; }}</style>",
                    unsafe_allow_html=True)
        with k3.container(key="gap_h2h"):
            st.metric(f"{d1} vs {d2} (median)",
                      f"{quick} {abs(diff):.3f}s faster" if round(diff, 3) else "Equal")
    elif gaps:
        # 1 driver: vs the field median, one value coloured green (faster) or red (slower)
        best, gap = next(iter(gaps.items()))
        with k3.container(key="gap_faster" if gap < 0 else "gap_slower"):
            st.metric(f"{best} vs field (median)", f"{abs(gap):.3f}s {'faster' if gap < 0 else 'slower'}")
    else:
        k3.metric("Driver vs field", "–")

    # Driver sector pace vs field median (grouped diverging bars): shown only when 2 drivers are selected
    if len(drvs) == 2 and not rl.empty:
        d1, d2 = drvs[0], drvs[1]
        rows_h2h = []
        for s in (1, 2, 3):
            t1 = rl.loc[rl.driver == d1, f"s{s}"].dropna()
            t2 = rl.loc[rl.driver == d2, f"s{s}"].dropna()
            if len(t1) and len(t2):
                f_med = field_stat(track, season, f"s{s}", "median", tyre)
                if f_med is None or np.isnan(f_med):
                    f_med = float(rl[f"s{s}"].median())
                m1, m2 = float(t1.median()), float(t2.median())
                # Negative = faster than field median (left), positive = slower than field median (right)
                rows_h2h.append((s, f_med, m1, m2, m1 - f_med, m2 - f_med))
        if rows_h2h:
            st.markdown(
                f"**Driver sector pace vs field median · {season}{tyre_title}**  "
                f"<span style='color:{MUTED}'>← Faster than field median · 0s = field median · Slower than field median →</span>",
                unsafe_allow_html=True,
            )
            y_labels = [f"<b>S{r[0]}</b>" if sector == r[0] else f"S{r[0]}" for r in rows_h2h]
            max_abs = max(max(abs(r[4]), abs(r[5])) for r in rows_h2h)
            max_abs = max(max_abs, 0.05)

            fig_delta = go.Figure()
            for drv, val_i, opp_i, med_i in [(d1, 4, 5, 2), (d2, 5, 4, 3)]:
                vals = [r[val_i] for r in rows_h2h]
                winners = [r[val_i] <= r[opp_i] for r in rows_h2h]
                fig_delta.add_trace(go.Bar(
                    x=vals,
                    y=y_labels,
                    orientation="h",
                    name=names.get(drv, drv),
                    marker=dict(
                        color=drv_color[drv],
                        opacity=[1.0 if w else 0.42 for w in winners],
                    ),
                    customdata=[
                        [r[0], fmt_time(r[med_i], False), fmt_time(r[1], False),
                         abs(r[val_i]), "faster" if r[val_i] <= 0 else "slower"]
                        for r in rows_h2h
                    ],
                    hovertemplate=(
                        f"<b>{names.get(drv, drv)}</b> (Sector %{{customdata[0]}})<br>"
                        "Driver median: %{customdata[1]}<br>"
                        "Field median: %{customdata[2]}<br>"
                        "%{customdata[3]:.3f}s %{customdata[4]} than field<extra></extra>"
                    ),
                ))
            # Prominent winner badge on the right for each sector
            for r, y_lbl in zip(rows_h2h, y_labels):
                diff = abs(r[2] - r[3])
                win_d = d1 if r[2] <= r[3] else d2
                is_tie = diff < 1e-4
                badge_col = MUTED if is_tie else drv_color[win_d]
                gap_txt = "<b>Tie</b> · 0.000s" if is_tie else f"<b>{win_d} faster</b> · <b>{diff:.3f}s</b>"
                fig_delta.add_annotation(
                    xref="paper", x=1.03, y=y_lbl, text=gap_txt, showarrow=False, xanchor="left",
                    font=dict(size=13, color=badge_col),
                    bgcolor="rgba(128, 128, 128, 0.10)", bordercolor=badge_col,
                    borderwidth=1, borderpad=5,
                )
            fig_delta.add_vline(x=0, line=dict(color=MUTED, width=1.4))
            fig_delta.update_layout(
                height=225, margin=dict(l=8, r=185, t=28, b=8),
                barmode="group", bargap=0.32, bargroupgap=0.0,
                dragmode=False,
                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
                xaxis=dict(
                    range=[-max_abs * 1.15, max_abs * 1.15], zeroline=False,
                    ticksuffix="s", showgrid=False,
                ),
                yaxis=dict(autorange="reversed", title_text=""),
            )
            st.plotly_chart(fig_delta, key="sector_delta", width="stretch", config={"displayModeBar": False})
            tyre_desc = "all tyres" if tyre == "All" else f"{tyre} tyres"
            st.caption(
                f"0s = field median sector time across all drivers on {tyre_desc} in {season}. "
                "Bars to the left (negative) are faster than the field; bars to the right (positive) are slower. "
                "Brighter bar highlights the faster driver in each sector."
            )
        else:
            missing_h2h = [
                names.get(d, d) for d in (d1, d2)
                if rl.loc[rl.driver == d, ["s1", "s2", "s3"]].dropna(how="all").empty
            ]
            tyre_desc = "all tyres" if tyre == "All" else f"{tyre} tyres"
            who = " / ".join(missing_h2h) if missing_h2h else "one of the selected drivers"
            st.caption(f"Driver sector comparison unavailable: no clean laps on {tyre_desc} in {season} for {who}.")

    d_left, d_right = st.columns(2, gap="large")
    with d_left:
        st.markdown(f"**Time distribution · {season} · {SECTORS[sector]}{tyre_title}**", help=HELP["dist"])
        fig = go.Figure()
        if len(ft):
            lo, hi = weighted_percentile(ft, fw, [0.5, 99.5])
            for t in dtimes.values():
                dlo, dhi = np.percentile(t, [0.5, 99.5])
                lo, hi = min(lo, dlo), max(hi, dhi)
            pad = (hi - lo) * 0.05
            lo, hi = lo - pad, hi + pad
            nb = 30
            width = (hi - lo) / nb
            counts, edges = np.histogram(ft, bins=nb, range=(lo, hi), weights=fw)
            counts = counts.round().astype(int)
            pct = counts / fw.sum() * 100
            centers = (edges[:-1] + edges[1:]) / 2
            fig.add_trace(go.Bar(x=centers, y=pct, width=width * 0.92, marker_color="#9ec5f4", name="All laps",
                                 customdata=np.stack([counts, [fmt_time(a, is_lap) for a in edges[:-1]],
                                                      [fmt_time(b, is_lap) for b in edges[1:]]], axis=1),
                                 hovertemplate="%{customdata[1]} – %{customdata[2]}<br>%{customdata[0]} laps "
                                               "(%{y:.1f}%)<extra></extra>", showlegend=False))
            xs = np.linspace(lo, hi, 300)
            y_top = pct.max()
            if len(ft) >= MIN_CURVE_LAPS:       # too few laps make a misleading smooth curve
                overall = kde(ft, xs, fw) * width * 100
                fig.add_trace(go.Scatter(x=xs, y=overall, mode="lines", name="Overall (all drivers)",
                                         line=dict(color=BLUE, width=2.5), hoverinfo="skip"))
                y_top = max(y_top, overall.max())
            for d, t in dtimes.items():
                fig.add_vline(x=float(np.median(t)), line=dict(color=drv_color[d], dash="dot", width=1.5))
                if len(t) < 3:                   # median line only
                    continue
                driver_curve = kde(t, xs) * width * 100
                fig.add_trace(go.Scatter(x=xs, y=driver_curve, mode="lines", name=labels[d],
                                         line=dict(color=drv_color[d], width=2.5),
                                         hovertemplate=f"<b>{labels[d]}</b><br>median {fmt_time(float(np.median(t)), is_lap)}"
                                                       f" ({gaps[d]:+.3f}s vs field)<extra></extra>"))
                y_top = max(y_top, driver_curve.max())
            # size the axis to the tallest of the bars and both curves so no curve is clipped
            fig.update_yaxes(range=[0, y_top * 1.08])
            fig.add_vline(x=field_median, line=dict(color=BLUE, dash="dot", width=1.5))
            step = next(s for s in (0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10) if (hi - lo) / s <= 8)
            ticks = np.arange(np.ceil(lo / step) * step, hi, step)
            dec = 0 if step >= 1 else (1 if step in (0.1, 0.2, 0.5) else 2)

            def tick_label(t: float) -> str:
                if is_lap:
                    return f"{int(t // 60)}:{t % 60:0{3 + dec if dec else 2}.{dec}f}"
                return f"{t:.{dec}f}s"

            fig.update_xaxes(tickvals=ticks, ticktext=[tick_label(t) for t in ticks],
                             title_text=("lap time" if is_lap else "sector time") + " →")
        fig.update_yaxes(title_text="% of laps", ticksuffix="%")
        fig.update_layout(height=400, margin=dict(l=8, r=8, t=8, b=8), bargap=0, dragmode=False,
                          legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
                          paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig, key="dist", width="stretch", config={"displayModeBar": False})
        if 0 < len(ft) < MIN_CURVE_LAPS:
            st.caption(f"Only {len(ft)} clean laps on {tyre} tyres in this race: bars only, no smoothed curve.")
        short = [labels[d] for d, t in dtimes.items() if len(t) < 3]
        if short:
            st.caption(f"Fewer than 3 laps for {', '.join(short)} on this selection: median line only.")
        missing = [labels[d] for d in drvs if d not in dtimes]
        if missing:
            st.caption(f"No clean laps{'' if tyre == 'All' else f' on {tyre} tyres'} for {', '.join(missing)}.")
        if gaps:
            dot = "display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px;background:{}"
            st.markdown("  \n".join(
                f"<span style='{dot.format(drv_color[d])}'></span>**{labels[d]}** · median "
                f"{fmt_time(float(np.median(dtimes[d])), is_lap)} · "
                f"{abs(g):.3f}s {'faster' if g < 0 else 'slower'} than the field · {len(dtimes[d])} laps"
                for d, g in sorted(gaps.items(), key=lambda kv: kv[1])), unsafe_allow_html=True)
        on_tyre = "" if tyre == "All" else f" on {tyre} tyres"
        st.caption(f"{int(fw.sum()):,} clean race laps{on_tyre} from {segment_laps(track, season, tyre).driver.nunique()} "
                   "drivers.")

    # NEW PLOT: Top 10 fastest drivers for the current track, season, segment, and tyre selection
    with d_right:
        if not rl.empty:
            h_left, h_right = st.columns([1.9, 1], vertical_alignment="center")
            with h_right:
                top10_mode = st.segmented_control(
                    "Top 10 metric", ["fastest", "median"],
                    format_func={"fastest": "Fastest", "median": "Median"}.get,
                    key="top10_mode", required=True, label_visibility="collapsed", width="stretch",
                )
            is_fast = top10_mode == "fastest"
            agg_fn = "min" if is_fast else "median"
            mode_lbl = "fastest" if is_fast else "median pace"

            top10 = rl.groupby("driver", as_index=False)[col].agg(agg_fn).nsmallest(10, col)
            best_t = float(top10[col].iloc[0])
            top10["gap"] = top10[col] - best_t
            top10["label"] = top10["driver"].map(lambda d: names.get(d, d))   # names only: half-width chart
            lead_tag = "fastest" if is_fast else "quickest"
            top10["text"] = [
                f"<span style='color:{drv_color[d]}'><b>{fmt_time(t, is_lap)} ({lead_tag})</b></span>" if (g == 0 and d in drv_color)
                else f"{fmt_time(t, is_lap)} ({lead_tag})" if g == 0
                else f"<span style='color:{drv_color[d]}'><b>+{g:.3f}s ({fmt_time(t, is_lap)})</b></span>" if d in drv_color
                else f"+{g:.3f}s ({fmt_time(t, is_lap)})"
                for d, t, g in zip(top10["driver"], top10[col], top10["gap"])
            ]
            bar_colors = [drv_color.get(d, "#9ec5f4") for d in top10["driver"]]
            y_ticktext = [
                f"<span style='color:{drv_color[d]}'><b>{lbl}</b></span>" if d in drv_color else lbl
                for d, lbl in zip(top10["driver"], top10["label"])
            ]

            max_gap = float(top10["gap"].max())
            x_max = max(max_gap * 1.3, 0.1)
            top10_key = f"top10_{st.session_state.get('top10_nonce', 0)}"

            def on_top10_click() -> None:
                pts = st.session_state.get(top10_key, {}).get("selection", {}).get("points", [])
                if not pts:
                    return
                cd = pts[0].get("customdata")
                if not cd or len(cd) < 3:
                    return
                drv = cd[2]
                cur = list(st.session_state.drivers)
                if drv in cur:
                    cur.remove(drv)                    # click again to deselect
                elif len(cur) < MAX_DRIVERS:
                    cur.append(drv)
                else:
                    cur = cur[1:] + [drv]              # when full, replace the oldest selection
                st.session_state.drivers = cur
                st.session_state.top10_nonce = st.session_state.get("top10_nonce", 0) + 1

            with h_left:
                st.markdown(
                    f"**Top 10 {mode_lbl} · {season} · {SECTORS[sector]}{tyre_title}**<br>"
                    f"<span style='color:{MUTED};font-size:0.85rem'>click a bar to compare</span>",
                    unsafe_allow_html=True,
                )

            fig_top = go.Figure()
            fig_top.add_trace(go.Bar(
                x=top10["gap"],
                y=top10["label"],
                orientation="h",
                marker_color=bar_colors,
                text=top10["text"],
                textposition="outside",
                cliponaxis=False,
                hoverinfo="skip",
            ))
            hover_lbl = "Best" if is_fast else "Median"
            fig_top.add_trace(go.Bar(
                x=np.maximum(top10["gap"], x_max * 0.22),
                y=top10["label"],
                orientation="h",
                marker_color="rgba(0,0,0,0)",
                customdata=np.stack(
                    [[fmt_time(t, is_lap) for t in top10[col]], top10["gap"], top10["driver"]],
                    axis=1,
                ),
                hovertemplate=f"<b>%{{y}}</b><br>{hover_lbl}: %{{customdata[0]}} (+%{{customdata[1]:.3f}}s)<br>Click to toggle<extra></extra>",
            ))
            fig_top.update_layout(
                height=400,
                margin=dict(l=8, r=130, t=8, b=8),
                barmode="overlay",
                dragmode=False,
                clickmode="event+select",
                showlegend=False,
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                xaxis=dict(
                    title_text=("Gap to fastest (s) →" if is_fast else "Gap to quickest median (s) →"),
                    range=[0, x_max],
                    ticksuffix="s",
                ),
                yaxis=dict(
                    autorange="reversed",
                    title_text="",
                    tickmode="array",
                    tickvals=top10["label"],
                    ticktext=y_ticktext,
                ),
            )
            st.plotly_chart(
                fig_top,
                key=top10_key,
                on_select=on_top10_click,
                selection_mode="points",
                width="stretch",
                config={"displayModeBar": False},
            )
            if is_fast:
                st.caption("Ranks each driver's single quickest clean time.")
            else:
                st.caption("Ranks each driver's typical (median) pace across clean laps.")
        else:
            st.info("No clean laps on this selection.")


# --------------------------------------------------------------------------- 3. strategy explorer
if view == "strategy":
    st.markdown(
        "<span style='font-size:1.65rem;font-weight:700;line-height:1.2'>"
        f"{VIEWS['strategy']}</span>",
        unsafe_allow_html=True, help=HELP["strategy"], width="content",
    )
    st.markdown("*How do tyre and pit-stop choices shape the race?*")
    strat_laps, stint_tbl = strategy_tables(track)
    if strat_laps.empty:
        st.info(f"No strategy data for {TRACK_LABEL[track]} yet.")
    else:
        has_focus = season in set(strat_laps.season)
        hl = st.session_state.hl_tyre
        t1, t2 = st.columns([1, 6], vertical_alignment="center")
        t1.markdown("**Highlight tyre**")
        with t2:
            st.segmented_control("Highlight tyre", ["All", "Soft", "Medium", "Hard"], key="hl_tyre",
                                 required=True, label_visibility="collapsed", width="stretch")

        # ---- KPI boxes (every season with strategy data at this track)
        k = strategy_kpis(track)
        rule_yrs = ", ".join(f"'{s % 100:02d}" for s in k["rule_seasons"])
        rule_names = " / ".join(dict.fromkeys(RULE_SEASONS[(track, s)] for s in k["rule_seasons"]))
        stop_sub = f"Per finisher ({k['std_span']}"
        stop_sub += f" excl. {rule_yrs}) · {k['stops_rule']:.2f} under the {rule_names}" if rule_yrs else ")"
        if has_focus and season in k["stops_by_season"]:
            stop_sub += f" · {season}: {k['stops_by_season'][season]:.2f}"
        k1, k2, k3, k4 = st.columns(4)
        with k1:
            kpi_card("Avg pit stops", f"{k['stops_std']:.2f} stops", stop_sub)
        with k2:
            kpi_card("Most-used tyre", f"{k['tyre']} · {k['tyre_pct']:.0f}%", f"Share of clean race laps ({k['span']})")
        with k3:
            kpi_card("Median stint length", f"{k['stint_med']:.0f} laps",
                     f"Median laps per stint, finishers ({k['span']})")
        with k4:
            race_stops = SSTOPS.loc[
                (SSTOPS.track == track)
                & (SSTOPS.season == season)
                & (SSTOPS.kind == "stop")
            ]
            first_pit_laps = race_stops.groupby("driver")["lap"].min()
            median_first_pit = first_pit_laps.median()

            kpi_card(
                "Median first pit lap",
                f"Lap {median_first_pit:g}" if pd.notna(median_first_pit) else "–",
                f"{season} · {len(first_pit_laps)} drivers with a recorded stop",
            )

        # ---- stint strategies by driver (focused year)
        st.markdown(f"**Stint strategies by driver · {season}** <span style='color:{MUTED};font-size:0.85rem'>"
                    "· finishing order (P1 top) · click a driver to compare</span>", unsafe_allow_html=True,
                    help=HELP["stints"])
        if not has_focus:
            st.info(no_strategy_msg(track, season))
        else:
            fig = stint_figure(track, season, hl, tuple(drvs), tuple(drv_color.items()))
            st.plotly_chart(fig, key=f"stints_{st.session_state.strat_nonce}", on_select=on_stint_click,
                            selection_mode="points", width="stretch", config={"displayModeBar": False})
            st.caption("A stint ends at every pit stop, red-flag stops included (◆), whether or not the tyres were "
                       "changed (hover a bar to see). OUT = retired; +1 lap = finished a lap down (lapped cars stop "
                       "when the leader takes the flag).")

        # ---- tyre wear vs tyre life (focused year): split after-a-stop vs race-start stints
        st.markdown(f"**Tyre wear vs tyre life · {season}**", help=HELP["wear"])
        if not has_focus:
            st.info(no_strategy_msg(track, season))
        else:
            st.session_state.setdefault("fuel", 0.03)
            st.session_state.setdefault("show_race_start", True)
            eff_fuel = round(float(st.session_state.fuel), 2)
            is_raw = eff_fuel == 0
            show_rs = bool(st.session_state.show_race_start)
            wear = wear_curves(track, season, eff_fuel)
            dry = ["Soft", "Medium", "Hard"]

            mode_desc = "raw stopwatch pace, no fuel correction" if is_raw else f"fuel-corrected at {eff_fuel:.2f} s/lap"
            st.markdown(
                f"<div style='font-size:1.1rem;font-weight:700;margin:0.1rem 0 0.15rem'>"
                f"{wear_headline(wear['panels'], season, is_raw)}</div>"
                f"<div style='color:{MUTED};font-size:0.86rem;line-height:1.4;margin-bottom:0.55rem'>"
                f"Time lost against each tyre set's first 3 laps ({mode_desc}). "
                f"<b>Coloured</b> = stints that began after a pit stop (tyre wear). "
                f"<b>Grey</b> = stints from the race start."
                f"</div>",
                unsafe_allow_html=True,
            )

            c_chk, c_fuel = st.columns([1.2, 3.6], vertical_alignment="center")
            with c_chk:
                st.checkbox("Show race-start stints", key="show_race_start")
            with c_fuel:
                st.slider(
                    "Fuel effect (lap time gained per lap)",
                    0.0,
                    0.08,
                    step=0.01,
                    key="fuel",
                    format="%.2f s/lap",
                )

            # Theme-adaptive compound header colours (Medium shifts slightly deeper on Light mode for contrast)
            panel_lbl_color = {
                "Soft": TYRE_COLORS["Soft"],
                "Medium": "#f5c518" if _DARK else "#b58900",
                "Hard": HARD_LINE,
            }

            # Per-panel summary header row aligned over the 3 compound panels
            hcols = st.columns(3, gap="medium")
            for col, c in zip(hcols, dry):
                p = wear["panels"][c]
                n_af = p["after_stop"]["n_stints"]
                slope = p["slope"]
                hdr_op = 1.0 if hl in ("All", c) else 0.35
                stint_word = "stint" if n_af == 1 else "stints"
                if slope is not None:
                    rate_html = (
                        f"<span style='font-size:1.45rem;font-weight:700;font-variant-numeric:tabular-nums'>"
                        f"{slope:+.1f} s</span> "
                        f"<span style='color:{MUTED};font-size:0.85rem'>/ 10 laps</span>"
                    )
                    sub_txt = f"after a stop · {n_af} {stint_word}"
                elif n_af < MIN_WEAR_STINTS:
                    rate_html = f"<span style='color:{MUTED};font-size:1.25rem;font-weight:600'>Too few stints</span>"
                    sub_txt = (
                        f"after a stop · {n_af} {stint_word} (need {MIN_WEAR_STINTS} to rate)"
                        if n_af > 0
                        else "after a stop · 0 stints"
                    )
                else:
                    rate_html = f"<span style='color:{MUTED};font-size:1.25rem;font-weight:600'>Too few laps</span>"
                    sub_txt = f"after a stop · {n_af} {stint_word} (too few overlapping laps)"
                with col:
                    st.markdown(
                        f"<div style='opacity:{hdr_op:.2f};padding-left:0.2rem;margin-top:0.25rem'>"
                        f"<div style='color:{panel_lbl_color[c]};font-size:0.9rem;font-weight:700;line-height:1.2'>{c}</div>"
                        f"<div style='line-height:1.3;margin-top:0.05rem'>{rate_html}</div>"
                        f"<div style='color:{MUTED};font-size:0.8rem;line-height:1.3'>{sub_txt}</div>"
                        f"</div>",
                        unsafe_allow_html=True,
                    )

            # Shared X and Y bounds across all 3 compound panels
            x_vals, y_vals = [], [0.0]
            for c in dry:
                p = wear["panels"][c]
                af_c, rs_c = p["after_stop"]["curve"], p["race_start"]["curve"]
                if not af_c.empty:
                    x_vals += [float(af_c.life.max())]
                    y_vals += [float(af_c.med.min()), float(af_c.med.max())]
                if show_rs and not rs_c.empty:
                    x_vals += [float(rs_c.life.max())]
                    y_vals += [float(rs_c.med.min()), float(rs_c.med.max())]
                for d in drvs:
                    dd = wear["drivers"].get((d, c))
                    if dd is None:
                        continue
                    sub_d = dd if show_rs else dd[dd.stint_type == "after_stop"]
                    if not sub_d.empty:
                        x_vals += [float(sub_d.life.max())]
                        y_vals += [float(sub_d.delta.min()), float(sub_d.delta.max())]

            raw_xmax = max(x_vals) if x_vals else 30.0
            x_max = int(max(20, np.ceil(raw_xmax / 5.0) * 5))
            lo_y, hi_y = min(y_vals), max(y_vals)
            if hi_y - lo_y < 1.2:
                mid = (lo_y + hi_y) / 2.0
                lo_y, hi_y = mid - 0.6, mid + 0.6
            pad = max(0.35, (hi_y - lo_y) * 0.16)
            y_range = [lo_y - pad, hi_y + pad]

            fig = make_subplots(rows=1, cols=3, shared_xaxes=True, shared_yaxes=True, horizontal_spacing=0.05)
            for i, c in enumerate(dry, start=1):
                p = wear["panels"][c]
                af_c, rs_c = p["after_stop"]["curve"], p["race_start"]["curve"]
                n_af, n_rs = p["after_stop"]["n_stints"], p["race_start"]["n_stints"]
                is_rated = p["slope"] is not None
                op = 1.0 if hl in ("All", c) else 0.25
                line_c = HARD_LINE if c == "Hard" else TYRE_COLORS[c]

                fig.add_hline(y=0, line=dict(color=MUTED, dash="dash", width=1), opacity=0.65, row=1, col=i)
                has_any = False
                label_pts = {}

                # 1. Grey race-start curve (behind the coloured after-a-stop curve)
                if show_rs:
                    if not rs_c.empty:
                        has_any = True
                        fig.add_trace(
                            go.Scatter(
                                x=rs_c.life,
                                y=rs_c.med,
                                mode="lines",
                                name="race start",
                                showlegend=False,
                                opacity=0.85 * op,
                                line=dict(color=MUTED, width=1.8),
                                customdata=rs_c.n,
                                hovertemplate=(
                                    f"<b>{c} · race start</b><br>"
                                    "Tyre life %{x} · %{y:+.2f} s · %{customdata} cars<extra></extra>"
                                ),
                            ),
                            row=1,
                            col=i,
                        )
                        label_pts["race_start"] = (float(rs_c.life.iloc[-1]), float(rs_c.med.iloc[-1]))
                    else:
                        rs_note = "no race-start stints" if n_rs == 0 else f"<3 race-start cars ({n_rs})"
                        fig.add_annotation(
                            x=x_max * 0.5,
                            y=y_range[0] + (y_range[1] - y_range[0]) * 0.08,
                            text=rs_note,
                            showarrow=False,
                            font=dict(size=10.5, color=MUTED),
                            opacity=0.85 * op,
                            row=1,
                            col=i,
                        )

                # 2. Coloured after-a-stop curve (real tyre wear)
                if not af_c.empty:
                    has_any = True
                    fig.add_trace(
                        go.Scatter(
                            x=af_c.life,
                            y=af_c.med,
                            mode="lines",
                            name="after a stop",
                            showlegend=False,
                            opacity=(1.0 if is_rated else 0.55) * op,
                            line=dict(color=line_c, width=2.8 if is_rated else 1.8),
                            customdata=af_c.n,
                            hovertemplate=(
                                f"<b>{c} · after a stop</b><br>"
                                "Tyre life %{x} · %{y:+.2f} s · %{customdata} cars<extra></extra>"
                            ),
                        ),
                        row=1,
                        col=i,
                    )
                    label_pts["after_stop"] = (float(af_c.life.iloc[-1]), float(af_c.med.iloc[-1]))

                # 3. Picked driver overlays (filled markers = after a stop, hollow = race start)
                for d in drvs:
                    dd = wear["drivers"].get((d, c))
                    if dd is None:
                        continue
                    for _, one in dd.groupby("tset"):
                        st_type = one.stint_type.iloc[0]
                        if st_type == "race_start" and not show_rs:
                            continue
                        has_any = True
                        st_lbl = "after a stop" if st_type == "after_stop" else "race start"
                        sym = "circle" if st_type == "after_stop" else "circle-open"
                        fig.add_trace(
                            go.Scatter(
                                x=one.life,
                                y=one.delta,
                                mode="markers",
                                showlegend=False,
                                opacity=0.9 * op,
                                marker=dict(size=5.5, color=drv_color[d], symbol=sym,
                                            line=dict(width=1.5, color=drv_color[d])),
                                customdata=one.lap,
                                hovertemplate=(
                                    f"<b>{names.get(d, d)}</b> ({st_lbl})<br>"
                                    "Tyre life %{x} (race lap %{customdata}) · %{y:+.2f} s<extra></extra>"
                                ),
                            ),
                            row=1,
                            col=i,
                        )

                if not has_any:
                    fig.add_trace(
                        go.Scatter(x=[1], y=[0], mode="markers", marker=dict(opacity=0),
                                   hoverinfo="skip", showlegend=False),
                        row=1,
                        col=i,
                    )
                    empty_txt = "no dry stints" if (n_af == 0 and n_rs == 0) else "too few stints"
                    fig.add_annotation(
                        x=x_max * 0.5,
                        y=0.0,
                        text=empty_txt,
                        showarrow=False,
                        yshift=14,
                        font=dict(size=11, color=MUTED),
                        opacity=0.8 * op,
                        row=1,
                        col=i,
                    )

                # 4. Direct inline line labels with overlap/edge guards
                close_pair = (
                    "after_stop" in label_pts
                    and "race_start" in label_pts
                    and abs(label_pts["after_stop"][0] - label_pts["race_start"][0]) < x_max * 0.28
                    and abs(label_pts["after_stop"][1] - label_pts["race_start"][1]) < (y_range[1] - y_range[0]) * 0.18
                )
                for kind, (lx, ly) in label_pts.items():
                    near_right = lx > x_max * 0.68
                    if kind == "after_stop":
                        txt = "after a stop" if is_rated else f"after a stop · {n_af}"
                        col_txt = panel_lbl_color[c]
                        lbl_op = (1.0 if is_rated else 0.78) * op
                    else:
                        txt = "race start"
                        col_txt = MUTED
                        lbl_op = 0.9 * op
                    yshift = 12 if near_right else 0
                    if close_pair:
                        other_y = label_pts["race_start" if kind == "after_stop" else "after_stop"][1]
                        yshift = 12 if ly >= other_y else -12
                    fig.add_annotation(
                        x=lx,
                        y=ly,
                        text=txt,
                        showarrow=False,
                        xanchor="right" if near_right else "left",
                        xshift=-2 if near_right else 6,
                        yshift=yshift,
                        font=dict(size=10.5, color=col_txt),
                        opacity=lbl_op,
                        row=1,
                        col=i,
                    )

            # Clean integer/half-second Y ticks formatted like -1s, 0, +1s, +2s
            y_span = y_range[1] - y_range[0]
            step = 0.5 if y_span <= 2.4 else (1.0 if y_span <= 6.5 else 2.0)
            t_start = np.ceil(y_range[0] / step) * step
            t_vals = np.arange(t_start, y_range[1] + 1e-9, step)
            t_text = [
                "0" if abs(v) < 1e-6 else (f"{v:+.1f}s" if step < 1.0 else f"{v:+.0f}s")
                for v in t_vals
            ]

            grid_col = "rgba(255,255,255,0.08)" if _DARK else "rgba(0,0,0,0.08)"
            fig.update_xaxes(
                range=[0, x_max],
                showgrid=False,
                zeroline=False,
                showspikes=True,
                spikemode="across",
                spikesnap="cursor",
                spikethickness=1,
                spikecolor=MUTED,
                spikedash="solid",
            )
            fig.update_yaxes(
                range=y_range,
                tickmode="array",
                tickvals=t_vals,
                ticktext=t_text,
                showgrid=True,
                gridcolor=grid_col,
                zeroline=False,
            )
            fig.update_xaxes(title_text="Tyre life (laps on this set) →", row=1, col=2)
            fig.update_layout(
                height=310,
                margin=dict(l=8, r=12, t=10, b=8),
                dragmode=False,
                hovermode="x",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
            )
            st.plotly_chart(fig, key="tyre_wear", width="stretch", config={"displayModeBar": False})
            drv_note = " · Picked drivers: ● after a stop, ○ race start." if drvs else ""
            st.caption(
                f"X · tyre life (laps on this tyre set, 0–{x_max}) · Y · seconds lost vs set's first 3 laps "
                f"· same scale in all panels ({mode_desc}).{drv_note}"
            )
            missing_wear = [
                d for d in drvs
                if not any(
                    (dd := wear["drivers"].get((d, c))) is not None
                    and not (dd if show_rs else dd[dd.stint_type == "after_stop"]).empty
                    for c in dry
                )
            ]
            if missing_wear:
                miss_names = ", ".join(names.get(d, d) for d in missing_wear)
                has_rs_only = not show_rs and any(
                    (dd := wear["drivers"].get((d, c))) is not None and not dd.empty
                    for d in missing_wear for c in dry
                )
                if has_rs_only:
                    st.caption(f"No after-a-stop wear data for {miss_names} (enable 'Show race-start stints' to view race-start laps).")
                else:
                    st.caption(f"No tyre-wear data for {miss_names} in {season} (fewer than 5 usable dry green-flag laps on a tyre set, e.g. early retirement).")

        # ---- tyre composition over time (every season with strategy data at this track)
        st.markdown(f"**Tyre composition over time** <span style='color:{MUTED};font-size:0.85rem'>"
                    "· click a tyre to highlight</span>", unsafe_allow_html=True, help=HELP["composition"])
        cl = strat_laps[strat_laps.is_clean]
        comp = (cl.groupby(["season", "compound_rel"]).size().unstack(fill_value=0)
                .reindex(columns=[c for c in TYRE_ORDER if c in set(cl.compound_rel)], fill_value=0))
        yrs = list(range(int(comp.index.min()), int(comp.index.max()) + 1))
        comp = comp.reindex(yrs, fill_value=0)              # seasons with no race stay as empty slots
        comp_pct = comp.div(comp.sum(axis=1).replace(0, np.nan), axis=0) * 100
        fig = go.Figure()
        for c in comp_pct.columns:
            fig.add_trace(go.Bar(x=[str(s) for s in yrs], y=comp_pct[c], name=c, marker_color=TYRE_COLORS[c],
                                 marker_line=dict(color=TYRE_EDGE, width=0.6),
                                 opacity=1 if hl in ("All", c) else 0.25,
                                 customdata=np.stack([[c] * len(yrs), comp[c].to_numpy()], axis=1),
                                 hovertemplate="%{x} · <b>%{customdata[0]}</b>: %{y:.0f}% "
                                               "(%{customdata[1]} laps)<extra></extra>"))
        for i, s in enumerate(yrs):
            if comp.loc[s].sum() == 0:      # x is the category's position (a "2020" string would be read as 2020)
                empty_lbl = "no<br>race" if race_laps(track, s).empty else "no tyre<br>data"
                fig.add_annotation(x=i, y=8, text=empty_lbl, showarrow=False, font=dict(size=10, color=MUTED))
        fig.update_layout(height=320, margin=dict(l=8, r=8, t=8, b=8), barmode="stack", dragmode=False,
                          bargap=0.35, clickmode="event+select",
                          legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
                          paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                          xaxis=dict(type="category", title_text="Season →", tickmode="array",
                                     tickvals=[str(s) for s in yrs],
                                     ticktext=[f"<b style='color:{F1_RED}'>{s}</b>" if s == season else str(s)
                                               for s in yrs]),
                          yaxis=dict(title_text="% of clean laps", ticksuffix="%", range=[0, 100]))
        st.plotly_chart(fig, key=f"tyre_comp_{st.session_state.strat_nonce}", on_select=on_tyre_click,
                        selection_mode="points", width="stretch", config={"displayModeBar": False})



st.caption("Data: all via FastF1. Race results through its Jolpica-F1 (Ergast) interface, lap/sector timing "
           "and car positions from F1 live timing, track outline from MultiViewer. Grid, maps and "
           "every clean race lap are pre-built by `scripts/build_data.py`; every race lap and pit stop by "
           "`scripts/build_strategy.py`. Prototype for DS 511.")

# Sync sticky navbar's solid background with the active Streamlit theme (instant on Light/Dark toggle)
# The script runs in the page itself (not in an iframe that a rerun can replace, which left the observer dead
# and the bar stuck in the old theme after switching views). It copies the page background into the CSS
# variable --f1-page-bg that the navbar's style reads, so a re-rendered navbar picks it up too.
st.html("""<script>
if (!window.__f1NavBg) {
  window.__f1NavBg = true;
  let queued = false;
  const sync = () => {
    queued = false;
    const app = document.querySelector('.stApp');
    if (!app) return;
    const bg = getComputedStyle(app).backgroundColor;
    if (bg && bg !== 'rgba(0, 0, 0, 0)' && bg !== 'transparent')
      document.documentElement.style.setProperty('--f1-page-bg', bg);
  };
  const later = () => { if (!queued) { queued = true; requestAnimationFrame(sync); } };
  sync();
  // a theme switch swaps the page's style sheets and the app's classes
  new MutationObserver(later).observe(document.head, {childList: true, subtree: true, characterData: true});
  new MutationObserver(later).observe(document.body, {attributes: true, subtree: true, attributeFilter: ['class']});
}
</script>""", unsafe_allow_javascript=True)

# Plotly's click-to-select uses the point under the last *hover*. Each rerun redraws the charts, so a click
# or tap with no mouse movement first (touchscreens) selected nothing until the second try. Sending the chart
# a hover at the pointer just before each press makes the first click count.
st.html("""<script>
if (!window.__f1HoverBeforeClick) {
  window.__f1HoverBeforeClick = true;
  document.addEventListener("pointerdown", (e) => {
    const drag = e.target.closest && e.target.closest(".js-plotly-plot .nsewdrag");
    if (drag) drag.dispatchEvent(new MouseEvent("mousemove",
        {clientX: e.clientX, clientY: e.clientY, bubbles: true}));
  }, true);
}
</script>""", unsafe_allow_javascript=True)
