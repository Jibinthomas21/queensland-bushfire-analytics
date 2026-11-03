# syntax=docker/dockerfile:1
# HDFS image used by the NameNode and the three DataNodes

# Hadoop version (can be changed with --build-arg HADOOP_VERSION=...)
ARG HADOOP_VERSION=3.3.6

# Stage 1: download, verify and unpack Hadoop
FROM eclipse-temurin:11-jre-jammy AS builder
ARG HADOOP_VERSION
#   --no-install-recommends : install only curl
RUN apt-get update && apt-get install -y --no-install-recommends curl

# Download Hadoop (Apache CDN, archive.apache.org as fallback), check its SHA-512 checksum,
# unpack it to /opt/hadoop and remove the documentation
#   curl -fsSL   : fail on HTTP errors, silent, show errors, follow redirects
#   sha512sum -c : stop the build if the checksum does not match
WORKDIR /tmp
RUN FILE=hadoop/common/hadoop-${HADOOP_VERSION}/hadoop-${HADOOP_VERSION}.tar.gz && \
    { curl -fsSL -o hadoop.tgz        https://dlcdn.apache.org/${FILE} && \
      curl -fsSL -o hadoop.tgz.sha512 https://dlcdn.apache.org/${FILE}.sha512 ; } || \
    { curl -fsSL -o hadoop.tgz        https://archive.apache.org/dist/${FILE} && \
      curl -fsSL -o hadoop.tgz.sha512 https://archive.apache.org/dist/${FILE}.sha512 ; } && \
    echo "$(grep -oE '[0-9a-fA-F]{128}' hadoop.tgz.sha512 | tr A-F a-f)  hadoop.tgz" | sha512sum -c - && \
    tar -xzf hadoop.tgz -C /opt && \
    mv /opt/hadoop-${HADOOP_VERSION} /opt/hadoop && \
    rm -rf /opt/hadoop/share/doc

# Stage 2: runtime image (Java 11)
FROM eclipse-temurin:11-jre-jammy

# Image metadata
LABEL author="Jibin Thomas Daniel" \
      description="HDFS NameNode/DataNode image for the Queensland bushfire project"

# Copy only the unpacked Hadoop from stage 1
COPY --from=builder /opt/hadoop /opt/hadoop

#   HADOOP_HOME     : Hadoop install folder
#   HADOOP_CONF_DIR : folder with core-site.xml and hdfs-site.xml
#   PATH            : run "hdfs" commands without the full path
ENV HADOOP_HOME=/opt/hadoop \
    HADOOP_CONF_DIR=/opt/hadoop/etc/hadoop \
    PATH=$PATH:/opt/hadoop/bin:/opt/hadoop/sbin

# HDFS configuration
COPY core-site.xml hdfs-site.xml ${HADOOP_CONF_DIR}/

# NameNode metadata and DataNode block folders (named volumes are mounted here)
RUN mkdir -p /hadoop/dfs/name /hadoop/dfs/data

# 9000 NameNode RPC | 9870 NameNode UI | 9866 DataNode data transfer | 9864 DataNode UI
EXPOSE 9000 9870 9866 9864

# Healthy when the NameNode (9870) or DataNode (9864) web UI accepts connections
#   --start-period : start-up grace time   --interval : time between checks
#   --timeout      : limit per check       --retries  : failures before "unhealthy"
HEALTHCHECK --start-period=20s --interval=30s --timeout=5s --retries=3 \
    CMD ["bash", "-c", "for p in 9870 9864; do (echo > /dev/tcp/localhost/$p) 2>/dev/null && exit 0; done; exit 1"]

# Default command: DataNode (docker-compose.yml sets the NameNode command)
CMD ["hdfs", "datanode"]
