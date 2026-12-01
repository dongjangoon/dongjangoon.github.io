---
layout: single
title: "Choosing a Loki Deployment Mode: Simple Scalable Mode and Troubleshooting Strategies"
date: 2025-09-10 14:00:00 +0000
last_modified_at: 2025-09-14
categories: monitoring
tags: [loki, grafana, observability, kubernetes, logging-architecture]
excerpt: "Compares Loki's deployment modes and covers the move to Simple Scalable mode and how to troubleshoot multi-tenancy issues."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

# Choosing a Loki Deployment Mode: Simple Scalable Mode and Troubleshooting Strategies

As log volume grows, the choice of Loki deployment mode becomes a decision that matters. In this post I go through the characteristics of each Loki deployment mode, the move to Simple Scalable mode, and troubleshooting cases that can come up in real operation.

## Overview of Loki deployment modes

### 1. Monolithic mode

Monolithic mode is the simplest way to deploy Loki. Every Loki component runs in a single process.

**Good fit**
- Daily log volume of 20GB or less
- Small environments, or development/test environments
- When you want to keep operational complexity to a minimum

**Limitations**
```yaml
# Limits of monolithic mode
Daily log throughput: ~20GB
Concurrent queries: limited
Scalability: vertical scaling only
High availability: Single Point of Failure
```

### 2. Simple Scalable mode (recommended)

Simple Scalable mode separates the read and write paths, which gives better performance and scalability.

**Architecture**
```mermaid
graph TB
    A[Log Sources] --> B[Distributor]
    B --> C[Ingester]
    C --> D[Object Storage]
    
    E[Query Frontend] --> F[Querier]
    F --> D
    F --> C
    
    G[Compactor] --> D
    H[Index Gateway] --> D
    
    subgraph "Write Path"
        B
        C
    end
    
    subgraph "Read Path"
        E
        F
        H
    end
```

**Capacity**
- Daily log volume: scales up to several TB
- Concurrent queries: supports high concurrency
- Scalability: horizontal scaling

### 3. Microservices mode

This is the most complex but most flexible way to deploy Loki. Every Loki component is split out into its own independent service.

**Good fit**
- Very high log throughput (TB scale)
- Complex multi-tenant environments
- When you need fine-grained resource tuning

## Moving to Simple Scalable mode

### When to make the move

If you are running monolithic mode today, consider moving to Simple Scalable mode in the following situations.

```bash
# Indicators you can check through monitoring metrics
# 1. Log throughput is growing
loki_distributor_bytes_received_total > 20GB/day

# 2. Query response time is growing
histogram_quantile(0.95, loki_request_duration_seconds) > 10s

# 3. Memory usage is growing
loki_ingester_memory_series > 1000000
```

### Migration steps

**1. Back up the existing data**
```bash
# Back up Loki data
kubectl create backup loki-backup-$(date +%Y%m%d)
```

**2. Prepare the Simple Scalable configuration**
```yaml
# loki-simple-scalable-values.yaml
loki:
  structuredConfig:
    ingester:
      max_chunk_age: 1h
      max_simultaneous_streams: 1000
      max_simultaneous_streams_per_user: 500
    
    limits_config:
      enforce_metric_name: false
      reject_old_samples: true
      reject_old_samples_max_age: 168h
      max_cache_freshness_per_query: 10m
      
    compactor:
      shared_store: s3
      compaction_interval: 5m
      
  schemaConfig:
    configs:
      - from: 2024-01-01
        store: tsdb
        object_store: s3
        schema: v13
        index:
          prefix: index_
          period: 24h

# Resource allocation
resources:
  read:
    requests:
      cpu: 500m
      memory: 1Gi
    limits:
      cpu: 2
      memory: 4Gi
  write:
    requests:
      cpu: 500m
      memory: 2Gi  
    limits:
      cpu: 2
      memory: 8Gi
```

**3. Roll out in stages**
```bash
# 1. Deploy the read components first
helm upgrade loki grafana/loki \
  -f loki-simple-scalable-values.yaml \
  --set read.replicas=2

# 2. Deploy the write components  
helm upgrade loki grafana/loki \
  -f loki-simple-scalable-values.yaml \
  --set write.replicas=3
```

