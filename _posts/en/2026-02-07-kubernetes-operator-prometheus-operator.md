---
layout: single
title: "How Kubernetes Operators Work: A Deep Dive Using the Prometheus Operator"
date: 2026-02-07 11:00:00 +0900
categories: kubernetes
tags: [kubernetes, operator, crd, prometheus, custom-controller, informer, reconciliation, servicemonitor]
excerpt: "How does a Kubernetes Operator work? Using the Prometheus Operator as the example, this post walks through the internals, from how a CRD extends the API to the Informer architecture of a Custom Controller and the Reconcile loop."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

"Please deploy Prometheus on Kubernetes. 3 replicas, 15 days of retention, and monitoring should be applied automatically whenever a new service is added."

Implementing this requirement with only a Deployment and a ConfigMap gets complicated quickly. You have to edit scrape_config by hand, update the ConfigMap, and reload Prometheus, every single time. Once the number of services grows to 10 or 100, this becomes close to unmanageable.

A Kubernetes Operator solves this problem at the root. It encodes **"the knowledge of an expert who runs Prometheus servers"** into software, so the user only declares the desired state and the Operator takes care of the rest.

In this post I look at the structure of the two core concepts of the Operator pattern, the CRD and the Custom Controller, and then use the Prometheus Operator as an example to cover how it actually works in depth. The Informer architecture and the Reconciliation concept covered in [the resource creation flow in the previous post](/kubernetes/2026/02/07/kubernetes-resource-creation-flow) play a central role here as well.

## What is the Operator pattern?

### Limits of the built-in controllers

The previous post covered the core loop of Kubernetes.

```
Desired State (etcd) ←→ Reconciliation Loop ←→ Current State (cluster)
```

Built-in controllers such as the Deployment Controller and the ReplicaSet Controller manage **general-purpose resources** such as Pods and ReplicaSets. But **domain-specific operational logic** such as "run a Prometheus server with 3 replicas and automatically apply a particular ServiceMonitor configuration" cannot be expressed with the built-in controllers.

The Operator solves this problem.

```
┌────────────────────────────────────────────────────────────────────┐
│                 Operator = CRD + Custom Controller                 │
│                                                                    │
│  ┌────────────────────┐     ┌─────────────────────────────────┐    │
│  │  Custom Resource   │     │   Custom Controller             │    │
│  │  Definition (CRD)  │     │                                 │    │
│  │                    │     │  "A domain expert's operational │    │
│  │  "What you want"   │     │   knowledge, written as code"   │    │
│  │                    │     │                                 │    │
│  │  e.g. Prometheus   │     │  e.g. how to create the         │    │
│  │       replicas: 3  │     │       StatefulSet, Service,     │    │
│  │       retention: 7d│     │       ConfigMap, and Secret     │    │
│  │                    │     │       so that Prometheus runs   │    │
│  │                    │     │       with 3 replicas           │    │
│  └────────────────────┘     └─────────────────────────────────┘    │
└────────────────────────────────────────────────────────────────────┘
```

To borrow the definition from the official documentation, an Operator is **a software extension to Kubernetes that uses Custom Resources to manage applications and their components**. The point is to encode the knowledge of a human operator into software.

## CRD (Custom Resource Definition): extending the API

### The role of a CRD

A CRD extends the Kubernetes API by registering a **new resource type**. As soon as a CRD is registered, the API Server automatically creates RESTful endpoints for that resource.

```
Before the CRD is registered:
  GET /apis/monitoring.coreos.com/v1/prometheuses → 404 Not Found

After the CRD is registered:
  GET /apis/monitoring.coreos.com/v1/prometheuses → 200 OK
  POST, PUT, PATCH, DELETE are all available
```

This is possible because of the **API Aggregation Layer** of the API Server. When a CRD is registered, the API Server loads the schema of that resource into memory and dynamically creates the handlers that store it in and read it from etcd.

### Internal structure of a CRD

A CRD is itself a Kubernetes resource. Here is the structure of the `Prometheus` CRD, one of the CRDs the Prometheus Operator registers.

