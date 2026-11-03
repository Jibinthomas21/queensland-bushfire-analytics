# Queensland Bushfire Analytics

**An end-to-end big data pipeline that joins 1.68M NASA satellite fire detections with daily weather to explain and predict bushfires across Queensland, Australia.** It runs on a self-built HDFS and Apache Spark cluster in Docker, deployed on Google Cloud.

The question: **can daily weather and recent fire history explain where, when and how intensely Queensland burns, and can they predict fires in a year the models have never seen?**

![Precision-recall curves, confusion matrix and feature importance on the 2025 test year](docs/images/classification.png)

## Results at a glance

All models were trained on 2019–2024 and evaluated only on the unseen year 2025.

| Task | Question | Model (baseline) | Result on 2025 |
|---|---|---|---|
| Classification | Will this grid cell burn today? | Gradient-boosted trees (logistic regression) | PR-AUC **0.451**, 8.5× a random model (0.053); ROC-AUC 0.913 |
| Regression | How intense is a fire day? | Random forest (linear regression, mean) | R² **0.19**; RMSE 1.35 vs 1.51 for the mean baseline |
| Clustering | Where and when do fires concentrate? | KMeans | **4 hotspot regimes**; silhouette 0.60 on train, 0.61 on 2025 |
| Association rules | Which conditions go with fire? | FPGrowth | **70 rules**; top lift 8.7 on train, 5.8–6.8 on 2025 |

**Main findings**

- **Recent fire in the same cell is the strongest predictor**, followed by location and solar radiation. Single-day weather adds less.
- **Fire activity is strongly seasonal:** about 8% of cell-days burn in November compared with 1.3% in March.
- **The north and south burn at different times,** so weather on its own, pooled across the state, produced no useful rules. Location and season are essential context.
- **Fire intensity stays hard to predict from weather.** It likely depends on fuel and terrain, which are not in this data.

## What this project demonstrates

- **Container engineering:** two multi-stage Dockerfiles written from scratch, with checksum-verified downloads, health checks and pinned dependencies
- **Distributed systems:** an 8-container HDFS and Spark standalone cluster, orchestrated with Docker Compose
- **Cloud deployment:** one Compute Engine VM with a restricted firewall and a costed setup
- **Data engineering:** a two-layer data lake (raw CSV, processed Parquet partitioned by year), measured cleaning and a spatial join between sources with no common key
- **Machine learning at scale:** four Spark MLlib tasks using leakage-safe features, a time-based split and metrics suited to imbalanced data

## Architecture

```mermaid
flowchart LR
    subgraph sources[NASA data]
        F[FIRMS MODIS<br/>fire detections]
        P[POWER API<br/>daily weather]
    end
    subgraph vm[Google Cloud VM: e2-standard-4, Docker network]
        J[JupyterLab<br/>Spark driver]
        subgraph spark[Spark standalone]
            M[Master]
            W1[Worker 1<br/>2 cores, 4 GB]
            W2[Worker 2<br/>2 cores, 4 GB]
        end
        subgraph hdfs[HDFS, replication 3]
            NN[NameNode<br/>metadata]
            D1[DataNode 1]
            D2[DataNode 2]
            D3[DataNode 3]
        end
    end
    F --> J
    P --> J
    J -->|submits jobs| M
    M --> W1
    M --> W2
    J -->|read and write| hdfs
    W1 -->|read and write| hdfs
    W2 -->|read and write| hdfs
    NN --- D1
    NN --- D2
    NN --- D3
```

| Layer | Technology |
|---|---|
| Storage | HDFS 3.3.6: 1 NameNode, 3 DataNodes |
| Processing | Apache Spark 3.5.9 standalone: 1 master, 2 workers; Spark SQL and MLlib |
| Notebooks | JupyterLab, PySpark, pandas, matplotlib |
| Containers | Docker multi-stage builds, Docker Compose |
| Cloud | Google Cloud Compute Engine (Sydney region) |

