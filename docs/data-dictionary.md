# Data dictionary

The project combines two independent NASA sources that have no common key. They are linked by **space** (each fire is snapped to the 0.5° grid cell its weather was downloaded for) and **time** (the date).

## NASA FIRMS: MODIS Collection 6.1 active fires

**1,675,961 rows × 15 columns, all of Australia, 2019–2025.** One row is one satellite pixel, about 1 km across, flagged as burning when the Terra or Aqua satellite passed over. A large fire produces many rows.

| Column | Meaning | Used for |
|---|---|---|
| `latitude`, `longitude` | Centre of the burning pixel (degrees) | Snapping to a grid cell |
| `acq_date` | Date of the satellite pass (UTC) | Join key |
| `acq_time` | Time of the pass (HHMM, UTC) | De-duplication |
| `satellite` | Terra or Aqua | De-duplication |
| `daynight` | D = day pass, N = night pass | Data checks |
| `confidence` | 0–100 likelihood of a real fire: below 30 low, 30–79 nominal, 80+ high | Cleaning: keep 30 and above |
| `frp` | Fire radiative power in megawatts: the energy a fire radiates | Intensity label and cluster profiles |
| `type` | 0 vegetation fire, 1 volcano, 2 other static land source, 3 offshore | Cleaning: keep 0 |
| `brightness`, `bright_t31` | Brightness temperatures in Kelvin | Not used; `frp` measures intensity |
| `scan`, `track` | Actual pixel size in km | Not used |
| `instrument`, `version` | Sensor and data version | Not used |

## NASA POWER: daily weather

**1,621,188 rows × 13 columns, 612 files, 2018-10-01 to 2025-12-31.** One row is one grid cell on one day, downloaded with [`scripts/download_power.py`](../scripts/download_power.py). The data starts three months before 2019 so that the 90-day rainfall window is full on 1 January 2019.

| Column | Meaning | Unit | Why it matters for fire |
|---|---|---|---|
| `cell_id` | Grid cell, e.g. `s27.25_e152.75` = 27.25°S, 152.75°E | | Join key |
| `cell_lat`, `cell_lon` | Cell centre | degrees | Location features |
| `date` | Day | | Join key and season features |
| `T2M` | Mean air temperature at 2 m | °C | Heat dries fuel |
| `T2M_MAX`, `T2M_MIN` | Daily maximum and minimum temperature | °C | Hot afternoons create fire weather |
| `RH2M` | Relative humidity at 2 m | % | Low humidity means drier fuel |
| `WS10M`, `WS10M_MAX` | Mean and maximum wind speed at 10 m | m/s | Wind spreads fire |
| `PRECTOTCORR` | Bias-corrected precipitation | mm/day | Rain wets fuel |
| `GWETTOP` | Surface soil wetness | 0–1 | Dry soil goes with dry vegetation |
| `ALLSKY_SFC_SW_DWN` | Solar radiation reaching the ground | MJ/m²/day | High on clear, dry days |

`grid_cells.csv` lists `cell_id`, `cell_lat` and `cell_lon` for the 612 cells whose centres fall inside a Queensland outline.

## Processed tables

### `fire_points`

**367,173 rows.** One row is one cleaned Queensland vegetation-fire detection. It is used for clustering and maps.

Columns: `lat`, `lon`, `date`, `acq_time`, `satellite`, `daynight`, `confidence`, `frp`, `type`, `cell_lat`, `cell_lon`, `cell_id`, `year`, `month`, `day_of_year`.

### `cell_days`

**1,564,884 rows × 29 columns (612 cells × 2,557 days).** One row is one grid cell on one day, and this is the table the classification, regression and rule-mining models use.

| Group | Columns | How it's made |
|---|---|---|
| Keys | `cell_id`, `date`, `cell_lat`, `cell_lon` | From POWER |
| Weather | The 9 POWER weather variables | Clipped to physical limits |
| Fire aggregates | `fire_count`, `frp_sum`, `frp_max` | Detections, total FRP and largest FRP that day. `frp_sum` and `frp_max` are null on days with no fire |
| Label | `fire` | 1 if `fire_count` > 0, otherwise 0 |
| Rainfall | `precip_7d`, `precip_30d`, `precip_90d` | Rain over today and the previous 6, 29 or 89 days |
| Dryness | `days_since_rain` | Days since the last day with at least 1 mm of rain |
| Recent weather | `tmax_7d_mean`, `rh_7d_mean` | 7-day mean of maximum temperature and humidity |
| Fire history | `fire_days_prev7` | Fire days in this cell over the previous 7 days, **excluding today** |
| Time | `year`, `month`, `day_of_year` | From `date`; `year` is the partition column |
| Season | `doy_sin`, `doy_cos` | Day of year on a circle, so 31 December sits next to 1 January |

## Model features

The classification and regression models use these 20 features:

- **Weather (9):** `T2M`, `T2M_MAX`, `T2M_MIN`, `RH2M`, `WS10M`, `WS10M_MAX`, `PRECTOTCORR`, `GWETTOP`, `ALLSKY_SFC_SW_DWN`
- **Rolling weather (6):** `precip_7d`, `precip_30d`, `precip_90d`, `tmax_7d_mean`, `rh_7d_mean`, `days_since_rain`
- **Fire history (1):** `fire_days_prev7`
- **Season (2):** `doy_sin`, `doy_cos`
- **Location (2):** `cell_lat`, `cell_lon`

`fire_count`, `frp_sum` and `frp_max` are deliberately **not** features. They are measured on the same day as the label, so using them would be leakage.
