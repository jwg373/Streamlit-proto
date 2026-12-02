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
TEAM_COLOR = "#12b886"               # constructor overlay in Strategy Explorer (distinct from blue & driver slots)
# one colour per compared driver (neither is the field's blue); more than two curves gets too busy
DRIVER_COLORS = ["#eb6834", "#d6336c"]
MAX_DRIVERS = len(DRIVER_COLORS)
MIN_CURVE_LAPS = 15      # fewer field laps than this on a tyre: bars only, no smoothed curve

# Pirelli compound colours (Hard uses slate-silver so it stays readable on both light and dark themes)
TYRE_COLORS = {
    "Hypersoft": "#ff7eb6",
    "Ultrasoft": "#a855f7",
    "Supersoft": "#fb7185",
    "Soft": "#e10600",
    "Medium": "#f5c518",
    "Hard": "#94a3b8",
    "Superhard": "#fb923c",
    "Intermediate": "#22c55e",
    "Wet": "#38bdf8",
    "Unknown": "#6b7280",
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
    "strategy": "Explore pit-stop counts, tyre compound choices over the seasons, and how lap pace changes "
                "as tyres age. Filter by constructor (Team), narrow the season range, or highlight a tyre "
                "compound across charts. Any drivers picked in the top bar are overlaid automatically. "
                "Click a year in 'Avg pit stops by season' to focus the whole dashboard on that race.",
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
    </style>
    """,
    unsafe_allow_html=True,
)


# --------------------------------------------------------------------------- data
@st.cache_data
def load_data():
    names = ("grid_results", "track_map", "corners", "race_drivers")
    laps = pd.read_csv(DATA / "laps.csv.gz")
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

    stints = tlaps.groupby(["season", "driver", "driver_name", "team_clean", "stint"], as_index=False).agg(
        compound=("compound", "first"),
        clean_laps=("lap", "size"),
    )
    drv_strat = stints.groupby(["season", "driver", "driver_name", "team_clean"], as_index=False).agg(
        stints=("stint", "size"),
        clean_laps=("clean_laps", "sum"),
        median_stint_laps=("clean_laps", "median"),
        strategy=("compound", lambda cs: " → ".join(c for c in cs if c != "Unknown")),
    )
    drv_strat["stops"] = drv_strat["stints"] - 1
    drv_strat = drv_strat.merge(
        g[["season", "driver", "position", "status", "finished", "crash"]],
        on=["season", "driver"],
        how="left",
    )
    drv_strat["finished"] = drv_strat["finished"].astype("boolean").fillna(False).astype(bool)
    drv_strat["crash"] = drv_strat["crash"].astype("boolean").fillna(False).astype(bool)
    return tlaps, drv_strat, g


def tyre_age_curve(ages: np.ndarray, times: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Centered 5-lap sliding median of lap time by integer tyre age, stopping where sample support ends."""
    if len(ages) < 4:
        return np.array([]), np.array([]), np.array([])

    def _compute(min_near: int, min_win: int):
        xs, ys, ns = [], [], []
        for a in range(int(ages.min()), int(ages.max()) + 1):
            near = np.abs(ages - a) <= 1
            win = np.abs(ages - a) <= 2
            if near.sum() >= min_near and win.sum() >= min_win:
                xs.append(a)
                ys.append(float(np.median(times[win])))
                ns.append(int(win.sum()))
        return np.array(xs), np.array(ys), np.array(ns)

    xs, ys, ns = _compute(min_near=2, min_win=3)
    if len(xs) < 3:
        xs, ys, ns = _compute(min_near=1, min_win=2)
    return xs, ys, ns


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
# seasons with lap timing for this circuit (FastF1 timing starts in 2018)
lap_seasons = sorted(LAPS.loc[LAPS.track == track, "season"].unique().tolist(), reverse=True) or [None]
if st.session_state.season not in lap_seasons:
    st.session_state.season = int(lap_seasons[0])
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
        fig.update_layout(height=420, xaxis=dict(visible=False), yaxis=dict(visible=False),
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


st.markdown(f"**Circuit map · {track}**  <span style='color:{MUTED}'>click a sector</span>",
            unsafe_allow_html=True)
st.plotly_chart(track_figure(track, sector), key=f"trackmap_{track}_{nonce}", on_select=on_map_click,
                selection_mode="points", use_container_width=True, config={"displayModeBar": False})

rl = segment_laps(track, season, tyre)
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
        st.metric(f"{best} vs field (median)" if len(gaps) == 1 else f"Quickest of {len(gaps)}: {best}",
                  f"{abs(gap):.3f}s {'faster' if gap < 0 else 'slower'}")
else:
    k3.metric("Driver vs field", "–")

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


with d_right:
    # NEW PLOT: Top 10 fastest drivers for the current track, season, segment, and tyre selection
    if not rl.empty:
        top10 = rl.groupby("driver", as_index=False)[col].min().nsmallest(10, col)
        best_t = float(top10[col].iloc[0])
        top10["gap"] = top10[col] - best_t
        top10["label"] = top10["driver"].map(lambda d: names.get(d, d))   # names only: half-width chart
        top10["text"] = [
            f"<span style='color:{drv_color[d]}'><b>{fmt_time(t, is_lap)} (fastest)</b></span>" if (g == 0 and d in drv_color)
            else f"{fmt_time(t, is_lap)} (fastest)" if g == 0
            else f"<span style='color:{drv_color[d]}'><b>+{g:.3f}s ({fmt_time(t, is_lap)})</b></span>" if d in drv_color
            else f"+{g:.3f}s ({fmt_time(t, is_lap)})"
            for d, t, g in zip(top10["driver"], top10[col], top10["gap"])
        ]
        # Highlight drivers selected in the comparison picker; use neutral blue for others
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

        st.markdown(
            f"**Top 10 fastest · {season} · {SECTORS[sector]}{tyre_title}**  "
            f"<span style='color:{MUTED}'>click a bar to compare</span>",
            unsafe_allow_html=True,
        )
        fig_top = go.Figure()
        # Visible bars encoding true gap from 0s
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
        # Invisible hit-area bars so the 0s fastest row and narrow bars are easy to click
        fig_top.add_trace(go.Bar(
            x=np.maximum(top10["gap"], x_max * 0.22),
            y=top10["label"],
            orientation="h",
            marker_color="rgba(0,0,0,0)",
            customdata=np.stack(
                [[fmt_time(t, is_lap) for t in top10[col]], top10["gap"], top10["driver"]],
                axis=1,
            ),
            hovertemplate="<b>%{y}</b><br>Best: %{customdata[0]} (+%{customdata[1]:.3f}s)<br>Click to toggle<extra></extra>",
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
                title_text="Gap to fastest (s) →",
                range=[0, x_max],  # keep a true 0 baseline with room for outside labels
                ticksuffix="s",
            ),
            yaxis=dict(
                autorange="reversed",  # fastest driver at the top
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

    # Pre-check tyre compounds used in the selected season window before drawing the pill bar
    y0_pre, y1_pre = st.session_state.strat_years if s_min < s_max else (s_min, s_max)
    win_laps_pre = tlaps_all[tlaps_all["season"].between(y0_pre, y1_pre)]
    win_tyre_counts = win_laps_pre.loc[win_laps_pre["compound"] != "Unknown", "compound"].value_counts()
    strat_tyre_opts = ["All"] + [c for c in COMPOUNDS if c in win_tyre_counts.index and c != "Unknown"]
    if st.session_state.strat_tyre not in strat_tyre_opts:
        st.session_state.strat_tyre = "All"

    with st.container(border=True, key="strategy_filters"):
        sf1, sf2 = st.columns([1.15, 2.2], gap="large", vertical_alignment="center")
        with sf1:
            st.selectbox(
                "Constructor (overlay)",
                team_opts,
                key="strat_team",
                format_func=lambda t: "All constructors" if t == "All" else t,
            )
        with sf2:
            if s_min < s_max:
                st.slider(
                    "Seasons included",
                    min_value=s_min,
                    max_value=s_max,
                    key="strat_years",
                )
            else:
                st.markdown(
                    f"<div style='font-size:0.88rem;padding-top:0.2rem'><b>Seasons included</b><br>"
                    f"<span style='color:{MUTED}'>{s_min} (only timed race at {track} so far)</span></div>",
                    unsafe_allow_html=True,
                )
        sf3, sf4 = st.columns([1, 6], vertical_alignment="center")
        sf3.markdown("**Highlight tyre**")
        with sf4:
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
        yr_span = f"{win_seasons[0]}" if len(win_seasons) == 1 else f"{win_seasons[0]}–{win_seasons[-1]}"

        finishers = win_strat[win_strat["finished"] & (win_strat["strategy"] != "")]
        st.caption(
            f"{len(win_seasons)} {'race' if len(win_seasons) == 1 else 'races'} ({yr_span}) · "
            f"{len(finishers):,} classified finishers · {len(win_laps):,} clean laps"
        )

    # ---- Strategy KPIs ----
    avg_stops = float(finishers["stops"].mean()) if not finishers.empty else np.nan
    team_fin = finishers[finishers["team_clean"] == strat_team] if strat_team != "All" else pd.DataFrame()
    team_avg_stops = float(team_fin["stops"].mean()) if not team_fin.empty else np.nan

    known_laps = win_laps[win_laps["compound"] != "Unknown"]
    if not known_laps.empty:
        if strat_tyre != "All":
            tyre_share = (known_laps["compound"] == strat_tyre).mean()
            kpi_tyre_lbl = f"{strat_tyre} lap share"
            kpi_tyre_val = f"{tyre_share:.0%}"
        else:
            vc = known_laps["compound"].value_counts()
            top_comp = str(vc.index[0])
            kpi_tyre_lbl = "Most-used tyre"
            kpi_tyre_val = f"{top_comp} ({vc.iloc[0] / len(known_laps):.0%})"
    else:
        kpi_tyre_lbl, kpi_tyre_val = "Most-used tyre", "–"

    stint_lengths = (
        win_laps.groupby(["season", "driver", "stint"]).size()
        if not win_laps.empty else pd.Series(dtype=float)
    )
    med_stint = float(stint_lengths.median()) if not stint_lengths.empty else np.nan

    n_starters = len(win_starters)
    n_dnf = int((~win_starters["finished"]).sum()) if n_starters else 0
    n_crash = int(win_starters["crash"].sum()) if n_starters else 0
    dnf_rate = n_dnf / n_starters if n_starters else np.nan

    sk1, sk2, sk3, sk4 = st.columns(4)
    sk1.metric(
        "Avg pit stops" if strat_team == "All" else f"Avg stops ({strat_team} vs field)",
        "–" if pd.isna(avg_stops) else (
            f"{avg_stops:.2f}" if strat_team == "All" or pd.isna(team_avg_stops)
            else f"{team_avg_stops:.2f} vs {avg_stops:.2f}"
        ),
    )
    sk2.metric(kpi_tyre_lbl, kpi_tyre_val)
    sk3.metric("Median clean stint", "–" if pd.isna(med_stint) else f"{int(round(med_stint))} laps")
    sk4.metric(
        "DNF rate (incidents)",
        "–" if pd.isna(dnf_rate) else f"{dnf_rate:.0%} ({n_crash} {'crash' if n_crash == 1 else 'crashes'})",
    )

    # ---- Row 1: Pit-stop distribution + Avg pit stops & retirements over time ----
    st_r1_left, st_r1_right = st.columns(2, gap="large")

    with st_r1_left:
        st.markdown(f"**Pit-stop distribution · {yr_span}**")
        stop_labels = ["0", "1", "2", "3", "4+"]
        fig_stops = go.Figure()
        if not finishers.empty:
            clamped = finishers["stops"].clip(0, 4)
            f_counts = np.array([(clamped == b).sum() for b in range(5)], dtype=int)
            f_pct = f_counts / len(finishers) * 100.0
            fig_stops.add_trace(go.Bar(
                x=stop_labels,
                y=f_pct,
                name="Circuit (all finishers)",
                marker_color="#9ec5f4",
                width=0.62,
                customdata=f_counts,
                hovertemplate="<b>%{x} pit stops</b><br>Circuit: %{y:.1f}% (%{customdata} finishers)<extra></extra>",
            ))
            y_stop_max = float(f_pct.max())

            if strat_team != "All" and not team_fin.empty:
                t_clamped = team_fin["stops"].clip(0, 4)
                t_counts = np.array([(t_clamped == b).sum() for b in range(5)], dtype=int)
                t_pct = t_counts / len(team_fin) * 100.0
                fig_stops.add_trace(go.Scatter(
                    x=stop_labels,
                    y=t_pct,
                    mode="lines+markers",
                    name=strat_team,
                    line=dict(color=TEAM_COLOR, width=2.5),
                    marker=dict(symbol="diamond", size=9, color=TEAM_COLOR),
                    customdata=np.stack([t_counts, f_pct], axis=1),
                    hovertemplate=(
                        f"<b>{strat_team} · %{{x}} stops</b><br>"
                        "%{y:.1f}% (%{customdata[0]} finishes)<br>"
                        "Circuit avg: %{customdata[1]:.1f}%<extra></extra>"
                    ),
                ))
                y_stop_max = max(y_stop_max, float(t_pct.max()))

            for d in drvs:
                d_fin = finishers[finishers["driver"] == d]
                if d_fin.empty:
                    continue
                d_clamped = d_fin["stops"].clip(0, 4)
                d_counts = np.array([(d_clamped == b).sum() for b in range(5)], dtype=int)
                d_pct = d_counts / len(d_fin) * 100.0
                fig_stops.add_trace(go.Scatter(
                    x=stop_labels,
                    y=d_pct,
                    mode="lines+markers",
                    name=names.get(d, d),
                    line=dict(color=drv_color[d], width=2, dash="dot"),
                    marker=dict(symbol="circle", size=8, color=drv_color[d]),
                    customdata=d_counts,
                    hovertemplate=(
                        f"<b>{names.get(d, d)} · %{{x}} stops</b><br>"
                        f"%{{y:.1f}}% (%{{customdata}} of {len(d_fin)} finishes here)<extra></extra>"
                    ),
                ))
                y_stop_max = max(y_stop_max, float(d_pct.max()))

            fig_stops.update_yaxes(range=[0, max(y_stop_max * 1.15, 10)])

        fig_stops.update_xaxes(title_text="Number of pit stops →", type="category")
        fig_stops.update_yaxes(title_text="% of finishers", ticksuffix="%")
        fig_stops.update_layout(
            height=360,
            margin=dict(l=8, r=8, t=8, b=8),
            dragmode=False,
            legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
        )
        st.plotly_chart(fig_stops, key="strat_stops_dist", width="stretch", config={"displayModeBar": False})

        if strat_team != "All" and team_fin.empty:
            st.caption(f"No classified finishes for {strat_team} at {track} in {yr_span}.")
        strat_pool = team_fin if (strat_team != "All" and not team_fin.empty) else finishers
        valid_seq = strat_pool.loc[strat_pool["strategy"] != "", "strategy"]
        if not valid_seq.empty:
            top_seq = valid_seq.value_counts().head(3)
            scope_lbl = strat_team if (strat_team != "All" and not team_fin.empty) else "Circuit"
            st.caption(
                f"Top compound sequences ({scope_lbl}, {yr_span}): "
                + " · ".join(f"{seq} ({cnt / len(valid_seq):.0%})" for seq, cnt in top_seq.items())
            )
        if drvs:
            s_cur = win_strat[win_strat["season"] == season].set_index("driver")
            drv_notes = []
            for d in drvs:
                if d in s_cur.index:
                    r = s_cur.loc[d]
                    seq_txt = r.strategy or "unknown tyres"
                    drv_notes.append(
                        f"<span style='color:{drv_color[d]}'>●</span> <b>{names.get(d, d)}</b> "
                        f"({season}): {int(r.stops)} {'stop' if int(r.stops) == 1 else 'stops'} ({seq_txt})"
                    )
            if drv_notes:
                st.markdown("<span style='font-size:0.88em'>" + " &nbsp;·&nbsp; ".join(drv_notes) + "</span>",
                            unsafe_allow_html=True)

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
            f"**Avg pit stops & retirements by season**  "
            f"<span style='color:{MUTED}'>click a year to focus</span>",
            unsafe_allow_html=True,
        )
        fig_yr = go.Figure()
        if win_seasons:
            x_strs = [str(y) for y in win_seasons]
            x_ticks = [
                f"<span style='color:{F1_RED}'><b>{y}</b></span>" if y == season else str(y)
                for y in win_seasons
            ]
            by_yr_fin = finishers.groupby("season")["stops"].agg(["mean", "size"]).reindex(win_seasons)
            by_yr_dnf = (
                win_starters.assign(dnf=~win_starters["finished"])
                .groupby("season")[["dnf", "crash"]]
                .sum()
                .reindex(win_seasons, fill_value=0)
            )
            dnf_vals = by_yr_dnf["dnf"].astype(int).to_numpy()
            crash_vals = by_yr_dnf["crash"].astype(int).to_numpy()
            mean_stops = by_yr_fin["mean"].to_numpy(float)
            fin_counts = by_yr_fin["size"].fillna(0).astype(int).to_numpy()

            # Subtle background bars for race DNFs on secondary axis (hover skipped so clicks hit the year line)
            fig_yr.add_trace(go.Bar(
                x=x_strs,
                y=dnf_vals,
                yaxis="y2",
                name="Retirements (DNF)",
                marker_color="rgba(217, 58, 43, 0.16)",
                width=0.52,
                hoverinfo="skip",
            ))

            pt_sizes = [11 if y == season else 7 for y in win_seasons]
            pt_lines = [F1_RED if y == season else BLUE for y in win_seasons]
            fig_yr.add_trace(go.Scatter(
                x=x_strs,
                y=mean_stops,
                mode="lines+markers",
                name="Circuit avg stops",
                line=dict(color=BLUE, width=2.5),
                marker=dict(size=pt_sizes, color=BLUE, line=dict(color=pt_lines, width=2)),
                customdata=np.stack([win_seasons, fin_counts, dnf_vals, crash_vals], axis=1),
                hovertemplate=(
                    "<b>%{x}</b><br>Avg pit stops: %{y:.2f} (%{customdata[1]} finishers)<br>"
                    "Retirements: %{customdata[2]} (%{customdata[3]} crashes)<br>"
                    "Click to focus %{x}<extra></extra>"
                ),
            ))

            if strat_team != "All" and not team_fin.empty:
                t_yr = team_fin.groupby("season")["stops"].agg(["mean", "size"]).reindex(win_seasons)
                keep_t = t_yr["mean"].notna()
                if keep_t.any():
                    ts_y = [y for y, k in zip(win_seasons, keep_t) if k]
                    fig_yr.add_trace(go.Scatter(
                        x=[str(y) for y in ts_y],
                        y=t_yr.loc[keep_t, "mean"].to_numpy(float),
                        mode="lines+markers",
                        name=f"{strat_team} avg",
                        line=dict(color=TEAM_COLOR, width=2.2),
                        marker=dict(symbol="diamond", size=8, color=TEAM_COLOR),
                        customdata=np.stack([ts_y, t_yr.loc[keep_t, "size"].astype(int).to_numpy()], axis=1),
                        hovertemplate=(
                            f"<b>{strat_team} · %{{x}}</b><br>"
                            "Avg pit stops: %{y:.2f} (%{customdata[1]} finished)<br>"
                            "Click to focus %{x}<extra></extra>"
                        ),
                    ))

            for d in drvs:
                d_yr = finishers[finishers["driver"] == d].set_index("season")
                d_seasons = [y for y in win_seasons if y in d_yr.index]
                if not d_seasons:
                    continue
                fig_yr.add_trace(go.Scatter(
                    x=[str(y) for y in d_seasons],
                    y=[float(d_yr.at[y, "stops"]) for y in d_seasons],
                    mode="lines+markers",
                    name=names.get(d, d),
                    line=dict(color=drv_color[d], width=2, dash="dot"),
                    marker=dict(size=8, color=drv_color[d]),
                    customdata=[[y] for y in d_seasons],
                    hovertemplate=f"<b>{names.get(d, d)} · %{{x}}</b><br>Pit stops: %{{y:.0f}}<extra></extra>",
                ))

            max_stops_y = float(np.nanmax(mean_stops)) if np.isfinite(mean_stops).any() else 2.0
            for tr in fig_yr.data:
                if getattr(tr, "yaxis", "y") != "y2" and tr.y is not None and len(tr.y):
                    arr = np.asarray(tr.y, dtype=float)
                    if np.isfinite(arr).any():
                        max_stops_y = max(max_stops_y, float(np.nanmax(arr)))
            max_dnf_y = max(int(dnf_vals.max()) * 2.2, 6)   # keep DNF bars tucked into the lower half

            fig_yr.update_layout(
                height=360,
                margin=dict(l=8, r=8, t=8, b=8),
                dragmode=False,
                clickmode="event+select",
                legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                xaxis=dict(
                    title_text="Season →",
                    type="category",
                    tickmode="array",
                    tickvals=x_strs,
                    ticktext=x_ticks,
                ),
                yaxis=dict(
                    title_text="Avg pit stops",
                    range=[0, max(max_stops_y * 1.22, 2.2)],
                ),
                yaxis2=dict(
                    title=dict(text="DNFs", font=dict(color=MUTED, size=11)),
                    overlaying="y",
                    side="right",
                    range=[0, max_dnf_y],
                    showgrid=False,
                    tickfont=dict(color=MUTED, size=10),
                ),
            )
        st.plotly_chart(
            fig_yr,
            key=strat_yr_key,
            on_select=on_strat_year_click,
            selection_mode="points",
            width="stretch",
            config={"displayModeBar": False},
        )
        st.caption("Shaded bars show non-finishers (DNFs) each year — red flags and safety cars often reshape pit counts.")

    # ---- Row 2: Tyre composition over time + Tyre pace by tyre age ----
    st_r2_left, st_r2_right = st.columns(2, gap="large")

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

        comp_scope = win_laps if strat_team == "All" else win_laps[win_laps["team_clean"] == strat_team]
        comp_scope = comp_scope[comp_scope["compound"] != "Unknown"]
        comp_title_scope = "" if strat_team == "All" else f" · {strat_team}"
        st.markdown(
            f"**Tyre composition over time{comp_title_scope}**  "
            f"<span style='color:{MUTED}'>click a tyre to highlight</span>",
            unsafe_allow_html=True,
        )
        fig_comp = go.Figure()
        if not comp_scope.empty:
            comp_seasons = sorted(comp_scope["season"].unique().tolist())
            cx_strs = [str(y) for y in comp_seasons]
            cx_ticks = [
                f"<span style='color:{F1_RED}'><b>{y}</b></span>" if y == season else str(y)
                for y in comp_seasons
            ]
            ct = comp_scope.groupby(["season", "compound"]).size().unstack(fill_value=0).reindex(comp_seasons, fill_value=0)
            row_totals = ct.sum(axis=1).replace(0, 1)
            used_comps = [c for c in COMPOUNDS if c in ct.columns and ct[c].sum() > 0]
            for c in used_comps:
                counts_c = ct[c].to_numpy(int)
                pcts_c = (ct[c] / row_totals * 100.0).to_numpy(float)
                active_c = strat_tyre in ("All", c)
                fig_comp.add_trace(go.Bar(
                    x=cx_strs,
                    y=pcts_c,
                    name="Inter" if c == "Intermediate" else c,
                    marker=dict(
                        color=TYRE_COLORS.get(c, MUTED),
                        line=dict(color="rgba(14,17,23,0.35)", width=0.8),
                    ),
                    opacity=1.0 if active_c else 0.28,
                    customdata=np.stack([[c] * len(comp_seasons), counts_c], axis=1),
                    hovertemplate=(
                        f"<b>{c} · %{{x}}</b><br>"
                        "%{y:.1f}% of clean laps (%{customdata[1]} laps)<br>"
                        "Click to highlight<extra></extra>"
                    ),
                ))
            fig_comp.update_layout(
                height=380,
                margin=dict(l=8, r=8, t=8, b=8),
                barmode="stack",
                dragmode=False,
                clickmode="event+select",
                legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                xaxis=dict(
                    title_text="Season →",
                    type="category",
                    tickmode="array",
                    tickvals=cx_strs,
                    ticktext=cx_ticks,
                ),
                yaxis=dict(title_text="% of clean laps", range=[0, 100], ticksuffix="%"),
            )
            st.plotly_chart(
                fig_comp,
                key=tyre_comp_key,
                on_select=on_tyre_comp_click,
                selection_mode="points",
                width="stretch",
                config={"displayModeBar": False},
            )
            if 2018 in comp_seasons:
                st.caption("2018 used Pirelli's absolute compound names (Hypersoft–Superhard); from 2019 onward each "
                           "dry weekend uses Soft, Medium and Hard.")
        else:
            st.info(f"No compound data for {strat_team} in {yr_span}.")

    with st_r2_right:
        st.markdown(f"**Tyre pace by tyre age · {season}**")
        s_laps = tlaps_all[
            (tlaps_all["season"] == season)
            & (tlaps_all["compound"] != "Unknown")
            & tlaps_all["tyre_life"].notna()
        ].copy()
        fig_wear = go.Figure()
        if not s_laps.empty:
            s_laps["tyre_life_int"] = s_laps["tyre_life"].astype(int)
            wear_comps = [c for c in COMPOUNDS if c in s_laps["compound"].unique() and c != "Unknown"]
            all_y_vals = []
            max_age_seen = 10

            for c in wear_comps:
                sub = s_laps[s_laps["compound"] == c]
                xs_c, ys_c, ns_c = tyre_age_curve(
                    sub["tyre_life_int"].to_numpy(int),
                    sub["lap_time"].to_numpy(float),
                )
                if not len(xs_c):
                    continue
                active_c = strat_tyre in ("All", c)
                all_y_vals.extend(ys_c.tolist())
                max_age_seen = max(max_age_seen, int(xs_c.max()))
                fig_wear.add_trace(go.Scatter(
                    x=xs_c,
                    y=ys_c,
                    mode="lines",
                    name="Inter" if c == "Intermediate" else c,
                    line=dict(
                        color=TYRE_COLORS.get(c, MUTED),
                        width=3.4 if (strat_tyre == c) else 2.6,
                    ),
                    opacity=1.0 if active_c else 0.25,
                    customdata=np.stack([[fmt_time(v, True) for v in ys_c], ns_c], axis=1),
                    hovertemplate=(
                        f"<b>{c} · tyre lap %{{x}}</b><br>"
                        "Median pace: %{customdata[0]} (%{customdata[1]} nearby laps)<extra></extra>"
                    ),
                ))

            # Overlay compared drivers' stints in the focused season (or selected constructor's laps)
            if drvs:
                for d in drvs:
                    d_sub = s_laps[s_laps["driver"] == d]
                    if strat_tyre != "All":
                        d_sub = d_sub[d_sub["compound"] == strat_tyre]
                    if d_sub.empty:
                        continue
                    first_stint = True
                    for _, st_df in d_sub.groupby("stint"):
                        ages_d = st_df["tyre_life_int"].to_numpy(int)
                        lt_d = st_df["lap_time"].to_numpy(float)
                        all_y_vals.extend(lt_d.tolist())
                        max_age_seen = max(max_age_seen, int(ages_d.max()))
                        comp_d = str(st_df["compound"].iloc[0])
                        fig_wear.add_trace(go.Scatter(
                            x=ages_d,
                            y=lt_d,
                            mode="lines+markers",
                            name=names.get(d, d),
                            legendgroup=d,
                            showlegend=first_stint,
                            line=dict(color=drv_color[d], width=1.6, dash="dot"),
                            marker=dict(size=5, color=drv_color[d]),
                            customdata=np.stack(
                                [st_df["lap"].to_numpy(int), [fmt_time(v, True) for v in lt_d]],
                                axis=1,
                            ),
                            hovertemplate=(
                                f"<b>{names.get(d, d)} · {comp_d}</b><br>"
                                "Race lap %{customdata[0]} (tyre lap %{x}): %{customdata[1]}<extra></extra>"
                            ),
                        ))
                        first_stint = False
            elif strat_team != "All":
                t_sub = s_laps[s_laps["team_clean"] == strat_team]
                if strat_tyre != "All":
                    t_sub = t_sub[t_sub["compound"] == strat_tyre]
                if not t_sub.empty:
                    ages_t = t_sub["tyre_life_int"].to_numpy(int)
                    lt_t = t_sub["lap_time"].to_numpy(float)
                    all_y_vals.extend(lt_t.tolist())
                    max_age_seen = max(max_age_seen, int(ages_t.max()))
                    fig_wear.add_trace(go.Scatter(
                        x=ages_t,
                        y=lt_t,
                        mode="markers",
                        name=f"{strat_team} laps",
                        marker=dict(symbol="diamond", size=5.5, color=TEAM_COLOR, opacity=0.75),
                        customdata=np.stack(
                            [t_sub["driver"].to_numpy(str), t_sub["compound"].to_numpy(str),
                             [fmt_time(v, True) for v in lt_t]],
                            axis=1,
                        ),
                        hovertemplate=(
                            f"<b>{strat_team} (%{{customdata[0]}}) · %{{customdata[1]}}</b><br>"
                            "Tyre lap %{x}: %{customdata[2]}<extra></extra>"
                        ),
                    ))

            if all_y_vals:
                y_arr = np.asarray(all_y_vals, dtype=float)
                w_lo, w_hi = float(np.percentile(y_arr, 1)), float(np.percentile(y_arr, 99))
                w_pad = max((w_hi - w_lo) * 0.12, 0.35)
                w_lo, w_hi = w_lo - w_pad, w_hi + w_pad
                w_step = next(s for s in (0.2, 0.5, 1, 2, 5, 10) if (w_hi - w_lo) / s <= 7)
                w_ticks = np.arange(np.ceil(w_lo / w_step) * w_step, w_hi, w_step)
                w_dec = 0 if w_step >= 1 else 1
                fig_wear.update_yaxes(
                    range=[w_lo, w_hi],
                    tickvals=w_ticks,
                    ticktext=[f"{int(t // 60)}:{t % 60:0{3 + w_dec if w_dec else 2}.{w_dec}f}" for t in w_ticks],
                )
            fig_wear.update_xaxes(title_text="Laps on tyre set (tyre age) →", range=[0.5, max_age_seen + 1.5])
            fig_wear.update_yaxes(title_text="Lap time (lower = faster)")
            fig_wear.update_layout(
                height=380,
                margin=dict(l=8, r=8, t=8, b=8),
                dragmode=False,
                legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
            )
            st.plotly_chart(fig_wear, key="tyre_wear", width="stretch", config={"displayModeBar": False})
            st.caption(
                f"5-lap rolling median per compound in {season}. Pace reflects both tyre wear (slower with age) "
                "and fuel burn (~0.05s/lap faster as the car lightens)."
            )
        else:
            st.info(f"No tyre-age data recorded for {track} {season}.")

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