```yaml
apiVersion: apiextensions.k8s.io/v1
kind: CustomResourceDefinition
metadata:
  name: prometheuses.monitoring.coreos.com
spec:
  group: monitoring.coreos.com          # API group
  names:
    kind: Prometheus                     # resource type name
    listKind: PrometheusList
    plural: prometheuses                 # used in the URL path
    singular: prometheus
    shortNames: ["prom"]                 # enables kubectl get prom
  scope: Namespaced                      # namespace-scoped
  versions:
  - name: v1
    served: true                         # serve the API at this version
    storage: true                        # store in etcd at this version
    schema:
      openAPIV3Schema:                   # schema validation
        type: object
        properties:
          spec:
            type: object
            properties:
              replicas:
                type: integer
                minimum: 1
              retention:
                type: string
                pattern: "^[0-9]+(y|w|d|h|m|s)$"
              serviceMonitorSelector:
                type: object
                properties:
                  matchLabels:
                    type: object
                    additionalProperties:
                      type: string
    additionalPrinterColumns:            # kubectl get output columns
    - name: Version
      type: string
      jsonPath: .spec.version
    - name: Replicas
      type: integer
      jsonPath: .spec.replicas
    - name: Age
      type: date
      jsonPath: .metadata.creationTimestamp
    subresources:
      status: {}                         # enable the /status subresource
      scale:                             # /scale subresource (HPA integration)
        specReplicasPath: .spec.replicas
        statusReplicasPath: .status.replicas
```

I'll go through the key fields one by one.

**openAPIV3Schema** is the set of schema validation rules for the CRD. This schema is used in the API Server's Schema Validation step covered in the previous post. It declaratively defines the constraints that `replicas` must be at least 1 and that `retention` must follow the regex pattern.

Enabling the `/status` subresource with **subresources.status** splits the main spec and the status into separate endpoints. This matters for two reasons. First, RBAC can allow ordinary users to modify only `spec` while allowing only the Controller to update `status`. Second, under Optimistic Concurrency, spec changes and status changes do not conflict with each other.

```
PUT /apis/.../prometheuses/main
  → only spec can be changed (user)

PUT /apis/.../prometheuses/main/status
  → only status can be changed (Controller)
```

**subresources.scale** lets the HPA (Horizontal Pod Autoscaler) recognize this resource as a scaling target. With `specReplicasPath` and `statusReplicasPath` set, the HPA can read and change the replica count through the standard Scale API.

### What happens inside the API Server when a CRD is registered

When a CRD is registered with the API Server, the following steps take place internally.

```
CRD creation request
    │
    ▼
API Server: stores the CRD object in etcd
    │
    ▼
CRD Controller (built-in): detects the new CRD
    │
    ├─ Dynamically registers the OpenAPI schema with the API Server
    ├─ Creates RESTful handlers (CRUD)
    ├─ Sets the etcd storage path: /registry/{group}/{resource}/{namespace}/{name}
    └─ Updates the API Discovery endpoint
    │
    ▼
New API endpoint is available
  /apis/monitoring.coreos.com/v1/namespaces/*/prometheuses
```

The moment a CRD is registered, the new endpoint becomes active **without restarting the API Server**. This is the core mechanism that makes the extensibility of Kubernetes possible.

## Prometheus Operator architecture

### The CRDs managed by the Prometheus Operator

The Prometheus Operator registers 5 main CRDs. Let's see which aspect of running Prometheus each CRD abstracts.

```
┌───────────────────────────────────────────────────────────────────────────┐
│                         Prometheus Operator CRDs                          │
│                                                                           │
│  ┌──────────────────┐    ┌────────────────────┐    ┌─────────────────┐    │
│  │    Prometheus    │    │    Alertmanager    │    │   ThanosRuler   │    │
│  │                  │    │                    │    │                 │    │
│  │ "The Prometheus  │    │ "The Alertmanager  │    │ "A Thanos Ruler │    │
│  │  server itself"  │    │  server itself"    │    │  instance"      │    │
│  └────────┬─────────┘    └────────────────────┘    └─────────────────┘    │
│           │                                                               │
│           │ references                                                    │
│           │                                                               │
│  ┌────────▼─────────┐    ┌────────────────────┐                           │
│  │  ServiceMonitor  │    │   PrometheusRule   │                           │
│  │                  │    │                    │                           │
│  │ "What to scrape" │    │ "Which alerting    │                           │
│  │                  │    │  rules to apply"   │                           │
│  └──────────────────┘    └────────────────────┘                           │
└───────────────────────────────────────────────────────────────────────────┘
```

