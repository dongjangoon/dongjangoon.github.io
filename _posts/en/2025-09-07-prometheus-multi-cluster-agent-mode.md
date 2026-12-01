---
layout: single
title: "Prometheus Multi-Cluster Monitoring: Centralized Metric Collection with Agent Mode and Remote Write"
date: 2025-09-07 10:00:00 +0000
last_modified_at: 2026-02-18
categories: monitoring
tags: [prometheus, multi-cluster, agent-mode, remote-write, observability]
excerpt: "How I built a centralized metric collection architecture for a multi-cluster environment using Prometheus Agent mode and Remote Write."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

# Prometheus Multi-Cluster Monitoring: Centralized Metric Collection with Agent Mode and Remote Write

As multi-cluster Kubernetes environments have become common, managing the metrics of every cluster from one central place has become an important problem. In this post I share how I built an efficient multi-cluster monitoring architecture using Prometheus Agent mode and Remote Write.

## Architecture overview

### Traditional Federation vs. Agent mode

With traditional Prometheus Federation, a central Prometheus scrapes the Prometheus server in each cluster. Agent mode has the following advantages over that approach.

- **Lower resource usage**: The Agent has no query engine and no storage, so it only collects and forwards metrics
- **Real-time data delivery**: Metrics are sent immediately through Remote Write
- **Simple network setup**: One-way communication simplifies the security policy

### The architecture I built

```
┌─────────────┐    Remote Write     ┌─────────────┐
│ Cluster 2   │ ─────────────────► │ Cluster 1   │
│ (Agent)     │                    │ (Central)   │
│             │                    │             │
│ Prometheus  │                    │ Prometheus  │
│ Agent Mode  │                    │ Server Mode │
└─────────────┘                    └─────────────┘
```

## Implementation settings

### Central Prometheus settings (Cluster 1)

The central cluster enables the Remote Write Receiver so that it can accept metrics from the Agent.

```yaml
# Central Prometheus settings
prometheus:
  prometheusSpec:
    # Enable the Remote Write Receiver
    enableRemoteWriteReceiver: true
    
    # External labels to tell clusters apart
    externalLabels:
      cluster: "cluster1"
      prometheus_instance: "central-prometheus"
    
    # Relabel per cluster
    scrapeClasses:
      - default: true
        name: cluster-relabeling
        relabelings:
          - sourceLabels: [ __name__ ]
            regex: (.*)
            targetLabel: cluster
            replacement: cluster1
            action: replace

# Enable Grafana multi-cluster dashboards
grafana:
  sidecar:
    dashboards:
      multicluster:
        global:
          enabled: true
```

### Agent Prometheus settings (Cluster 2)

The remote cluster runs in Agent mode and is responsible only for collecting and forwarding metrics.

```yaml
nameOverride: "prometheus-agent"
fullnameOverride: "prometheus-agent"

prometheus:
  enabled: true
  prometheusSpec:
    # Agent mode
    mode: "Agent"
    replicas: 1
    
    # Scrape interval (set shorter than the central one to avoid losing metrics)
    scrapeInterval: "30s"
    evaluationInterval: "30s"
    scrapeTimeout: "10s"
    
    # External labels that identify the cluster
    externalLabels:
      cluster: "cluster2"
      environment: "test"
      prometheus_type: "agent"
      prometheus_instance: "agent"
    
    # Remote Write settings
    remoteWrite:
    - url: "http://172.28.139.113:30090/api/v1/write"
    
    # Minimal storage (temporary buffer)
    storageSpec:
      volumeClaimTemplate:
        metadata:
          name: prometheus-agent-storage
        spec:
          storageClassName: local-path
          accessModes: ["ReadWriteOnce"]
          resources:
            requests:
              storage: 5Gi
    
    # Short retention (in case Remote Write fails)
    retention: "2h"
    
    resources:
      requests:
        memory: "512Mi"
        cpu: "200m"
      limits:
        memory: "1Gi"
        cpu: "300m"

# Disable components that Agent mode does not need
grafana:
  enabled: false
alertmanager:
  enabled: false
defaultRules:
  create: false

# Keep the components that produce metrics enabled
nodeExporter:
  enabled: true
kubeStateMetrics:
  enabled: true
```

## Key design considerations

### 1. Data durability and reliability

Local storage is very limited in Agent mode, so I set it up as follows.

- **Short retention**: Set to 2 hours so that it acts as a temporary buffer when Remote Write fails
- **Minimal storage**: Set to 5Gi to keep resource usage low
- **Frequent delivery**: Scraping every 30 seconds minimizes the risk of data loss

### 2. Metric labeling strategy

The most important thing in a multi-cluster environment is to make the origin of every metric unambiguous.

```yaml
externalLabels:
  cluster: "cluster2"           # Identifies the cluster
  environment: "test"           # Identifies the environment
  prometheus_type: "agent"      # Prometheus type
  prometheus_instance: "agent"  # Identifies the instance
```

### 3. Network optimization

Remote Write uses HTTP/HTTPS, which brings the following properties.

- **One-way communication**: Only the Agent → Central direction is needed
- **Firewall friendly**: Uses ordinary HTTP ports
- **Compression support**: Compression is on by default, which saves bandwidth

## Experience in operation

### Advantages

