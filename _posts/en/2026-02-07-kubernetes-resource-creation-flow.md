---
layout: single
title: "The Kubernetes Resource Creation Flow: From kubectl apply to a Running Container"
date: 2026-02-07 10:00:00 +0900
categories: kubernetes
tags: [kubernetes, api-server, etcd, scheduler, kubelet, controller, informer, admission-controller, cri, cni]
excerpt: "What happens inside the cluster when you run kubectl apply? This post follows the whole flow in depth, from the API Server's authentication/authorization/admission chain and the controllers' Informer architecture to the Scheduler's node selection and the kubelet's CRI/CNI/CSI calls."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

`kubectl apply -f deployment.yaml`

Anyone who has used Kubernetes has typed this command countless times. But what exactly happens inside the cluster the moment this one line runs?

Most of us know that "a Deployment creates a ReplicaSet, and the ReplicaSet creates Pods...". Far fewer can explain precisely which chain a request passes through inside the API Server, how a controller notices a change, or which algorithm the Scheduler uses to pick a node.

In this post I follow the whole resource creation flow, down to the internals of each component, based on the official Kubernetes documentation and the source code.

## Architecture overview

I start with the overall structure of a Kubernetes cluster. It helps to know which component each step of the resource creation flow happens in.

```
┌──────────────────────────────────────────────────────────────┐
│                       Control Plane                          │
│                                                              │
│  ┌──────────┐    ┌────────────┐    ┌───────────────────┐     │
│  │ kubectl   │──▶│ API Server │──▶│       etcd         │     │
│  │ (client)  │   │ (kube-     │   │ (Consistent KV     │     │
│  └──────────┘   │  apiserver) │   │  Store)             │     │
│                  └──────┬─────┘   └───────────────────┘     │
│                         │                                    │
│             ┌───────────┼───────────┐                        │
│             ▼           ▼           ▼                        │
│   ┌──────────────┐ ┌──────────┐ ┌───────────────┐           │
│   │kube-scheduler│ │  kube-   │ │  Admission     │           │
│   │              │ │controller│ │  Controllers   │           │
│   │              │ │ -manager │ │  (Webhook)     │           │
│   └──────────────┘ └──────────┘ └───────────────┘           │
└──────────────────────────────────────────────────────────────┘
                          │
             ┌────────────┼────────────┐
             ▼            ▼            ▼
┌───────────────┐ ┌───────────────┐ ┌───────────────┐
│    Node 1     │ │    Node 2     │ │    Node 3     │
│ ┌───────────┐ │ │ ┌───────────┐ │ │ ┌───────────┐ │
│ │  kubelet  │ │ │ │  kubelet  │ │ │ │  kubelet  │ │
│ ├───────────┤ │ │ ├───────────┤ │ │ ├───────────┤ │
│ │kube-proxy │ │ │ │kube-proxy │ │ │ │kube-proxy │ │
│ ├───────────┤ │ │ ├───────────┤ │ │ ├───────────┤ │
│ │ container │ │ │ │ container │ │ │ │ container │ │
│ │  runtime  │ │ │ │  runtime  │ │ │ │  runtime  │ │
│ └───────────┘ │ │ └───────────┘ │ │ └───────────┘ │
└───────────────┘ └───────────────┘ └───────────────┘
```

A single resource goes through roughly **five phases** before it exists.

1. **Client → API Server**: the HTTP request is sent
2. **API Server internal processing**: authentication → authorization → admission → write to etcd
3. **Controller Manager**: realizes the desired state (Deployment → ReplicaSet → Pod)
4. **Scheduler**: decides node placement
5. **kubelet**: runs the actual containers

I go through each phase in depth below.

## Phase 1: From the client to the API Server

### How kubectl builds the request

When you run `kubectl apply -f deployment.yaml`, kubectl goes through the following steps internally.

```
kubectl → read kubeconfig → load credentials → convert YAML→JSON → call REST API
```

kubectl reads the cluster endpoint, certificates, and context information from `~/.kube/config` (the kubeconfig), converts the YAML manifest to JSON, and sends an HTTP request to the API Server.

The actual API call looks like this.

```
POST /apis/apps/v1/namespaces/default/deployments
Content-Type: application/json
Authorization: Bearer <token>

{
  "apiVersion": "apps/v1",
  "kind": "Deployment",
  "metadata": { "name": "nginx-deploy" },
  "spec": { ... }
}
```

