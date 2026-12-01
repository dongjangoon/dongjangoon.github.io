---
layout: single
title: "A Log Collection Architecture with Kafka: From Topic Design to Operational Tuning"
date: 2025-09-07 16:00:00 +0000
last_modified_at: 2026-02-18
categories: monitoring
tags: [kafka, logging, architecture, topic-management, kubernetes]
excerpt: "Based on hands-on experience, this post shares topic design strategies and operational tuning approaches for a high-volume log collection system built on Kafka in a Kubernetes environment."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

# A Log Collection Architecture with Kafka: From Topic Design to Operational Tuning

In a high-volume log processing system, Kafka is a core component that provides reliable data streaming and scalability. Especially when logs from several clusters are collected centrally in a Kubernetes environment, appropriate topic design and partitioning strategy decide the performance of the whole system. In this post I share the design principles of a Kafka-based log collection architecture I applied in production and what I learned from tuning it.

## Overview of the Kafka-based log collection architecture

### Overall architecture

```
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│   Cluster 1     │    │   Cluster 2     │    │   Cluster N     │
│                 │    │                 │    │                 │
│  ┌───────────┐  │    │  ┌───────────┐  │    │  ┌───────────┐  │
│  │FluentBit  │──┼────┼──│FluentBit  │──┼────┼──│FluentBit  │──┼─┐
│  └───────────┘  │    │  └───────────┘  │    │  └───────────┘  │ │
└─────────────────┘    └─────────────────┘    └─────────────────┘ │
                                                                  │
                            ┌─────────────────────────────────────┘
                            │
                            ▼
                  ┌─────────────────┐
                  │  Kafka Cluster  │
                  │                 │
                  │  ┌───────────┐  │
                  │  │kubernetes-│  │    ┌─────────────────┐
                  │  │logs       │  │    │                 │
                  │  └───────────┘  │────│   OpenSearch    │
                  │  ┌───────────┐  │    │   Cluster       │
                  │  │app-logs   │  │    │                 │
                  │  └───────────┘  │    └─────────────────┘
                  │  ┌───────────┐  │
                  │  │system-logs│  │
                  │  └───────────┘  │
                  └─────────────────┘
```

This architecture greatly improves the resilience and scalability of the system by **decoupling log sources from storage**.

## Installing Kafka and basic configuration

### Preparing Java and installing Kafka

The installation steps below are based on Kafka 4.0.

```bash
# Install Java 23 (Amazon Corretto recommended)
sudo dnf install -y java-23-amazon-corretto-devel

# Check the JAVA_HOME environment variable
java -version

# Download Kafka 4.0
wget https://downloads.apache.org/kafka/4.0.0/kafka_2.13-4.0.0.tgz

# Extract and change directory
tar -xzf kafka_2.13-4.0.0.tgz
cd kafka_2.13-4.0.0

# Generate a cluster ID (the new method per KIP-853)
CLUSTER_ID=$(bin/kafka-storage.sh random-uuid)
echo $CLUSTER_ID

# Format the log directory (required on first run)
bin/kafka-storage.sh format -t $CLUSTER_ID -c config/server.properties --standalone
```

### Starting the Kafka server

```bash
# Run in the foreground (dev/test environments)
bin/kafka-server-start.sh config/server.properties

# Run in the background (recommended for production)
bin/kafka-server-start.sh -daemon config/server.properties

# Check that it is running
ps aux | grep kafka
netstat -tlnp | grep 9092
```

## Topic design strategy for log collection

### Criteria for classifying topics

In production I worked out the **topic separation strategy** around the following criteria.

1. **Separation by log type**: application logs, system logs, error logs
2. **Separation by source**: per cluster or per namespace
3. **Separation by importance**: priority based on whether real-time alerting is needed

### A unified log topic (recommended setup)

This is the most commonly used configuration, a single unified log topic.

```bash
# Unified Kubernetes log topic - collects logs from all clusters into one topic
kafka-topics.sh --create \
  --bootstrap-server $PLAINTEXT:9092 \
  --topic kubernetes-logs \
  --partitions 6 \                      # partition count for parallelism (2x the node count recommended)
  --replication-factor 1 \              # 1 in a single-broker environment
  --config cleanup.policy=delete \      # policy that deletes old logs automatically
  --config retention.ms=604800000 \     # 7-day retention (7 * 24 * 60 * 60 * 1000 ms)
  --config compression.type=snappy      # compression saves disk usage (20-30% saved)
```

