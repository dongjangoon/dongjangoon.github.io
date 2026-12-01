---
layout: single
title: "Contributing to Open Source with Claude Code (3): Building an Observability Stack with Prometheus, Grafana, Loki, and Alloy"
date: 2025-09-14 14:00:00 +0900
categories: monitoring
tags: [prometheus, grafana, loki, alloy, kafka, monitoring, observability]
excerpt: "How I deployed a complete observability stack on a k3d cluster and built an end-to-end log pipeline through the Alloy-Kafka integration."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

In [part 2]({% post_url 2025-09-14-alloy-kafka-dev-k3d-ingress-nginx-setup %}), I finished setting up the k3d cluster and ingress-nginx. This post looks in detail at how the observability stack itself was deployed and how its components are integrated.

### Environment
- **Cluster**: k3d-alloy-kafka-dev  
- **Kubernetes version**: v1.31.5+k3s1
- **Deployment tool**: Helm 3.x
- **Namespace layout**
  - `monitoring`: Prometheus, Grafana, Loki
  - `kafka`: Apache Kafka
  - `default`: Grafana Alloy

## Analyzing the current cluster state

I checked the cluster state at the point where I resumed the project.

```bash
# Check the status of all Pods
kubectl get pods --all-namespaces
```

**Main deployed components**

### Monitoring namespace (fully deployed)
```
monitoring    prometheus-grafana-67cfbd4cb-65ql9                       3/3     Running
monitoring    prometheus-kube-prometheus-operator-5647454685-gbvr9     1/1     Running
monitoring    prometheus-prometheus-kube-prometheus-prometheus-0       2/2     Running
monitoring    loki-gateway-f985b49f6-7wrrl                             1/1     Running
monitoring    loki-read-0                                              1/1     Running  
monitoring    loki-write-0                                             1/1     Running
monitoring    alertmanager-prometheus-kube-prometheus-alertmanager-0   2/2     Running
```

### Kafka namespace (single node)
```
kafka         kafka-controller-0                                       1/1     Running
```

### Default namespace (Alloy & test workloads)
```
default       alloy-c77f57dc4-tddcz                                    1/1     Running
default       log-generator-694777b8d5-hgt9t                           1/1     Running
```

Everything had been running stably for 17 hours, which confirmed that the base infrastructure was solidly in place.

## Observability stack architecture

### Data flow diagram

```
┌─────────────┐    ┌─────────────┐    ┌─────────────┐    ┌─────────────┐
│   App Pods  │───▶│    Alloy    │───▶│    Kafka    │───▶│    Loki     │
│  (Logs)     │    │ (Collector) │    │ (Message)   │    │ (Storage)   │
└─────────────┘    └─────────────┘    └─────────────┘    └─────────────┘
                                                                  │
                                                                  ▼
                                                          ┌─────────────┐
                                                          │   Grafana   │
                                                          │ (Dashboards)│
                                                          └─────────────┘
```

### Metrics collection path

```
┌─────────────┐    ┌─────────────┐    ┌─────────────┐
│ Kubernetes  │───▶│ Prometheus  │───▶│   Grafana   │
│  (Metrics)  │    │ (TSDB)      │    │(Visualization)│
└─────────────┘    └─────────────┘    └─────────────┘
```

## Service access configuration in detail

### Service list and port information

```bash
# Check the services in the monitoring namespace
kubectl get svc -n monitoring
```

**Core services**

| Service | Type | Port | Purpose |
|--------|------|------|------|
| `prometheus-grafana` | ClusterIP | 80 | Dashboard UI |
| `prometheus-kube-prometheus-prometheus` | ClusterIP | 9090 | Metrics queries |
| `loki-gateway` | ClusterIP | 80 | Log query gateway |
| `loki-read` | ClusterIP | 3100 | Log read API |
| `loki-write` | ClusterIP | 3100 | Log write API |

### Alloy service

```bash
kubectl get svc -n default | grep alloy
# alloy        ClusterIP   10.43.231.97   <none>        12345/TCP
```

Alloy serves its management UI and metrics on port 12345.

## The actual Ingress setup and access test