| CRD | Role | Child resources created |
|-----|------|-------------------|
| **Prometheus** | Defines a Prometheus server instance | StatefulSet, Service, ConfigMap, Secret, ServiceAccount |
| **ServiceMonitor** | Defines the services to scrape | Injects scrape_config into the Prometheus ConfigMap |
| **PrometheusRule** | Defines alerting/recording rules | Injects rule_files into the Prometheus ConfigMap |
| **Alertmanager** | Defines an Alertmanager instance | StatefulSet, Service, ConfigMap |
| **ThanosRuler** | Defines a Thanos Ruler instance | StatefulSet, Service |

### End-to-end flow

Here is the full flow of what happens internally when a single Prometheus CR is created.

```
User: kubectl apply -f prometheus.yaml
         │
         ▼
┌────────────────────────────────────────────────────────────────────────────┐
│  API Server                                                                │
│  - Passes Authentication/Authorization/Admission                           │
│  - Stores the Prometheus CR in etcd                                        │
└─────────────────────────────┬──────────────────────────────────────────────┘
                              │ Watch event
                              ▼
┌────────────────────────────────────────────────────────────────────────────┐
│  Prometheus Operator (Custom Controller)                                   │
│                                                                            │
│  The Informer detects the Prometheus CR creation event                     │
│         │                                                                  │
│         ▼                                                                  │
│  The Reconcile function runs                                               │
│         │                                                                  │
│         ├─ 1. Create/update the ServiceAccount                             │
│         ├─ 2. Set up ClusterRole/ClusterRoleBinding                        │
│         ├─ 3. Create the Service (for access to the Prometheus web UI/API) │
│         ├─ 4. Create the Secret (TLS certificates, credentials)            │
│         ├─ 5. Create the ConfigMap                                         │
│         │     ├─ ServiceMonitor → converted to scrape_configs              │
│         │     └─ PrometheusRule → converted to rule_files                  │
│         ├─ 6. Create/update the StatefulSet                                │
│         │     ├─ replicas: the number set in spec                          │
│         │     ├─ volumeClaimTemplates: storage settings                    │
│         │     └─ containers: prometheus, config-reloader                   │
│         └─ 7. Update Status                                                │
│               └─ conditions, availableReplicas, etc.                       │
└────────────────────────────────────────────────────────────────────────────┘
         │
         ▼  (the created StatefulSet, Service, etc.)
┌────────────────────────────────────────────────────────────────────────────┐
│  Built-in controllers (kube-controller-manager)                            │
│                                                                            │
│  StatefulSet Controller → creates Pods (in order, stable names)            │
│  Service Controller → manages Endpoints                                    │
│  PV Controller → binds PVCs to PVs                                         │
└────────────────────────────────────────────────────────────────────────────┘
         │
         ▼
┌────────────────────────────────────────────────────────────────────────────┐
│  kubelet: runs the Pods                                                    │
│  - Starts the Prometheus container                                         │
│  - Starts the config-reloader sidecar                                      │
│  - Mounts the PVC (stores TSDB data)                                       │
└────────────────────────────────────────────────────────────────────────────┘
```

The StatefulSet created by the Operator goes through the same built-in controller chain covered in the previous post (StatefulSet Controller → Pod creation → Scheduler → kubelet). The Operator's job is to translate domain-specific resources into Kubernetes-native resources, and it delegates the execution after that to Kubernetes itself.

### A real CR example and the resources it creates

Suppose we create the following Prometheus CR.

```yaml
apiVersion: monitoring.coreos.com/v1
kind: Prometheus
metadata:
  name: main
  namespace: monitoring
spec:
  replicas: 3
  retention: 15d
  version: v2.51.0
  serviceAccountName: prometheus
  serviceMonitorSelector:
    matchLabels:
      team: platform
  ruleSelector:
    matchLabels:
      role: alert-rules
  storage:
    volumeClaimTemplate:
      spec:
        storageClassName: fast-ssd
        resources:
          requests:
            storage: 100Gi
  resources:
    requests:
      cpu: "2"
      memory: "8Gi"
    limits:
      cpu: "4"
      memory: "16Gi"
```

When the Operator's Reconcile processes this CR, the following resources are created automatically.