**How to choose the partition count**
- **3-6**: small environments (under 100GB of logs per day)
- **6-12**: medium environments (100GB-1TB of logs per day)
- **12 or more**: large environments (1TB or more of logs per day)

### Separate topics by purpose (consider when scaling)

This applies when log volume grows or some logs need special handling.

```bash
# Application log topic - logs related to business logic
kafka-topics.sh --create \
  --bootstrap-server $PLAINTEXT:9092 \
  --topic app-logs \
  --partitions 3 \
  --replication-factor 1 \
  --config retention.ms=1209600000      # 14-day retention (important business logs)

# System log topic - OS and infrastructure logs  
kafka-topics.sh --create \
  --bootstrap-server $PLAINTEXT:9092 \
  --topic system-logs \
  --partitions 3 \
  --replication-factor 1 \
  --config retention.ms=604800000       # 7-day retention

# Error log topic - error logs that need immediate alerting
kafka-topics.sh --create \
  --bootstrap-server $PLAINTEXT:9092 \
  --topic error-logs \
  --partitions 2 \                      # error logs are relatively low volume
  --replication-factor 1 \
  --config retention.ms=2592000000      # 30-day retention (for long-term analysis)
```

## Topic management and tuning

### Basic topic management commands

```bash
# List topics - check every topic that has been created
kafka-topics.sh --list --bootstrap-server $PLAINTEXT:9092

# Describe a topic - check partitions, replicas, and configuration
kafka-topics.sh --describe \
  --bootstrap-server $PLAINTEXT:9092 \
  --topic kubernetes-logs

# Example output:
# Topic: kubernetes-logs  PartitionCount: 6  ReplicationFactor: 1
# Topic: kubernetes-logs  Partition: 0  Leader: 0  Replicas: 0  Isr: 0
# Topic: kubernetes-logs  Partition: 1  Leader: 0  Replicas: 0  Isr: 0
# ...
```

### Tuning topic settings

These are the commands for adjusting topic settings while the system is running.

```bash
# Change the retention period - adjust dynamically to storage capacity
kafka-configs.sh --alter \
  --bootstrap-server $PLAINTEXT:9092 \
  --entity-type topics \
  --entity-name kubernetes-logs \
  --add-config retention.ms=1209600000  # change from 7 days → 14 days

# Increase the partition count - when more throughput is needed (note: it cannot be decreased)
kafka-topics.sh --bootstrap-server $PLAINTEXT:9092 \
  --topic kubernetes-logs \
  --alter \
  --partitions 12                       # increase from 6 → 12

# Add a compression setting - reduce disk usage
kafka-configs.sh --bootstrap-server $PLAINTEXT:9092 \
  --entity-type topics \
  --entity-name kubernetes-logs \
  --alter \
  --add-config compression.type=lz4     # change from snappy → lz4 (faster compression)
```

**Characteristics of each compression type**
- **snappy**: balanced compression ratio and speed (recommended)
- **lz4**: fast compression and decompression, lower compression ratio
- **gzip**: high compression ratio, slow (for cases sensitive to storage cost)

### Deleting a topic (use caution)

```bash
# Delete a topic - run with care because data can be lost
kafka-topics.sh --delete \
  --bootstrap-server $PLAINTEXT:9092 \
  --topic old-logs

# Confirm the deletion
kafka-topics.sh --list --bootstrap-server $PLAINTEXT:9092 | grep old-logs
```

## Consumer monitoring and management

### Monitoring consumer group state

For a log collection system to stay stable, the state of its consumers has to be monitored continuously.

```bash
# List all consumer groups
kafka-consumer-groups.sh --bootstrap-server $PLAINTEXT:9092 --list

# Describe a specific consumer group - check lag and processing status
kafka-consumer-groups.sh --bootstrap-server $PLAINTEXT:9092 \
  --group fluentbit-consumers \
  --describe

# Important indicators in the example output:
# GROUP           TOPIC           PARTITION  CURRENT-OFFSET  LOG-END-OFFSET  LAG
# fluentbit-consumers kubernetes-logs 0      12500          12500          0    # LAG=0: healthy
# fluentbit-consumers kubernetes-logs 1      8900           9100           200  # LAG=200: lagging

# Describe all consumer groups - see the state of the whole system
kafka-consumer-groups.sh --bootstrap-server $PLAINTEXT:9092 \
  --all-groups \
  --describe
```

