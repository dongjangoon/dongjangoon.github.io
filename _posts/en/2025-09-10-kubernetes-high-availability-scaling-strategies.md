---
layout: single
title: "High Availability and Stability in Kubernetes: HPA, PDB, and Scaling Strategies"
date: 2025-09-10 00:00:00 +0000
last_modified_at: 2025-09-14
categories: kubernetes
tags: [kubernetes, hpa, pdb, scaling, high-availability, cluster-autoscaler]
excerpt: "A detailed look, based on hands-on experience, at high availability and stable scaling strategies for production Kubernetes using HPA, PDB, and Cluster Autoscaler."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

# High Availability and Stability in Kubernetes: HPA, PDB, and Scaling Strategies

One of the most important things in a production Kubernetes environment is **the stability and availability of the service**. The point is to keep the service running through traffic spikes and node failures. In this post I cover an end-to-end high availability strategy built on HPA (Horizontal Pod Autoscaler), PDB (PodDisruptionBudget), and Cluster Autoscaler, from an operator's point of view.

<!--more-->

## Understanding the core components

### HPA (Horizontal Pod Autoscaler)
A controller that **automatically adjusts the number of Pods** based on metrics such as CPU and memory. It adds Pods when traffic grows and removes them when traffic drops, which maximizes resource efficiency. It can also be configured with custom metrics.

### PDB (PodDisruptionBudget)
It guarantees service availability by **limiting the number of Pods that can be disrupted at the same time** during cluster maintenance or node upgrades. For example, you can require that at least 3 out of 5 Pods are always running.

### Cluster Autoscaler
It **automatically adjusts the number of nodes in the cluster** when there are not enough nodes to schedule Pods on, or when node utilization is low. Where HPA works at the Pod level, Cluster Autoscaler handles autoscaling at the infrastructure level.

## Architecture overview

The core components of a highly available Kubernetes cluster are shown below.

```
┌─────────────────────────────────────────────────────────────┐
│                    Cluster Level                           │
│  ┌─────────────────┐    ┌─────────────────┐                │
│  │ Cluster         │    │ Node            │                │
│  │ Autoscaler      │◄──►│ Autoscaler      │                │
│  └─────────────────┘    └─────────────────┘                │
└─────────────────────────────────────────────────────────────┘
           │                            │
           ▼                            ▼
┌─────────────────────────────────────────────────────────────┐
│                    Node Level                              │
│  ┌─────────────────┐    ┌─────────────────┐                │
│  │ Resource        │    │ Pod             │                │
│  │ Management      │    │ Distribution    │                │
│  └─────────────────┘    └─────────────────┘                │
└─────────────────────────────────────────────────────────────┘
           │                            │
           ▼                            ▼
┌─────────────────────────────────────────────────────────────┐
│                    Pod Level                               │
│  ┌─────────────────┐    ┌─────────────────┐                │
│  │ HPA             │◄──►│ PDB             │                │
│  │ (Scale Out/In)  │    │ (Disruption)    │                │
│  └─────────────────┘    └─────────────────┘                │
└─────────────────────────────────────────────────────────────┘
```

## 1. Optimizing HPA (Horizontal Pod Autoscaler)

### Resource-based HPA strategy

These are HPA configuration principles that have held up in production.

**Autoscaling between 3 and 35 Pods with thresholds of 60% CPU and 65% memory**

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: production-app-hpa
  namespace: production
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: production-app
  minReplicas: 3                    # Guarantees minimum availability
  maxReplicas: 35                   # Upper bound derived from the resource calculation
  metrics:
  - type: Resource
    resource:
      name: cpu
      target:
        type: Utilization
        averageUtilization: 60      # Set with the 70% node limit in mind
  - type: Resource
    resource:
      name: memory
      target:
        type: Utilization
        averageUtilization: 65      # Memory is set slightly higher
  behavior:                         # Controls scaling behavior
    scaleDown:
      stabilizationWindowSeconds: 300
      policies:
      - type: Percent
        value: 50
        periodSeconds: 60
    scaleUp:
      stabilizationWindowSeconds: 60
      policies:
      - type: Percent
        value: 100
        periodSeconds: 30
```

### How to calculate resources in practice

**Example cluster spec**
- Total capacity: 128 cores, 512GB
- 70% utilization limit: 89.6 cores, 358.4GB
- Resources per Pod: 2 cores, 8GB
- Theoretical maximum: 44 Pods
- **With a safety margin: HPA max of 35** (to account for system Pods)

**Resource requests and limits of 1.5 CPU and 6-8GB of memory per Pod**

```yaml
# Deployment resource settings
resources:
  requests:
    memory: "6Gi"           # Based on actual usage
    cpu: "1500m"
  limits:
    memory: "8Gi"           # Includes a buffer
    cpu: "2000m"
