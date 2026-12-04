"""F1 Circuit Explorer: Streamlit prototype covering every circuit on the 2026 F1 calendar.

All data comes from FastF1, pre-built into ./data by scripts/build_data.py: grid
history, track outlines and every clean race lap since 2018 (data/laps.csv.gz). The
app itself never calls FastF1, so it needs no credentials and no network access.
"""

from __future__ import annotations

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
# Pit Wall dark palette for Strategy Explorer: high contrast for Pirelli tyres, amber/white for selection
PW_BG, PW_CARD, PW_PLOT, PW_BORDER = "#13161f", "#1b1f2b", "#181c26", "#2c3244"
PW_TEXT, PW_MUTED, PW_GRID = "#f1f3f5", "#9aa1b2", "rgba(154,161,178,0.16)"
PW_SELECT = "#fbbf24"                # amber selection accent (leaves red exclusively for Soft tyre)
PW_FIELD_BAR = "#3b82f6"             # field baseline bars on dark Pit Wall surface
TEAM_COLOR = "#2dd4bf"               # bright teal constructor overlay (distinct from blue, amber & driver slots)
# one colour per compared driver (neither is the field's blue); more than two curves gets too busy
DRIVER_COLORS = ["#eb6834", "#d6336c"]
MAX_DRIVERS = len(DRIVER_COLORS)
MIN_CURVE_LAPS = 15      # fewer field laps than this on a tyre: bars only, no smoothed curve