**LAG monitoring thresholds**
- **LAG < 1000**: healthy
- **LAG 1000-10000**: needs attention (check consumer performance)
- **LAG > 10000**: warning (add consumers or improve performance)

## What I learned tuning operations in production

### Why the partitioning strategy matters

**A mistake in the initial setup and the lesson from it**
I first set the partition count to 3, and as log volume grew, processing started to lag.
So I took the following points into account.

1. **Size the partition count for 2x the expected load**: leaves headroom for scaling
2. **Consumer instances ≤ partition count**: consumers beyond the partition count sit idle
3. **Partitions can be increased but not decreased**: which is why the initial design matters

### Balancing compression and retention policy

**The trade-off between storage cost and performance**
```yaml
# Storage-related settings
retention.ms: 604800000        # 7 days (based on the log analysis cycle)
compression.type: snappy       # 20-30% compression ratio, moderate CPU overhead
segment.ms: 86400000          # 1-day segments (easier to manage)
```

With these settings I was able to compress and store **80GB of daily logs as about 56GB (a 30% saving)**.

### Failure response scenarios

**Responding to a spike in consumer lag**
```bash
# 1. Check the current lag
kafka-consumer-groups.sh --bootstrap-server $PLAINTEXT:9092 \
  --group fluentbit-consumers --describe

# 2. Check producer throughput  
kafka-run-class.sh kafka.tools.JmxTool \
  --object-name kafka.server:type=BrokerTopicMetrics,name=MessagesInPerSec,topic=kubernetes-logs

# 3. Consider adding consumer instances or increasing partitions
# 4. Temporarily filter out unnecessary logs
```

**Recovering from a broker failure**
```bash
# Check broker status
kafka-broker-api-versions.sh --bootstrap-server $PLAINTEXT:9092

# Reassign replicas (if needed)
kafka-reassign-partitions.sh --bootstrap-server $PLAINTEXT:9092 \
  --reassignment-json-file reassignment.json \
  --execute
```

## Monitoring and alerting setup

### Core monitoring metrics

```yaml
# Kafka cluster level
cluster_metrics:
  - kafka.server:type=BrokerTopicMetrics,name=MessagesInPerSec
  - kafka.server:type=BrokerTopicMetrics,name=BytesInPerSec  
  - kafka.server:type=ReplicaManager,name=LeaderCount

# Topic level
topic_metrics:
  - kafka.server:type=BrokerTopicMetrics,name=TotalProduceRequestsPerSec,topic=kubernetes-logs
  - kafka.server:type=BrokerTopicMetrics,name=FailedProduceRequestsPerSec,topic=kubernetes-logs

# Consumer group level  
consumer_metrics:
  - kafka.consumer:type=consumer-fetch-manager-metrics,client-id=fluentbit
  - kafka.consumer:type=consumer-coordinator-metrics,client-id=fluentbit
```

### Prometheus-based alert rules

```yaml
groups:
- name: kafka.rules
  rules:
  - alert: KafkaConsumerLagHigh
    expr: kafka_consumer_lag_sum{group="fluentbit-consumers"} > 10000
    for: 5m
    labels:
      severity: warning
    annotations:
      summary: "Kafka consumer lag is high"
      description: "Consumer group fluentbit-consumers has lag {% raw %}{{ $value }}{% endraw %}"

  - alert: KafkaTopicPartitionOffline
    expr: kafka_topic_partition_leader == -1
    for: 0m
    labels:
      severity: critical
    annotations:
      summary: "Kafka topic partition is offline"
```

## Conclusion

What matters in running Kafka is **sound topic design and continuous monitoring (storage and lag)**.

This post was about a logging architecture built on Kafka, but I think the points that matter when using Kafka are similar in other cases too. In particular, the following points need to be considered during design and operation.

### Considerations at the design stage
1. **Deciding the partition count**: set it with headroom over the current load to keep room for scaling
2. **Retention policy**: find the balance between business requirements and storage cost
3. **Compression**: snappy gives the best balance of performance and storage space

### What matters at the operations stage
1. **Consumer lag monitoring**: use alerts to prepare for unexpected failures
2. **Incremental tuning**: adjust settings based on actual usage patterns

Whenever I adopt a technology I come back to the same thought, that **"a perfect initial design matters, but so do operations."** Log patterns and volume change as the service grows, so continuous tuning based on monitoring data is essential.