```

### Scaling strategy for GPU workloads

Special considerations for AI/ML workloads

- The configuration below is an example
- The settings themselves are similar, though. Only GPU services should be deployed on GPU nodes, so nodeSelector, taints, and tolerations are required.

**ML service deployment configured for GPU-only node scheduling and resource spreading**

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: ml-training-service
  namespace: ml-workloads
spec:
  replicas: 2
  template:
    spec:
      # Schedule only on GPU nodes
      nodeSelector:
        workload-type: ai-ml
        gpu-memory-gb: "32"
      
      # Tolerations for GPU nodes
      tolerations:
      - key: nvidia.com/gpu
        operator: Exists
        effect: NoSchedule
      - key: gpu-workload
        operator: Equal
        value: "true"
        effect: NoSchedule
      
      # Constraint for even spreading
      topologySpreadConstraints:
      - maxSkew: 1
        topologyKey: accelerator-type
        whenUnsatisfiable: ScheduleAnyway
        labelSelector:
          matchLabels:
            accelerator-type: gpu
      
      containers:
      - name: ml-training
        image: tensorflow/tensorflow:2.13.0-gpu
        resources:
          requests:
            memory: "8Gi"
            cpu: "2000m"
            nvidia.com/gpu: 1
          limits:
            memory: "16Gi"
            cpu: "4000m"
            nvidia.com/gpu: 1
```

## 2. Guaranteeing availability with PDB (PodDisruptionBudget)

### PDB configuration patterns

**1. Highly available web application**

**A PDB that keeps at least 2 out of 5 Pods running at all times**

```yaml
apiVersion: policy/v1
kind: PodDisruptionBudget
metadata:
  name: web-app-pdb
  namespace: production
spec:
  minAvailable: 2           # Always keep at least 2 Pods
  selector:
    matchLabels:
      app: web-app
---
# Corresponding Deployment
apiVersion: apps/v1
kind: Deployment
metadata:
  name: web-app
spec:
  replicas: 5               # Comfortably larger than the PDB minAvailable
```

**2. Percentage-based PDB**

**A percentage-based PDB that always keeps at least 75% of all Pods**

```yaml
apiVersion: policy/v1
kind: PodDisruptionBudget
metadata:
  name: api-server-pdb
spec:
  minAvailable: 75%         # Keep at least 75%
  selector:
    matchLabels:
      tier: api-server
```

**3. PDB for a StatefulSet**

```yaml
apiVersion: policy/v1
kind: PodDisruptionBudget
metadata:
  name: database-pdb
spec:
  maxUnavailable: 1         # Restart only one at a time
  selector:
    matchLabels:
      app: postgresql
```

### Tuning HPA and PDB to work together

```yaml
# HPA settings
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: web-hpa
spec:
  minReplicas: 3
  maxReplicas: 10
  
---
# Corresponding PDB settings
apiVersion: policy/v1
kind: PodDisruptionBudget
metadata:
  name: web-pdb
spec:
  minAvailable: 2           # Set lower than the HPA minReplicas (3)
  selector:
    matchLabels:
      app: web
```

### What should you watch out for when using PDB and HPA together?

The PDB's `minAvailable` must be set lower than the HPA's `minReplicas`. If the two are equal, a rolling update has no room to create new Pods and can stall. As in the example above, when the HPA minReplicas is 3, setting the PDB minAvailable to 2 is the safe choice.

**⚠️ PDB configuration caveats**

```yaml
# ❌ Dangerous setting (can deadlock)
replicas: 3
minAvailable: 3             # Rolling updates are impossible

# ✅ Safe setting
replicas: 5
minAvailable: 3             # Availability is guaranteed during updates too
```

## 3. Operating Cluster Autoscaler

### Tuning the default settings

| Setting | Recommended value | Reason |
|-----------|---------|------|
| Minimum node count | 3 | Spread across multiple AZs |
| Maximum node count | 10 | Cost control |
| Resource utilization threshold | 50% | Scale down with headroom |
| Time utilization must stay below the threshold | 10 minutes | Accounts for traffic patterns |
| Scale-down delay after scale-up | 10 minutes | Wait for Pods to stabilize |

### Conditions for adding and removing nodes

**Conditions for adding a node**
- No node is available for a Pod to be scheduled on
- Current node count < maximum node count

