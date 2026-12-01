---
layout: single
title: "Taking Apart Apache Kafka's Architecture: The Disk-Based Log Structure and Message Broker Design"
date: 2025-09-07 14:00:00 +0000
last_modified_at: 2025-09-14
categories: monitoring
tags: [kafka, message-broker, distributed-systems, log-architecture, rabbitmq, event-streaming, high-throughput]
excerpt: "This post analyzes how Kafka's disk-based log structure achieves high throughput and compares its routing and replication architecture with RabbitMQ's."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

Apache Kafka is one of the most widely used streaming platforms in modern distributed systems. By taking an approach entirely different from traditional message queue systems, it reaches the striking figure of **millions of messages processed per second**.

In this post I take a close look at the core of Kafka, its **disk-based log structure**, and compare its architecture with RabbitMQ's to see the design philosophy behind each system.

## Kafka's storage architecture: the disk-based log structure

### The core of a log-centric architecture

Kafka's most distinctive trait is that **the log itself is the primary store**. There is no separate database or in-memory structure. The log files on disk manage all of the data.

#### 1. Sequential log file layout

```
/kafka-logs/
├── topic-0/
│   ├── 00000000000000000000.log  # log file for partition 0
│   ├── 00000000000000000000.index
│   └── 00000000000000000000.timeindex
├── topic-1/
│   ├── 00000000000000000000.log  # log file for partition 1
│   └── ...
└── topic-2/
    └── ...
```

**Key characteristics**
- **Append-only**: data is always added at the end, and existing data is never modified
- **Independent per partition**: each partition has its own set of log files
- **Sequential writes**: uses the fastest I/O pattern a disk offers

#### 2. Sequential writes vs random writes