## How the pipeline works

1. **Ingest:** download weather for 612 grid cells from the NASA POWER API and copy both raw datasets into HDFS.
2. **Check:** inspect schemas, nulls and value ranges, and confirm every fire cell-day has matching weather.
3. **Clean:** keep reliable vegetation fires inside Queensland, reducing 1,675,961 detections to 367,173.
4. **Join:** snap each fire to its 0.5° grid cell, then join to weather on `(cell_id, date)`. This produces **1,564,884 cell-days**, of which 4.28% have fire.
5. **Engineer features:** use window functions for rolling rainfall, heat, humidity, days since rain and fires in the previous 7 days, which excludes today to prevent label leakage.
6. **Store:** write the tables to HDFS as Parquet, partitioned by year.
7. **Model and evaluate:** run four MLlib tasks, fitting everything on 2019–2024 and scoring on 2025.

![Rows remaining after each FIRMS cleaning step](docs/images/cleaning.png)

## Results in pictures

**Fire season and yearly activity.** 2022, a wet La Niña year, had the fewest fire cell-days.

![Fire cell-days per year and share of cell-days burning per month](docs/images/fire_season.png)

**Where Queensland burns.** The far north burns most often.

![Map of fire-day rate per grid cell and a sample of fire detections](docs/images/fire_map.png)

**Four fire regimes found by KMeans.** Clusters use location and season, which is why they overlap on this map.

![Silhouette score by k and a map of the four fire clusters](docs/images/clustering.png)

| Cluster | Region | Median month | Share of detections |
|---|---|---|---|
| 0 | Gulf and northern Queensland | November | 46% |
| 2 | South-east and southern Queensland | October | 26% |
| 3 | Cape York | July | 18% |
| 1 | Inland southern Queensland | March | 10% |

**Rules hold in the new year.** Lift falls from about 8 to about 6 on 2025, partly because 2025 had a higher base fire rate.

![Confidence and lift of the top 10 rules on train and on 2025](docs/images/association_rules.png)

**Intensity is the hard part.** Predictions stay near the average and miss the largest fires.

![Random forest predicted versus actual fire intensity and feature importance](docs/images/regression.png)

The full code, outputs and plots are in the executed notebooks: [data ingestion](nbs/01_data_ingestion.ipynb) and [analysis](nbs/02_bushfire_analysis.ipynb).

## How I deployed it on Google Cloud

I developed and tested the stack locally first, then moved to Google Cloud because full runs needed more memory than my laptop could give Docker. The same `docker-compose.yml` runs in both places, with no changes.

| Resource | What I used |
|---|---|
| Compute | Compute Engine VM, `e2-standard-4` (4 vCPU, 16 GB) |
| Region | `australia-southeast1` (Sydney) |
| Operating system and disk | Ubuntu 22.04, 50 GB balanced disk |
| Network access | VPC firewall rule on network tag `bushfire`: TCP 8080, 8888, 9870 and 4040, from my own IP only (`/32`) |
| Estimated cost | About US$18 for 60 hours; about US$146 per month if left running |

**The steps I followed:**

1. **Created the VM** in the Cloud Console and gave it the `bushfire` network tag.
2. **Created the firewall rule,** limited to my IP because JupyterLab has no password and HDFS permissions are off.
3. **Installed Docker** over SSH, using Docker's official install script.
4. **Uploaded the project and data** through the SSH window, then unzipped them on the VM.
5. **Built and started the cluster** with `docker compose up -d --build`, and confirmed all 8 containers were healthy.
6. **Ran both notebooks** in JupyterLab through the VM's external IP. The results in this repo come from that run.
7. **Verified the cluster:** 3 live DataNodes and the stored data in HDFS, and both workers in the Spark UI.
8. **Stopped the containers and the VM** when idle to limit cost. HDFS data stays in Docker volumes on the VM's disk.

