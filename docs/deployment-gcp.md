# Google Cloud deployment

The same Docker Compose stack runs unchanged on one Compute Engine VM. I deployed the project this way, and the results in this repo come from that run. Follow these steps to reproduce it.

The one difference is step 4: I uploaded the project as a zip through the SSH window, while this guide clones the repository.

> **Security:** JupyterLab has no password and HDFS permissions are off. Anyone who can reach port 8888 can run commands on the VM, so **never set the firewall source to `0.0.0.0/0`**. Allow only your own IP.

## 1. Create the VM

In **Compute Engine → Create instance**:

| Setting | Value |
|---|---|
| Machine type | `e2-standard-4` (4 vCPU, 16 GB) |
| Region | `australia-southeast1` (Sydney) |
| Operating system | Ubuntu 22.04 |
| Disk | 50 GB balanced |
| Network tag | `bushfire` |

## 2. Create the firewall rule

In **VPC network → Firewall → Create firewall rule**:

| Setting | Value |
|---|---|
| Target tag | `bushfire` |
| Source IPv4 range | `<your IP>/32` |
| Protocol and ports | TCP `8080,8888,9870,4040` |

Your IP changes between networks, so update the rule when you move. https://ifconfig.me shows your current public IP.

## 3. Install Docker

SSH into the VM, then run:

```bash
# Install Docker Engine and Docker Compose
curl -fsSL https://get.docker.com | sudo sh
# Allow the current user to run docker without sudo
sudo usermod -aG docker $USER && newgrp docker
```

## 4. Get the project and data

```bash
# Clone the repository and enter it (replace <your-username>)
git clone https://github.com/<your-username>/queensland-bushfire-analytics.git
cd queensland-bushfire-analytics
```

Upload your FIRMS archive using the **Upload file** option in the SSH window, then unpack it:

```bash
# Install unzip (-y: no prompt)
sudo apt-get install -y unzip
# Unpack the archive into a folder named after it (-d: destination folder)
unzip ~/DL_FIRE_M-C61_<id>.zip -d data/raw/DL_FIRE_M-C61_<id>
```

## 5. Start the cluster

```bash
# Build both images and start all 8 containers in the background
docker compose up -d --build
# Wait until every container shows "healthy"
docker compose ps
```

## 6. Open the interfaces

Use the VM's external IP, which changes each time the VM is stopped and started unless you reserve a static one.

| Service | URL |
|---|---|
| JupyterLab | `http://<VM IP>:8888` |
| Spark master | `http://<VM IP>:8080` |
| HDFS NameNode | `http://<VM IP>:9870` |
| Running Spark application | `http://<VM IP>:4040` |

Port 4040 only responds while a notebook has an active Spark session.

## 7. Run and check

Run `01_data_ingestion.ipynb`, then `02_bushfire_analysis.ipynb`, in JupyterLab. Then check HDFS:

```bash
# Show 3 live DataNodes and the cluster's capacity
docker exec namenode hdfs dfsadmin -report
# Show the size of each stored folder (-h: human-readable)
docker exec namenode hdfs dfs -du -h /bushfire
```

## 8. Stop

```bash
# Stop the containers; HDFS data is kept
docker compose down
```

Then stop the VM in the Cloud Console so that it stops charging for compute.

To delete all HDFS data as well, use `docker compose down -v`. This can't be undone, and you'd need to run both notebooks again.

## Cost

Estimates from the Google Cloud Pricing Calculator for the Sydney region:

| Usage | VM | Disk | Total |
|---|---|---|---|
| 730 hours (always on) | US$138.82 | US$6.75 | **US$145.57 per month** |
| 60 hours | | | **US$18.16** |

Stopping the VM when it's idle makes the biggest difference. The disk is still charged while the VM is stopped.
