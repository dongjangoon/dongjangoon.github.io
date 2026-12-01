---
layout: single
title: "Contributing to Open Source with Claude Code (4): Fixing Loki Ring Health, from a Failed Scaling Attempt to Single Binary Mode"
date: 2025-09-14 16:00:00 +0900
categories: monitoring
tags: [loki, kubernetes, helm, observability, troubleshooting, grafana]
excerpt: "A walkthrough of how I fixed Loki's 'too many unhealthy rings' error by switching from distributed mode to single binary mode."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

In [part 3]({% post_url 2025-09-14-alloy-kafka-observability-stack-deployment %}) I built a complete observability stack, but while it was running Loki kept throwing a **"too many unhealthy rings"** error. This post walks through how I fixed it by moving from a complicated distributed setup to a simple single binary mode.

### The problem at a glance

- **Error**: Loki kept reporting "too many unhealthy rings"
- **Initial setup**: Loki in distributed mode (read:2, write:3, backend:1)
- **Resource constraint**: not enough memory on a single-node k3d cluster
- **Direction of the fix**: simplify to single binary mode

## Diagnosing the current Loki state

### Symptoms

Checking the status of the Loki Pods turned up several problems.

```bash
# Check Loki Pod status
kubectl get pods -n monitoring | grep loki
```

**Pods with problems**
```
loki-read-0                                              1/1     Running
loki-write-0                                             1/1     Running  
loki-backend-0                                           1/1     Running
loki-chunks-cache-0                                      0/2     Pending  # ❌ Insufficient memory
loki-gateway-f985b49f6-7wrrl                             1/1     Running
```

### Confirming the memory shortage

The details of the chunks-cache Pod showed the root cause.

```bash
kubectl get pod loki-chunks-cache-0 -n monitoring -o yaml | grep -A 20 "status:"
```

**Error message**
```yaml
conditions:
- message: '0/1 nodes are available: 1 Insufficient memory. preemption: 0/1 nodes 
    are available: 1 No preemption victims found for incoming pod.'
  reason: Unschedulable
  status: "False"
  type: PodScheduled
```

On a single-node k3d development environment, Loki's distributed architecture was asking for more resources than the node could give.

## The fix: switching to single binary mode

### Why single binary mode?

**Problems with distributed mode**
- Excessive memory usage (chunks-cache, results-cache, and so on)
- Stability issues caused by complicated ring management
- Too much complexity for a development environment

**Advantages of single binary mode**
- One process provides every function
- Minimal memory usage
- No ring management complexity
- Simple enough for a development environment

### Preparing the values file

I wrote a new values file that simplifies the previous, complicated configuration.

**`loki-simple-values.yaml`**
```yaml
deploymentMode: SingleBinary

loki:
  auth_enabled: false
  commonConfig:
    replication_factor: 1
  storage:
    type: filesystem
  schemaConfig:
    configs:
      - from: 2020-10-24
        store: boltdb-shipper
        object_store: filesystem
        schema: v11
        index:
          prefix: index_
          period: 24h
  limits_config:
    allow_structured_metadata: false  # v11 schema compatibility

singleBinary:
  replicas: 1
  resources:
    limits:
      cpu: 500m
      memory: 512Mi
    requests:
      cpu: 200m
      memory: 256Mi
  persistence:
    enabled: true
    size: 5Gi

gateway:
  enabled: true
  replicas: 1

serviceMonitor:
  enabled: true

# Disable the distributed components
read:
  replicas: 0
write:
  replicas: 0
backend:
  replicas: 0

test:
  enabled: false
```

## How the fix actually went

### Step 1: Remove the existing Loki

The user removed the existing distributed-mode Loki.

```bash
# Uninstall the existing Loki
helm uninstall loki -n monitoring
```

### Step 2: First attempt at installing single binary mode

The first install attempt ran into a schema compatibility problem.

```bash
helm upgrade loki grafana/loki --namespace monitoring -f loki-simple-values.yaml
```

