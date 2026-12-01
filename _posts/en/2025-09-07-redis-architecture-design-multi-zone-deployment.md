---
layout: single
title: "Redis Architecture Design: Deployment Strategies for a Multi-Zone Environment"
date: 2025-09-07 14:00:00 +0000
last_modified_at: 2025-09-14
categories: infrastructure
tags: [redis, architecture, high-availability, cluster, sentinel, caching, multi-zone]
excerpt: "A look at strategies for deploying Redis effectively in a multi-zone environment that mixes PaaS and IaaS, and at how to implement them in practice."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

In modern cloud infrastructure, it is common to deploy services across several zones for **high availability** and **performance optimization**. In an environment that mixes PaaS and IaaS in particular, how to deploy **Redis** is one of the important architecture decisions.

This post looks in detail at **Redis deployment strategies** for a multi-zone environment, the pros and cons of each, and how to implement them in practice.

## Redis deployment strategy options

### 1. Independent Redis cluster per zone (recommended)

**Architecture overview**
```
VPC
├── Subnet A (Zone A)
│   ├── PaaS Cluster A
│   ├── IaaS VMs
│   └── Redis Cluster A (Master-Slave)
│       ├── Redis-A-Master (VM)
│       └── Redis-A-Slave (VM)
│
├── Subnet B (Zone B)
│   ├── PaaS Cluster B
│   ├── IaaS VMs
│   └── Redis Cluster B (Master-Slave)
│       ├── Redis-B-Master (VM)
│       └── Redis-B-Slave (VM)
│
└── Subnet C (Zone C)
    ├── PaaS Cluster C
    ├── IaaS VMs
    └── Redis Cluster C (Master-Slave)
        ├── Redis-C-Master (VM)
        └── Redis-C-Slave (VM)
```

**Pros**
- **Complete isolation between zones**: network separation improves security
- **A failure in one zone does not affect the others**: failures do not propagate
- **Minimal network latency**: communication stays within the same subnet
- **Each zone can scale independently**: flexible expansion in line with traffic

**Cons**
- **Higher resource usage**: every zone needs its own infrastructure
- **More things to manage**: running several clusters adds operational complexity
- **No data sharing**: synchronizing data between zones is difficult

### 2. Centralized Redis Cluster

**Architecture overview**
```
VPC
├── Subnet A (Zone A)
│   ├── PaaS Cluster A
│   └── IaaS VMs
│
├── Subnet B (Zone B)
│   ├── PaaS Cluster B
│   └── IaaS VMs
│
├── Subnet C (Zone C)
│   ├── PaaS Cluster C
│   └── IaaS VMs
│
└── Subnet Redis (central Redis zone)
    ├── Redis Cluster (Sharded)
    │   ├── Redis-Shard-1 (Master + Slaves)
    │   ├── Redis-Shard-2 (Master + Slaves)
    │   └── Redis-Shard-3 (Master + Slaves)
    └── Redis Proxy/LB
```

**Pros**
- **Resource efficiency**: centralized resources lower the cost
- **Centralized management**: running a single cluster reduces management complexity
- **Data can be shared between zones**: one unified data store
- **Lower operational complexity**: only one Redis cluster to run

**Cons**
- **Single point of failure risk**: a failure of the central Redis affects every service
- **Higher network latency**: cross-zone communication adds delay
- **Creates dependencies between zones**: when the network has problems, services affect one another

### 3. Hybrid approach (recommended in some situations)

**Architecture overview**
```
VPC
├── Subnet A (Zone A)
│   ├── PaaS Cluster A
│   ├── IaaS VMs
│   └── Redis-A-Local (for caching)
│
├── Subnet B (Zone B)
│   ├── PaaS Cluster B
│   ├── IaaS VMs
│   └── Redis-B-Local (for caching)
│
├── Subnet C (Zone C)
│   ├── PaaS Cluster C
│   ├── IaaS VMs
│   └── Redis-C-Local (for caching)
│
└── Subnet Shared (for shared data)
    └── Redis Cluster (sessions, shared cache)
        ├── Redis-Shared-1
        ├── Redis-Shared-2
        └── Redis-Shared-3
```

**Characteristics**
- **Per-zone cache**: data that needs a fast response uses the local Redis
- **Shared data**: session information and common caches use the central Redis
- **Flexible data separation**: each kind of data is placed where its purpose calls for

## Concrete design recommendations

### Independent Redis per zone (recommended)

#### 1. A Redis cluster in each subnet

**Network layout**
```yaml
# Zone A Redis configuration
Redis-A:
  Master: 10.0.1.10 (AZ-1)
  Slave:  10.0.1.11 (AZ-2)
  Sentinel: 10.0.1.12, 10.0.1.13, 10.0.1.14

# Zone B Redis configuration  
Redis-B:
  Master: 10.0.2.10 (AZ-1)
  Slave:  10.0.2.11 (AZ-2)
  Sentinel: 10.0.2.12, 10.0.2.13, 10.0.2.14
```

