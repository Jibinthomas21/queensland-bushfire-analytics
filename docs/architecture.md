# Architecture

The system is one Docker Compose stack: **8 containers built from 2 custom images**, on one Docker network (`spark-net`). Containers reach each other by service name, such as `hdfs://namenode:9000` and `spark://spark-master:7077`.

## Containers

| Container | Image | Role | Host ports |
|---|---|---|---|
| `namenode` | `bushfire/hadoop:3.3.6` | HDFS master: folder tree, file-to-block map, block locations | 9870 (UI) |
| `datanode1`, `datanode2`, `datanode3` | `bushfire/hadoop:3.3.6` | Store the data blocks | none |
| `bushfire-spark-master` | `bushfire/spark:3.5.9` | Registers workers and allocates executors | 8080 (UI), 7077 (RPC) |
| `bushfire-worker-1`, `bushfire-worker-2` | `bushfire/spark:3.5.9` | Run executors, offering 2 cores and 4 GB each | 8081, 8082 (UI) |
| `bushfire-jupyter` | `bushfire/spark:3.5.9` | JupyterLab, and the Spark driver when a notebook runs | 8888 (Jupyter), 4040 (app UI) |

The NameNode's RPC port 9000 is only used inside the Docker network.

## How a job runs

1. A notebook in `bushfire-jupyter` (the driver) connects to the master at `spark://spark-master:7077`.
2. The master starts executors on the two workers.
3. Spark splits each query into tasks, using 16 shuffle partitions for operations like `groupBy`, joins and window functions.
4. To read a file, the executors ask the NameNode where its blocks are, then read those blocks directly from the DataNodes.
5. Results are aggregated in Spark. Only small results come back to the driver as pandas DataFrames for plotting.

## Docker images

Both images are written from scratch and use multi-stage builds, so build tools and downloads stay out of the final image.

### HDFS image: `docker/hadoop/Dockerfile`

- **Stage 1** starts from `eclipse-temurin:11-jre-jammy`, installs `curl` and downloads Hadoop 3.3.6, with the Apache CDN first and `archive.apache.org` as a fallback.
- **The download is verified:** `sha512sum -c` compares the archive with Apache's published SHA-512 checksum, and the build stops if they differ.
- **Stage 2** copies only the unpacked Hadoop onto a clean Java 11 image, then adds the configuration, storage folders and a health check.
- **One image has two roles:** the default command is `hdfs datanode`, and Compose overrides it for the NameNode.

### Spark image: `docker/spark/Dockerfile`

- **Stage 1** starts from `apache/spark:3.5.9-python3` and installs the pinned libraries into `/opt/pylibs`.
- **Stage 2** copies those libraries onto a clean Spark image and adds `spark-defaults.conf` and a health check.
- **One image has three roles:** master, worker and JupyterLab. Because they share an image, the driver and executors always run the same Python and Spark versions, which avoids PySpark version-mismatch errors.

## Configuration

| File | Setting | Purpose |
|---|---|---|
| `core-site.xml` | `fs.defaultFS = hdfs://namenode:9000` | Where clients find HDFS |
| `hdfs-site.xml` | `dfs.replication = 3` | Store each block on all 3 DataNodes |
| `hdfs-site.xml` | `dfs.permissions.enabled = false` | Keep access simple for one user; requires the firewall restriction |
| `spark-defaults.conf` | `spark.master = spark://spark-master:7077` | Default cluster for every session |
| `spark-defaults.conf` | driver 2 GB, executor 3 GB | Fits a 16 GB VM alongside the HDFS processes |
| `spark-defaults.conf` | `spark.sql.shuffle.partitions = 16` | The default of 200 creates too many small tasks for this data on 4 cores |
| `requirements.txt` | pinned versions | Every rebuild gets the same libraries |

## Docker Compose features

- **YAML anchors** (`x-hadoop`, `x-spark`) define shared build settings once.
- **Health checks with `depends_on: service_healthy`** enforce start order: the NameNode and master start first, then the DataNodes and workers, then Jupyter.
- **Safe formatting:** the NameNode formats HDFS only if `/hadoop/dfs/name/current` doesn't exist, so a restart never erases data.
- **Named volumes** keep HDFS data across `docker compose down`. Only `docker compose down -v` deletes it.
- **Bind mounts** map `./nbs`, `./data`, `./scripts` and `./events` from the host into the containers.

## Data storage layout

HDFS holds a two-layer data lake rather than a relational database. Spark reads the files as DataFrames with explicit schemas.

```
/bushfire
├── raw/                          Original data, unchanged (CSV)
│   ├── firms/                    1 file, 1,675,961 rows, 135.8 MB
│   └── power/                    613 files, 1,621,188 weather rows, 145.2 MB
└── processed/                    Cleaned and joined (Parquet)
    ├── cell_days/year=YYYY/      1,564,884 rows x 29 columns, 58.2 MB
    └── fire_points/year=YYYY/    367,173 rows, 9.0 MB
```

With 3 replicas, the raw layer uses about 843 MB of disk.

```mermaid
erDiagram
    GRID_CELLS ||--o{ POWER : "cell_id"
    GRID_CELLS ||--o{ FIRE_POINTS : "cell_id"
    POWER ||--|| CELL_DAYS : "cell_id + date"
    FIRE_POINTS }o--o| CELL_DAYS : "aggregated per cell_id + date"
```

## Design decisions

| Decision | Why | Trade-off |
|---|---|---|
| Custom images instead of prebuilt ones | Full control of versions and a matching driver and executor environment | More to build and maintain |
| Spark standalone, no YARN | Spark is the only workload, so a separate resource manager adds nothing | Less suited to shared multi-tenant clusters |
| Containers on one VM | Simple and cheap, and shows the full distributed topology | One disk and one machine remain a single point of failure |
| Raw layer kept unchanged | Processed tables can always be rebuilt | Uses extra storage |
| Parquet partitioned by year | Columnar, compressed and has a stored schema; the time split becomes a cheap partition filter | Files aren't human-readable |
| A wide `cell_days` table | No joins needed at training time | Repeats location values in every row |
| 3 replicas on 3 DataNodes | Survives the loss of a DataNode container | Uses 3× the storage |

## Problems solved along the way

- **Spark ran out of memory** on a laptop with 7.4 GB for Docker, so full runs moved to a 16 GB VM.
- **JupyterLab couldn't find its assets** after `pip install --target`. Setting `JUPYTER_PATH` and `JUPYTERLAB_DIR` fixed it.
- **The Hadoop archive mirror was very slow,** at about 55 KB/s. The Dockerfile now uses the Apache CDN first and keeps the archive as a fallback.
- **FPGrowth found no rules ending in fire** using weather items alone, because the north and south burn in different seasons. Adding zone, season and recent-fire items produced 70 rules.