**Sequential writes (Kafka's approach)**
- Minimal disk head movement
- Data stored in contiguous blocks
- **Throughput**: ~600MB/s (on a typical SATA SSD)

**Random writes (traditional databases)**
- Index-based updates at specific positions
- Complex structures such as B+ trees and LSM trees
- **Throughput**: ~100MB/s (on the same hardware)

```bash
# Sequential write performance test
dd if=/dev/zero of=sequential.dat bs=1M count=1000 oflag=direct
# Result: 600 MB/s

# Random write performance test  
fio --name=random-write --ioengine=libaio --rw=randwrite --bs=4k --size=1G
# Result: ~100 MB/s
```

### WAL vs log-centric architecture

#### The WAL pattern in traditional databases

```
Client request
    ↓
Write to the WAL first (guarantees durability)
    ↓
Apply to the actual data pages
    ↓
Checkpoint and WAL cleanup
```

The WAL serves as an **auxiliary mechanism for recovery**.

#### Kafka's log-centric architecture

```
Message received
    ↓
Append directly to the log file
    ↓
Done (no separate WAL needed)
```

The log file itself is **the primary and only store**.

## Why not use a database?

### 1. Performance

#### High throughput requirements
- **Goal**: process millions of messages per second
- **Bottleneck removal**: eliminate the overhead of a database layer entirely
- **Direct I/O**: talk to the file system directly

#### Using the OS page cache
```bash
# Kafka's memory usage pattern
# JVM heap: kept relatively small (2-4GB)
# OS page cache: gets most of the memory (tens of GB)

# Typical Kafka JVM settings
export KAFKA_HEAP_OPTS="-Xmx2G -Xms2G"
```

Kafka keeps the JVM heap to a minimum and uses the OS page cache as much as possible.

### 2. Optimized for what a message broker does

#### Data is temporary
```bash
# Example Kafka retention policy settings
log.retention.hours=168        # keep for 7 days
log.retention.bytes=1073741824 # 1GB limit
log.segment.bytes=1073741824   # 1GB segments
```

Messages are **deleted automatically after a set time**, so complex persistence features are unnecessary.

#### A simple data model
- **No complex queries needed**: SELECT, JOIN, INDEX and the like are not supported
- **Sequential reads and writes only**: it only handles storing and consuming messages in order
- **Simpler schema management**: schemas are managed separately in a schema registry

### 3. Natural horizontal scaling

```
Topic: user-events (6 partitions)
├── Partition 0 → Broker 1
├── Partition 1 → Broker 2  
├── Partition 2 → Broker 3
├── Partition 3 → Broker 1
├── Partition 4 → Broker 2
└── Partition 5 → Broker 3
```

Each partition operates independently, which gives **linear scalability**.

## Kafka vs RabbitMQ: comparing routing architectures

### RabbitMQ: centralized routing

#### Exchange-based routing

```
Producer → Exchange → Binding rules → Queue → Consumer
```

**Routing by exchange type**
```bash
# Direct Exchange - exact match on the routing key
rabbitmqctl declare exchange direct_logs direct

# Topic Exchange - pattern matching
rabbitmqctl declare exchange topic_logs topic

# Fanout Exchange - broadcast
rabbitmqctl declare exchange logs fanout
```

#### Strengths and limits
**Strengths**
- Supports complex routing rules
- Bindings can be managed dynamically
- Flexible message distribution

**Limits**
- The exchange is a centralized bottleneck
- Routing computation overhead
- Metadata management complexity

### Kafka: distributed direct routing

#### Producer-driven routing

```java
// Partition selection in a Kafka producer
Properties props = new Properties();
props.put("bootstrap.servers", "localhost:9092");
props.put("partitioner.class", "org.apache.kafka.clients.producer.internals.DefaultPartitioner");

Producer<String, String> producer = new KafkaProducer<>(props);

// Key-based partition selection (uses a hash function)
producer.send(new ProducerRecord<>("user-events", userId, eventData));

// Explicit partition
producer.send(new ProducerRecord<>("user-events", 2, userId, eventData));
```

#### Client-side metadata caching
```bash
# The producer requests metadata from a broker
Request: MetadataRequest(topics=['user-events'])
Response: MetadataResponse(
  brokers=[
    {id=1, host='kafka-1', port=9092},
    {id=2, host='kafka-2', port=9092}
  ],
  partitions=[
    {topic='user-events', partition=0, leader=1},
    {topic='user-events', partition=1, leader=2}
  ]
)
```

**Routing steps**
1. **Metadata caching**: the broker-to-partition mapping is stored locally
2. **Partition selection**: key hash or round robin
3. **Direct connection**: the message goes straight to the leader broker of that partition

## Replication architecture: push vs pull

### RabbitMQ: push-based synchronous replication

#### Master-mirror synchronization

```
1. The master queue receives a message
2. It pushes to all mirror queues at once
3. It waits for an ACK from every mirror
4. It responds to the producer once all are done
```

**Example configuration**
```bash
# Set a mirrored queue policy
rabbitmqctl set_policy ha-all "^ha\." '{"ha-mode":"all","ha-sync-mode":"automatic"}'
```

**Characteristics**
- **Strong consistency**: every replica is guaranteed to be in sync
- **Immediate replication**: replication starts the moment a message arrives
- **Performance constraint**: the slowest mirror determines overall performance

### Kafka: pull-based asynchronous replication + ISR

#### The ISR (In-Sync Replicas) mechanism

```java
// Kafka replication settings
Properties props = new Properties();
props.put("acks", "all");  // wait for acknowledgment from every ISR member
props.put("replication.factor", "3");  // 3 replicas
props.put("min.in.sync.replicas", "2");  // minimum ISR size
```

#### Dynamic ISR management

```bash
# Check ISR state
kafka-topics.sh --describe --topic user-events --bootstrap-server localhost:9092

# Example output:
# Topic: user-events  Partition: 0  Leader: 1  Replicas: 1,2,3  Isr: 1,2
```

**How the ISR behaves**
1. **Normal state**: ISR = [1, 2, 3] (all replicas in sync)
2. **Follower lag**: broker 3 exceeds `replica.lag.time.max.ms`
3. **ISR adjustment**: ISR = [1, 2] (broker 3 removed)
4. **Performance preserved**: the slow replica has no effect

#### Batch optimization in the pull model

```java
// Fetch request from a follower broker
FetchRequest fetchRequest = new FetchRequest.Builder()
    .setMaxWaitMs(500)          // maximum wait time
    .setMinBytes(1024)          // minimum batch size
    .setMaxBytes(1024 * 1024)   // maximum batch size
    .build();
```

Batching maximizes network efficiency.

## Performance and scalability comparison

### Throughput characteristics

| Metric | RabbitMQ | Kafka |
|---|---|---|
| **Sequential throughput** | ~20K msg/sec | ~2M msg/sec |
| **Replication overhead** | Inversely proportional to replica count | Independent of replica count |
| **Memory usage** | In-memory queuing | OS page cache |
| **Disk I/O** | Random access | Sequential access |

### Scaling patterns

#### RabbitMQ: mostly vertical scaling
```bash
# Add a cluster node
rabbitmqctl join_cluster rabbit@node1

# But the exchange is still a centralized bottleneck
```

#### Kafka: optimized for horizontal scaling
```bash
# Scale by increasing partitions
kafka-topics.sh --alter --topic user-events --partitions 12 --bootstrap-server localhost:9092

# Reassign partitions after adding a broker
kafka-reassign-partitions.sh --bootstrap-server localhost:9092 --reassignment-json-file expand.json --execute
```

## Trade-offs from the CAP theorem's point of view

### RabbitMQ: CP (consistency + partition tolerance)

```bash
# Behavior during a network partition
# Connection between master and mirrors lost → the whole queue becomes unavailable
# Guarantees strong consistency but sacrifices availability
```

**Good fits**
- Financial transaction systems
- Order processing workflows
- Systems where message loss is fatal

### Kafka: AP (availability + partition tolerance)

```bash
# Behavior during a network partition
# ISR size adjusted → service continues on the available replicas
# Eventual consistency model → guarantees high availability
```

**Good fits**
- Log collection and analysis
- Event streaming pipelines
- Real-time data processing

## Operational considerations in practice

### Tuning Kafka cluster settings

```bash
# Main server.properties settings
num.network.threads=8
num.io.threads=16
socket.send.buffer.bytes=102400
socket.receive.buffer.bytes=102400

# Log retention policy
log.retention.hours=168
log.segment.bytes=1073741824
log.cleanup.policy=delete

# Replication settings
default.replication.factor=3
min.insync.replicas=2
unclean.leader.election.enable=false
```

### Key metrics to monitor

```bash
# Collect key metrics over JMX
kafka.server:type=BrokerTopicMetrics,name=MessagesInPerSec
kafka.server:type=BrokerTopicMetrics,name=BytesInPerSec
kafka.server:type=ReplicaManager,name=UnderReplicatedPartitions
kafka.server:type=RequestMetrics,name=RequestsPerSec,request=Produce
```

### Performance tuning checklist

**Hardware**
- [ ] SSDs recommended (NVMe > SATA SSD > HDD)
- [ ] Enough memory (for the OS page cache)
- [ ] Network bandwidth (10Gbps+ recommended)

**OS-level tuning**
```bash
# Raise the file descriptor limit
echo "* soft nofile 100000" >> /etc/security/limits.conf
echo "* hard nofile 100000" >> /etc/security/limits.conf

# Disable swap
swapoff -a

# Tune the disk scheduler
echo deadline > /sys/block/sda/queue/scheduler
```

**Application-level tuning**
```java
// Producer tuning
props.put("batch.size", 16384);
props.put("linger.ms", 10);
props.put("compression.type", "snappy");

// Consumer tuning
props.put("fetch.min.bytes", 1024);
props.put("fetch.max.wait.ms", 500);
props.put("max.partition.fetch.bytes", 1048576);
```

## Conclusion

### What Kafka's architecture changed

Kafka's success comes from **a design specialized to the extreme for one domain**.

1. **Simplicity**: complex database features removed, a log-centric structure
2. **Performance**: tuned for sequential I/O and the OS page cache
3. **Scalability**: natural horizontal scaling through partitioning
4. **Durability**: data protected through distributed replication

### Different design philosophies

**RabbitMQ (the message queue paradigm)**
- Supports complex routing and workflows
- Strong consistency and exact message delivery
- Centralized control and management

**Kafka (the event streaming paradigm)**
- Simple and predictable performance
- High throughput and scalability first
- Distributed control and automation

### Guidelines for choosing

**When to choose Kafka**
- Processing hundreds of thousands of messages per second or more
- Building real-time data pipelines
- Implementing an event sourcing architecture
- Asynchronous communication between microservices

**When to choose RabbitMQ**
- Complex routing rules are needed
- Transactions and strong consistency are required
- Task queues and work distribution systems
- Message priority handling is needed

For modern data-centric applications, Kafka's architecture, which applies the **single responsibility principle** at the system level, set out a new paradigm for distributed system design. It is a representative case of giving up generality and specializing in one domain to reach a new level of performance and scalability.