#### 2. Redis cluster setup script

```bash
#!/bin/bash
# setup-redis-cluster.sh

SUBNET_PREFIX=$1  # e.g. 10.0.1
CLUSTER_NAME=$2   # e.g. redis-cluster-a

# Master setup
docker run -d --name ${CLUSTER_NAME}-master \
  --network host \
  -v /data/redis-master:/data \
  redis:7-alpine redis-server \
  --bind 0.0.0.0 \
  --port 6379 \
  --appendonly yes \
  --replica-announce-ip ${SUBNET_PREFIX}.10

# Slave setup
docker run -d --name ${CLUSTER_NAME}-slave \
  --network host \
  -v /data/redis-slave:/data \
  redis:7-alpine redis-server \
  --bind 0.0.0.0 \
  --port 6379 \
  --appendonly yes \
  --replicaof ${SUBNET_PREFIX}.10 6379 \
  --replica-announce-ip ${SUBNET_PREFIX}.11

# Sentinel setup
for i in {1..3}; do
  docker run -d --name ${CLUSTER_NAME}-sentinel-$i \
    --network host \
    redis:7-alpine redis-sentinel /etc/redis/sentinel.conf
done
```

#### 3. Network security settings

```yaml
# Security group rules
Redis-SecurityGroup:
  Inbound:
    - Port: 6379
      Source: subnet-internal CIDR only
    - Port: 26379 (Sentinel)
      Source: subnet-internal CIDR only
  Outbound:
    - Allowed narrowly, only where needed
```

### Accounting for per-database usage patterns

#### 4. Redis configuration by usage pattern

```yaml
# Zone-specific configuration
ZoneA-Redis (user sessions):
  - TTL: 30 minutes
  - MaxMemory: 4GB
  - EvictionPolicy: allkeys-lru

ZoneB-Redis (cache data):
  - TTL: 1 hour
  - MaxMemory: 8GB
  - EvictionPolicy: volatile-ttl

ZoneC-Redis (temporary queues):
  - Persistence: AOF
  - MaxMemory: 2GB
  - EvictionPolicy: noeviction
```

#### 5. Application connection settings

```python
# Python example - per-zone Redis connection
import redis
from redis.sentinel import Sentinel

class RedisManager:
    def __init__(self, zone):
        self.zone = zone
        self.sentinels = self._get_sentinels(zone)
        self.redis_client = self._connect()
    
    def _get_sentinels(self, zone):
        sentinel_configs = {
            'zone-a': [('10.0.1.12', 26379), ('10.0.1.13', 26379)],
            'zone-b': [('10.0.2.12', 26379), ('10.0.2.13', 26379)],
            'zone-c': [('10.0.3.12', 26379), ('10.0.3.13', 26379)]
        }
        return Sentinel(sentinel_configs[zone])
    
    def _connect(self):
        return self.sentinels.master_for(f'redis-{self.zone}')

# Usage example
redis_a = RedisManager('zone-a')
redis_a.redis_client.set('key', 'value')
```

### Operational considerations

#### 6. Monitoring and backup

```bash
# Install an Exporter for Redis monitoring
docker run -d --name redis-exporter-zone-a \
  -p 9121:9121 \
  oliver006/redis_exporter \
  --redis.addr=redis://10.0.1.10:6379

# Automatic backup script
#!/bin/bash
# backup-redis.sh
ZONE=$1
BACKUP_PATH="/backups/redis-${ZONE}"

# RDB backup
redis-cli -h 10.0.${ZONE}.10 BGSAVE

# AOF backup  
cp /data/redis-master/appendonly.aof ${BACKUP_PATH}/appendonly-$(date +%Y%m%d).aof
```

#### 7. Failure recovery plan

```bash
# Response by failure scenario
1. Master failure: Sentinel fails over automatically
2. Slave failure: create a new Slave instance, then start replication
3. Total failure: restore from backup, then restart the service

# Recovery script
./restore-redis-cluster.sh zone-a /backups/redis-zone-a/latest
```

## Advanced Redis cluster configuration

### Tuning the Sentinel configuration

```conf
# sentinel.conf
sentinel monitor redis-zone-a 10.0.1.10 6379 2
sentinel auth-pass redis-zone-a yourpassword
sentinel down-after-milliseconds redis-zone-a 30000
sentinel parallel-syncs redis-zone-a 1
sentinel failover-timeout redis-zone-a 180000

# Guard against network partitions
sentinel deny-scripts-reconfig yes
sentinel resolve-hostnames yes
```

### Redis cluster sharding strategy