```
After kubectl apply -f prometheus.yaml:

monitoring namespace:
├── prometheus/main (Prometheus CR) ← created by the user
│
├── statefulset/prometheus-main     ← created by the Operator
│   ├── pod/prometheus-main-0
│   ├── pod/prometheus-main-1
│   └── pod/prometheus-main-2
│
├── service/prometheus-main         ← created by the Operator
│   └── port: 9090 (web), 8080 (reloader)
│
├── configmap/prometheus-main-rulefiles  ← created by the Operator
│   └── rule files converted from PrometheusRules
│
├── secret/prometheus-main               ← created by the Operator
│   └── prometheus.yaml.gz (scrape config)
│
├── serviceaccount/prometheus            ← created by the Operator
│
├── pvc/prometheus-main-db-prometheus-main-0  ← created by the StatefulSet
├── pvc/prometheus-main-db-prometheus-main-1
└── pvc/prometheus-main-db-prometheus-main-2
```

The user only has to manage the single Prometheus CR, and the Operator takes full charge of creating and managing the 6 to 7 kinds of child resources.

### Why a StatefulSet

There are clear reasons the Prometheus Operator chose a **StatefulSet** rather than a Deployment.

| Requirement | Deployment | StatefulSet |
|---------|-----------|-------------|
| Stable network ID | ❌ Random names | ✅ prometheus-main-0, 1, 2 |
| Stable storage | ❌ Data lost when a Pod is recreated | ✅ PVCs map 1:1 to Pods |
| Ordered deployment/scaling | ❌ Created concurrently | ✅ Order 0 → 1 → 2 guaranteed |
| TSDB data preservation | ❌ | ✅ PVC kept even when the Pod restarts |

Prometheus stores its TSDB (Time Series Database) data on local disk. Even when a Pod restarts, it has to be mounted to the same PVC again for the collected metric data to be preserved. A StatefulSet addresses exactly this characteristic of stateful workloads.

## Inside the Custom Controller

### The Controller's Informer setup

The Informer architecture covered in the previous post applies here in the same way. The difference is that the Prometheus Operator's Controller **Watches several resources at the same time**.

```
┌──────────────────────────────────────────────────────────────┐
│               Prometheus Operator Controller                 │
│                                                              │
│  Informers (each does List & Watch):                         │
│  ┌──────────────────┐  ┌───────────────────┐                 │
│  │ Prometheus       │  │ ServiceMonitor    │                 │
│  │ Informer         │  │ Informer          │                 │
│  └─────────┬────────┘  └─────────┬─────────┘                 │
│            │                      │                          │
│  ┌─────────┴────────┐  ┌─────────┴─────────┐                 │
│  │ PrometheusRule   │  │ StatefulSet       │                 │
│  │ Informer         │  │ Informer          │                 │
│  └─────────┬────────┘  └─────────┬─────────┘                 │
│            │                      │                          │
│  ┌─────────┴────────┐  ┌─────────┴─────────┐                 │
│  │ ConfigMap        │  │ Secret            │                 │
│  │ Informer         │  │ Informer          │                 │
│  └─────────┬────────┘  └─────────┬─────────┘                 │
│            │                      │                          │
│            └───────────┬──────────┘                          │
│                        ▼                                     │
│                ┌──────────────┐                              │
│                │  Work Queue  │                              │
│                │  (key:       │                              │
│                │   namespace/ │                              │
│                │   name)      │                              │
│                └──────┬───────┘                              │
│                       │                                      │
│                       ▼                                      │
│                ┌──────────────┐                              │
│                │  Reconcile() │                              │
│                └──────────────┘                              │
└──────────────────────────────────────────────────────────────┘
```

The key point is that **no matter which resource changes, the key of the Prometheus CR ends up in the same Work Queue**.

For example, when a ServiceMonitor changes, the Operator does a reverse lookup to find which Prometheus CR references this ServiceMonitor and puts the key of that CR on the queue.

```
ServiceMonitor "app-metrics" changes
    │
    ▼
Event Handler: "this ServiceMonitor's label is team=platform"
    │
    ▼
Indexer lookup: "which Prometheus has serviceMonitorSelector: {team: platform}?"
    │
    ▼
Result: Prometheus "main"
    │
    ▼
Enqueue "monitoring/main" on the Work Queue
    │
    ▼
Reconcile("monitoring/main") runs
```

This pattern is called **Cross-resource Reconciliation**, and it is one of the most important design patterns in Operator development. Not only direct changes to the Prometheus CR, but also changes to the related ServiceMonitors and PrometheusRules, and even to the child StatefulSet, all converge on the same Reconcile function.