The key point is that **every resource operation is a RESTful API call**. kubectl is only a CLI client for this API, and the same API can be called the same way through SDKs such as client-go or the Python client. The Kubernetes dashboard, Terraform, and ArgoCD all use the same API.

### API path structure

The Kubernetes API is organized systematically by group and version.

```
Core API (Legacy):     /api/v1/namespaces/{ns}/pods
Apps Group:            /apis/apps/v1/namespaces/{ns}/deployments
Batch Group:           /apis/batch/v1/namespaces/{ns}/jobs
Custom Resources:      /apis/{group}/{version}/namespaces/{ns}/{resource}
```

Core resources such as Pod, Service, and ConfigMap live under `/api/v1`, while resources added later, such as Deployment and StatefulSet, follow the `/apis/{group}/{version}` form. Resources registered through a CRD (Custom Resource Definition) are exposed with the same pattern.

kube-apiserver provides **API Discovery** endpoints (`/apis`, `/api`) so that clients can dynamically discover every registered API group, version, and resource.

## Phase 2: The API Server's internal processing pipeline

This part is the heart of the resource creation flow. Inside the API Server, a request passes through **a chain in exactly the order below**. If any single step fails, the request is rejected.

```
HTTP Request
    │
    ▼
┌──────────────────────────────────────┐
│  1. Authentication                   │  ← "Who are you?"
│     - x509 Client Cert               │
│     - Bearer Token                   │
│     - OIDC                           │
│     - ServiceAccount Token           │
│     - Webhook Token Auth             │
├──────────────────────────────────────┤
│  2. Authorization                    │  ← "Are you allowed to?"
│     - RBAC (most common)             │
│     - ABAC                           │
│     - Node Authorizer                │
│     - Webhook                        │
├──────────────────────────────────────┤
│  3. Mutating Admission Webhooks      │  ← "Transform the request"
│     - inject/modify resource fields  │
│     - sidecar injection (e.g. Istio) │
│     - set default values             │
├──────────────────────────────────────┤
│  4. Object Schema Validation         │  ← "Schema validity check"
│     - OpenAPI v3 schema validation   │
│     - check required fields          │
├──────────────────────────────────────┤
│  5. Validating Admission Webhooks    │  ← "Policy validation"
│     - OPA/Gatekeeper                 │
│     - check resource constraints     │
│     - approve/reject, no changes     │
├──────────────────────────────────────┤
│  6. etcd Persistence                 │  ← "Store"
│     - Serialization (protobuf)       │
│     - Write to etcd                  │
└──────────────────────────────────────┘
```

### Authentication

The API Server runs **several authentication modules as a chain**. Authentication completes as soon as one of them succeeds, and if all of them fail the server returns `401 Unauthorized`.

```
Request → x509 check → fail → Bearer Token check → fail → OIDC check → success!
                                                              │
                                                              ▼
                                                   user: donghyun
                                                   groups: ["dev-team"]
```

The result of authentication is a **UserInfo object** (username, UID, groups, extra). This information is passed as is to the authorization step that follows.

The main authentication methods are summarized below.

| Method | Use case | Characteristics |
|-----|------------|------|
| x509 Client Certificate | kubectl, component-to-component communication | CN maps to the username, O to the group |
| Bearer Token | ServiceAccount, external systems | JWT format, verified through the TokenReview API |
| OIDC | SSO integration in enterprise environments | Uses a token issued by the IdP |
| Webhook Token Auth | Custom authentication systems | Delegates authentication to an external service |

### Authorization, with a focus on RBAC

This step decides whether the authenticated user's request is allowed. The request is broken down into the following **Attributes**.

| Attribute | Example |
|-----------|------|
| user | `donghyun` |
| group | `dev-team` |
| verb | `create` |
| resource | `deployments` |
| apiGroup | `apps` |
| namespace | `default` |

RBAC (Role-Based Access Control) is the most common authorization method. Permissions are defined in a Role/ClusterRole and attached to users through a RoleBinding/ClusterRoleBinding.

```yaml
# ClusterRole: defines which permissions exist
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata:
  name: deployment-manager
rules:
- apiGroups: ["apps"]
  resources: ["deployments"]
  verbs: ["get", "list", "create", "update", "delete"]
```

```yaml
# RoleBinding: attaches the permissions to a user
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: deploy-binding
  namespace: default
subjects:
- kind: User
  name: donghyun
roleRef:
  kind: ClusterRole
  name: deployment-manager
```