**Conditions for removing a node**
- Node resource utilization stays at or below the threshold (50%) for 10 minutes
- Current node count > minimum node count

**Conditions that exclude a node from removal**
- Pods constrained by a PodDisruptionBudget
- Pods in the kube-system namespace
- Pods that use local storage
- Pods pinned to a specific node by a nodeSelector

### When does Cluster Autoscaler not remove a node?

The most common reason is that the node holds Pods protected by a PDB, or system Pods. A node is also excluded from scale-down if it has Pods that use local volumes or DaemonSet Pods. When scale-down is not happening, check the cluster-autoscaler logs with `kubectl logs`.

### Monitoring and alerting

```yaml
groups:
- name: cluster-autoscaling
  rules:
  - alert: ClusterAutoscalerDown
    expr: up{job="cluster-autoscaler"} == 0
    for: 5m
    labels:
      severity: critical
    annotations:
      summary: "Cluster Autoscaler is down"
      
  - alert: NodeUtilizationHigh
    expr: (1 - node_memory_available_bytes/node_memory_total_bytes) > 0.7
    for: 5m
    labels:
      severity: warning
    annotations:
      summary: "Node memory utilization is high"
      
  - alert: TooManyPendingPods
    expr: kube_pod_status_phase{phase="Pending"} > 5
    for: 2m
    labels:
      severity: critical
    annotations:
      summary: "Too many pods in Pending state"
      
  - alert: NodeScaleUpFailed
    expr: increase(cluster_autoscaler_failed_scale_ups_total[10m]) > 0
    for: 1m
    labels:
      severity: warning
    annotations:
      summary: "Node scale up has failed"
```

### Operational commands

```bash
# List scaling events
kubectl get events --field-selector reason="TriggeredScaleUp" -A
kubectl get events --field-selector reason="ScaleDown" -A

# Check Cluster Autoscaler status
kubectl get configmap cluster-autoscaler-status -n kube-system -o yaml

# Check resource utilization per node
kubectl top nodes

# List Pods in Pending state
kubectl get pods --field-selector=status.phase=Pending -A
```

## 4. Putting it all together

### Scaling scenario, stage by stage

**Stage 1: Traffic increase detected**
```
Normal traffic → CPU reaches 60% → HPA starts adding Pods
```

**Stage 2: Node resources run short**
```
Pods added → Pods go Pending → Cluster Autoscaler adds nodes
```

**Stage 3: Traffic decreases**
```
Traffic decreases → HPA removes Pods → Node utilization at or below 50% → Nodes removed
```

### Practical troubleshooting guide

**Problem 1: HPA does not scale**
```bash
# Check the metrics server
kubectl get apiservice v1beta1.metrics.k8s.io

# Check HPA status
kubectl describe hpa your-app-hpa

# Check resource utilization
kubectl top pods -n your-namespace
```

**Problem 2: Nodes are not scaled down**
```bash
# Check PDB status
kubectl get pdb -A

# Check Pod distribution on the node
kubectl get pods -o wide --field-selector spec.nodeName=node-name

# Check Cluster Autoscaler logs
kubectl logs -n kube-system deployment/cluster-autoscaler
```

## 5. Cost optimization considerations

### Maximizing resource efficiency

```yaml
# Efficient resource settings
resources:
  requests:                 # Set based on actual usage
    memory: "1Gi"
    cpu: "500m"
  limits:                   # Burst allowance
    memory: "2Gi"
    cpu: "1000m"
```

### Scaling cost analysis

- **HPA scale-up cost**: Cost is incurred as soon as Pods are added
- **Node scale-up cost**: Account for the provisioning time of a new node (2-5 minutes)
- **Scale-down timing**: Decide the best timing by analyzing traffic patterns

## Conclusion

High availability and stability in Kubernetes come down to **HPA, PDB, and Cluster Autoscaler working closely together**.

### Core principles
1. **Plan resources with headroom**: Apply thresholds of 70% for nodes and 60% for HPA
2. **Scale in stages**: Automatic expansion in the order Pods → nodes
3. **Availability first**: Guarantee a minimum service level with PDB
4. **Continuous monitoring**: Respond ahead of time based on alerts and metrics

### Operations checklist
- [ ] Confirm HPA metrics are being collected normally
- [ ] Verify that the PDB settings still allow updates
- [ ] Monitor Cluster Autoscaler events
- [ ] Review resource utilization thresholds periodically
- [ ] Analyze cost-performance optimization

In the next post I will cover **"Designing a Multi-Cluster Ingress Architecture for Kubernetes"**.
