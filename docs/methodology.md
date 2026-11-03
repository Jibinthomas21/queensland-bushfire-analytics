# Methodology

This page explains each pipeline step and model. All figures come from the full run on Google Cloud, which is saved in the [executed notebooks](../nbs/).

## 1. Ingestion and data checks

[Notebook 01](../nbs/01_data_ingestion.ipynb) builds a 0.5° grid over Queensland (612 cells) and downloads each cell's daily weather from the NASA POWER API, using 4 parallel requests. Finished cells are skipped, so an interrupted download can resume. All 612 cells succeeded.

Both raw datasets are copied into HDFS through the Hadoop `FileSystem` API, reached from PySpark with `spark._jvm`. The notebook then checks schemas, nulls, value ranges, category counts and completeness. A `left_anti` join confirms that every fire cell-day has a matching weather row, with 0 unmatched.

## 2. Cleaning

Each FIRMS rule records its row count, so its effect is visible:

| Step | Rows remaining |
|---|---|
| Raw detections, all of Australia | 1,675,961 |
| Location and date present | 1,675,961 |
| `type == 0` (vegetation fires) | 1,662,422 |
| `confidence >= 30` (low confidence is often a false alarm) | 1,571,940 |
| `frp >= 0` | 1,571,940 |
| De-duplicated (same place, time and satellite) | 1,571,940 |
| Within 2019–2025 | 1,571,940 |
| Inside the Queensland grid | **367,173** |

POWER had no duplicates, no out-of-range values and no missing values. The rules stay in the pipeline so that it remains safe on new data.

## 3. Joining two sources with no common key

FIRMS has exact coordinates, while POWER has grid cells. Each fire is snapped to its cell centre:

```python
F.round(F.floor(col / 0.5) * 0.5 + 0.25, 2)   # -27.31 becomes -27.25
```

Fires are then counted per cell per day, and **left-joined onto the weather** on `(cell_id, date)`. Starting from the weather keeps all 1,564,884 cell-days, and days without a detection become the no-fire class. An inner join would keep only the days that burned.

The 0.5° grid matches POWER's native resolution, since a finer grid would only repeat the same weather values.

## 4. Feature engineering

Window functions, partitioned by cell and ordered by date, compute the rolling features. Each cell has exactly one row per day, so a window of rows is also a window of days.

```python
w = Window.partitionBy("cell_id").orderBy("date")
F.sum("PRECTOTCORR").over(w.rowsBetween(-29, 0))   # rain over the last 30 days
F.sum("fire").over(w.rowsBetween(-7, -1))          # fire days in the 7 days BEFORE today
```

**Preventing leakage:** `rowsBetween(-7, -1)` stops before today, so the feature can't see the label it helps to predict.

## 5. Train and test split

| Set | Years | Rows | Fire rows | Fire rate |
|---|---|---|---|---|
| Train | 2019–2024 | 1,341,504 | 55,130 | 4.11% |
| Test | 2025 | 223,380 | 11,903 | 5.33% |

The split is by time because the goal is to predict a future year. Neighbouring days are very similar, so a random split would let the model learn from days next to each test day.

Everything that gets fitted (imputer medians, scaler statistics, quantile bins, cluster centres and rules) is fitted on train only. Spark ML `Pipeline` objects enforce this: `fit(train)` learns every stage, and `transform(test)` reuses what was learned.

## 6. Classification: will this cell burn today?