### The Reconcile logic in detail

The Reconcile function must be **idempotent**. The principle is that the result has to be the same no matter how many times it runs.

```
Reconcile("monitoring/main") runs:
    │
    ▼
┌─ 1. Fetch the Prometheus CR ─────────────────────────────────┐
│  - Look it up in the Indexer (local cache)                   │
│  - If it is missing, it was deleted → run the cleanup logic  │
│  - If DeletionTimestamp is set → handle the Finalizer        │
└──────────────────────────────────────────────────────────────┘
    │
    ▼
┌─ 2. Collect ServiceMonitors ─────────────────────────────────┐
│  - Find the SMs that match spec.serviceMonitorSelector       │
│  - Filter by namespace (serviceMonitorNamespaceSelector)     │
│  - Convert each SM's endpoints to a Prometheus scrape_config │
│                                                              │
│  ServiceMonitor:              Converted result:              │
│  spec:                        scrape_configs:                │
│    selector:                  - job_name: ns/app             │
│      matchLabels:               kubernetes_sd_configs:       │
│        app: my-app              - role: endpoints            │
│    endpoints:                   relabel_configs:             │
│    - port: metrics              - source_labels:             │
│      path: /metrics               [__meta_...]               │
└──────────────────────────────────────────────────────────────┘
    │
    ▼
┌─ 3. Collect PrometheusRules ─────────────────────────────────┐
│  - Find the Rules that match spec.ruleSelector               │
│  - Convert them to YAML rule_files                           │
│  - Store them in a ConfigMap                                 │
└──────────────────────────────────────────────────────────────┘
    │
    ▼
┌─ 4. Create/update child resources ───────────────────────────┐
│                                                              │
│  Apply the "Create or Update" pattern to each resource:      │
│                                                              │
│  existing := GET(resource)                                   │
│  if NotFound:                                                │
│      CREATE(desired)                                         │
│  else:                                                       │
│      if existing.spec != desired.spec:                       │
│          UPDATE(desired with existing.resourceVersion)       │
│      else:                                                   │
│          // no change, skip                                  │
│                                                              │
│  Order of application:                                       │
│  ServiceAccount → RBAC → Secret → ConfigMap                  │
│  → Service → StatefulSet                                     │
└──────────────────────────────────────────────────────────────┘
    │
    ▼
┌─ 5. Update Status ───────────────────────────────────────────┐
│  PATCH /apis/.../prometheuses/main/status                    │
│                                                              │
│  status:                                                     │
│    availableReplicas: 3                                      │
│    conditions:                                               │
│    - type: Available                                         │
│      status: "True"                                          │
│    - type: Reconciled                                        │
│      status: "True"                                          │
└──────────────────────────────────────────────────────────────┘
```

In the "Create or Update" pattern of step 4, the use of `existing.resourceVersion` is important. This is where the Optimistic Concurrency covered in the previous post comes in. If another controller or a user is modifying the same resource at the same time, the Operator gets a 409 Conflict and retries.

### OwnerReference and Garbage Collection

The OwnerReference covered in the previous post plays a central role in Operators too. Every child resource the Operator creates gets an OwnerReference that points to the Prometheus CR.

```yaml
# metadata of the StatefulSet created by the Operator
metadata:
  name: prometheus-main
  ownerReferences:
  - apiVersion: monitoring.coreos.com/v1
    kind: Prometheus
    name: main
    uid: "abc-123-def"
    controller: true
    blockOwnerDeletion: true
```

Thanks to this reference, running `kubectl delete prometheus main` cleans up the StatefulSet, Service, ConfigMap, and so on automatically through a **Cascading Delete**. The Kubernetes Garbage Collector handles it even if the Operator implements no separate deletion logic.

However, external resources (for example, cloud storage or DNS records) cannot be managed by the Kubernetes GC, so the Operator has to clean them up itself using a **Finalizer**.

### The Finalizer pattern

A Finalizer is a mechanism that guarantees cleanup work runs before an object is deleted.

```yaml
# Prometheus CR with a Finalizer set
metadata:
  name: main
  finalizers:
  - monitoring.coreos.com/prometheus-finalizer
  deletionTimestamp: "2026-02-07T10:00:00Z"  # deletion requested
```

The flow works as follows.