# Official Pirelli compound colours on the dark Pit Wall background (>7:1 contrast for S / M / H)
DRY_2018_LADDER = ["Hypersoft", "Ultrasoft", "Supersoft", "Soft", "Medium", "Hard", "Superhard"]
STRATEGY_COMPOUNDS = ["Soft", "Medium", "Hard", "Intermediate", "Wet"]
TYRE_COLORS = {
    "Soft": "#ff3b30",
    "Medium": "#ffd60a",
    "Hard": "#f4f6fb",
    "Intermediate": "#22c55e",
    "Wet": "#38bdf8",
    "Unknown": "#64748b",
}
TYRE_BAND_RGBA = {
    "Soft": "rgba(255, 59, 48, 0.16)",
    "Medium": "rgba(255, 214, 10, 0.16)",
    "Hard": "rgba(244, 246, 251, 0.16)",
    "Intermediate": "rgba(34, 197, 94, 0.16)",
    "Wet": "rgba(56, 189, 248, 0.16)",
}
TEAM_CANON = {
    "Red Bull Racing": "Red Bull",
    "Alpine F1 Team": "Alpine",
    "Haas F1 Team": "Haas",
    "Cadillac F1 Team": "Cadillac",
    "RB": "Racing Bulls",
    "RB F1 Team": "Racing Bulls",
    "Alfa Romeo Racing": "Alfa Romeo",
    "Kick Sauber": "Sauber",
}
CRASH_STATUSES = {"Collision", "Accident", "Collision damage", "Spun off"}
# One-off FIA rule races excluded from baseline stop averages, plus season-chart explanations
RULE_2STOP_RACES = {("Monaco", 2025)}
SEASON_CALLOUTS = {
    ("Monaco", 2024): "Lap-1 red flag<br>(free tyre swap)",
    ("Monaco", 2025): "2-stop rule",
    ("Monaco", 2026): "Late caution<br>(Soft sprint)",
}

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
    "strategy": "Pit Wall view of race strategy at this circuit: pit-stop distribution (with 2025's one-off "
                "2-stop rule separated), stacked season stops & retirements (with gaps where no race ran), "
                "weekend-normalized Soft / Medium / Hard usage since 2018, fuel-corrected tyre wear, and "
                "each driver's stint timeline for the focused year.",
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
      .st-key-navbar {{ background: {PAGE_BG}; padding: 0.35rem 0 0.6rem;
        border-bottom: 3px solid {F1_RED}; }}
      h1.title {{ font-size: 1.9rem; margin: 0; }}
      .rule {{ border-top: 3px solid {F1_RED}; margin: 0.2rem 0 0.6rem; }}
      .badge {{ background:{F1_RED}; color:#fff; border-radius:4px; padding:0 7px; margin-right:6px; font-size:0.85em; }}
      div[data-testid="stMetricValue"] {{ font-size: 1.6rem; }}
      .st-key-gap_faster div[data-testid="stMetricValue"] {{ color: {GAIN}; font-size: 1.35rem; }}
      .st-key-gap_slower div[data-testid="stMetricValue"] {{ color: {LOSS}; font-size: 1.35rem; }}
      /* Dark Pit Wall theme for Strategy Explorer; amber/white selection leaves red strictly for Soft tyre */
      .st-key-strategy_shell {{
        background: {PW_BG}; color: {PW_TEXT}; border: 1px solid {PW_BORDER};
        border-radius: 12px; padding: 1.15rem 1.3rem 1.35rem; margin-top: 0.55rem;
      }}
      .st-key-strategy_shell p, .st-key-strategy_shell label,
      .st-key-strategy_shell span:not(.badge) {{ color: inherit; }}
      .st-key-strategy_filters {{
        background: {PW_CARD} !important; border: 1px solid {PW_BORDER} !important;
        border-radius: 10px !important; padding: 0.75rem 1rem 0.65rem !important;
      }}
      /* Override Streamlit's red active accent inside Strategy Explorer to Pit Wall Amber */
      .st-key-strategy_shell [data-baseweb="button-group"] button {{
        background: #232838 !important; color: {PW_TEXT} !important;
        border: 1px solid {PW_BORDER} !important;
      }}
      .st-key-strategy_shell [data-baseweb="button-group"] button[aria-pressed="true"],
      .st-key-strategy_shell [data-baseweb="button-group"] button[aria-checked="true"] {{
        background: rgba(251, 191, 36, 0.18) !important; color: {PW_SELECT} !important;
        border: 1.5px solid {PW_SELECT} !important; font-weight: 700 !important;
      }}
      .st-key-strategy_shell [data-baseweb="slider"] div[role="slider"] {{
        background-color: {PW_SELECT} !important; border-color: #ffffff !important;
      }}
      .st-key-strategy_shell [data-testid="stTickBarMin"],
      .st-key-strategy_shell [data-testid="stTickBarMax"],
      .st-key-strategy_shell [data-testid="stThumbValue"] {{ color: {PW_MUTED} !important; }}
      .st-key-strategy_shell [data-baseweb="select"] > div {{
        background-color: #232838 !important; color: {PW_TEXT} !important;
        border-color: {PW_BORDER} !important;
      }}
      .pw-kpi {{
        background: {PW_CARD}; border: 1px solid {PW_BORDER}; border-radius: 9px;
        padding: 0.68rem 0.85rem; height: 100%;
      }}
      .pw-kpi-lbl {{ font-size: 0.8rem; color: {PW_MUTED}; margin-bottom: 0.15rem; }}
      .pw-kpi-val {{ font-size: 1.35rem; font-weight: 700; color: {PW_TEXT}; line-height: 1.2; }}
      .pw-kpi-sub {{ font-size: 0.78rem; color: {PW_MUTED}; margin-top: 0.22rem; line-height: 1.25; }}
      .pw-year-chip {{
        display: inline-flex; align-items: center; gap: 6px; background: rgba(251, 191, 36, 0.14);
        border: 1.5px solid {PW_SELECT}; color: {PW_SELECT}; border-radius: 999px;
        padding: 2px 10px; font-size: 0.82rem; font-weight: 700;
      }}
    </style>
    """,
    unsafe_allow_html=True,
)


# --------------------------------------------------------------------------- data
def normalize_2018_compounds(laps: pd.DataFrame) -> pd.DataFrame:
    """Relabel 2018's three nominated dry compounds at each race to Soft / Medium / Hard, matching 2019+."""
    m18 = laps["season"] == 2018
    if not m18.any():
        return laps
    laps = laps.copy()
    for tr, grp in laps.loc[m18].groupby("track"):
        dry_used = [c for c in DRY_2018_LADDER if c in set(grp["compound"])]
        if len(dry_used) == 3:
            remap = dict(zip(dry_used, ("Soft", "Medium", "Hard")))
            idx = m18 & (laps["track"] == tr) & laps["compound"].isin(remap)
            laps.loc[idx, "compound"] = laps.loc[idx, "compound"].map(remap)
    return laps


@st.cache_data
def load_data():
    names = ("grid_results", "track_map", "corners", "race_drivers")
    laps = normalize_2018_compounds(pd.read_csv(DATA / "laps.csv.gz"))
    return (*(pd.read_csv(DATA / f"{name}.csv") for name in names), laps)


GRID, TRACK_MAP, CORNERS, RACE_DRIVERS, LAPS = load_data()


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
def grid_stats(track: str) -> pd.DataFrame:
    g = GRID[(GRID.track == track) & (GRID.grid.between(1, GRID_SLOTS))]
    stats = g.groupby("grid").agg(
        races=("position", "size"),
        win=("position", lambda p: (p == 1).mean()),
        podium=("position", lambda p: (p <= 3).mean()),
        finish=("position", "mean"),
    )
    return stats.reindex(range(1, GRID_SLOTS + 1))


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


def canon_team(raw) -> str:
    name = str(raw).strip() if pd.notna(raw) else ""
    return TEAM_CANON.get(name, name) or "Unknown"


def is_finished_status(s: pd.Series) -> pd.Series:
    txt = s.fillna("").astype(str)
    return (txt == "Finished") | (txt == "Lapped") | txt.str.startswith("+")


@st.cache_data
def track_strategy_data(track: str) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Returns (laps_with_stint, driver_strategy_summary, race_starters) for timed seasons at `track`."""
    tlaps = LAPS[LAPS.track == track].sort_values(["season", "driver", "lap"]).reset_index(drop=True)
    if tlaps.empty:
        empty = pd.DataFrame()
        return empty, empty, empty

    timed_seasons = sorted(tlaps.season.unique().tolist())
    g = GRID[(GRID.track == track) & (GRID.season.isin(timed_seasons))].copy()
    first_dates = g.groupby("season")["date"].transform("min")
    g = g[g.date == first_dates].copy()
    g["team_clean"] = g["team"].map(canon_team)
    g["finished"] = is_finished_status(g["status"])
    g["crash"] = g["status"].fillna("").isin(CRASH_STATUSES)

    rd = RACE_DRIVERS[RACE_DRIVERS.track == track].copy()
    rd["team_clean"] = rd["team"].map(canon_team)
    tlaps = tlaps.merge(
        rd[["season", "driver", "driver_name", "team_clean"]],
        on=["season", "driver"],
        how="left",
    )
    tlaps["driver_name"] = tlaps["driver_name"].fillna(tlaps["driver"])
    tlaps["team_clean"] = tlaps["team_clean"].fillna("Unknown")

    # A new tyre stint starts on a new race/driver, a compound change, or when tyre_life step != lap step
    same_drv = (tlaps.season == tlaps.season.shift()) & (tlaps.driver == tlaps.driver.shift())
    comp_chg = tlaps.compound != tlaps.compound.shift()
    tl_cur = pd.to_numeric(tlaps.tyre_life, errors="coerce")
    tl_prev = tl_cur.shift()
    age_jump = tl_cur.notna() & tl_prev.notna() & ((tlaps.lap - tlaps.lap.shift()) != (tl_cur - tl_prev))
    new_stint = (~same_drv) | comp_chg | age_jump
    tlaps["stint"] = new_stint.groupby([tlaps.season, tlaps.driver]).cumsum()
    tlaps["tl_num"] = tl_cur

    stints = tlaps.groupby(["season", "driver", "driver_name", "team_clean", "stint"], as_index=False).agg(
        compound=("compound", "first"),
        clean_laps=("lap", "size"),
        first_lap=("lap", "min"),
        last_lap=("lap", "max"),
        first_tl=("tl_num", "first"),
    )
    drv_strat = stints.groupby(["season", "driver", "driver_name", "team_clean"], as_index=False).agg(
        stints=("stint", "size"),
        clean_laps=("clean_laps", "sum"),
        median_stint_laps=("clean_laps", "median"),
        first_lap=("first_lap", "min"),
        last_lap=("last_lap", "max"),
        first_tl=("first_tl", "first"),
        strategy=("compound", lambda cs: " → ".join(c for c in cs if c != "Unknown")),
    )
    drv_strat = drv_strat.merge(
        g[["season", "driver", "position", "status", "finished", "crash"]],
        on=["season", "driver"],
        how="left",
    )
    drv_strat["finished"] = drv_strat["finished"].astype("boolean").fillna(False).astype(bool)
    drv_strat["crash"] = drv_strat["crash"].astype("boolean").fillna(False).astype(bool)

    # Catch pit stops hidden before the first clean lap (early VSC/SC/traffic stops) or on the penultimate lap.
    # A race-wide Lap-1 red-flag swap (e.g. Monaco 2024) sets first_off == 1 for >=5 cars and is NOT a pit stop.
    drv_strat["first_off"] = drv_strat["first_lap"] - drv_strat["first_tl"]
    off1_by_season = drv_strat.groupby("season")["first_off"].transform(lambda s: (s == 1).sum())
    pre_stop = drv_strat["first_off"].notna() & (
        (drv_strat["first_off"] >= 2) | ((drv_strat["first_off"] == 1) & (off1_by_season < 5))
    )
    max_race_lap = drv_strat.groupby("season")["last_lap"].transform("max")
    end_cars = drv_strat.groupby("season")["last_lap"].transform(lambda s: (s == s.max()).sum())
    late_stop = (
        (drv_strat["status"].fillna("") == "Finished")
        & (end_cars >= 3)
        & (drv_strat["last_lap"] == max_race_lap - 2)
    )
    drv_strat["pre_stop"] = pre_stop.astype(int)
    drv_strat["late_stop"] = late_stop.astype(int)
    drv_strat["stops"] = (drv_strat["stints"] - 1) + drv_strat["pre_stop"] + drv_strat["late_stop"]
    return tlaps, drv_strat, g


def season_stint_segments(tlaps_s: pd.DataFrame, starters_s: pd.DataFrame, drv_strat_s: pd.DataFrame) -> pd.DataFrame:
    """Reconstruct contiguous [start_lap, end_lap] tyre stints per starter in finishing order for one race."""
    if tlaps_s.empty or starters_s.empty:
        return pd.DataFrame()
    race_laps = int(tlaps_s["lap"].max())
    ds_lookup = drv_strat_s.set_index("driver")
    rows = []
    for r in starters_s.sort_values("position").itertuples():
        drv = r.driver
        status = str(r.status or "")
        fin = bool(r.finished)
        pos_lbl = f"P{int(r.position)}"
        sub = tlaps_s[tlaps_s["driver"] == drv]
        if sub.empty:
            rows.append({
                "driver": drv, "driver_name": r.driver_name, "team_clean": r.team_clean,
                "position": int(r.position), "pos_lbl": pos_lbl, "finished": fin, "status": status,
                "compound": "Out early", "start": 0.0, "end": 0.6, "laps": 0, "stops": 0,
            })
            continue
        meta = ds_lookup.loc[drv]
        pre_stop = int(meta["pre_stop"])
        late_stop = int(meta["late_stop"])
        stops_tot = int(meta["stops"])
        st_list = [
            (
                str(g["compound"].iloc[0]),
                int(g["lap"].min()),
                int(g["lap"].max()),
                float(g["tl_num"].iloc[0]) if pd.notna(g["tl_num"].iloc[0]) else np.nan,
            )
            for _, g in sub.groupby("stint")
        ]

        segs: list[tuple[str, int, int]] = []
        cur_start = 0
        if pre_stop:
            p0 = int(np.clip(round(float(meta["first_off"])), 1, max(st_list[0][1] - 1, 1)))
            segs.append(("Unrecorded", 0, p0))
            cur_start = p0

        for idx, (comp, f_lap, l_lap, f_tl) in enumerate(st_list):
            if idx + 1 < len(st_list):
                _, nxt_f_lap, _, nxt_tl = st_list[idx + 1]
                if pd.notna(nxt_tl) and (nxt_f_lap - nxt_tl) >= l_lap - 1:
                    pit = int(np.clip(round(nxt_f_lap - nxt_tl), l_lap, nxt_f_lap - 1))
                else:
                    pit = max(l_lap, nxt_f_lap - 2)
                segs.append((comp, cur_start, pit))
                cur_start = pit
            else:
                if late_stop:
                    segs.append((comp, cur_start, race_laps - 2))
                    segs.append(("Unrecorded", race_laps - 2, race_laps))
                elif status == "Finished":
                    segs.append((comp, cur_start, race_laps))
                elif status.startswith("+"):
                    parts = status[1:].split()
                    down = int(parts[0]) if parts and parts[0].isdigit() else 1
                    segs.append((comp, cur_start, max(l_lap, race_laps - down)))
                else:
                    segs.append((comp, cur_start, l_lap))

        for comp, a, b in segs:
            if b > a:
                rows.append({
                    "driver": drv, "driver_name": r.driver_name, "team_clean": r.team_clean,
                    "position": int(r.position), "pos_lbl": pos_lbl, "finished": fin, "status": status,
                    "compound": comp, "start": float(a), "end": float(b), "laps": int(b - a), "stops": stops_tot,
                })
    return pd.DataFrame(rows)


@st.cache_data
def default_normal_dry_season(track: str) -> int | None:
    """Pick the newest normal dry race at `track` (avoiding 2025's 2-stop rule, wet races, and short red-flag races)."""
    tl = LAPS[LAPS.track == track]
    if tl.empty:
        return None
    seasons_desc = sorted(tl["season"].unique().tolist(), reverse=True)
    counts_by_yr = tl.groupby("season").size()
    peak_laps = int(counts_by_yr.max())

    for min_comps in (3, 2):
        for yr in seasons_desc:
            if (track, int(yr)) in RULE_2STOP_RACES:
                continue
            sub = tl[tl["season"] == yr]
            if len(sub) < peak_laps * 0.68:
                continue
            wet_share = sub["compound"].isin(("Intermediate", "Wet")).mean()
            if wet_share >= 0.05:
                continue
            dry_vc = sub.loc[sub["compound"].isin(("Soft", "Medium", "Hard")), "compound"].value_counts()
            if int((dry_vc >= 35).sum()) >= min_comps:
                return int(yr)

    for yr in seasons_desc:
        if (track, int(yr)) not in RULE_2STOP_RACES:
            return int(yr)
    return int(seasons_desc[0])


def stint_wear_data(s_laps: pd.DataFrame):
    """Correct lap times by RACE lap for fuel burn (never resetting on pit stops), then measure each lap
    as time lost (s) against that stint's first 3 clean laps so every stint starts at 0."""
    max_lap = max(int(s_laps["lap"].max()), 40)
    fuel_rate = 3.15 / max_lap   # ~0.04–0.06 s/lap fuel penalty burned off per race lap
    df = s_laps.sort_values(["driver", "lap"]).copy()
    # Fuel correction uses race lap (`lap`), growing ~fuel_rate per race lap without resetting at pit stops
    df["fc_time"] = df["lap_time"] + (df["lap"] - 1) * fuel_rate

    stint_rows = []
    for (_, _), grp in df.groupby(["driver", "stint"], sort=False):
        if len(grp) < 4:
            continue
        base_3 = float(grp["fc_time"].iloc[:3].median())
        tl0 = int(grp["tyre_life_int"].iloc[0])
        g_out = grp.copy()
        g_out["stint_age"] = g_out["tyre_life_int"] - tl0 + 1
        g_out["time_lost"] = g_out["fc_time"] - base_3
        stint_rows.append(g_out)

    norm_df = pd.concat(stint_rows, ignore_index=True) if stint_rows else pd.DataFrame()
    panel_comps = ["Soft", "Medium", "Hard"]
    if not norm_df.empty:
        for wc in ("Intermediate", "Wet"):
            if norm_df.loc[norm_df["compound"] == wc, "driver"].nunique() >= 3:
                panel_comps.append(wc)

    curves: dict[str, dict] = {}
    for c in panel_comps:
        if norm_df.empty:
            curves[c] = {"xs": np.array([]), "med": np.array([]), "q25": np.array([]),
                         "q75": np.array([]), "cars": np.array([]), "laps": np.array([]), "slope10": np.nan}
            continue
        sub = norm_df[norm_df["compound"] == c]
        if len(sub) < 4:
            curves[c] = {"xs": np.array([]), "med": np.array([]), "q25": np.array([]),
                         "q75": np.array([]), "cars": np.array([]), "laps": np.array([]), "slope10": np.nan}
            continue
        ages = sub["stint_age"].to_numpy(int)
        vals = sub["time_lost"].to_numpy(float)
        drvs_arr = sub["driver"].to_numpy(str)
        pts = []
        for a in range(1, int(ages.max()) + 1):
            near = np.abs(ages - a) <= 1
            win = np.abs(ages - a) <= 2
            n_cars = len(set(drvs_arr[near]))
            # Strict cutoff: require >=3 distinct cars at this stint age
            if n_cars >= 3 and win.sum() >= 4:
                w = vals[win]
                pts.append((a, float(np.median(w)), float(np.percentile(w, 25)),
                            float(np.percentile(w, 75)), n_cars, int(win.sum())))
        if pts:
            xs = np.array([p[0] for p in pts], dtype=int)
            med = np.array([p[1] for p in pts], dtype=float)
            q25 = np.array([p[2] for p in pts], dtype=float)
            q75 = np.array([p[3] for p in pts], dtype=float)
            cars = np.array([p[4] for p in pts], dtype=int)
            laps_n = np.array([p[5] for p in pts], dtype=int)
            # Anchor start of summary curve cleanly at 0.0s
            y0 = med[0]
            med, q25, q75 = med - y0, q25 - y0, q75 - y0
            slope10 = float(np.polyfit(xs, med, 1)[0] * 10.0) if len(xs) >= 5 else np.nan
            curves[c] = {"xs": xs, "med": med, "q25": q25, "q75": q75,
                         "cars": cars, "laps": laps_n, "slope10": slope10}
        else:
            curves[c] = {"xs": np.array([]), "med": np.array([]), "q25": np.array([]),
                         "q75": np.array([]), "cars": np.array([]), "laps": np.array([]), "slope10": np.nan}
    return norm_df, panel_comps, curves, fuel_rate


# --------------------------------------------------------------------------- state
DEFAULTS = {"track": "Monaco", "metric": "win", "grid": 1, "sector": 0, "drivers": [], "season": None,
            "tyre": "All", "strat_team": "All", "strat_tyre": "All", "strat_years": None}
for k, v in DEFAULTS.items():
    st.session_state.setdefault(k, list(v) if isinstance(v, list) else v)
st.session_state.setdefault("nonce", 0)          # bump to clear chart click selections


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
    st.session_state.strat_team = "All"
    st.session_state.strat_tyre = "All"
    st.session_state.strat_years = None
    st.session_state.grid = 1
    st.session_state.sector = 0
    st.session_state.nonce += 1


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

**Time distribution**: how lap or sector times are spread across the field. Only clean
race laps are used (no lap 1, pit laps, safety-car laps or other slow laps).

**Race strategy & tyres**: dry races require running at least two dry compounds (*Soft*,
*Medium*, *Hard*). Softer tyres offer more initial grip at the cost of faster wear; harder
tyres last longer for fewer pit stops.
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

**Distribución de tiempos (Time distribution)**: cómo se distribuyen los tiempos de vuelta
o sector en toda la parrilla. Solo se usan vueltas limpias (sin vuelta 1, paradas en boxes,
coche de seguridad ni otras vueltas lentas).

**Estrategia y neumáticos (Strategy & tyres)**: en seco es obligatorio usar al menos dos
compuestos distintos (*Soft*, *Medium*, *Hard*). Los blandos dan más agarre inicial pero se
degradan antes; los duros permiten tandas más largas y menos paradas en boxes.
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

**圈速分布 (Time distribution)**：全场车手单圈或赛段用时的分布情况。统计仅保留“干净
圈”（已剔除第 1 圈、进出维修区、安全车及其他异常慢圈）。

**进站与轮胎策略 (Strategy & tyres)**：干地正赛规则要求至少使用两种不同配方干胎（软胎
*Soft*、中性胎 *Medium*、硬胎 *Hard*）。软胎抓地力更强但衰竭更快，硬胎更耐磨、适合减少
进站次数。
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
                "<div style='color:#898781'>Grid position, sector times &amp; race strategy · data via FastF1</div>",
                unsafe_allow_html=True)
with h2:
    if st.button("F1 Primer", type="primary", use_container_width=True):
        primer()

# --------------------------------------------------------------------------- top bar (sticky)
# Everything the bar's widgets depend on is worked out before they render (widget state may only be
# set before its widget is drawn in a run).
track = st.session_state.track
nonce = st.session_state.nonce
# seasons with lap timing for this circuit (FastF1 timing starts in 2018); default to a normal dry race
lap_seasons = sorted(LAPS.loc[LAPS.track == track, "season"].unique().tolist(), reverse=True) or [None]
if st.session_state.season not in lap_seasons:
    st.session_state.season = default_normal_dry_season(track) or int(lap_seasons[0])
season = st.session_state.season

driver_opts = RACE_DRIVERS[(RACE_DRIVERS.track == track) & (RACE_DRIVERS.season == season)].sort_values(
    ["team", "driver_name"])
labels = {r.driver: f"{r.driver_name} ({r.team})" for r in driver_opts.itertuples()}
names = {r.driver: r.driver_name for r in driver_opts.itertuples()}
# keep only drivers who raced in this season
st.session_state.drivers = [d for d in st.session_state.drivers if d in labels][:MAX_DRIVERS]
drvs = st.session_state.drivers
# each driver keeps their colour while selected, so removing one doesn't recolour the others
kept = {d: c for d, c in st.session_state.get("drv_colors", {}).items() if d in drvs}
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
# colour each picked driver's chip to match their curve (chip i is the i-th driver in the list)
st.markdown("<style>" + "".join(
    f".st-key-drivers [data-tag-index='{i}'] {{ background-color: {drv_color[d]} !important; "
    "color: #fff !important; }" for i, d in enumerate(drvs))
    + ".st-key-drivers [data-tag-index] * { color: #fff !important; fill: #fff !important; }</style>",
    unsafe_allow_html=True)

# --------------------------------------------------------------------------- 1. grid explorer
n_slots = 22 if season == 2026 else 20
stats = grid_stats(track).reindex(range(1, n_slots + 1))
seasons_grid = GRID.loc[GRID.track == track, "season"]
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
    "<span class='badge'>1</span>Grid Explorer</span>",
    unsafe_allow_html=True, help=HELP["grid"], width="content",
)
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


def rank_list_html(stats: pd.DataFrame, metric: str, selected: int,
                   marks: dict[int, tuple[str, str]], n_slots: int = 20) -> str:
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
        ring = (f"box-shadow:0 0 0 1.5px {marks[gp][1]};" if gp in marks
                else f"box-shadow:0 0 0 1.5px {F1_RED};" if gp == selected else "")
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
        f"**All seasons ({seasons_grid.min()}–{seasons_grid.max()}, {seasons_grid.nunique()} races)** "
        f"<span style='color:{MUTED}'>· darker = better{grid_note}</span>",
        unsafe_allow_html=True,
    )
    marks = {int(r.grid): (d, drv_color[d]) for d, r in drv_starts.items() if 1 <= r.grid <= n_slots}
    gc, rc = st.columns([3.8, 1.3], gap="small")
    with gc:
        st.plotly_chart(grid_figure(stats, metric, st.session_state.grid, marks, n_slots), key=f"gridmap_{nonce}",
                        on_select=on_grid_click, selection_mode="points", use_container_width=True,
                        config={"displayModeBar": False})
    with rc:   # the slots sorted best first, with length-encoded mini bars
        st.markdown(rank_list_html(stats, metric, st.session_state.grid, marks, n_slots), unsafe_allow_html=True)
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
    st.markdown(
        f"<span style='color:{MUTED};font-size:0.9em'>Corner <span style='color:{GAIN}'>●</span>+ / "
        f"<span style='color:{LOSS}'>●</span>− = places a slot moves up or down when the "
        f"grid is sorted by {METRICS[metric]} (ties keep grid order; blank = same place)</span>",
        unsafe_allow_html=True)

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
            st.caption(f"Small sample (n = {int(row['races'])}): treat percentages with caution. Weather, "
                       "crashes, safety cars and strategy also affect outcomes.")