The RBAC authorizer keeps every RoleBinding/ClusterRoleBinding in an **in-memory cache** and matches against it quickly. The Node Authorizer is a special authorizer that restricts each kubelet to the Pods scheduled on its own node.

### Admission Controllers: Mutating and Validating

A request that has passed authorization then goes through the Admission Controller chain. In practice, this step is the main mechanism for enforcing security policies and operational rules.

Two kinds of admission run **in order**.

```
Mutating Admission (runs sequentially, may modify the request)
    │
    ▼
Object Schema Validation
    │
    ▼
Validating Admission (runs in parallel, may only approve/reject)
```

**Mutating Admission** can modify the request object. The best-known example is Istio's sidecar injection.

```
Original Pod spec:                 After the Mutating Webhook:
┌──────────────┐                   ┌──────────────────────────┐
│ containers:  │                   │ containers:              │
│ - app: nginx │      ──────▶      │ - app: nginx             │
│              │                   │ - istio-proxy (injected) │
│              │                   │ initContainers:          │
│              │                   │ - istio-init (injected)  │
└──────────────┘                   └──────────────────────────┘
```

The Pod spec the user defined contains a single nginx container, but the Mutating Webhook automatically injects the istio-proxy sidecar and an init container. From the user's point of view, the service mesh is applied without any code change.

**Validating Admission** does not modify the request. It only approves or rejects it. OPA/Gatekeeper is the typical example.

```
No resource limits in the Pod spec
    │
    ▼
Validating Webhook rejects it
    │
    ▼
403 Forbidden: "all containers must have resource limits"
```

In heavily regulated environments, it is common to enforce security policies, resource limits, image policies, and so on at this step. You can automatically verify that a container image comes from an approved registry, that resource limits are set, or that a specific label exists.

### Writing to etcd

Once the object has passed every admission step, it is **serialized as protobuf** and stored in etcd.

```
etcd key structure:
/registry/{resource-type}/{namespace}/{name}

Example:
/registry/deployments/default/nginx-deploy
```

When the write to etcd completes, the API Server returns a **201 Created** response to the client.

The important point here is that **no Pod exists yet at this moment**. All that has happened is that a Deployment object has been recorded in etcd. The controllers in the later phases have to act before actual Pods are created and containers run.

## Phase 3: Controller Manager, realizing the desired state

Once the Deployment is stored in etcd, the core philosophy of Kubernetes, the **Declarative Model + Reconciliation Loop**, comes into play.

### The Informer architecture

Every controller uses a common framework called the **Informer** to detect changes in the API Server efficiently. Understanding this structure is the key to understanding Kubernetes internals.

```
┌───────────────────────────────────────────────────────────────┐
│            Controller (e.g., Deployment Controller)           │
│                                                               │
│  ┌──────────────┐     ┌──────────────┐     ┌──────────────┐   │
│  │  Reflector   │────▶│  DeltaFIFO   │────▶│   Indexer    │   │
│  │ (List&Watch) │     │  (Queue)     │     │ (Local Cache)│   │
│  └──────┬───────┘     └──────┬───────┘     └──────────────┘   │
│         │                    │                                │
│         │                    ▼                                │
│         │             ┌──────────────┐                        │
│         │             │    Event     │                        │
│         │             │   Handlers   │                        │
│         │             │ (Add/Update/ │                        │
│         │             │  Delete)     │                        │
│         │             └──────┬───────┘                        │
│         │                    │                                │
│         │                    ▼                                │
│         │             ┌──────────────┐                        │
│  API    │             │  Work Queue  │                        │
│  Server ◀─────────────│ (Rate-limited│                        │
│         │             │  Retry Queue)│                        │
│         │             └──────┬───────┘                        │
│         │                    │                                │
│         │                    ▼                                │
│         ◀─────────────┌──────────────┐                        │
│  (Write API calls)    │ Reconcile()  │                        │
│                       │ (core logic) │                        │
│                       └──────────────┘                        │
└───────────────────────────────────────────────────────────────┘
```

Here is what each component does.

**Reflector (List & Watch)**

It performs a `List` (the initial full listing) and a `Watch` (the stream of changes after that) against the API Server. A Watch is a **streaming connection** built on HTTP chunked responses.

```
GET /apis/apps/v1/namespaces/default/deployments?watch=true&resourceVersion=12345
---
{"type":"ADDED","object":{...}}
{"type":"MODIFIED","object":{...}}
```