```
User: kubectl delete prometheus main
    │
    ▼
API Server: sets DeletionTimestamp (does not delete immediately)
    │
    ▼
Operator: Reconcile runs → sees that DeletionTimestamp exists
    │
    ├─ Cleans up external resources (e.g. backup data in an S3 bucket)
    ├─ Confirms the cleanup is complete
    └─ Removes the Finalizer: removes it from metadata.finalizers
    │
    ▼
API Server: the Finalizers are empty, so the object is actually deleted
    │
    ▼
GC: Cascading Delete of child resources based on OwnerReference
```

As long as a Finalizer is present, the object is not actually deleted from etcd. It is deleted only after the Operator finishes the cleanup work and removes the Finalizer. Without this mechanism, external resources could be left orphaned and keep incurring cost.

## ServiceMonitor → Prometheus configuration conversion

One of the Operator's most powerful features is that it **automatically converts a ServiceMonitor into Prometheus's native configuration**. Let's look at this process in detail.

### ServiceMonitor definition

```yaml
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: app-metrics
  namespace: production
  labels:
    team: platform              # matches the Prometheus serviceMonitorSelector
spec:
  namespaceSelector:
    matchNames: ["production"]
  selector:
    matchLabels:
      app: my-app               # targets Services that have this label
  endpoints:
  - port: metrics               # port name of the Service
    path: /metrics
    interval: 30s
    scrapeTimeout: 10s
```

### Conversion result

The Operator converts this ServiceMonitor into the following Prometheus-native scrape_config.

```yaml
# Prometheus configuration generated by the Operator (stored in a Secret)
scrape_configs:
- job_name: serviceMonitor/production/app-metrics/0
  honor_labels: false
  kubernetes_sd_configs:
  - role: endpoints
    namespaces:
      names: ["production"]
    selectors:
    - role: endpoints
      label: "app=my-app"
  scrape_interval: 30s
  scrape_timeout: 10s
  metrics_path: /metrics
  relabel_configs:
  # filter by the port name of the Service
  - source_labels: [__meta_kubernetes_service_port_name]
    regex: metrics
    action: keep
  # add metadata labels
  - source_labels: [__meta_kubernetes_namespace]
    target_label: namespace
  - source_labels: [__meta_kubernetes_service_name]
    target_label: service
  - source_labels: [__meta_kubernetes_pod_name]
    target_label: pod
```

The user only has to define the scrape targets in the intuitive ServiceMonitor form, and the Operator automatically converts them into native configuration that Prometheus understands. There is no longer any need to write complex settings such as `kubernetes_sd_configs` and `relabel_configs` by hand.

### The config reload mechanism

When the configuration changes, the **config-reloader sidecar** refreshes it without restarting the Prometheus process.

```
ServiceMonitor changes
    │
    ▼
Operator: Reconcile → updates the Secret/ConfigMap
    │
    ▼
config-reloader sidecar: detects the file change (inotify/polling)
    │
    ▼
Sends HTTP POST /-/reload to Prometheus
    │
    ▼
Prometheus: reloads the configuration (no downtime)
```

The config-reloader container inside the StatefulSet is configured as follows.

```yaml
containers:
- name: config-reloader
  image: quay.io/prometheus-operator/prometheus-config-reloader
  args:
  - --reload-url=http://localhost:9090/-/reload
  - --config-file=/etc/prometheus/config/prometheus.yaml.gz
  - --config-envsubst-file=/etc/prometheus/config_out/prometheus.env.yaml
  volumeMounts:
  - name: config
    mountPath: /etc/prometheus/config
    readOnly: true
```

Thanks to this design, adding a new ServiceMonitor or changing a PrometheusRule is applied without restarting the Prometheus Pods. In production, changing the monitoring configuration never interrupts metric collection.

## Full sequence: adding monitoring for a new service

Putting it all together, here is the full sequence of adding monitoring for a new service.

```
t=0ms    Dev team: creates ServiceMonitor "app-metrics"
         │
t=5ms    API Server: authentication/authorization/Admission → stored in etcd
         │
t=15ms   Operator: the ServiceMonitor Informer detects the event
         │
t=16ms   Operator: "which Prometheus matches this SM's label (team=platform)?"
         → finds Prometheus "main"
         │
t=17ms   Operator: enqueues "monitoring/main" on the Work Queue
         │
t=20ms   Operator: Reconcile("monitoring/main") starts
         │
t=25ms   Operator: collects all ServiceMonitors (existing + newly added)
t=30ms   Operator: regenerates the entire scrape_config
t=35ms   Operator: updates the Secret (including the new scrape_config)
         │
t=40ms   kubelet: Secret changed → updates the Pod's volume
         │
t=50ms   config-reloader: detects the file change
t=55ms   config-reloader: POST http://localhost:9090/-/reload
         │
t=60ms   Prometheus: finishes loading the new configuration
         │
t=90ms   Prometheus: starts discovery of the new target
         │
t=120ms  Prometheus: runs the first scrape
         │
         ▼
         Metric collection for the new service begins!
```