# --------------------------------------------------------------------------- 2. segment explorer
st.markdown("<div class='rule' style='border-color:#e1e0d9;border-width:1px;margin-top:1rem'></div>",
            unsafe_allow_html=True)
st.markdown(
    "<span style='font-size:1.65rem;font-weight:700;line-height:1.2'>"
    "<span class='badge'>2</span>Segment Explorer</span>",
    unsafe_allow_html=True, help=HELP["segment"], width="content",
)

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
    cn = CORNERS[CORNERS.track == track]
    fig = go.Figure()
    if tm.empty:
        fig.add_annotation(text="No track outline available", showarrow=False, font=dict(color=MUTED))
        fig.update_layout(height=360, xaxis=dict(visible=False), yaxis=dict(visible=False),
                          paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
        return fig
    fig.add_trace(go.Scatter(x=tm.x, y=tm.y, mode="lines", hoverinfo="skip", showlegend=False,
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
    if not cn.empty:
        spots = label_spots(xy, cn[["x", "y"]].to_numpy(float), span * 0.035)
        fig.add_trace(go.Scatter(x=spots[:, 0], y=spots[:, 1], mode="text", text=cn.number, hoverinfo="skip",
                                 showlegend=False, textfont=dict(size=10, color="#5f5d58")))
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
                    selection_mode="points", use_container_width=True, config={"displayModeBar": False})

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
        st.plotly_chart(fig_box, key="sector_spread_box", use_container_width=True, config={"displayModeBar": False})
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
if gaps:
    best = min(gaps, key=gaps.get)
    gap = gaps[best]
    # one value only, coloured green (faster) or red (slower) via the container's CSS key
    with k3.container(key="gap_faster" if gap < 0 else "gap_slower"):
        st.metric(f"{best} vs field (median)" if len(gaps) == 1 else f"Faster median: {best}",
                  f"{abs(gap):.3f}s {'faster' if gap < 0 else 'slower'}")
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
        st.plotly_chart(fig_delta, key="sector_delta", use_container_width=True, config={"displayModeBar": False})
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
    st.plotly_chart(fig, key="dist", use_container_width=True, config={"displayModeBar": False})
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
               "drivers (lap 1, pit in/out laps, "
               "laps under a safety car, VSC or yellow flag, and laps slower than 107% of the race's fastest lap "
               "are removed).")

# NEW PLOT: Top 10 fastest drivers for the current track, season, segment, and tyre selection
with d_right:
    if not rl.empty:
        h_left, h_right = st.columns([1.9, 1], vertical_alignment="center")
        with h_right:
            top10_mode = st.segmented_control(
                "Top 10 metric", ["fastest", "median"], default="fastest",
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
            use_container_width=True,
            config={"displayModeBar": False},
        )
        if is_fast:
            st.caption("Ranks each driver's single quickest clean time — shows peak speed, "
                        "which can differ from consistent Median pace.")
        else:
            st.caption("Ranks each driver's typical (median) pace across clean laps — "
                        "shows race consistency, so the quickest driver can differ from single-lap Fastest.")
    else:
        st.info("No clean laps on this selection.")

# --------------------------------------------------------------------------- 3. strategy explorer
st.markdown("<div class='rule' style='border-color:#e1e0d9;border-width:1px;margin-top:1rem'></div>",
            unsafe_allow_html=True)
st.markdown(
    "<span style='font-size:1.65rem;font-weight:700;line-height:1.2'>"
    "<span class='badge'>3</span>Strategy Explorer</span>",
    unsafe_allow_html=True, help=HELP["strategy"], width="content",
)

tlaps_all, drv_strat_all, starters_all = track_strategy_data(track)
if tlaps_all.empty:
    st.info(f"No race strategy data available for {track} yet.")
else:
    avail_seasons = sorted(tlaps_all["season"].unique().tolist())
    s_min, s_max = int(avail_seasons[0]), int(avail_seasons[-1])
    cur_yrs = st.session_state.strat_years
    if (not isinstance(cur_yrs, (tuple, list)) or len(cur_yrs) != 2
            or cur_yrs[0] < s_min or cur_yrs[1] > s_max or cur_yrs[0] > cur_yrs[1]):
        st.session_state.strat_years = (s_min, s_max)

    team_opts = ["All"] + sorted(
        t for t in drv_strat_all["team_clean"].unique().tolist() if t and t != "Unknown"
    )
    if st.session_state.strat_team not in team_opts:
        st.session_state.strat_team = "All"

    y0_pre, y1_pre = st.session_state.strat_years if s_min < s_max else (s_min, s_max)
    win_laps_pre = tlaps_all[tlaps_all["season"].between(y0_pre, y1_pre)]
    win_tyre_counts = win_laps_pre.loc[win_laps_pre["compound"] != "Unknown", "compound"].value_counts()
    strat_tyre_opts = ["All"] + [c for c in STRATEGY_COMPOUNDS if c in win_tyre_counts.index]
    if st.session_state.strat_tyre not in strat_tyre_opts:
        st.session_state.strat_tyre = "All"

    with st.container(key="strategy_shell"):
        # ---- Shared Pit Wall Filter & Selection Bar ----
        with st.container(border=True, key="strategy_filters"):
            sf1, sf2, sf3 = st.columns([1.25, 1.95, 1.45], gap="medium", vertical_alignment="center")
            with sf1:
                st.selectbox(
                    "Constructor overlay",
                    team_opts,
                    key="strat_team",
                    format_func=lambda t: "All constructors" if t == "All" else t,
                )
            with sf2:
                if s_min < s_max:
                    st.slider(
                        "Seasons included (multi-year charts)",
                        min_value=s_min,
                        max_value=s_max,
                        key="strat_years",
                    )
                else:
                    st.markdown(
                        f"<div style='font-size:0.86rem'><b>Seasons included</b><br>"
                        f"<span style='color:{PW_MUTED}'>{s_min} (only timed race at {track} so far)</span></div>",
                        unsafe_allow_html=True,
                    )
            with sf3:
                st.markdown(
                    f"<div style='padding-top:0.15rem'>"
                    f"<span class='pw-year-chip'>● Focused year: {season}</span>"
                    f"<div style='font-size:0.76rem;color:{PW_MUTED};margin-top:4px;line-height:1.25'>"
                    f"Controls <b>Tyre Wear</b> &amp; <b>Driver Stints</b> · click a year below to switch</div></div>",
                    unsafe_allow_html=True,
                )

            tf1, tf2 = st.columns([1, 6], vertical_alignment="center")
            tf1.markdown(f"<span style='font-size:0.9rem;font-weight:600;color:{PW_TEXT}'>Highlight tyre</span>",
                         unsafe_allow_html=True)
            with tf2:
                st.segmented_control(
                    "Highlight tyre",
                    strat_tyre_opts,
                    key="strat_tyre",
                    required=True,
                    width="stretch",
                    label_visibility="collapsed",
                    format_func=lambda c: "Inter" if c == "Intermediate" else c,
                )

            y_lo, y_hi = st.session_state.strat_years if s_min < s_max else (s_min, s_max)
            strat_team = st.session_state.strat_team
            strat_tyre = st.session_state.strat_tyre

            win_laps = tlaps_all[tlaps_all["season"].between(y_lo, y_hi)]
            win_strat = drv_strat_all[drv_strat_all["season"].between(y_lo, y_hi)]
            win_starters = starters_all[starters_all["season"].between(y_lo, y_hi)]
            win_seasons = sorted(win_laps["season"].unique().tolist())
            cal_years = list(range(y_lo, y_hi + 1))
            yr_span = f"{win_seasons[0]}" if len(win_seasons) == 1 else f"{win_seasons[0]}–{win_seasons[-1]}"

            finishers_all = win_strat[win_strat["finished"] & (win_strat["strategy"] != "")]
            has_2stop_rule = (track, 2025) in RULE_2STOP_RACES and (2025 in win_seasons)
            has_std_seasons = any((track, y) not in RULE_2STOP_RACES for y in win_seasons)
            split_2025 = has_2stop_rule and has_std_seasons

            std_finishers = (
                finishers_all[finishers_all["season"] != 2025] if split_2025 else finishers_all
            )
            rule25_finishers = finishers_all[finishers_all["season"] == 2025] if has_2stop_rule else pd.DataFrame()
            team_std_fin = (
                std_finishers[std_finishers["team_clean"] == strat_team]
                if strat_team != "All" else pd.DataFrame()
            )
            team_all_fin = (
                finishers_all[finishers_all["team_clean"] == strat_team]
                if strat_team != "All" else pd.DataFrame()
            )

        # ---- Context-Rich Pit Wall KPIs ----
        std_avg = float(std_finishers["stops"].mean()) if not std_finishers.empty else np.nan
        r25_avg = float(rule25_finishers["stops"].mean()) if not rule25_finishers.empty else np.nan
        team_std_avg = float(team_std_fin["stops"].mean()) if not team_std_fin.empty else np.nan

        std_yrs = [y for y in win_seasons if not (split_2025 and y == 2025)]
        std_lbl = f"{std_yrs[0]}" if len(std_yrs) == 1 else f"{std_yrs[0]}–{std_yrs[-1]}"
        if split_2025 and 2025 not in (std_yrs[0], std_yrs[-1]):
            std_lbl = f"{std_lbl} excl. '25"

        if pd.isna(std_avg):
            kpi1_val, kpi1_sub = "–", "No classified finishes"
        elif strat_team != "All" and pd.notna(team_std_avg):
            kpi1_val = f"{team_std_avg:.2f} stops"
            kpi1_sub = f"{strat_team} vs {std_avg:.2f} field ({std_lbl})"
            if split_2025 and pd.notna(r25_avg):
                kpi1_sub += f" · {r25_avg:.1f} in '25 rule"
        else:
            kpi1_val = f"{std_avg:.2f} stops"
            if split_2025 and pd.notna(r25_avg):
                kpi1_sub = f"Std rules ({std_lbl}) vs {r25_avg:.2f} under 2025 2-stop rule"
            elif has_2stop_rule and not has_std_seasons:
                kpi1_sub = "2025 mandatory 2-stop rule (≥3 tyre sets)"
            else:
                kpi1_sub = f"Across {len(std_finishers)} finishers ({yr_span})"

        known_laps = win_laps[win_laps["compound"] != "Unknown"]
        team_known_laps = known_laps[known_laps["team_clean"] == strat_team] if strat_team != "All" else pd.DataFrame()
        if not known_laps.empty:
            if strat_tyre != "All":
                f_share = (known_laps["compound"] == strat_tyre).mean()
                kpi2_lbl = f"{strat_tyre} tyre usage"
                if strat_team != "All" and not team_known_laps.empty:
                    t_share = (team_known_laps["compound"] == strat_tyre).mean()
                    kpi2_val = f"{t_share:.0%} of laps"
                    kpi2_sub = f"{strat_team} vs {f_share:.0%} field ({yr_span})"
                else:
                    kpi2_val = f"{f_share:.0%} of laps"
                    kpi2_sub = f"Weekend S/M/H normalized ({yr_span})"
            else:
                pool_k = team_known_laps if (strat_team != "All" and not team_known_laps.empty) else known_laps
                vc = pool_k["compound"].value_counts()
                top_c = str(vc.index[0])
                kpi2_lbl = "Most-used tyre" if strat_team == "All" else f"Top tyre ({strat_team})"
                kpi2_val = f"{top_c} · {vc.iloc[0] / len(pool_k):.0%}"
                kpi2_sub = f"Share of clean race laps ({yr_span})"
        else:
            kpi2_lbl, kpi2_val, kpi2_sub = "Most-used tyre", "–", "No tyre compound data"

        stint_lens = (
            win_laps.groupby(["season", "driver", "stint"]).size()
            if not win_laps.empty else pd.Series(dtype=float)
        )
        med_stint = float(stint_lens.median()) if not stint_lens.empty else np.nan
        kpi3_val = "–" if pd.isna(med_stint) else f"{int(round(med_stint))} laps"
        if strat_team != "All" and not team_known_laps.empty:
            t_lens = team_known_laps.groupby(["season", "driver", "stint"]).size()
            kpi3_sub = f"{strat_team}: {int(round(float(t_lens.median())))} laps vs {kpi3_val} field"
        else:
            kpi3_sub = f"Median clean laps per stint ({yr_span})"

        n_starters = len(win_starters)
        n_dnf = int((~win_starters["finished"]).sum()) if n_starters else 0
        n_crash = int(win_starters["crash"].sum()) if n_starters else 0
        dnf_rate = n_dnf / n_starters if n_starters else np.nan
        kpi4_val = "–" if pd.isna(dnf_rate) else f"{dnf_rate:.0%} of starters retired"
        kpi4_sub = (
            f"{n_dnf} retired of {n_starters} starters · {n_crash} {'crash' if n_crash == 1 else 'crashes'}"
            if n_starters else "No starters in range"
        )

        k_cols = st.columns(4, gap="small")
        for col_k, (lbl_k, val_k, sub_k) in zip(
            k_cols,
            [
                ("Avg pit stops", kpi1_val, kpi1_sub),
                (kpi2_lbl, kpi2_val, kpi2_sub),
                ("Median stint length", kpi3_val, kpi3_sub),
                ("Retirements & crashes", kpi4_val, kpi4_sub),
            ],
        ):
            col_k.markdown(
                f"<div class='pw-kpi'><div class='pw-kpi-lbl'>{lbl_k}</div>"
                f"<div class='pw-kpi-val'>{val_k}</div>"
                f"<div class='pw-kpi-sub'>{sub_k}</div></div>",
                unsafe_allow_html=True,
            )

        st.markdown("<div style='height:0.65rem'></div>", unsafe_allow_html=True)

        # ---- Row 1: Pit-stop distribution (std rules + 2025 split) | Stacked season stops & DNFs ----
        st_r1_left, st_r1_right = st.columns(2, gap="large")

        with st_r1_left:
            dist_sub_lbl = f"{std_lbl} std rules" if split_2025 else yr_span
            st.markdown(
                f"<div style='font-weight:700;font-size:1.02rem;color:{PW_TEXT}'>"
                f"Pit-stop distribution · {dist_sub_lbl}</div>",
                unsafe_allow_html=True,
            )
            stop_labels = ["0", "1", "2", "3+"] + (["2025 (2-stop)"] if split_2025 else [])
            fig_stops = go.Figure()
            if not std_finishers.empty:
                clamped = std_finishers["stops"].clip(0, 3)
                f_counts = [int((clamped == b).sum()) for b in range(4)]
                f_pct = [c / len(std_finishers) * 100.0 for c in f_counts]
                bar_fills = [PW_FIELD_BAR] * 4
                hover_scopes = [f"Standard rules ({std_lbl})"] * 4

                if split_2025 and not rule25_finishers.empty:
                    r25_two_plus = int((rule25_finishers["stops"] >= 2).sum())
                    f_counts.append(r25_two_plus)
                    f_pct.append(r25_two_plus / len(rule25_finishers) * 100.0)
                    bar_fills.append("rgba(251, 191, 36, 0.50)")
                    hover_scopes.append("2025 mandatory 2-stop rule (≥2 stops)")

                fig_stops.add_trace(go.Bar(
                    x=stop_labels,
                    y=f_pct,
                    name="Field",
                    marker=dict(color=bar_fills, line=dict(width=0)),
                    width=0.58,
                    customdata=np.stack([f_counts, hover_scopes], axis=1),
                    hovertemplate=(
                        "<b>%{x} stops</b> · %{customdata[1]}<br>"
                        "Field: %{y:.1f}% (%{customdata[0]} finishers)<extra></extra>"
                    ),
                ))
                y_stop_max = max(f_pct) if f_pct else 10.0

                # Constructor overlay: bright teal outlined bars directly over the field's bars
                if strat_team != "All" and not team_std_fin.empty:
                    t_clamped = team_std_fin["stops"].clip(0, 3)
                    t_counts = [int((t_clamped == b).sum()) for b in range(4)]
                    t_pct = [c / len(team_std_fin) * 100.0 for c in t_counts]
                    if split_2025:
                        t_r25 = rule25_finishers[rule25_finishers["team_clean"] == strat_team]
                        if not t_r25.empty:
                            c25 = int((t_r25["stops"] >= 2).sum())
                            t_counts.append(c25)
                            t_pct.append(c25 / len(t_r25) * 100.0)
                        else:
                            t_counts.append(0)
                            t_pct.append(0.0)
                    fig_stops.add_trace(go.Bar(
                        x=stop_labels,
                        y=t_pct,
                        name=f"{strat_team} (outlined)",
                        marker=dict(
                            color="rgba(45, 212, 191, 0.22)",
                            line=dict(color=TEAM_COLOR, width=2.6),
                        ),
                        width=0.58,
                        customdata=np.stack([t_counts, f_pct], axis=1),
                        hovertemplate=(
                            f"<b>{strat_team} · %{{x}} stops</b><br>"
                            "%{y:.1f}% (%{customdata[0]} finishes) vs %{customdata[1]:.1f}% field<extra></extra>"
                        ),
                    ))
                    y_stop_max = max(y_stop_max, max(t_pct))

                for d in drvs:
                    d_fin = std_finishers[std_finishers["driver"] == d]
                    if d_fin.empty:
                        continue
                    d_clamped = d_fin["stops"].clip(0, 3)
                    d_counts = [int((d_clamped == b).sum()) for b in range(4)]
                    d_pct = [c / len(d_fin) * 100.0 for c in d_counts]
                    fig_stops.add_trace(go.Scatter(
                        x=stop_labels[:4],
                        y=d_pct,
                        mode="lines+markers",
                        name=names.get(d, d),
                        line=dict(color=drv_color[d], width=2.2, dash="dot"),
                        marker=dict(symbol="circle", size=8, color=drv_color[d],
                                    line=dict(color="#ffffff", width=1)),
                        customdata=d_counts,
                        hovertemplate=(
                            f"<b>{names.get(d, d)} · %{{x}} stops</b><br>"
                            f"%{{y:.1f}}% (%{{customdata}} of {len(d_fin)} std-rule finishes)<extra></extra>"
                        ),
                    ))
                    y_stop_max = max(y_stop_max, max(d_pct))

                if split_2025:
                    fig_stops.add_vline(x=3.5, line=dict(color=PW_MUTED, width=1.2, dash="dash"))
                fig_stops.update_yaxes(range=[0, max(y_stop_max * 1.18, 15)])

            fig_stops.update_layout(
                height=390,
                barmode="overlay",
                margin=dict(l=8, r=8, t=28, b=8),
                dragmode=False,
                font=dict(color=PW_TEXT),
                legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, font=dict(color=PW_TEXT, size=11)),
                paper_bgcolor=PW_PLOT,
                plot_bgcolor=PW_PLOT,
                xaxis=dict(
                    title=dict(text="Pit stops per finisher →", font=dict(color=PW_MUTED, size=12)),
                    type="category",
                    tickfont=dict(color=PW_TEXT, size=11),
                    showgrid=False,
                ),
                yaxis=dict(
                    title=dict(text="% of finishers", font=dict(color=PW_MUTED, size=12)),
                    ticksuffix="%",
                    tickfont=dict(color=PW_MUTED, size=11),
                    gridcolor=PW_GRID,
                    zerolinecolor=PW_GRID,
                ),
            )
            st.plotly_chart(fig_stops, key="strat_stops_dist", width="stretch", config={"displayModeBar": False})
            if split_2025:
                st.markdown(
                    f"<div style='font-size:0.8rem;color:{PW_MUTED}'>2025 mandated ≥2 stops (3 tyre sets) and is "
                    "separated on the right so the 0–3+ bars compare standard-rule seasons only.</div>",
                    unsafe_allow_html=True,
                )
            elif strat_team != "All" and team_std_fin.empty:
                st.markdown(
                    f"<div style='font-size:0.8rem;color:{PW_MUTED}'>No classified finishes for {strat_team} "
                    f"at {track} in {yr_span}.</div>",
                    unsafe_allow_html=True,
                )

        with st_r1_right:
            strat_yr_key = f"strat_yr_{st.session_state.get('strat_yr_nonce', 0)}"

            def on_strat_year_click() -> None:
                pts = st.session_state.get(strat_yr_key, {}).get("selection", {}).get("points", [])
                if not pts or "customdata" not in pts[0]:
                    return
                cd = pts[0]["customdata"]
                yr = int(cd[0] if isinstance(cd, (list, tuple, np.ndarray)) else cd)
                if yr in lap_seasons:
                    st.session_state.season = yr
                st.session_state.strat_yr_nonce = st.session_state.get("strat_yr_nonce", 0) + 1

            st.markdown(
                f"<div style='font-weight:700;font-size:1.02rem;color:{PW_TEXT}'>"
                f"Stops &amp; retirements by season "
                f"<span style='font-weight:400;font-size:0.85rem;color:{PW_MUTED}'>· click a year to focus</span></div>",
                unsafe_allow_html=True,
            )
            fig_yr = make_subplots(
                rows=2, cols=1, shared_xaxes=True,
                row_heights=[0.63, 0.37], vertical_spacing=0.09,
            )
            if cal_years:
                by_yr_fin = finishers_all.groupby("season")["stops"].agg(["mean", "size"]).reindex(cal_years)
                by_yr_dnf = (
                    win_starters.assign(dnf=~win_starters["finished"])
                    .groupby("season")[["dnf", "crash"]]
                    .sum()
                    .reindex(cal_years)
                )
                # Keep NaN on unheld seasons (e.g. 2020) so lines break cleanly across missing years
                has_race = [y in win_seasons for y in cal_years]
                mean_stops = [float(by_yr_fin.at[y, "mean"]) if y in win_seasons else np.nan for y in cal_years]
                fin_counts = [int(by_yr_fin.at[y, "size"]) if y in win_seasons and pd.notna(by_yr_fin.at[y, "size"]) else 0 for y in cal_years]
                dnf_vals = [float(by_yr_dnf.at[y, "dnf"]) if y in win_seasons and pd.notna(by_yr_dnf.at[y, "dnf"]) else np.nan for y in cal_years]
                crash_vals = [int(by_yr_dnf.at[y, "crash"]) if y in win_seasons and pd.notna(by_yr_dnf.at[y, "crash"]) else 0 for y in cal_years]

                pt_sizes = [11 if y == season else 7.5 for y in cal_years]
                pt_fills = [PW_SELECT if y == season else PW_FIELD_BAR for y in cal_years]
                pt_borders = ["#ffffff" if y == season else PW_FIELD_BAR for y in cal_years]
                pt_bwidths = [2.5 if y == season else 1.0 for y in cal_years]

                fig_yr.add_trace(
                    go.Scatter(
                        x=cal_years,
                        y=mean_stops,
                        mode="lines+markers",
                        connectgaps=False,
                        name="Field avg stops",
                        line=dict(color=PW_FIELD_BAR, width=2.6),
                        marker=dict(size=pt_sizes, color=pt_fills, line=dict(color=pt_borders, width=pt_bwidths)),
                        customdata=np.stack([cal_years, fin_counts, crash_vals], axis=1),
                        hovertemplate=(
                            "<b>%{x}</b><br>Avg pit stops: %{y:.2f} (%{customdata[1]} finishers)<br>"
                            "Click to focus %{x}<extra></extra>"
                        ),
                    ),
                    row=1, col=1,
                )

                # Constructor second line on top subplot + outlined DNF bars on bottom subplot
                if strat_team != "All" and not team_all_fin.empty:
                    t_yr = team_all_fin.groupby("season")["stops"].agg(["mean", "size"]).reindex(cal_years)
                    t_means = [float(t_yr.at[y, "mean"]) if pd.notna(t_yr.at[y, "mean"]) else np.nan for y in cal_years]
                    t_cnts = [int(t_yr.at[y, "size"]) if pd.notna(t_yr.at[y, "size"]) else 0 for y in cal_years]
                    fig_yr.add_trace(
                        go.Scatter(
                            x=cal_years,
                            y=t_means,
                            mode="lines+markers",
                            connectgaps=False,
                            name=f"{strat_team} stops",
                            line=dict(color=TEAM_COLOR, width=2.6),
                            marker=dict(symbol="diamond", size=8.5, color=TEAM_COLOR,
                                        line=dict(color="#ffffff", width=1)),
                            customdata=np.stack([cal_years, t_cnts], axis=1),
                            hovertemplate=(
                                f"<b>{strat_team} · %{{x}}</b><br>"
                                "Avg pit stops: %{y:.2f} (%{customdata[1]} finished)<br>"
                                "Click to focus %{x}<extra></extra>"
                            ),
                        ),
                        row=1, col=1,
                    )

                for d in drvs:
                    d_yr = finishers_all[finishers_all["driver"] == d].set_index("season")
                    if d_yr.empty:
                        continue
                    d_vals = [float(d_yr.at[y, "stops"]) if y in d_yr.index else np.nan for y in cal_years]
                    fig_yr.add_trace(
                        go.Scatter(
                            x=cal_years,
                            y=d_vals,
                            mode="lines+markers",
                            connectgaps=False,
                            name=names.get(d, d),
                            line=dict(color=drv_color[d], width=2, dash="dot"),
                            marker=dict(size=7.5, color=drv_color[d]),
                            customdata=[[y] for y in cal_years],
                            hovertemplate=f"<b>{names.get(d, d)} · %{{x}}</b><br>Pit stops: %{{y:.0f}}<extra></extra>",
                        ),
                        row=1, col=1,
                    )

                # Bottom subplot: Retirements (DNFs) on matching calendar axis
                dnf_fills = [
                    "rgba(251, 191, 36, 0.55)" if y == season else "rgba(148, 163, 184, 0.48)"
                    for y in cal_years
                ]
                dnf_lines = ["#ffffff" if y == season else "rgba(148, 163, 184, 0.75)" for y in cal_years]
                dnf_lwidths = [2.0 if y == season else 1.0 for y in cal_years]
                fig_yr.add_trace(
                    go.Bar(
                        x=cal_years,
                        y=dnf_vals,
                        name="DNFs",
                        showlegend=False,
                        marker=dict(color=dnf_fills, line=dict(color=dnf_lines, width=dnf_lwidths)),
                        width=0.58,
                        customdata=np.stack([cal_years, crash_vals], axis=1),
                        hovertemplate=(
                            "<b>%{x} retirements</b><br>%{y:.0f} DNFs (%{customdata[1]} crashes)<br>"
                            "Click to focus %{x}<extra></extra>"
                        ),
                    ),
                    row=2, col=1,
                )

                if strat_team != "All":
                    t_starters = win_starters[win_starters["team_clean"] == strat_team]
                    if not t_starters.empty:
                        t_dnf_yr = t_starters.assign(dnf=~t_starters["finished"]).groupby("season")["dnf"].sum().reindex(cal_years)
                        t_dnf_vals = [float(t_dnf_yr.at[y]) if y in win_seasons and pd.notna(t_dnf_yr.at[y]) else np.nan for y in cal_years]
                        fig_yr.add_trace(
                            go.Bar(
                                x=cal_years,
                                y=t_dnf_vals,
                                name=f"{strat_team} DNFs",
                                showlegend=False,
                                marker=dict(color="rgba(45, 212, 191, 0.28)", line=dict(color=TEAM_COLOR, width=2.2)),
                                width=0.58,
                                customdata=[[y] for y in cal_years],
                                hovertemplate=f"<b>{strat_team} · %{{x}}</b><br>DNFs: %{{y:.0f}}<extra></extra>",
                            ),
                            row=2, col=1,
                        )

                # Callout annotations for rule/race outliers (2024 red flag, 2025 2-stop rule, 2026 late caution)
                callout_offsets = {2024: (-20, -28), 2025: (-22, -26), 2026: (-24, 34)}
                for idx_y, y in enumerate(cal_years):
                    note_txt = SEASON_CALLOUTS.get((track, y))
                    if note_txt and np.isfinite(mean_stops[idx_y]):
                        ax_o, ay_o = callout_offsets.get(y, (0, -26))
                        fig_yr.add_annotation(
                            x=y, y=mean_stops[idx_y], xref="x", yref="y",
                            text=note_txt, showarrow=True, arrowhead=2, arrowsize=0.8, arrowwidth=1.2,
                            arrowcolor=PW_MUTED, ax=ax_o, ay=ay_o,
                            font=dict(size=9.5, color=PW_TEXT),
                            bgcolor="rgba(19, 22, 31, 0.88)", bordercolor=PW_BORDER, borderwidth=1, borderpad=3,
                        )

                # Mark single missing seasons (e.g. 2020 COVID cancellation) explicitly in the gap
                missing_yrs = [y for y, ok in zip(cal_years, has_race) if not ok]
                if 1 <= len(missing_yrs) <= 2:
                    for my in missing_yrs:
                        fig_yr.add_annotation(
                            x=my, y=0.12, xref="x", yref="y",
                            text="no<br>race", showarrow=False,
                            font=dict(size=9, color=PW_MUTED),
                        )

                finite_stops = [v for v in mean_stops if np.isfinite(v)]
                max_stops_y = max(finite_stops) if finite_stops else 2.0
                if strat_team != "All" and not team_all_fin.empty:
                    max_stops_y = max(max_stops_y, float(team_all_fin.groupby("season")["stops"].mean().max()))
                finite_dnfs = [v for v in dnf_vals if np.isfinite(v)]
                max_dnf_y = max(finite_dnfs) if finite_dnfs else 5.0

                x_tick_text = [
                    f"<span style='color:{PW_SELECT}'><b>{y}</b></span>" if y == season else str(y)
                    for y in cal_years
                ]
                fig_yr.update_layout(
                    height=390,
                    barmode="overlay",
                    margin=dict(l=8, r=8, t=28, b=8),
                    dragmode=False,
                    clickmode="event+select",
                    font=dict(color=PW_TEXT),
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, font=dict(color=PW_TEXT, size=11)),
                    paper_bgcolor=PW_PLOT,
                    plot_bgcolor=PW_PLOT,
                )
                fig_yr.update_xaxes(
                    range=[y_lo - 0.55, y_hi + 0.55],
                    tickmode="array",
                    tickvals=cal_years,
                    ticktext=x_tick_text,
                    showgrid=False,
                    row=1, col=1,
                )
                fig_yr.update_xaxes(
                    title=dict(text="Season →", font=dict(color=PW_MUTED, size=12)),
                    range=[y_lo - 0.55, y_hi + 0.55],
                    tickmode="array",
                    tickvals=cal_years,
                    ticktext=x_tick_text,
                    tickfont=dict(color=PW_TEXT, size=10.5),
                    showgrid=False,
                    row=2, col=1,
                )
                fig_yr.update_yaxes(
                    title=dict(text="Avg stops", font=dict(color=PW_MUTED, size=11.5)),
                    range=[0, max(max_stops_y * 1.32, 2.4)],
                    tickfont=dict(color=PW_MUTED, size=10.5),
                    gridcolor=PW_GRID,
                    zerolinecolor=PW_GRID,
                    row=1, col=1,
                )
                fig_yr.update_yaxes(
                    title=dict(text="DNFs", font=dict(color=PW_MUTED, size=11.5)),
                    range=[0, max(max_dnf_y * 1.25, 4)],
                    tickfont=dict(color=PW_MUTED, size=10.5),
                    gridcolor=PW_GRID,
                    zerolinecolor=PW_GRID,
                    row=2, col=1,
                )
            st.plotly_chart(
                fig_yr,
                key=strat_yr_key,
                on_select=on_strat_year_click,
                selection_mode="points",
                width="stretch",
                config={"displayModeBar": False},
            )
            st.markdown(
                f"<div style='font-size:0.8rem;color:{PW_MUTED}'>Separate scales prevent false crossover readings; "
                "empty slots mark years when the Grand Prix was not held.</div>",
                unsafe_allow_html=True,
            )

        st.markdown("<div style='height:0.55rem'></div>", unsafe_allow_html=True)

        # ---- Row 2: Tyre composition over time (S/M/H normalized) | 3-panel Tyre wear ----
        st_r2_left, st_r2_right = st.columns([0.92, 1.48], gap="large")

        with st_r2_left:
            tyre_comp_key = f"tyre_comp_{st.session_state.get('tyre_comp_nonce', 0)}"

            def on_tyre_comp_click() -> None:
                pts = st.session_state.get(tyre_comp_key, {}).get("selection", {}).get("points", [])
                if not pts or "customdata" not in pts[0]:
                    return
                cd = pts[0]["customdata"]
                comp = str(cd[0] if isinstance(cd, (list, tuple, np.ndarray)) else cd)
                if comp in strat_tyre_opts:
                    st.session_state.strat_tyre = "All" if st.session_state.strat_tyre == comp else comp
                st.session_state.tyre_comp_nonce = st.session_state.get("tyre_comp_nonce", 0) + 1

            field_comp_laps = win_laps[win_laps["compound"] != "Unknown"]
            comp_scope = (
                field_comp_laps if strat_team == "All"
                else field_comp_laps[field_comp_laps["team_clean"] == strat_team]
            )
            comp_badge = (
                "" if strat_team == "All"
                else f" <span style='color:{TEAM_COLOR};font-weight:700'>· {strat_team}</span>"
            )
            st.markdown(
                f"<div style='font-weight:700;font-size:1.02rem;color:{PW_TEXT}'>"
                f"Tyre composition over time{comp_badge} "
                f"<span style='font-weight:400;font-size:0.85rem;color:{PW_MUTED}'>· click a tyre to highlight</span></div>",
                unsafe_allow_html=True,
            )
            fig_comp = go.Figure()
            if not comp_scope.empty:
                ct = comp_scope.groupby(["season", "compound"]).size().unstack(fill_value=0).reindex(cal_years, fill_value=0)
                ct_field = field_comp_laps.groupby(["season", "compound"]).size().unstack(fill_value=0).reindex(cal_years, fill_value=0)
                row_totals = ct.sum(axis=1)
                f_totals = ct_field.sum(axis=1).replace(0, 1)
                used_comps = [c for c in STRATEGY_COMPOUNDS if c in ct.columns and ct[c].sum() > 0]
                for c in used_comps:
                    counts_c = ct[c].to_numpy(int)
                    pcts_c = np.where(row_totals > 0, ct[c] / row_totals.replace(0, 1) * 100.0, np.nan)
                    f_pcts_c = (ct_field[c] / f_totals * 100.0).to_numpy(float) if c in ct_field.columns else np.zeros(len(cal_years))
                    active_c = strat_tyre in ("All", c)
                    fig_comp.add_trace(go.Bar(
                        x=cal_years,
                        y=pcts_c,
                        name="Inter" if c == "Intermediate" else c,
                        marker=dict(
                            color=TYRE_COLORS.get(c, PW_MUTED),
                            line=dict(color=PW_PLOT, width=1.2),
                        ),
                        width=0.64,
                        opacity=1.0 if active_c else 0.24,
                        customdata=np.stack([[c] * len(cal_years), counts_c, f_pcts_c], axis=1),
                        hovertemplate=(
                            f"<b>{c} · %{{x}}</b><br>"
                            + (
                                f"{strat_team}: %{{y:.1f}}% (%{{customdata[1]}} laps) · Field: %{{customdata[2]:.1f}}%"
                                if strat_team != "All"
                                else "%{y:.1f}% of clean laps (%{customdata[1]} laps)"
                            )
                            + "<br>Click to highlight<extra></extra>"
                        ),
                    ))
                cx_ticks = [
                    f"<span style='color:{PW_SELECT}'><b>{y}</b></span>" if y == season else str(y)
                    for y in cal_years
                ]
                fig_comp.update_layout(
                    height=380,
                    margin=dict(l=8, r=8, t=28, b=8),
                    barmode="stack",
                    dragmode=False,
                    clickmode="event+select",
                    font=dict(color=PW_TEXT),
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, font=dict(color=PW_TEXT, size=11)),
                    paper_bgcolor=PW_PLOT,
                    plot_bgcolor=PW_PLOT,
                    xaxis=dict(
                        title=dict(text="Season →", font=dict(color=PW_MUTED, size=12)),
                        range=[y_lo - 0.55, y_hi + 0.55],
                        tickmode="array",
                        tickvals=cal_years,
                        ticktext=cx_ticks,
                        tickfont=dict(color=PW_TEXT, size=10.5),
                        showgrid=False,
                    ),
                    yaxis=dict(
                        title=dict(text="% of clean laps", font=dict(color=PW_MUTED, size=12)),
                        range=[0, 100],
                        ticksuffix="%",
                        tickfont=dict(color=PW_MUTED, size=10.5),
                        gridcolor=PW_GRID,
                    ),
                )
                st.plotly_chart(
                    fig_comp,
                    key=tyre_comp_key,
                    on_select=on_tyre_comp_click,
                    selection_mode="points",
                    width="stretch",
                    config={"displayModeBar": False},
                )
                st.markdown(
                    f"<div style='font-size:0.8rem;color:{PW_MUTED}'>All seasons (including 2018) use each "
                    "weekend's Soft, Medium and Hard nomination so compounds compare like-for-like.</div>",
                    unsafe_allow_html=True,
                )
            else:
                st.info(f"No compound data for {strat_team} in {yr_span}.")

        with st_r2_right:
            st.markdown(
                f"<div style='font-weight:700;font-size:1.02rem;color:{PW_TEXT}'>"
                f"Tyre wear vs stint start · <span style='color:{PW_SELECT}'>{season}</span></div>",
                unsafe_allow_html=True,
            )
            s_laps = tlaps_all[
                (tlaps_all["season"] == season)
                & (tlaps_all["compound"] != "Unknown")
                & tlaps_all["tyre_life"].notna()
            ].copy()
            if not s_laps.empty:
                s_laps["tyre_life_int"] = s_laps["tyre_life"].astype(int)
                norm_df, panel_comps, wear_curves, fuel_rate = stint_wear_data(s_laps)
                n_panels = len(panel_comps)

                panel_titles = []
                for c in panel_comps:
                    c_lbl = "Inter" if c == "Intermediate" else c
                    c_hex = TYRE_COLORS.get(c, PW_TEXT)
                    slp = wear_curves[c]["slope10"]
                    if pd.notna(slp):
                        rate_str = f"{slp:+.2f}s / 10L".replace("-", "−")
                    elif len(wear_curves[c]["xs"]) > 0:
                        rate_str = "short stint"
                    else:
                        rate_str = "&lt;3 cars"
                    panel_titles.append(f"<span style='color:{c_hex}'><b>{c_lbl}</b></span> · {rate_str}")

                fig_wear = make_subplots(
                    rows=1,
                    cols=n_panels,
                    shared_yaxes=True,
                    shared_xaxes=True,
                    horizontal_spacing=0.045,
                    subplot_titles=panel_titles,
                )
                for ann in fig_wear.layout.annotations:
                    ann.font = dict(size=11, color=PW_TEXT)

                band_y_vals = [0.0]
                max_age_seen = 15
                shown_drv_legend: set[str] = set()
                shown_team_legend = False

                for col_i, c in enumerate(panel_comps, start=1):
                    active_c = strat_tyre in ("All", c)
                    c_hex = TYRE_COLORS.get(c, PW_MUTED)
                    cdata = wear_curves[c]
                    xs_m = cdata["xs"]
                    med_m = cdata["med"]
                    q25_m = cdata["q25"]
                    q75_m = cdata["q75"]
                    cars_m = cdata["cars"]
                    laps_m = cdata["laps"]

                    fig_wear.add_hline(
                        y=0.0,
                        line=dict(color="rgba(241, 243, 245, 0.28)", width=1, dash="dash"),
                        row=1, col=col_i,
                    )

                    # Faint background dots for picked drivers (or selected constructor) — no connecting lines
                    if not norm_df.empty and drvs:
                        for d in drvs:
                            d_sub = norm_df[(norm_df["driver"] == d) & (norm_df["compound"] == c)]
                            if d_sub.empty:
                                continue
                            ages_d = d_sub["stint_age"].to_numpy(int)
                            loss_d = d_sub["time_lost"].to_numpy(float)
                            max_age_seen = max(max_age_seen, int(ages_d.max()))
                            show_leg = d not in shown_drv_legend
                            shown_drv_legend.add(d)
                            fig_wear.add_trace(
                                go.Scatter(
                                    x=ages_d,
                                    y=loss_d,
                                    mode="markers",
                                    name=names.get(d, d),
                                    legendgroup=f"drv_{d}",
                                    showlegend=show_leg,
                                    marker=dict(
                                        size=5,
                                        color=drv_color[d],
                                        opacity=0.45 if active_c else 0.16,
                                        line=dict(color="rgba(255,255,255,0.65)", width=0.7),
                                    ),
                                    customdata=np.stack(
                                        [d_sub["lap"].to_numpy(int), [f"{v:+.2f}s".replace("-", "−") for v in loss_d]],
                                        axis=1,
                                    ),
                                    hovertemplate=(
                                        f"<b>{names.get(d, d)} · {c}</b><br>"
                                        "Stint lap %{x} (race lap %{customdata[0]}): %{customdata[1]}<extra></extra>"
                                    ),
                                ),
                                row=1, col=col_i,
                            )
                    elif not norm_df.empty and strat_team != "All":
                        t_sub = norm_df[(norm_df["team_clean"] == strat_team) & (norm_df["compound"] == c)]
                        if not t_sub.empty:
                            ages_t = t_sub["stint_age"].to_numpy(int)
                            loss_t = t_sub["time_lost"].to_numpy(float)
                            max_age_seen = max(max_age_seen, int(ages_t.max()))
                            fig_wear.add_trace(
                                go.Scatter(
                                    x=ages_t,
                                    y=loss_t,
                                    mode="markers",
                                    name=f"{strat_team} laps",
                                    legendgroup="team_dots",
                                    showlegend=not shown_team_legend,
                                    marker=dict(
                                        symbol="diamond",
                                        size=5,
                                        color=TEAM_COLOR,
                                        opacity=0.45 if active_c else 0.16,
                                    ),
                                    customdata=np.stack(
                                        [t_sub["driver"].to_numpy(str), [f"{v:+.2f}s".replace("-", "−") for v in loss_t]],
                                        axis=1,
                                    ),
                                    hovertemplate=(
                                        f"<b>{strat_team} (%{{customdata[0]}}) · {c}</b><br>"
                                        "Stint lap %{x}: %{customdata[1]}<extra></extra>"
                                    ),
                                ),
                                row=1, col=col_i,
                            )
                            shown_team_legend = True

                    if len(xs_m) >= 2:
                        band_y_vals.extend(q25_m.tolist() + q75_m.tolist())
                        max_age_seen = max(max_age_seen, int(xs_m.max()))
                        if active_c:
                            fig_wear.add_trace(
                                go.Scatter(
                                    x=xs_m, y=q75_m, mode="lines", line=dict(width=0),
                                    showlegend=False, hoverinfo="skip",
                                ),
                                row=1, col=col_i,
                            )
                            fig_wear.add_trace(
                                go.Scatter(
                                    x=xs_m, y=q25_m, mode="lines", line=dict(width=0),
                                    fill="tonexty", fillcolor=TYRE_BAND_RGBA.get(c, "rgba(255,255,255,0.14)"),
                                    showlegend=False, hoverinfo="skip",
                                ),
                                row=1, col=col_i,
                            )
                        fig_wear.add_trace(
                            go.Scatter(
                                x=xs_m,
                                y=med_m,
                                mode="lines",
                                name=c,
                                showlegend=False,
                                line=dict(color=c_hex, width=2.8),
                                opacity=1.0 if active_c else 0.28,
                                customdata=np.stack(
                                    [[f"{v:+.2f}s".replace("-", "−") for v in med_m], cars_m, laps_m],
                                    axis=1,
                                ),
                                hovertemplate=(
                                    f"<b>{c} · stint lap %{{x}}</b><br>"
                                    "Time lost vs stint start: <b>%{customdata[0]}</b><br>"
                                    "Contributing sample: %{customdata[1]} cars (%{customdata[2]} laps)<extra></extra>"
                                ),
                            ),
                            row=1, col=col_i,
                        )
                    else:
                        fig_wear.add_annotation(
                            x=0.5, y=0.5,
                            xref=f"x{col_i if col_i > 1 else ''} domain",
                            yref=f"y{col_i if col_i > 1 else ''} domain",
                            text="Fewer than 3 cars<br>ran this compound",
                            showarrow=False,
                            font=dict(size=10, color=PW_MUTED),
                        )

                y_arr = np.asarray(band_y_vals, dtype=float)
                y_lo_w = min(-0.45, float(np.percentile(y_arr, 3)) - 0.25)
                y_hi_w = max(1.6, float(np.percentile(y_arr, 97)) + 0.30)

                fig_wear.update_layout(
                    height=380,
                    margin=dict(l=8, r=8, t=42 if (drvs or strat_team != "All") else 30, b=8),
                    dragmode=False,
                    font=dict(color=PW_TEXT),
                    legend=dict(orientation="h", yanchor="bottom", y=1.10, x=0, font=dict(color=PW_TEXT, size=10.5)),
                    paper_bgcolor=PW_PLOT,
                    plot_bgcolor=PW_PLOT,
                )
                for col_i in range(1, n_panels + 1):
                    fig_wear.update_xaxes(
                        title=dict(text="Stint lap →" if col_i == (n_panels + 1) // 2 else "", font=dict(color=PW_MUTED, size=11.5)),
                        range=[0.5, max_age_seen + 1.5],
                        tickfont=dict(color=PW_MUTED, size=10),
                        gridcolor=PW_GRID,
                        row=1, col=col_i,
                    )
                    fig_wear.update_yaxes(
                        title=dict(text="Time lost vs first 3 laps (s)" if col_i == 1 else "", font=dict(color=PW_MUTED, size=11.5)),
                        range=[y_lo_w, y_hi_w],
                        ticksuffix="s",
                        tickfont=dict(color=PW_MUTED, size=10),
                        gridcolor=PW_GRID,
                        zeroline=False,
                        row=1, col=col_i,
                    )

                st.plotly_chart(fig_wear, key="tyre_wear", width="stretch", config={"displayModeBar": False})
                monaco_note = ""
                if track == "Monaco":
                    if season == 2025:
                        monaco_note = (" In 2025's 2-stop race, teams backed up the pack deliberately to protect "
                                       "pit windows, so pace loss reflects team tactics rather than tyre wear.")
                    else:
                        monaco_note = (" At Monaco, tyre wear is always partly hidden by traffic queues and "
                                       "deliberate tyre management.")
                st.markdown(
                    f"<div style='font-size:0.8rem;color:{PW_MUTED}'>Each stint starts at 0s (first 3 laps); "
                    f"race-lap fuel burn (~{fuel_rate:.2f}s/lap) removed. Bands show 25th–75th percentile where "
                    f"≥3 cars run.{monaco_note}</div>",
                    unsafe_allow_html=True,
                )
            else:
                st.info(f"No tyre-age data recorded for {track} {season}.")

        st.markdown("<div style='height:0.65rem'></div>", unsafe_allow_html=True)

        # ---- Row 3: Classic F1 Driver Tyre Stint Strategy Chart for Focused Season ----
        tlaps_s = tlaps_all[tlaps_all["season"] == season]
        starters_s = starters_all[starters_all["season"] == season]
        drv_strat_s = drv_strat_all[drv_strat_all["season"] == season]
        stint_segs = season_stint_segments(tlaps_s, starters_s, drv_strat_s)

        stint_chart_key = f"stint_gantt_{season}_{st.session_state.get('stint_nonce', 0)}"

        def on_stint_click() -> None:
            pts = st.session_state.get(stint_chart_key, {}).get("selection", {}).get("points", [])
            if not pts or "customdata" not in pts[0]:
                return
            cd = pts[0]["customdata"]
            drv = str(cd[0] if isinstance(cd, (list, tuple, np.ndarray)) else cd)
            if drv not in labels:
                return
            cur = list(st.session_state.drivers)
            if drv in cur:
                cur.remove(drv)
            elif len(cur) < MAX_DRIVERS:
                cur.append(drv)
            else:
                cur = cur[1:] + [drv]
            st.session_state.drivers = cur
            st.session_state.stint_nonce = st.session_state.get("stint_nonce", 0) + 1

        st.markdown(
            f"<div style='font-weight:700;font-size:1.02rem;color:{PW_TEXT}'>"
            f"Tyre stint strategies by driver · <span style='color:{PW_SELECT}'>{season}</span> "
            f"<span style='font-weight:400;font-size:0.85rem;color:{PW_MUTED}'>"
            f"· finishing order (P1 top) · click a driver bar to compare</span></div>",
            unsafe_allow_html=True,
        )
        if not stint_segs.empty:
            fig_stints = go.Figure()
            race_total_laps = max(int(tlaps_s["lap"].max()), int(stint_segs["end"].max()))
            ordered_drvs = starters_s.sort_values("position")
            row_keys = [f"P{int(r.position)}  {r.driver}" for r in ordered_drvs.itertuples()]
            key_of_drv = {r.driver: f"P{int(r.position)}  {r.driver}" for r in ordered_drvs.itertuples()}
            stint_segs["row_key"] = stint_segs["driver"].map(key_of_drv)

            y_tick_html = []
            for r in ordered_drvs.itertuples():
                rk = key_of_drv[r.driver]
                if r.driver in drv_color:
                    y_tick_html.append(f"<span style='color:{drv_color[r.driver]}'><b>{rk}</b></span>")
                elif strat_team != "All" and r.team_clean == strat_team:
                    y_tick_html.append(f"<span style='color:{TEAM_COLOR}'><b>{rk}</b></span>")
                elif not r.finished:
                    y_tick_html.append(f"<span style='color:{PW_MUTED}'>{rk}</span>")
                else:
                    y_tick_html.append(rk)

            comp_short = {"Soft": "S", "Medium": "M", "Hard": "H", "Intermediate": "I", "Wet": "W"}
            seg_order = ["Soft", "Medium", "Hard", "Intermediate", "Wet", "Unknown", "Unrecorded", "Out early"]
            for c in seg_order:
                c_df = stint_segs[stint_segs["compound"] == c]
                if c_df.empty:
                    continue
                is_real = c in STRATEGY_COMPOUNDS
                active_c = (strat_tyre in ("All", c)) if is_real else (strat_tyre == "All")
                fill_c = TYRE_COLORS.get(c, "#3f4659") if c not in ("Unrecorded", "Out early") else "#353b4d"
                dark_ink = c in ("Medium", "Hard")
                bar_texts = [
                    (f"<b>{comp_short[c]}</b>" if (c in comp_short and l >= 5) else "")
                    for l in c_df["laps"]
                ]
                border_colors = [
                    drv_color[d] if d in drv_color
                    else (TEAM_COLOR if (strat_team != "All" and tm == strat_team) else PW_PLOT)
                    for d, tm in zip(c_df["driver"], c_df["team_clean"])
                ]
                border_widths = [
                    2.2 if (d in drv_color or (strat_team != "All" and tm == strat_team)) else 1.6
                    for d, tm in zip(c_df["driver"], c_df["team_clean"])
                ]
                disp_name = (
                    "Inter" if c == "Intermediate"
                    else "SC / pit stint" if c == "Unrecorded"
                    else c
                )
                fig_stints.add_trace(go.Bar(
                    y=c_df["row_key"],
                    x=c_df["end"] - c_df["start"],
                    base=c_df["start"],
                    orientation="h",
                    name=disp_name,
                    showlegend=(c != "Out early"),
                    marker=dict(color=fill_c, line=dict(color=border_colors, width=border_widths)),
                    opacity=1.0 if active_c else 0.25,
                    text=bar_texts,
                    textposition="inside",
                    insidetextanchor="middle",
                    insidetextfont=dict(color="#111318" if dark_ink else "#ffffff", size=10),
                    customdata=np.stack(
                        [
                            c_df["driver"].to_numpy(str),
                            c_df["driver_name"].to_numpy(str),
                            c_df["team_clean"].to_numpy(str),
                            np.maximum(c_df["start"].round().astype(int), 1),
                            c_df["end"].round().astype(int),
                            c_df["laps"].to_numpy(int),
                            c_df["stops"].to_numpy(int),
                            c_df["status"].to_numpy(str),
                        ],
                        axis=1,
                    ),
                    hovertemplate=(
                        "<b>%{customdata[1]} (%{customdata[2]})</b> · " + disp_name + "<br>"
                        "Laps %{customdata[3]}–%{customdata[4]} (%{customdata[5]} laps) · "
                        "Total stops: %{customdata[6]} · %{customdata[7]}<br>"
                        "Click to compare driver<extra></extra>"
                    ),
                ))

            # Mark retired cars right where their stint ended
            end_by_drv = stint_segs.groupby("driver")["end"].max()
            for r in ordered_drvs.itertuples():
                if not r.finished and r.driver in end_by_drv.index:
                    fig_stints.add_annotation(
                        x=float(end_by_drv.loc[r.driver]) + 0.5,
                        y=key_of_drv[r.driver],
                        text="OUT", showarrow=False, xanchor="left",
                        font=dict(size=9, color=PW_MUTED),
                    )

            stint_h = max(460, len(row_keys) * 23 + 56)
            fig_stints.update_layout(
                height=stint_h,
                barmode="overlay",
                bargap=0.24,
                margin=dict(l=8, r=28, t=28, b=8),
                dragmode=False,
                clickmode="event+select",
                font=dict(color=PW_TEXT),
                legend=dict(orientation="h", yanchor="bottom", y=1.015, x=0, font=dict(color=PW_TEXT, size=11)),
                paper_bgcolor=PW_PLOT,
                plot_bgcolor=PW_PLOT,
                xaxis=dict(
                    title=dict(text=f"Race lap (1–{race_total_laps}) →", font=dict(color=PW_MUTED, size=12)),
                    range=[0, race_total_laps + 4],
                    tickfont=dict(color=PW_MUTED, size=10.5),
                    gridcolor=PW_GRID,
                    zeroline=False,
                ),
                yaxis=dict(
                    autorange="reversed",
                    type="category",
                    categoryorder="array",
                    categoryarray=row_keys,
                    tickmode="array",
                    tickvals=row_keys,
                    ticktext=y_tick_html,
                    tickfont=dict(color=PW_TEXT, size=10.5),
                    showgrid=False,
                ),
            )
            st.plotly_chart(
                fig_stints,
                key=stint_chart_key,
                on_select=on_stint_click,
                selection_mode="points",
                width="stretch",
                config={"displayModeBar": False},
            )
            st.markdown(
                f"<div style='font-size:0.8rem;color:{PW_MUTED}'>Each bar segment is one tyre set (pit stops appear as "
                "dark breaks between segments). Retirements end at the lap the car stopped with an OUT tag.</div>",
                unsafe_allow_html=True,
            )

st.caption("Data: all via FastF1. Race results through its Jolpica-F1 (Ergast) interface, lap/sector timing "
           "and car positions from F1 live timing, track outline and corners from MultiViewer. Grid, maps and "
           "every clean race lap are pre-built by `scripts/build_data.py`. Prototype for DS 511.")

# Sync sticky navbar's solid background with the active Streamlit theme (instant on Light/Dark toggle)
st.iframe(
    """
    <script>
    const doc = window.parent.document;
    function syncNavBg() {
      const nav = doc.querySelector('.st-key-navbar');
      const app = doc.querySelector('.stApp') || doc.body;
      if (!nav || !app) return;
      const bg = getComputedStyle(app).backgroundColor;
      if (bg && bg !== 'rgba(0, 0, 0, 0)' && bg !== 'transparent') {
        nav.style.backgroundColor = bg;
      }
    }
    syncNavBg();
    if (!window.parent._navBgObserver) {
      window.parent._navBgObserver = new MutationObserver(syncNavBg);
      window.parent._navBgObserver.observe(doc.head, { childList: true, subtree: true });
    }
    </script>
    """
)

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
