# 🏁 F1 Circuit Explorer

Interactive dashboard for exploring the **23 circuits on the 2026 F1 calendar** (from Albert Park
to Yas Marina) with multi-season history (**2000–2026** grid results where held; **2018–2026** lap
timing and tyre strategy) across three tabbed views, plus an **F1 Primer** in English, Español,
and 中文:

1. **Grid Explorer**: a map of the starting grid (P1–P22) for the selected track paired with a
   ranked list, coloured by win %, podium % or average finish from each slot. Click a slot for its
   details and historical winners.
2. **Segment Explorer**: the real track outline split into its three timing sectors, alongside a
   sector-spread box plot (highlighting the key decider sector), lap/sector time distribution, a
   Top 10 chart (Fastest / Median toggle), and a diverging bar chart comparing two drivers against
   the field median. Filter by sector or tyre compound, and click sectors or bars to link views.
3. **Strategy Explorer**: race strategy KPIs, a driver stint timeline in finishing order (marking
   red-flag stops and retirements), tyre wear vs. tyre life curves (splitting after-stop and
   race-start stints with an adjustable fuel-effect slider), and a 100% stacked bar chart of tyre
   composition across seasons.

Live app: [https://blank-app-t8weoxwxcf.streamlit.app/](https://f1-app-t8weoxwxcf.streamlit.app/)

## Data

Everything comes from **FastF1** and is pre-built into `data/` by `scripts/build_data.py` and
`scripts/build_strategy.py`. The app never calls FastF1 itself, so it needs no credentials and
loads instantly.

| Data | FastF1 source | File |
|---|---|---|
| Grid slot + finish for every driver at each circuit (2000–2026) | Jolpica-F1 (Ergast) interface | `data/grid_results.csv` |
| Every clean race lap with sector times, tyre compound and tyre age (2018–2026) | F1 live timing | `data/laps.csv.gz`, plus `data/race_drivers.csv` for names and teams |
| Track outline split into timing sectors | MultiViewer outline + car positions at the sector split times, oriented like formula1.com's circuit maps | `data/track_map.csv` |
| Full race laps, stints and pit stops for strategy analysis (2018–2026) | F1 live timing | `data/race_laps.csv.gz`, `data/pit_stops.csv` |

The track list (app name, Jolpica circuit id) lives in `TRACK_INFO` in `f1data.py`.

### F1 account credentials (data build only)

FastF1's timing data needs a signed-in Formula 1 account. To rebuild `data/`, copy
`.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` (git-ignored) and fill in
`[f1_credentials]`. The access token FastF1 gets back is kept in memory only. The
deployed app doesn't need these.

## Run it locally

Prerequisite: install [`uv`](https://docs.astral.sh/uv/).

```
uv sync
uv run streamlit run streamlit_app.py
```

Streamlit Community Cloud installs from `requirements.txt`. Locally, `pyproject.toml` is used by uv.

Refresh the pre-built data (installs the optional `data` group with FastF1; needs the
credentials above):

```
uv run --group data python scripts/build_data.py                  # grid, maps and clean laps
uv run --group data python scripts/build_data.py --only laps      # add races that aren't built yet
uv run --group data python scripts/build_data.py --only map --tracks Hungary
uv run --group data python scripts/build_strategy.py              # full race laps and pit stops
```