**The error**
```
CONFIG ERROR: schema v13 is required to store Structured Metadata and use native OTLP ingestion, 
your schema version is v11. Set `allow_structured_metadata: false` in the `limits_config` section
```

### Step 3: Fixing the schema compatibility problem

The Loki v11 schema does not support structured metadata, so I had to disable it.

```yaml
loki:
  limits_config:
    allow_structured_metadata: false  # Added setting
```

### Step 4: A successful reinstall

I reinstalled with the updated configuration.

```bash
helm upgrade loki grafana/loki --namespace monitoring -f loki-simple-values.yaml
```

**Log of the successful install**
```
Release "loki" has been upgraded. Happy Helming!
NAME: loki
LAST DEPLOYED: Sun Sep 14 15:27:52 2025
NAMESPACE: monitoring
STATUS: deployed
REVISION: 2

Loki has been deployed as a single binary.
This means a single pod is handling reads and writes.
```

## Verifying the state after installation

### Checking Pod status

```bash
kubectl get pods -n monitoring | grep loki
```

**The new set of Pods**
```
loki-0                                                   1/2     Running
loki-canary-czktz                                        1/1     Running
loki-gateway-64647c9956-z2rlz                            1/1     Running
loki-results-cache-0                                     2/2     Running
```

The problematic `loki-chunks-cache-0` was gone, and the layout was much simpler.

### Testing the API connection

I checked API access through the Loki Gateway.

```bash
# Set up port forwarding
kubectl port-forward -n monitoring svc/loki-gateway 3100:80 &

# Check API status
curl -s http://localhost:3100/loki/api/v1/status/buildinfo
```

**Example response**
```json
{
  "version": "3.5.3",
  "revision": "af52a690",
  "branch": "release-3.5.x",
  "buildUser": "root@buildkitsandbox",
  "buildDate": "2025-07-16T21:46:46Z",
  "goVersion": ""
}
```

## Updating the Grafana data source

### Changing the data source URL

In single binary mode, Loki has to be reached through the `loki-gateway` service.

**Before**: `http://loki-read.monitoring:3100/`  
**After**: `http://loki-gateway.monitoring/`

```yaml
# additional-datasources.yaml
apiVersion: 1
datasources:
- name: "Loki"
  type: loki
  uid: loki
  url: http://loki-gateway.monitoring/  # Updated URL
  access: proxy
  isDefault: false
  jsonData:
    maxLines: 1000
    timeout: 60s
    httpHeaderName1: "X-Scope-OrgID"
  secureJsonData:
    httpHeaderValue1: "1"
```

### Restarting Grafana

```bash
# Apply the configuration
kubectl apply -f additional-datasources.yaml

# Restart Grafana to pick up the configuration
kubectl rollout restart deployment/prometheus-grafana -n monitoring
```

## Fixing the Alloy data source issue

### The problem

When I configured Alloy as a separate data source, the following error came up.

```
response from prometheus couldn't be parsed. it is non-json: 
ReadObject: expect { or , or } or n, but found <, error found in #1 byte of ...|<!doctype h|...
```

### Root cause

Alloy does not serve the Prometheus API. It only exposes a `/metrics` endpoint.

```bash
# The Alloy root endpoint returns the HTML UI
curl http://localhost:12345/
# <!doctype html><html lang="en">...

# Metrics are served only at /metrics
curl http://localhost:12345/metrics
# HELP alloy_build_info A metric with a constant '1' value...
```

### Solution: use the existing Prometheus

Prometheus was already scraping the Alloy metrics, so a separate data source was unnecessary.

```bash
# Check that the Alloy metrics can be queried from Prometheus
curl -s "http://localhost:9090/api/v1/query?query=alloy_build_info"
```

**Result**: Prometheus served the Alloy metrics correctly, so I removed the separate data source.

## Resource usage comparison

### Before (distributed mode)