The **resourceVersion** plays the central role here. This value maps to an etcd revision, and when a Watch connection drops and reconnects, events are received again starting from that version, which **prevents data loss**.

**DeltaFIFO**

It queues events in order while compressing (deduplicating) repeated events for the same object. For example, if the same object is updated several times in a short period, only the final state is processed.

**Indexer (Local Cache)**

This is an in-memory cache that lets a controller look things up locally and quickly instead of sending a GET request to the API Server every time. It is the key mechanism that dramatically reduces the load on the API Server. When a controller checks "how many ReplicaSets does this Deployment currently have?", it reads from the local cache, not from the API Server.

**Work Queue**

The Event Handler puts the events it receives into the Work Queue, and separate worker goroutines take them out and run the Reconcile function. Rate limiting and retry (exponential backoff) logic are built in, so a failed Reconcile is retried automatically.

### The controller chain when a Deployment is created

When a single Deployment is created, **three controllers act in a chain**. Each controller detects a change in the resource it watches and creates the resource for the next step.

```
Deployment Controller          ReplicaSet Controller         Scheduler
      │                              │                          │
      │ Watch: Deployment created    │                          │
      ▼                              │                          │
 Create ReplicaSet                   │                          │
 (POST to API Server)                │                          │
      │                              │                          │
      │                              ▼                          │
      │                    Watch: ReplicaSet created            │
      │                              │                          │
      │                              ▼                          │
      │                    Create Pod object                    │
      │                    (spec.nodeName = "")                 │
      │                              │                          │
      │                              │                          ▼
      │                              │              Watch: unscheduled Pod detected
      │                              │                          │
      │                              │                          ▼
      │                              │              Run scheduling algorithm
      │                              │                          │
      │                              │                          ▼
      │                              │              Pod.spec.nodeName = "node-2"
      │                              │              (PATCH to API Server)
```

At each step a new resource is written to etcd, the next controller detects it through its Watch, and a chain reaction follows. This is the **loose coupling** in the design of Kubernetes. The controllers never call each other directly. They cooperate indirectly, with the API Server (etcd) as the intermediary.

### The Deployment Controller's Reconcile logic

The Deployment Controller's Reconcile works roughly as follows.

```go
func (dc *DeploymentController) Reconcile(deployment *appsv1.Deployment) error {
    // 1. List the ReplicaSets it currently owns (from the Indexer cache)
    rsList := dc.getReplicaSets(deployment)
    
    // 2. Decide whether a new RS is needed (check whether the spec changed)
    newRS, oldRSs := dc.getAllReplicaSetsAndSyncRevision(deployment, rsList)
    
    // 3. Perform the rollout according to the Strategy
    switch deployment.Spec.Strategy.Type {
    case RollingUpdateDeploymentStrategyType:
        return dc.rolloutRolling(deployment, newRS, oldRSs)
    case RecreateDeploymentStrategyType:
        return dc.rolloutRecreate(deployment, newRS, oldRSs)
    }
}
```

With the RollingUpdate strategy, the new ReplicaSet is scaled up gradually and the existing ReplicaSet is scaled down according to the `maxSurge` and `maxUnavailable` settings. During this process the Deployment Controller repeats the Reconcile cycle many times.

### OwnerReference and garbage collection

The ReplicaSet created by a Deployment and the Pods created by a ReplicaSet are all linked through an **OwnerReference**.

```yaml
# ReplicaSet metadata
metadata:
  ownerReferences:
  - apiVersion: apps/v1
    kind: Deployment
    name: nginx-deploy
    uid: "abc-123"
    controller: true
```

Thanks to this reference, deleting a Deployment cleans up its child ReplicaSets and Pods automatically through a **Cascading Delete**. The Garbage Collector built into kube-controller-manager follows the OwnerReference graph and removes orphaned resources.

## Phase 4: Scheduler, deciding node placement

When the ReplicaSet Controller creates a Pod object, that Pod's `spec.nodeName` is empty. The Scheduler watches for such **unscheduled Pods**, and when it detects one it runs a **two-stage algorithm**.

### Scheduling Framework