```yaml
# Sharding for large data volumes
Sharding per zone:
  Zone-A:
    - Shard-1: User-ID 0-999
    - Shard-2: User-ID 1000-1999
  Zone-B:
    - Shard-1: Session data
    - Shard-2: Cache data
  Zone-C:
    - Shard-1: Analytics data
    - Shard-2: Temporary queues
```

### Connection pool tuning

```java
// Java example - Jedis connection pool settings
JedisPoolConfig poolConfig = new JedisPoolConfig();
poolConfig.setMaxTotal(200);
poolConfig.setMaxIdle(50);
poolConfig.setMinIdle(10);
poolConfig.setTestOnBorrow(true);
poolConfig.setTestOnReturn(true);
poolConfig.setTestWhileIdle(true);
poolConfig.setTimeBetweenEvictionRunsMillis(30000);

// Sentinel-based connection pool
Set<String> sentinels = new HashSet<>();
sentinels.add("10.0.1.12:26379");
sentinels.add("10.0.1.13:26379");
sentinels.add("10.0.1.14:26379");

JedisSentinelPool pool = new JedisSentinelPool(
    "redis-zone-a", sentinels, poolConfig, 2000, "password"
);
```

## Performance optimization and tuning

### Memory optimization

```conf
# redis.conf tuning settings
maxmemory 4gb
maxmemory-policy allkeys-lru
maxmemory-samples 5

# Compression settings
hash-max-ziplist-entries 512
hash-max-ziplist-value 64
list-max-ziplist-size -2
set-max-intset-entries 512

# Background save tuning
save 900 1
save 300 10
save 60 10000
stop-writes-on-bgsave-error yes
```

### Network optimization

```bash
# Increase the TCP backlog
echo 'net.core.somaxconn = 65535' >> /etc/sysctl.conf

# Enable TCP reuse
echo 'net.ipv4.tcp_tw_reuse = 1' >> /etc/sysctl.conf

# Allow memory overcommit
echo 'vm.overcommit_memory = 1' >> /etc/sysctl.conf

sysctl -p
```

## Monitoring and alerting setup

### Collecting Prometheus metrics

```yaml
# prometheus.yml
- job_name: 'redis-zone-a'
  static_configs:
    - targets: ['10.0.1.10:9121']
  scrape_interval: 15s
  
- job_name: 'redis-zone-b'  
  static_configs:
    - targets: ['10.0.2.10:9121']
  scrape_interval: 15s
```

### Key monitoring metrics

```yaml
Core metrics:
  - redis_connected_clients: number of connected clients
  - redis_used_memory_bytes: memory usage
  - redis_commands_total: command throughput
  - redis_keyspace_hits_total: cache hit rate
  - redis_master_repl_offset: replication lag
  
Alert thresholds:
  - Memory utilization > 85%
  - Connections > 80% of max connections
  - Replication lag > 10MB
  - Cache hit rate < 80%
```

### Grafana dashboard

```json
{
  "dashboard": {
    "title": "Redis Multi-Zone Monitoring",
    "panels": [
      {
        "title": "Memory Usage by Zone",
        "type": "graph",
        "targets": [
          {
            "expr": "redis_used_memory_bytes",
            "legendFormat": "Zone-{{zone}}"
          }
        ]
      },
      {
        "title": "Commands per Second",
        "type": "graph", 
        "targets": [
          {
            "expr": "rate(redis_commands_total[5m])",
            "legendFormat": "{{zone}}-{{command}}"
          }
        ]
      }
    ]
  }
}
```

## Final recommendations

### Recommended strategy by situation

- **Services are fully independent**: use **independent Redis per zone**
  - When each zone is responsible for a different service
  - When failure isolation is the top priority

- **Some data needs to be shared**: use the **hybrid approach**
  - Multi-instance applications that need shared sessions
  - Some caches are shared, while performance caches stay local

- **Saving resources matters**: **centralized** (but high availability is mandatory)
  - When cutting cost matters during the initial build-out
  - When data consistency is very important

### Implementation priorities

1. **Step 1**: Set up independent Redis per zone
2. **Step 2**: Implement Sentinel-based high availability
3. **Step 3**: Set up monitoring and alerting
4. **Step 4**: Automated backup/recovery system
5. **Step 5**: Performance optimization and tuning

### Operations checklist

- [ ] Confirm the Redis cluster in each zone is running normally
- [ ] Complete a Sentinel failover test
- [ ] Verify the backup/recovery process
- [ ] Build the monitoring dashboards
- [ ] Document the incident response process
- [ ] Set performance thresholds and configure alerts

## Conclusion

Designing Redis for a multi-zone environment means weighing **service characteristics**, **availability requirements**, and **resource constraints** together.

**Independent Redis per zone** is the safest and most scalable approach, but depending on the situation the hybrid or centralized layout is also worth considering.

What matters is building a stable Redis infrastructure through **thorough monitoring**, **automated backups**, and **a clear incident response procedure**.