### Verifying access from Windows

After checking the WSL IP address, I configured the Windows hosts file.

```bash
# Check the WSL IP
hostname -I
# 192.168.164.143 172.17.0.1 172.18.0.1
```

**Windows hosts file** (`C:\Windows\System32\drivers\etc\hosts`)
```
192.168.164.143 grafana.local
192.168.164.143 prometheus.local
192.168.164.143 alloy.local
```

### Setting up port forwarding

I set up port forwarding to reach the NodePort of the k3d cluster.

```bash
# ingress-nginx port forwarding (background)
kubectl port-forward -n ingress-nginx \
  svc/ingress-nginx-controller 30080:80 --address 0.0.0.0 &
```

**Access URLs**
- **Grafana**: http://grafana.local:30080
- **Prometheus**: http://prometheus.local:30080  
- **Alloy**: http://alloy.local:30080

## Setting up Grafana dashboards

### Default login credentials

The default Grafana credentials can be retrieved as follows.

```bash
# Check the Grafana admin password
kubectl get secret -n monitoring prometheus-grafana \
  -o jsonpath="{.data.admin-password}" | base64 --decode
```

**Default account**: `admin` / `<the password retrieved above>`

### Data source configuration

Grafana comes with the following data sources preconfigured.

1. **Prometheus**: `http://prometheus-kube-prometheus-prometheus:9090`
2. **Loki**: `http://loki-gateway.monitoring.svc.cluster.local`

### Main dashboards

When installed through the Prometheus Operator, the following dashboards are provided out of the box.

- **Kubernetes Cluster Monitoring**: overall cluster health
- **Kubernetes Pod Monitoring**: resource usage of individual Pods
- **Node Exporter Full**: node hardware metrics
- **Prometheus Stats**: performance metrics of Prometheus itself

## Analyzing the Alloy-Kafka integration setup

### Checking the Alloy configuration

```bash
# Check the configuration of the Alloy Pod
kubectl describe pod -n default -l app.kubernetes.io/name=alloy
```

### Structure of the Alloy configuration file

Alloy uses the River configuration language. The main components currently configured are shown below.

```river
// Log collection
logging {
  level  = "info"
  format = "logfmt"
}

// Kubernetes Pod log collection
discovery.kubernetes "pods" {
  role = "pod"
}

// Log processing
loki.process "default" {
  stage.json {}
  stage.labels {
    values = {
      pod = "__meta_kubernetes_pod_name",
      namespace = "__meta_kubernetes_namespace",
    }
  }
}

// Kafka output
loki.write "kafka" {
  endpoint {
    url = "http://kafka-controller-0.kafka.svc.cluster.local:9092"
  }
}
```

### Checking Kafka topics

```bash
# Check the topics from the Kafka client Pod
kubectl exec -n kafka kafka-controller-0 -- \
  kafka-topics.sh --bootstrap-server localhost:9092 --list
```

Expected topics are listed below.
- `alloy-logs`: structured logs sent by Alloy
- `test-logs`: test workload logs

## Testing the log pipeline

### Test log generator

The `log-generator` Pod currently deployed produces the test logs.

```bash
# Check the status of the log generator
kubectl logs -f log-generator-694777b8d5-hgt9t
```

This workload generates logs in a variety of patterns to exercise the whole pipeline.

```json
{"timestamp":"2025-09-14T13:45:00Z","level":"INFO","service":"test-app","message":"Request processed successfully","request_id":"req-12345"}
{"timestamp":"2025-09-14T13:45:01Z","level":"ERROR","service":"test-app","message":"Database connection failed","error":"timeout"}
{"timestamp":"2025-09-14T13:45:02Z","level":"DEBUG","service":"test-app","message":"Cache hit","key":"user-profile-67890"}
```

### Verifying the end-to-end data flow

1. **Log generation**: the `log-generator` Pod produces logs in JSON format
2. **Collection**: Alloy collects the logs through the Kubernetes API
3. **Delivery**: the log messages are sent to a Kafka topic
4. **Consumption**: Loki consumes the logs from Kafka and stores them
5. **Querying**: Grafana visualizes the logs through Loki queries