The exact settings and commands are in the [Google Cloud deployment guide](docs/deployment-gcp.md).

## Run it yourself

**You need:** Docker with Docker Compose and about 16 GB of memory for Docker. A 7.4 GB allocation ran out of memory during testing.

**1. Get the fire data.** The raw data isn't in this repo because it is about 300 MB. Request an archive from [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/download/) with these settings: Australia, MODIS Collection 6.1, 2019-01-01 to 2025-12-31, CSV. Then unzip it into `data/raw/`, so the file is at `data/raw/DL_FIRE_M-C61_<id>/fire_archive_*.csv`.

**2. Start the cluster:**

```bash
# Build both images and start all 8 containers in the background
docker compose up -d --build
# Wait until every container shows "healthy"
docker compose ps
```

**3. Run the notebooks** in JupyterLab at http://localhost:8888, in order:

- `01_data_ingestion.ipynb` downloads the weather (45–75 minutes, resumable) and loads HDFS.
- `02_bushfire_analysis.ipynb` runs the full analysis (about 10–15 minutes).

**4. Explore** the HDFS UI at http://localhost:9870 and the Spark UI at http://localhost:8080.

> **Security:** JupyterLab has no password and HDFS permissions are off, to keep this research setup simple. Don't expose these ports to the internet. On a cloud VM, allow only your own IP, as described in the [deployment guide](docs/deployment-gcp.md).

## Limitations and next steps

- **Recent fire dominates the classifier.** The model largely captures fires that continue or spread, so it isn't an ignition predictor. Comparing it against a recent-fire-only baseline is an obvious next test.
- **Model settings were fixed.** Hyperparameters weren't tuned by cross-validation, and only one year (2025) was held out.
- **The grid is coarse.** A 0.5° cell is about 55 km across, and fuel, vegetation and terrain are missing.
- **Detections are not all fires.** MODIS can miss small or cloud-covered fires.
- **Rules show association, not causation.**
- **One VM isn't true fault tolerance.** HDFS replication protects against a container failure, but all replicas share one disk. The same design could be spread over several VMs.

**Possible extensions:** add fuel and vegetation layers, use VIIRS 375 m detections for finer resolution, and score risk live with Spark Structured Streaming on near-real-time FIRMS feeds.

## Repository layout

```
├── docker-compose.yml        The 8-container stack
├── docker/
│   ├── hadoop/               HDFS image: Dockerfile, core-site.xml, hdfs-site.xml
│   └── spark/                Spark and Jupyter image: Dockerfile, requirements, defaults
├── nbs/
│   ├── 01_data_ingestion.ipynb      Download, load into HDFS, data checks
│   └── 02_bushfire_analysis.ipynb   Cleaning, features, four MLlib tasks, results
├── scripts/download_power.py NASA POWER downloader
├── docs/                     Detailed documentation and plots
├── data/raw/                 Raw data goes here (not committed)
└── events/                   Spark event logs (not committed)
```

## Detailed documentation

- [Architecture](docs/architecture.md): containers, Docker image design, HDFS layout and design decisions
- [Data dictionary](docs/data-dictionary.md): every column in the sources and in the tables built from them
- [Methodology](docs/methodology.md): how each pipeline step and model works, and how results were evaluated
- [Google Cloud deployment](docs/deployment-gcp.md): VM setup, firewall and cost

## About this project

I built this as my individual project for INFS3208 (Cloud Computing) at The University of Queensland, in 2026.

I chose the topic, requirements and data, ran and tested the system locally and on Google Cloud, and reviewed the results. Claude (Anthropic), through Claude Code, generated most of the implementation code and helped with troubleshooting and documentation.

## Acknowledgements

- **NASA FIRMS:** MODIS Collection 6.1 active fire data, NASA Earth Science Data and Information System (ESDIS).
- **NASA POWER:** data obtained from the NASA Langley Research Center POWER Project.