**Data:** all cell-days. **Label:** `fire`. **Features:** the [20 model features](data-dictionary.md#model-features).

| | Logistic regression (baseline) | Gradient-boosted trees (main) |
|---|---|---|
| How it works | Weights the features, sums them and passes the result through a sigmoid to get a probability. The decision boundary is linear | Builds small trees in sequence, each one correcting the errors of those before it. Captures non-linear effects and combinations such as recent fire in the north in spring |
| Settings | `maxIter=50`, `regParam=0.01`, standardised features | `maxIter=40` trees, `maxDepth=5`, `stepSize=0.1` |
| PR-AUC on train / 2025 | 0.400 / 0.423 | 0.435 / **0.451** |
| ROC-AUC on 2025 | 0.894 | **0.913** |
| Precision / recall / F1 on 2025 | 0.411 / 0.502 / 0.452 | **0.426 / 0.523 / 0.469** |

**Handling imbalance:** fire rows get a weight of 23.3, the ratio of no-fire to fire rows in the training set.

**Why PR-AUC:** always predicting "no fire" would be about 95% accurate on 2025 and find nothing. PR-AUC focuses on the rare fire class, and a random model scores about the fire rate (0.053). The GBT is 8.5× better than that.

**Decision threshold:** 0.87, the maximum-F1 point on the training data, applied unchanged to 2025. It's high because class weights push predicted probabilities upward.

| GBT on 2025 | Predicted no fire | Predicted fire |
|---|---|---|
| **Actual no fire** | 203,097 | 8,380 |
| **Actual fire** | 5,681 | 6,222 |

The model catches 52% of fire cell-days, and 43% of its alarms are correct. Train and test PR-AUC are similar, so there's no sign of overfitting. `fire_days_prev7` is by far the most important feature, followed by location and solar radiation.

## 7. Regression: how intense is a fire day?

**Data:** fire days only (55,130 train, 11,903 test). **Label:** `log1p(frp_sum)`. The log compresses the very skewed values, so that a few huge fires don't dominate the squared error.

| Model on 2025 | RMSE | MAE | R² |
|---|---|---|---|
| Always predict the training mean | 1.505 | 1.230 | 0.000 |
| Linear regression (`regParam=0.01`, L2) | 1.372 | 1.111 | 0.170 |
| **Random forest** (100 trees, `maxDepth=10`, `minInstancesPerNode=20`) | **1.352** | **1.094** | **0.194** |

A random forest averages many trees, each trained on a random sample of rows and using random subsets of features at each split. Averaging reduces variance.

**Reading the result:** the model beats both baselines but explains only about 19% of the variation. An RMSE of 1.35 in log units is roughly a factor of 3.9 in FRP. Predictions stay close to the average, so the largest fires are under-predicted. Recent fire, solar radiation and maximum temperature are the most important features.

## 8. Clustering: where and when do fires concentrate?

**Data:** the cleaned fire detections. **Features:** `lat`, `lon`, `doy_sin` and `doy_cos`, standardised so that location and season carry equal weight.

KMeans assigns each point to its nearest centre, moves each centre to the mean of its points, and repeats until the centres settle.

**Choosing k:** models with k = 2 to 10 were scored on a 20% training sample using the silhouette score, which ranges from -1 to 1 and rises when clusters are compact and well separated. k = 4 scored best, at 0.601.

**Evaluation:** the final model was fitted on all training detections, then applied to 2025. The silhouette was 0.600 on train and 0.609 on 2025, so the same regimes hold in the new year.

| Cluster | Mean location | Median month (train / 2025) | Share (train / 2025) | Median FRP (MW) |
|---|---|---|---|---|
| 0: Gulf and northern Queensland | 17.19°S, 142.56°E | Nov / Oct | 45.8% / 46.6% | 28.8 |
| 2: South-east and southern Queensland | 25.12°S, 149.49°E | Oct / Oct | 26.0% / 30.5% | 24.9 |
| 3: Cape York | 15.03°S, 142.60°E | Jul / Jul | 18.2% / 13.3% | 20.3 |
| 1: Inland southern Queensland | 24.60°S, 147.96°E | Mar / Feb | 10.0% / 9.6% | 20.4 |

## 9. Association rules: which conditions go with fire?

Each cell-day becomes a basket of items:

- **Six weather variables** (`days_since_rain`, `precip_30d`, `RH2M`, `T2M_MAX`, `WS10M_MAX`, `GWETTOP`), binned into low, mid and high using training-set terciles
- **Season:** summer, autumn, winter or spring
- **Zone:** south, central or north, using latitude terciles
- **Recent fire:** yes or no, from `fire_days_prev7`
- **`fire`:** added on fire days

FPGrowth compresses the baskets into a prefix tree and mines frequent itemsets from it, without generating every candidate combination the way Apriori does. Rules are then built from those itemsets, and only rules that conclude `fire` are kept.

| Measure | Meaning | Value |
|---|---|---|
| Support | Share of cell-days containing the itemset | Minimum 0.005 |
| Confidence | Of the days a rule's conditions hold, the share that burned | Minimum 0.08; top rules about 0.36 |
| Lift | Confidence divided by the overall fire rate | Top 8.7 on train |

The run found 21,887 frequent itemsets and 70 rules ending in fire. The top 10 were re-scored on 2025 baskets:

| Rule → fire | Confidence (train / 2025) | Lift (train / 2025) |
|---|---|---|
| recent fire, spring, north | 0.356 / 0.351 | 8.67 / 6.58 |
| recent fire, low 30-day rain, high days since rain, north | 0.356 / 0.335 | 8.66 / 6.29 |
| recent fire, low 30-day rain, north | 0.356 / 0.363 | 8.66 / 6.81 |
| recent fire, high days since rain, north | 0.344 / 0.308 | 8.38 / 5.78 |
| recent fire, mid days since rain, north | 0.343 / 0.348 | 8.33 / 6.54 |
| recent fire, high max wind, north | 0.337 / 0.328 | 8.19 / 6.16 |
| recent fire, high max temperature, north | 0.336 / 0.333 | 8.18 / 6.24 |
| recent fire, spring, low 30-day rain | 0.329 / 0.315 | 8.01 / 5.92 |
| recent fire, spring, high max temperature | 0.325 / 0.329 | 7.91 / 6.17 |
| recent fire, mid soil wetness, north | 0.319 / 0.311 | 7.76 / 5.83 |

Confidence stays close to its training value on 2025. Lift falls partly because 2025 had a higher base fire rate, which is the denominator of lift.

## 10. Exploration: what the weather shows

Median weather differs only slightly between fire and no-fire cell-days across the state:

| Variable | No fire | Fire |
|---|---|---|
| Days since rain | 7 | 7 |
| 30-day rain (mm) | 17.19 | 17.17 |
| Relative humidity (%) | 52.02 | 57.51 |
| Maximum temperature (°C) | 31.26 | 32.28 |
| Maximum wind (m/s) | 6.27 | 6.18 |
| Soil wetness | 0.32 | 0.35 |

Fire days are even slightly more humid here, which is counter-intuitive. One likely reason is that the state-wide figures mix regions and seasons: the north and south burn at different times. That fits the other results, where location, season and recent fire carry most of the signal.

![Boxplots of weather on fire and no-fire cell-days](images/weather_boxplots.png)

## Limitations

- **No ignition prediction:** recent fire dominates, so the classifier mainly captures fires that persist or spread. It hasn't been compared with a recent-fire-only baseline.
- **Fixed settings:** hyperparameters weren't tuned by cross-validation.
- **One test year:** results could differ for a wetter year such as 2022.
- **Missing drivers:** fuel, vegetation and terrain aren't in the data.
- **Coarse grid:** a 0.5° cell is about 55 km across.
- **Satellite limits:** MODIS can miss small or cloud-covered fires, and one fire can appear on several rows.
- **Association, not causation:** the rules show what occurs together, not what causes fire.
