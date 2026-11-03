# syntax=docker/dockerfile:1
# Spark image used by the Spark master, both workers and JupyterLab

# Spark version (can be changed with --build-arg SPARK_VERSION=...)
ARG SPARK_VERSION=3.5.9

# Stage 1: install the Python libraries into /opt/pylibs
FROM apache/spark:${SPARK_VERSION}-python3 AS builder
# root is needed to install packages
USER root
COPY requirements.txt /tmp/requirements.txt
#   --no-cache-dir : do not keep downloaded packages   --target : install into one folder
RUN pip install --no-cache-dir --target=/opt/pylibs -r /tmp/requirements.txt

# Stage 2: runtime image (official Apache Spark image with Java 11 and Python 3)
FROM apache/spark:${SPARK_VERSION}-python3

# Image metadata
LABEL author="Jibin Thomas Daniel" \
      description="Spark master/worker/Jupyter image for the Queensland bushfire project"

# Run as root so the mounted notebook and event-log folders are writable
USER root

# Copy only the installed libraries from stage 1
COPY --from=builder /opt/pylibs /opt/pylibs

# Cluster defaults: master URL, HDFS address, memory, event log
COPY spark-defaults.conf /opt/spark/conf/spark-defaults.conf

#   PYTHONPATH            : installed libraries + PySpark and py4j
#   PATH                  : jupyter and spark-class without full paths
#   PYSPARK_PYTHON        : Python used by the executors
#   PYSPARK_DRIVER_PYTHON : Python used by the driver (Jupyter)
#   JUPYTER_PATH / JUPYTERLAB_DIR : location of the JupyterLab files
ENV PYTHONPATH=/opt/pylibs:/opt/spark/python:/opt/spark/python/lib/py4j-0.10.9.7-src.zip \
    PATH=/opt/pylibs/bin:$PATH:/opt/spark/bin:/opt/spark/sbin \
    PYSPARK_PYTHON=python3 \
    PYSPARK_DRIVER_PYTHON=python3 \
    JUPYTER_PATH=/opt/pylibs/share/jupyter \
    JUPYTERLAB_DIR=/opt/pylibs/share/jupyter/lab

# Notebook folder and Spark event-log folder
RUN mkdir -p /opt/work/nbs /tmp/spark-events
WORKDIR /opt/work

# 7077 master RPC | 8080 master UI | 8081 worker UI | 8888 Jupyter | 4040 Spark application UI
EXPOSE 7077 8080 8081 8888 4040

# Healthy when the container's web UI port (8080, 8081 or 8888) accepts connections
#   --start-period : start-up grace time   --interval : time between checks
#   --timeout      : limit per check       --retries  : failures before "unhealthy"
HEALTHCHECK --start-period=20s --interval=30s --timeout=5s --retries=3 \
    CMD ["bash", "-c", "for p in 8080 8081 8888; do (echo > /dev/tcp/localhost/$p) 2>/dev/null && exit 0; done; exit 1"]

# Default command: Spark master (docker-compose.yml sets the command for workers and Jupyter)
CMD ["spark-class", "org.apache.spark.deploy.master.Master"]