#### 1. Much better resource efficiency
Agent mode saves a significant amount of resources compared with the regular Prometheus Server mode. These are the results I measured in a real operating environment.
- **Memory usage**: 2GB before → 512MB (about 75% saved)
- **CPU usage**: 1vCPU before → 200m (about 80% saved)
- **Disk I/O**: Close to 0, because there is no query engine and no long-term storage

The reason is that each cluster does not run the full Prometheus stack and works with the metric collection and forwarding functions alone.

#### 2. Far less operational complexity
The complexity of managing Grafana, Alertmanager, and dashboards separately in every cluster of a multi-cluster environment goes away.
- **Centralized dashboards**: The metrics of every cluster are managed in a single Grafana
- **Unified alerting policy**: Alertmanager settings are managed only in the central cluster
- **Consistent visualization**: Comparing and correlating metrics across clusters becomes easy

#### 3. Real-time delivery and data consistency
Unlike the pull-based collection of Federation, push-based Remote Write offers the following.
- **Immediate delivery**: Metrics are sent every 30 seconds, which is close to real time
- **Data integrity**: A cluster label is attached to every metric automatically, so the origin is clear
- **Network friendly**: Being based on HTTP/HTTPS, it fits corporate firewall policies

#### 4. Scalability and maintainability
Adding a new cluster works as follows.
- **Simple setup**: Deploying the Agent mode values.yaml is enough to integrate it right away
- **Automation friendly**: Template-based deployment from a GitOps pipeline is possible
- **Version control**: Settings are managed consistently through the Helm Chart

### Caveats

#### 1. Network dependency and a single point of failure
The biggest risk of the Remote Write approach is a failed network connection.
- **Metric loss**: During a network outage, data is lost permanently once the 2-hour retention has passed
- **Bandwidth usage**: Large clusters generate a considerable amount of network traffic
- **Central dependency**: If the Central Prometheus fails, the whole monitoring system stops

**Mitigation**
```yaml
# Queue settings that improve resilience to network failures
queueConfig:
  maxSamplesPerSend: 1000      # Samples sent per request
  maxShards: 10                # Number of concurrent send threads
  capacity: 10000              # Larger queue capacity
  batchSendDeadline: 5s        # Wait time before a batch is sent
  maxRetries: 3                # Number of retries
  minBackoff: 30ms             # Minimum retry interval
  maxBackoff: 100ms            # Maximum retry interval
```

#### 2. Limits of local debugging
The query API is disabled in Agent mode, so the following are not possible.
- **Checking metrics on the spot**: The state of metrics cannot be checked directly in each cluster
- **Local troubleshooting**: Live queries through the Prometheus UI are not available
- **Validating configuration**: Errors in ServiceMonitor and PodMonitor settings are hard to notice right away

**Workarounds**
```bash
# Check the state through the Agent logs
kubectl logs -n monitoring prometheus-agent-0 | grep -E "(error|failed|retry)"

# Check the Remote Write delivery state
kubectl port-forward -n monitoring prometheus-agent-0 9091:9091
curl http://localhost:9091/metrics | grep prometheus_remote_storage
```

#### 3. Duplicate metrics and label collisions
Wrong labeling settings cause the following problems.
- **Clusters cannot be told apart**: If externalLabels is missing, the origin of a metric is unknown
- **Metrics overwritten**: Metrics with identical labels collide with each other
- **Cardinality explosion**: A wrong label setting makes the number of metrics surge

**Prevention**
```yaml
# Validation rules for required labels
writeRelabelConfigs:
- sourceLabels: [cluster]
  regex: ^$
  action: drop                 # Drop metrics that have no cluster label
- targetLabel: cluster_source
  replacement: "agent"         # State the metric origin explicitly
```

#### 4. Security considerations
A centralized architecture carries the following security risks.
- **Missing authentication**: No authentication on the Remote Write endpoint
- **Data leakage**: Metric data may be exposed on the network
- **Access control**: The data of every cluster is concentrated in the central system

**Hardening**
```yaml
remoteWrite:
- url: "https://central-prometheus:9090/api/v1/write"
  basicAuth:
    username:
      name: prometheus-remote-auth
      key: username
    password:
      name: prometheus-remote-auth
      key: password
  tlsConfig:
    serverName: "prometheus.internal"
    insecureSkipVerify: false
```

### Further optimization

In a production environment, the following settings are also worth considering.

```yaml
# Filter metrics to reduce network usage
writeRelabelConfigs:
- sourceLabels: [__name__]
  regex: 'up|kube_.*|node_.*|container_.*|prometheus_.*'
  action: keep
- sourceLabels: [__name__]
  regex: 'container_blkio_.*|container_memory_failures_.*'
  action: drop
- targetLabel: remote_cluster
  replacement: "cluster2"
```

## Conclusion

Multi-cluster monitoring with Prometheus Agent mode and Remote Write has many advantages over traditional Federation in terms of resource efficiency and operational complexity. It is an especially effective solution in environments with network restrictions between clusters or with limited resources.

That said, network stability and the single point of failure that comes with centralization have to be covered by a separate high-availability design. A real production environment needs detailed tuning such as security settings, metric filtering, and queue optimization, and with that tuning you can build a stable and efficient multi-cluster monitoring system.