Once the dev team creates a single ServiceMonitor, monitoring starts automatically, with no need to edit the Prometheus configuration file by hand or redeploy. The whole process of manually editing prometheus.yml, replacing the ConfigMap, and triggering a reload is automated.

## Design principles of the Operator pattern

Here are the three design principles that run through everything above.

### Desired State Declaration

The user declares only "what state Prometheus should be in". "How to reach that state" is the Operator's responsibility.

```
What the user declares:          What the Operator handles:
"replicas: 3"            →     Creates the StatefulSet, manages Pods
"retention: 15d"         →     Generates the Prometheus configuration file
"serviceMonitorSelector" →     Generates/refreshes scrape_config automatically
```

This extends the Declarative Model of Kubernetes to the application domain level. Just as Kubernetes handles "keep 3 Pods running" declaratively, the Operator handles "run a Prometheus server with this configuration" declaratively.

### Level-triggered Reconciliation

As covered in the previous post, the Operator also works in a **Level-triggered (state-based)** way rather than an Edge-triggered (event-based) one. The Reconcile function computes not "what changed" but "what is the difference between the current state and the desired state".

Thanks to this principle, even if the Operator Pod goes down temporarily and then recovers, once Reconcile runs again it inspects the current state and takes whatever action is needed. There is no need to worry about having missed an event.

### Single Writer Principle

A given field of each resource should be **modified by only one Controller**. What happens if a user directly edits the spec of a StatefulSet created by the Prometheus Operator? On the next Reconcile, the Operator reverts it to the original state. This is the intended behavior.

```
Correct path:
  User → edits the Prometheus CR → Operator Reconcile → StatefulSet updated

Wrong path (causes drift):
  User → edits the StatefulSet directly → reverted on the next Reconcile
```

Changes must be made only through the Prometheus CR. The Operator can keep a consistent state only if this principle is followed.

## Summary

A Kubernetes Operator is a pattern that defines a domain-specific API with CRDs and implements the operational automation logic with a Custom Controller. The core behavior seen through the Prometheus Operator is summarized below.

| Component | Role | Prometheus Operator example |
|----------|------|------------------------|
| CRD | Extends the API, registers new resource types | Prometheus, ServiceMonitor, PrometheusRule, etc. |
| Custom Controller | Realizes the desired state through the Reconcile loop | Prometheus CR → creates StatefulSet, ConfigMap, etc. |
| Informer | Efficiently detects changes to several resources | ServiceMonitor change → triggers Reconcile of the Prometheus CR |
| OwnerReference | Ownership between resources, automatic cleanup | Prometheus deleted → Cascading Delete of child resources |
| Finalizer | Guarantees cleanup of external resources before deletion | Deletion allowed after external storage is cleaned up |
| Config Reloader | Applies configuration changes without downtime | Secret change → calls Prometheus /-/reload |

The real value of the Operator pattern is **turning operational knowledge into code**. The know-how needed to run Prometheus reliably, such as StatefulSet composition, storage management, configuration generation, and zero-downtime reload, is all implemented in code, so the user only has to declare the desired state in YAML.

## References

- [Kubernetes Operator Pattern](https://kubernetes.io/docs/concepts/extend-kubernetes/operator/)
- [Custom Resources](https://kubernetes.io/docs/concepts/extend-kubernetes/api-extension/custom-resources/)
- [Extend the Kubernetes API with CustomResourceDefinitions](https://kubernetes.io/docs/tasks/extend-kubernetes/custom-resources/custom-resource-definitions/)
- [Prometheus Operator Documentation](https://prometheus-operator.dev/docs/prologue/introduction/)
- [Prometheus Operator API Reference](https://prometheus-operator.dev/docs/operator/api/)
- [controller-runtime: The Kubebuilder Book](https://book.kubebuilder.io/)