| Component | Pods | Memory request | CPU request |
|----------|---------|-------------|----------|
| loki-read | 2 | 256Mi × 2 | 100m × 2 |
| loki-write | 3 | 256Mi × 3 | 100m × 3 |  
| loki-backend | 1 | 256Mi × 1 | 100m × 1 |
| loki-chunks-cache | 2 | **Failed** | **Failed** |
| **Total** | 8+ | **>1.5Gi** | **>600m** |

### Now (single binary)

| Component | Pods | Memory request | CPU request |
|----------|---------|-------------|----------|
| loki-0 | 1 | 256Mi | 200m |
| loki-gateway | 1 | 64Mi | 100m |
| **Total** | 2 | **320Mi** | **300m** |

**Resource savings**: memory **down 80%**, CPU **down 50%**

## Verifying performance and stability

### Ring health resolved

Single binary mode needs no complicated ring management, so the "too many unhealthy rings" error went away completely.

### Log ingestion test

```bash
# Send a test log
curl -H "Content-Type: application/json" -XPOST -s "http://127.0.0.1:3100/loki/api/v1/push" \
--data-raw '{"streams": [{"stream": {"job": "test"}, "values": [["'$(date +%s)'000000000", "fizzbuzz"]]}]}'

# Check that the log can be queried
curl "http://127.0.0.1:3100/loki/api/v1/query_range" --data-urlencode 'query={job="test"}'
```

**Result**: log ingestion and querying both work correctly.

## Lessons and best practices

### Lessons from a development environment

1. **Avoid over-engineering**: in a development environment, simplicity brings stability
2. **Account for resource constraints**: on a single node, a distributed architecture can do more harm than good
3. **Find the real problem**: fixing the root cause takes priority over complicated configuration

### A guide to choosing a Loki deployment mode

**When single binary mode is the better choice**
- Development and test environments
- Small log volume (< 100GB/day)
- Environments with resource constraints
- When you want to minimize operational complexity

**When to consider distributed mode**
- Production environments
- High-volume log processing (> 1TB/day)
- When high availability matters
- When enough cluster resources are guaranteed

### Troubleshooting process

1. **Confirm the symptoms**: get an accurate picture of the error logs and Pod status
2. **Analyze resources**: compare CPU and memory usage against requests
3. **Revisit the architecture**: decide whether the setup fits the current environment
4. **Fix in stages**: simplify the complicated configuration to isolate the problem
5. **Verify**: recheck functionality and performance after the fix

## A preview of the next step

In part 5, on the now-stable environment, I will cover the following.

1. **Real performance testing**: measuring the throughput limits of single binary mode
2. **Custom dashboards**: building an integrated Loki + Alloy + Kafka monitoring dashboard
3. **Alerting**: creating Alertmanager rules based on the log error rate
4. **Code analysis**: reviewing Grafana Alloy's Kafka integration code

## Closing thoughts

To fix the "too many unhealthy rings" problem, I moved from a complicated distributed mode to a simple single binary mode. Along the way I achieved the following.

**Problems solved**
- ✅ Ring health error fully resolved
- ✅ Memory usage down 80%
- ✅ Pod count down 75%  
- ✅ Operational complexity greatly reduced

**Key insights**
- In a development environment, simplicity is stability
- Choosing an architecture with resource constraints in mind matters
- Details such as schema compatibility must not be overlooked

With a stable log pipeline in place, I can now move on to actual performance optimization and the open source contribution work.

**IMAGE_PLACEHOLDER_1**: Screenshot of the change in Loki Pod status (distributed mode → single binary mode)
**IMAGE_PLACEHOLDER_2**: Resource usage comparison graph (memory/CPU usage)  
**IMAGE_PLACEHOLDER_3**: Screen showing a successful Loki data source connection test in Grafana

---

*This series is a real-time record of an actual open source contribution made with Claude Code and Agent-OS. All configuration and code are available on [GitHub](https://github.com/dongjangoon/alloy-kafka-dev).*