```
┌──────────────────────────────────────────────────────────────────────┐
│                         Scheduling Framework                         │
│                                                                      │
│  ┌──────────────────────────────────────────────────────────────┐    │
│  │  Phase 1: Filtering (Predicates)                             │    │
│  │                                                              │    │
│  │  All nodes [N1, N2, N3, N4, N5]                              │    │
│  │      │                                                       │    │
│  │      ├─ NodeResourcesFit    → N3 rejected (insufficient CPU) │    │
│  │      ├─ PodTopologySpread   → pass                           │    │
│  │      ├─ NodeAffinity        → N5 rejected                    │    │
│  │      ├─ TaintToleration     → N4 rejected                    │    │
│  │      │                                                       │    │
│  │      ▼                                                       │    │
│  │  Candidate nodes: [N1, N2]                                   │    │
│  └──────────────────────────────────────────────────────────────┘    │
│                      │                                               │
│                      ▼                                               │
│  ┌──────────────────────────────────────────────────────────────┐    │
│  │  Phase 2: Scoring (Priorities)                               │    │
│  │                                                              │    │
│  │  N1: LeastRequestedPriority    = 70                          │    │
│  │      ImageLocality             = 20                          │    │
│  │      InterPodAffinity          = 50                          │    │
│  │                          Total = 140                         │    │
│  │                                                              │    │
│  │  N2: LeastRequestedPriority    = 85                          │    │
│  │      ImageLocality             = 0                           │    │
│  │      InterPodAffinity          = 80                          │    │
│  │                          Total = 165 ← selected              │    │
│  └──────────────────────────────────────────────────────────────┘    │
└──────────────────────────────────────────────────────────────────────┘
```

The **Filtering stage** excludes nodes that cannot satisfy the Pod's requirements. Insufficient CPU or memory, an untolerated Taint, and a NodeAffinity mismatch are all reasons for a node to be filtered out. If every node is filtered out, the Pod stays in the Pending state.

The **Scoring stage** scores the remaining candidate nodes and selects the best one. LeastRequestedPriority gives a higher score to nodes with more free resources, and ImageLocality gives a higher score to nodes that already have the required image.

### Extension points in the Scheduling Framework

Since Kubernetes v1.19, the Scheduling Framework has used a plugin-based architecture. It provides an Extension Point at each stage, where custom scheduling logic can be inserted.

```
PreFilter → Filter → PostFilter → PreScore → Score → 
Reserve → Permit → PreBind → Bind → PostBind
```

| Extension Point | Role | Example |
|-----|------|------|
| PreFilter | Precomputation, preprocessing of Pod information | Precomputing inter-pod affinity |
| Filter | Excludes unsuitable nodes | NodeResourcesFit, TaintToleration |
| Score | Scores the candidate nodes | LeastRequested, BalancedAllocation |
| Reserve | Reserves resources on the selected node | Volume binding |
| Permit | Final approve/wait/reject | Gang scheduling |
| Bind | Binds the Pod to the node | Default: PATCH to the API Server |

In environments that run GPU workloads, **Extended Resources** (`nvidia.com/gpu`) are checked by the NodeResourcesFit plugin in the Filter stage. The Device Plugin reports the node's GPU count in Allocatable, and the Scheduler filters based on that.

## Phase 5: kubelet, running the actual containers

Once the Scheduler assigns a node, the kubelet on that node detects the new Pod assigned to it through its Watch. This is where the process of actually creating containers begins.

```
kubelet (Node Agent)
┌──────────────────────────────────────────────────────────────┐
│  1. Admission (inside kubelet)                               │
│     - verify sufficient resources, check eviction threshold  │
│     - validate PodSecurityAdmission                          │
├──────────────────────────────────────────────────────────────┤
│  2. CRI (Container Runtime Interface)                        │
│     kubelet ──gRPC──▶ containerd/CRI-O                       │
│                                                              │
│     RunPodSandbox()  → create pause container                │
│     CreateContainer() → create app container                 │
│     StartContainer()  → start container                      │
├──────────────────────────────────────────────────────────────┤
│  3. CNI (Container Network Interface)                        │
│     - allocate Pod IP                                        │
│     - create veth pair                                       │
│     - set up network namespace                               │
│     - (Calico/Cilium) apply eBPF/iptables rules              │
├──────────────────────────────────────────────────────────────┤
│  4. CSI (Container Storage Interface)                        │
│     - Volume Mount                                           │
│     - verify PVC → PV binding                                │
│     - Device mount → Container mount                         │
├──────────────────────────────────────────────────────────────┤
│  5. Start probes                                             │
│     - startupProbe → readinessProbe                          │
│     - livenessProbe (periodic)                               │
├──────────────────────────────────────────────────────────────┤
│  6. Report status                                            │
│     kubelet → API Server (Pod status update)                 │
│     conditions: [{type: Ready, status: True}]                │
└──────────────────────────────────────────────────────────────┘
```