## Troubleshooting case: multi-tenancy 401 errors

### The problem

While running Loki in single-tenant mode, you can hit 401 Unauthorized errors like the following.

```bash
# Example error log
level=warn ts=2025-09-10T10:30:00.000Z caller=middleware.go msg="error authenticating request" err="no tenant ID found"

# Fluent Bit error
[2025/09/10 10:30:00] [error] [output:loki:loki.0] HTTP status=401
```

### Root cause

```yaml
# When the Loki configuration sets auth_enabled: false
auth_enabled: false  # Single-tenant mode
```

In single-tenant mode the `fake` tenant is used by default, but if the client does not send the appropriate header, an authentication error occurs.

### Fixes

**Option 1: add the header in the Fluent Bit configuration**
```conf
# fluent-bit.conf
[OUTPUT]
    Name        loki
    Match       *
    Host        loki-gateway.monitoring.svc.cluster.local
    Port        80
    Http_User   
    Http_Passwd 
    # Add the header for single-tenant mode
    header      X-Scope-OrgID fake
    uri         /loki/api/v1/push
    format      json
    labels      job=fluent-bit
```

**Option 2: inject the header at an NGINX proxy**
```nginx
# nginx.conf
server {
    listen 80;
    server_name loki-proxy.monitoring.local;
    
    location /loki/api/v1/push {
        # Add the default header for single-tenant
        proxy_set_header X-Scope-OrgID fake;
        proxy_pass http://loki-backend:3100;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
    
    location /loki/api/v1/query {
        proxy_set_header X-Scope-OrgID fake;
        proxy_pass http://loki-backend:3100;
    }
}
```

**Option 3: Grafana Agent/Alloy configuration**
```yaml
# agent.yaml
loki.write "default" {
  endpoint {
    url = "http://loki-gateway.monitoring.svc.cluster.local/loki/api/v1/push"
    
    # Set the single-tenant header
    headers = {
      "X-Scope-OrgID" = "fake"
    }
  }
}
```

### Verification

After setting the header, you can confirm that everything works with the following commands.

```bash
# Test with a direct API call
curl -X POST \
  -H "Content-Type: application/json" \
  -H "X-Scope-OrgID: fake" \
  -d '{"streams": [{"stream": {"job": "test"}, "values": [["1694000000000000000", "test log message"]]}]}' \
  http://loki-gateway.monitoring.svc.cluster.local/loki/api/v1/push

# Query test
curl -G \
  -H "X-Scope-OrgID: fake" \
  --data-urlencode 'query={job="test"}' \
  --data-urlencode 'limit=10' \
  http://loki-gateway.monitoring.svc.cluster.local/loki/api/v1/query
```

## Performance tuning tips

### 1. Indexing strategy

```yaml
# An efficient label layout
# Good example
{job="api-server", environment="production", region="us-west-2"}

# Example to avoid (high cardinality)
{job="api-server", request_id="12345678-1234-1234-1234-123456789012"}
```

### 2. Tuning chunk settings

```yaml
# loki-config.yaml
ingester:
  max_chunk_age: 1h          # maximum time a chunk is kept
  chunk_target_size: 1572864 # 1.5MB target size
  chunk_block_size: 262144   # 256KB block size
```

### 3. Monitoring memory usage

```promql
# Query for monitoring Loki memory usage
container_memory_usage_bytes{pod=~"loki-.*"}

# Monitor the number of series per ingester  
loki_ingester_memory_series
```

## Conclusion

Choosing a Loki deployment mode is a trade-off between log throughput and operational complexity.

- **20GB/day or less**: monolithic mode
- **20GB to several TB/day**: Simple Scalable mode (recommended)  
- **Several TB/day or more**: microservices mode

When you move to Simple Scalable mode, what matters is securing stability through a staged rollout and enough testing, and configuring the multi-tenancy settings correctly so that authentication errors do not occur.