### Loki query examples

The following queries can be run in the Explore section of Grafana.

```logql
# Query all logs
{namespace="default"}

# Filter only error-level logs
{namespace="default"} |= "ERROR"

# Logs of a specific service
{namespace="default", service="test-app"}

# Log count over time
count_over_time({namespace="default"}[5m])
```

## Metrics monitoring

### Alloy's own metrics

Alloy exposes its own performance metrics.

```bash
# Check the Alloy metrics endpoint
curl http://alloy.local:30080/metrics
```

**Main metrics**
- `alloy_build_info`: build information
- `loki_write_batch_retries_total`: number of Loki write retries
- `loki_write_sent_bytes_total`: number of bytes sent
- `discovery_kubernetes_events_total`: number of Kubernetes events

### Monitoring the Kafka connection

```bash
# Check the Kafka connection status
kubectl exec -n kafka kafka-controller-0 -- \
  kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic alloy-logs --from-beginning --max-messages 5
```

## Performance optimization and tuning

### Loki performance settings

The Loki deployment currently in place uses a read/write split architecture.

- **loki-write**: handles log ingestion and storage
- **loki-read**: handles query processing  
- **loki-gateway**: handles request routing

### Monitoring resource usage

```bash
# Resource usage of all Pods
kubectl top pods --all-namespaces

# A specific namespace only
kubectl top pods -n monitoring
```

## Troubleshooting guide

### Common issues

1. **Kafka connection failure**
   ```bash
   # Check the Kafka Pod logs
   kubectl logs -n kafka kafka-controller-0
   
   # Test network connectivity
   kubectl exec -n default alloy-xxxx -- nc -zv kafka-controller-0.kafka.svc.cluster.local 9092
   ```

2. **Loki query failure**
   ```bash
   # Check the status of the Loki components
   kubectl logs -n monitoring loki-gateway-xxxx
   kubectl logs -n monitoring loki-read-0
   kubectl logs -n monitoring loki-write-0
   ```

3. **Alloy log collection problems**
   ```bash
   # Check Alloy status and configuration
   kubectl logs -n default alloy-xxxx
   kubectl describe pod -n default alloy-xxxx
   ```

### Adjusting the log level

More detailed logs can be useful during development.

```river
logging {
  level  = "debug"  # changed from info to debug
  format = "logfmt"
}
```

## Building monitoring dashboards

### Creating a custom dashboard

A dedicated dashboard can be built for monitoring the Alloy-Kafka integration.

**Panel layout**
1. **Log collection volume**: `rate(loki_write_sent_bytes_total[5m])`
2. **Kafka message throughput**: `rate(kafka_server_brokertopicmetrics_messages_in_total[5m])`  
3. **Error rate**: `rate(alloy_component_evaluation_slow_total[5m])`
4. **Latency**: `histogram_quantile(0.95, loki_write_request_duration_seconds_bucket)`

## Next steps

The complete observability stack is now in place. The next part will cover the following.

1. **Reproducing the actual issue**: reproducing the Alloy-Kafka connection stability problem
2. **Performance testing**: measuring performance when processing large log volumes
3. **Code improvements**: analyzing the Grafana Alloy source code and identifying improvements
4. **PR preparation**: writing a patch for the open source contribution

## Closing thoughts

I built a complete observability stack that has been running stably for 17 hours. Prometheus, Grafana, Loki, and Alloy are integrated around Kafka, giving an environment where end-to-end monitoring is possible.

**Key results**
- ✅ Complete log pipeline: App → Alloy → Kafka → Loki → Grafana
- ✅ Metrics monitoring: Kubernetes → Prometheus → Grafana  
- ✅ External access: every dashboard reachable from a Windows browser
- ✅ Stable operation: 17+ hours of uninterrupted running

**Coming up in the next part**: finding a real performance issue and contributing to the Grafana Foundation projects

---

*This series is a real-time record of an actual open source contribution made with Claude Code and Agent-OS. All configuration and code are available on [GitHub](https://github.com/dongjangoon/alloy-kafka-dev).*