### The CRI call flow

The kubelet talks to the container runtime over **gRPC**. Because it uses standardized calls defined by the CRI (Container Runtime Interface) specification, it works through the same interface whether the runtime is containerd or CRI-O.

```
kubelet
  │
  │ gRPC: RunPodSandbox(PodSandboxConfig)
  ▼
containerd ──────▶ runc (OCI runtime)
  │                    │
  │                    ├─ create Linux namespaces (net, ipc, uts)
  │                    ├─ configure cgroups (CPU/Memory limits)
  │                    ├─ apply seccomp/AppArmor profiles
  │                    └─ run pause container (network namespace holder)
  │
  │ gRPC: CreateContainer(PodSandboxId, ContainerConfig)
  ▼
containerd
  │
  │ gRPC: StartContainer(ContainerId)
  ▼
containerd ──────▶ runc
                       │
                       └─ run the actual application process
```

The reason **RunPodSandbox** runs first matters. The sandbox (pause container) **owns the network namespace**. Every container created afterwards joins this sandbox's network namespace, which is why containers in the same Pod can reach each other over localhost.

runc is what actually calls into the Linux kernel's **namespace**, **cgroups**, **seccomp**, and related features to build the isolated container environment. This connects to the earlier post on [the relationship between systemd and cgroups](/linux/linux-systemd). The `resources.limits` of a Kubernetes Pod end up being translated into cgroup settings.

### CNI: network setup

Once the sandbox is created, the kubelet calls the CNI plugin to set up the network.

```
kubelet → runs the CNI binary (ADD command)
    │
    ▼
┌───────────────────────────────────────────────┐
│ CNI plugin (e.g. Calico)                      │
│                                               │
│  1. IPAM: allocate Pod IP (e.g. 10.244.1.5)   │
│  2. create veth pair                          │
│     - Pod side: eth0 (Pod network namespace)  │
│     - Host side: cali-xxxx (host namespace)   │
│  3. set up routing rules                      │
│  4. apply eBPF/iptables rules                 │
└───────────────────────────────────────────────┘
```

The implementation differs by CNI plugin (Calico, Cilium, Flannel, and others), but the result is the same: the Pod gets a unique IP within the cluster and a network through which it can talk to other Pods.

### Probes and incoming traffic

A container does not receive traffic the moment it starts. It has to pass its probe checks first.

```
Container starts
    │
    ▼
startupProbe starts (if configured) ← other probes disabled until it passes
    ▼
readinessProbe starts
    │ ← registered in Endpoints once it turns True
    ▼
Endpoint Controller: detects Pod Ready → updates Endpoints/EndpointSlice
    │
    ▼
kube-proxy: detects Endpoints change → updates iptables/IPVS rules
    │
    ▼
Ready to receive traffic!
```

When the readinessProbe passes, the Endpoint Controller detects it and registers the Pod IP in the Service's Endpoints. kube-proxy watches for this change and updates the iptables/IPVS rules, and only then can external traffic reach the Pod.

## Timeline of the whole flow

Putting everything covered so far in chronological order gives the following.

```
t=0ms    kubectl apply -f deployment.yaml
         │
t=1ms    API Server: Authentication ✓
t=2ms    API Server: Authorization (RBAC) ✓
t=3ms    API Server: Mutating Admission Webhooks ✓
t=4ms    API Server: Schema Validation ✓
t=5ms    API Server: Validating Admission ✓
t=6ms    API Server: etcd write (store Deployment)
t=7ms    API Server → Client: 201 Created
         │
t=10ms   Deployment Controller: Watch event received
t=12ms   Deployment Controller: create ReplicaSet (API Server POST)
         │
t=15ms   ReplicaSet Controller: Watch event received
t=18ms   ReplicaSet Controller: create Pod (spec.nodeName = "")
         │
t=25ms   Scheduler: detects unscheduled Pod via Watch
t=30ms   Scheduler: Filter + Score done
t=32ms   Scheduler: Pod.spec.nodeName = "node-2" (PATCH)
         │
t=40ms   kubelet (node-2): detects new Pod via Watch
t=50ms   kubelet: CRI - create Sandbox
t=60ms   kubelet: CNI - network setup
t=70ms   kubelet: CSI - volume mount
t=100ms  kubelet: Container start
t=200ms  kubelet: startupProbe passed
t=250ms  kubelet: readinessProbe passed
t=260ms  kubelet: Pod status → Running, Ready (API Server update)
         │
         ▼
         Endpoint Controller: detects Pod Ready → updates Endpoints
         kube-proxy: detects Endpoints change → updates iptables/IPVS rules
         Ready to receive traffic!
```

