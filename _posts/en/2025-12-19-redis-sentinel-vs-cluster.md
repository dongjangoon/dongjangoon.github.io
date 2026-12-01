---
layout: single
title: "Redis Sentinel vs Redis Cluster"
date: 2025-12-19 00:00:00 +0000
last_modified_at: 2025-12-20
categories: infrastructure
tags: [redis, sentinel, cluster, high-availability, architecture, distributed-system, sharding]
excerpt: "A detailed look at how Redis Sentinel and Redis Cluster differ in architecture, how to lay out their nodes, and the reason behind the 16384 hash slots."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

Redis is an in-memory data structure store used for caching, session management, message brokering, and more. When running Redis in production, the two most important considerations are **high availability** and **scalability**.

Redis offers two main solutions for this.
- **Redis Sentinel**: Master-Replica replication + automatic failover
- **Redis Cluster**: a sharding-based distributed system + high availability

This post compares the architecture, components, and node placement strategy of the two, and then looks at why Redis Cluster uses 16384 hash slots.

## Redis Sentinel

### Architecture

- **Purpose**: provide high availability
- **Structure**: Master-Replica replication + independent Sentinel processes
- **Data distribution**: none (all data lives on the Master, and Replicas copy the Master's data)

### Components

#### 1. Redis instances

- **1 Master**: handles reads and writes
- **N Replicas**: replicate the Master's data, read-only

#### 2. Sentinel processes

- **At least 3 recommended** (because of quorum, 2 must still agree even if 1 dies)
- Monitor the Master and run health checks
- Perform automatic failover when a failure is detected
- Promote a Replica to the new Master
- Tell clients where the new Master is

### Node layout examples

The official Redis documentation gives several good examples of how Sentinel guarantees availability. I will look at just two of them here.

#### Example 1: Redis and Sentinel together on 3 nodes

```
       +----+
       | M1 |
       | S1 |
       +----+
          |
+----+    |    +----+
| R2 |----+----| R3 |
| S2 |         | S3 |
+----+         +----+

Configuration: quorum = 2
```

This is the simplest setup and the minimum layout that guarantees availability. If the first node dies, S2 and S3 agree to promote R2 to M2, and Redis keeps working normally.

If node 2 then dies as well, the result is an outage. But if node 1 comes back before that happens, availability is guaranteed again.

#### Example 2: Master 1 + Replica 1 + Sentinel 3

```
            +----+         +----+
            | M1 |----+----| R1 |
            |    |    |    |    |
            +----+    |    +----+
                      |
         +------------+------------+
         |            |            |
         |            |            |
      +----+        +----+      +----+
      | C1 |        | C2 |      | C3 |
      | S1 |        | S2 |      | S3 |
      +----+        +----+      +----+

      Configuration: quorum = 2
```

Here the Sentinel quorum is 2, so losing 1 Sentinel has no effect on the system. And if the Master fails, the Replica is promoted to Master right away and the failover succeeds.

Separating Sentinel from the Redis instances matters because **the failure domains do not overlap**. The system responds quickly when a Redis instance fails, and it copes well with physical failures that are hard to predict.

### Limits of Sentinel

However, when Redis hits an error such as memory full, the same load lands on the newly promoted Redis instance after the failover. If that instance fails too, the result is an outage after all.

In this case the fixes come down to the following.
- Set memory limits properly
- Set an eviction policy and monitor evictions
- **Consider Redis Cluster for horizontal scaling**

## Redis Cluster

### Architecture

- **Purpose**: horizontal scaling + high availability
- **Structure**: a sharding-based distributed system
- **Data distribution**: data is spread across 16384 hash slots in total

### Components

#### 1. Redis nodes (single process)

- **Master nodes**: own a specific range of hash slots, so reads and writes are distributed
- **Replica nodes**: a copy of each Master
- **Cluster management is built into every node**
  - Nodes share state with each other over the Gossip protocol
  - Automatic failover (majority vote)

### Node layout

```
┌─────────────────────────────────────────────────────────────────┐
│                      Redis Cluster (6 Nodes)                    │
│                                                                 │
│  Node 1                Node 2                Node 3            │
│  ┌──────────┐          ┌──────────┐          ┌──────────┐      │
│  │ Master A │          │ Master B │          │ Master C │      │
│  │          │          │          │          │          │      │
│  │ Slot:    │          │ Slot:    │          │ Slot:    │      │
│  │ 0-5461   │          │5462-10922│          │10923-    │      │
│  │          │          │          │          │ 16383    │      │
│  └────┬─────┘          └────┬─────┘          └────┬─────┘      │
│       │                     │                     │            │
│       │ replicates          │ replicates          │ replicates │
│       │                     │                     │            │
│       ↓                     ↓                     ↓            │
│  ┌──────────┐          ┌──────────┐          ┌──────────┐      │
│  │Replica C │          │Replica A │          │Replica B │      │
│  │          │          │          │          │          │      │
│  │ Slot:    │          │ Slot:    │          │ Slot:    │      │
│  │10923-    │          │ 0-5461   │          │5462-10922│      │
│  │ 16383    │          │          │          │          │      │
│  └──────────┘          └──────────┘          └──────────┘      │
│  Node 4                Node 5                Node 6            │
│                                                                 │
│  Gossip Protocol: every node talks to every other node          │
│  ←─────────────────────────────────────────────────────────→   │
└─────────────────────────────────────────────────────────────────┘
```

- Each Master owns a different set of hash slots
- Each Master's Replica is placed on a different node
- All nodes share state through Gossip
- **Cluster Bus**: uses port 16379

### The benefit of horizontal scaling

Redis Cluster is a sharded structure in which the Masters split the read and write load among themselves.

A **hash slot** is not a key but a **bucket**, and each slot can hold an unlimited number of keys.

With Sentinel, as mentioned above, once a certain amount of load comes in and failures begin, consecutive failures are still possible even after a Replica is promoted to Master and the failover completes.

At that point you have to **scale up** by adding memory to the node, but that still feels fragile, and on a live system it can mean downtime.

With Cluster, on the other hand, you can **scale horizontally by adding Master and Replica nodes**.

The service stays healthy unless a Master and its Replica fail at the same time, or the Replica fails after the Master has failed but before it has been promoted to Master.

## Why 16384 slots?

The same question was raised as an issue on the Redis GitHub repository 10 years ago, and the Redis developer answered it there.

### Gossip Protocol packet size

Redis Cluster uses the **Gossip protocol** for nodes to health-check each other.

Every node sends heartbeats to every other node, and each heartbeat carries the slot mapping information.

```
# Heartbeat packet structure
┌────────────────────────────────────────┐
│         Gossip Heartbeat packet        │
├────────────────────────────────────────┤
│ Header: 64 bytes                       │
│ - Node ID, IP, Port, state, etc.       │
├────────────────────────────────────────┤
│ Slot Bitmap: 2048 bytes (2KB)          │
│ - Each bit = ownership of 1 slot       │
│ - e.g. 00110011... (binary)            │
│   Slot 0: not owned (0)                │
│   Slot 1: not owned (0)                │
│   Slot 2: owned (1)                    │
│   Slot 3: owned (1)                    │
├────────────────────────────────────────┤
│ Gossip Section: variable               │
│ - Info about other nodes               │
└────────────────────────────────────────┘
```

As the example shows, whether a node owns each slot is recorded in a **bitmap**, and 16384 slots come to exactly 2KB.

```
16384 bits = 2048 bytes = 2KB
```

### Network bandwidth calculation

Assume 6 nodes that each send a heartbeat to every other node once per second.
- 30 heartbeats per second in total
- Bandwidth: **60KB/sec**

If the slot bitmap were **65536 bits**, it would be 8KB, about 4 times larger, and the network load would grow by the same factor.

As nodes are added, this number grows faster than linearly, so the developer judged that **keeping it around 2KB was the right size**.

### Other considerations

The Redis developer's answer also mentions the following.
1. **Node count limit**: Redis Cluster is recommended for up to 1000 nodes (in practice far fewer are used)
2. **Resharding overhead**: the more slots there are, the more metadata has to be transferred during resharding
3. **Memory efficiency**: keep the slot mapping information each node has to maintain to a minimum

## Choosing between Sentinel and Cluster

### When to choose Sentinel

- The dataset fits in the memory of a single node
- You only need to scale out Replicas for better read performance
- You prefer a simple architecture
- Automatic failover is all you need

### When to choose Cluster

- The dataset exceeds the memory of a single node
- Write performance also needs to scale horizontally
- You need both high availability and scalability
- Traffic keeps growing

## Conclusion

**Redis Sentinel** and **Redis Cluster** were each designed to solve a different problem.

- **Sentinel**: focused on high availability, minimizing downtime through automatic failover
- **Cluster**: horizontal scaling + high availability, for large datasets and heavy traffic

In production, the choice should take data size, traffic patterns, and availability requirements into account together. In many cases a good strategy is to start with Sentinel and migrate to Cluster once scalability becomes necessary.

## Reference

- [Redis: High availability with Sentinel](https://redis.io/docs/latest/operate/oss_and_stack/management/sentinel/)
- [Redis: Scale with Redis Cluster](https://redis.io/docs/latest/operate/oss_and_stack/management/scaling/#redis-cluster-configuration-parameters)
- [Redis GitHub Issue: Why 16384 slots?](https://github.com/redis/redis/issues/2576)