## Core design principles

Three Kubernetes design principles run through the whole flow.

### Level-triggered, not Edge-triggered

A Kubernetes controller does not act on "which event occurred" (edge-triggered). It acts on **"what is the difference between the current state and the desired state"** (level-triggered).

Even if a Watch event is missed, the next Reconcile cycle checks the current state, detects the difference from the desired state, and repairs it. Thanks to this design, the cluster eventually converges on the desired state even through transient failures such as a brief network interruption or an API Server restart.

### Optimistic Concurrency

Every Kubernetes object has a `metadata.resourceVersion` field. This value maps to an etcd MVCC (Multi-Version Concurrency Control) revision.

An update to an object succeeds only if its resourceVersion matches the version currently stored in etcd. If two controllers try to modify the same object at the same time, only the one that succeeds first is applied, and the later one receives `409 Conflict` and retries.

```
Controller A: GET Pod (resourceVersion: 100)
Controller B: GET Pod (resourceVersion: 100)
Controller A: PUT Pod (resourceVersion: 100) → success (new resourceVersion: 101)
Controller B: PUT Pod (resourceVersion: 100) → 409 Conflict → retry
```

### Single Source of Truth

All cluster state is stored **only in etcd**. Controllers, the kubelet, the Scheduler, and other components keep local caches through Informers, but those exist only to optimize reads. State changes always go through the API Server → etcd path, and every other component learns about the change through a Watch.

Because of this principle, any component that restarts can reload the current state from etcd with a List and resume normal operation.

## Summary

When the single line `kubectl apply` runs, the API Server's authentication/authorization/admission chain, the controllers' Informer-based detection and reconciliation, the Scheduler's Filter/Score algorithm, and the kubelet's CRI/CNI/CSI calls act one after another, until a container is finally running and receiving traffic.

Each phase is summarized below.

| Phase | Component | Key action |
|-----|---------|--------|
| 1. Sending the request | kubectl | Calls the REST API with kubeconfig credentials |
| 2. Processing the request | API Server | Authentication → authorization → Mutating → Validation → Validating → write to etcd |
| 3. Realizing the state | Controller Manager | Detects changes through Informers → Reconcile → creates child resources |
| 4. Node placement | Scheduler | Filter (exclude unsuitable) → Score (select the best) → bind nodeName |
| 5. Running the containers | kubelet | CRI (runtime) → CNI (network) → CSI (storage) → Probes → Ready |

Understanding this flow lets you systematically diagnose many of the problems you run into while operating Kubernetes, such as why a Pod is Pending, what causes a CrashLoopBackOff, or why traffic does not arrive immediately after a deployment.

## References

- [Kubernetes Components](https://kubernetes.io/docs/concepts/overview/components/)
- [API Server](https://kubernetes.io/docs/reference/command-line-tools-reference/kube-apiserver/)
- [Authenticating](https://kubernetes.io/docs/reference/access-authn-authz/authentication/)
- [Authorization Overview](https://kubernetes.io/docs/reference/access-authn-authz/authorization/)
- [Admission Controllers](https://kubernetes.io/docs/reference/access-authn-authz/admission-controllers/)
- [Dynamic Admission Control](https://kubernetes.io/docs/reference/access-authn-authz/extensible-admission-controllers/)
- [kube-controller-manager](https://kubernetes.io/docs/reference/command-line-tools-reference/kube-controller-manager/)
- [Kubernetes Scheduler](https://kubernetes.io/docs/concepts/scheduling-eviction/kube-scheduler/)
- [Scheduling Framework](https://kubernetes.io/docs/concepts/scheduling-eviction/scheduling-framework/)
- [kubelet](https://kubernetes.io/docs/reference/command-line-tools-reference/kubelet/)
- [Container Runtime Interface (CRI)](https://kubernetes.io/docs/concepts/architecture/cri/)
- [Cluster Networking](https://kubernetes.io/docs/concepts/cluster-administration/networking/)
