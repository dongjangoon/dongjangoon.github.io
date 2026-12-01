---
layout: single
title: "Installing ArgoCD and Setting Up GitOps on k3d in WSL"
date: 2025-11-03 22:30:00 +0900
categories: infrastructure
tags: [argocd, gitops, kubernetes, k3d, wsl, kustomize]
excerpt: "I installed ArgoCD on a k3d cluster in WSL and set up Kustomize-based GitOps. This post shares the problems I ran into and how I solved them."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

I use ArgoCD at work, but this was only the second time I had installed it myself. Building ArgoCD on a test cluster in my local development environment gave me a much deeper understanding of the quirks of WSL, the constraints of k3d, and how ArgoCD works internally.

This post goes beyond a simple installation guide and covers **the philosophy of ArgoCD and the role of each component**, along with **the causes and fixes for the problems I ran into during the actual installation**, in detail.

## What is ArgoCD?

ArgoCD is a declarative GitOps CD (Continuous Delivery) tool for Kubernetes. It is a CNCF graduated project and one of the most widely used GitOps solutions in the Kubernetes ecosystem.

**The core philosophy of GitOps**

```
Git Repository (Single Source of Truth)
    ↓
ArgoCD watches continuously
    ↓
Detects Git state ≠ cluster state
    ↓
Syncs automatically (Auto-Sync)
    ↓
Cluster state = Git state (Desired State)
```

**The 3 core features of ArgoCD**

1. **Auto-Sync**: Applies Git changes to the cluster automatically
2. **Self-Heal**: Automatically reverts manual changes in the cluster back to the Git state
3. **Prune**: Automatically deletes resources from the cluster once they are deleted from Git

## ArgoCD architecture and components

To make sense of the problems I ran into during installation, I will first go through the ArgoCD architecture.

**ArgoCD component structure**

```
┌─────────────────────────────────────────────────────┐
│                  ArgoCD Server                      │  ← Serves the API/UI
│  - Serves the REST API                              │
│  - Serves the WebUI                                 │
│  - Handles CLI requests                             │
└─────────────────────────────────────────────────────┘
                      ↓
┌─────────────────────────────────────────────────────┐
│           Application Controller                    │  ← Core controller
│  - Watches Application resources                    │
│  - Compares Git state vs cluster state              │
│  - Runs synchronization (Sync)                      │
│  - Checks Health status                             │
└─────────────────────────────────────────────────────┘
          ↓                           ↓
┌──────────────────────┐    ┌─────────────────────────────┐
│   Repo Server        │    │  Kubernetes API             │
│  - Git clone         │    │  - Create/update resources  │
│  - Build manifests   │    │  - Query state              │
│  - Kustomize build   │    └─────────────────────────────┘
│  - Helm render       │
└──────────────────────┘
          ↓
┌──────────────────────┐
│   Dex Server         │
│  - SSO/OAuth auth    │
│  - RBAC integration  │
└──────────────────────┘
```

**The role of each component**

1. **API Server (argocd-server)**
    - Provides the user interfaces (UI, CLI, API)
    - Handles authentication and authorization
    - Handles requests to create or modify Applications
    - This component has to be exposed externally for UI/CLI access to work

2. **Application Controller (argocd-application-controller)**
    - **The brain of ArgoCD**
    - Continuously watches Application CRD resources
    - Polls the Git repository (every 3 minutes by default)
    - Compares the Desired State (Git) with the Actual State (cluster)
    - Runs an automatic sync when it detects OutOfSync

3. **Repo Server (argocd-repo-server)**
    - Connects to and clones Git repositories
    - Handles multiple formats such as Kustomize, Helm, and plain YAML
    - Generates manifests (kustomize build, helm template, and so on)
    - **Credentials (SSH keys, tokens) are used here**

4. **Dex Server (argocd-dex-server)**
    - SSO/OIDC integration
    - Integrates external identity providers such as GitHub, GitLab, and Google
    - Ties into the RBAC configuration

5. **Redis (argocd-redis)**
    - Cache store
    - Git repository cache
    - Stores session information

## Installation environment

I did this installation in an environment with the following constraints.

**Environment**
- **OS**: WSL2 (Windows Subsystem for Linux)
- **Kubernetes**: k3d (a lightweight Docker-based k3s cluster)
- **Cluster**: alloy-kafka-dev (single server node)
- **Tooling**: Kustomize (base/overlays pattern)
- **Repository**: Private GitHub repository

**What is unusual about this environment**
- WSL2 uses a separate virtual network, which isolates it from the Windows host
- k3d runs as Docker containers, so ordinary NodePort exposure is limited
- It is a development environment rather than an air-gapped one, but it uses a private repository

## Kustomize-based configuration strategy

Following the principle that ArgoCD itself should also be managed through GitOps, I applied the Kustomize base/overlays pattern.

**Directory structure**

```
kustomization/
├── argocd/
│   ├── base/
│   │   ├── kustomization.yaml
│   │   └── namespace.yaml
│   └── overlays/
│       ├── k3d-alloy-kafka-dev/
│       │   └── kustomization.yaml
│       ├── k3d-central/
│       │   └── kustomization.yaml
│       └── production/
│           └── kustomization.yaml
└── applications/
    ├── k3d-alloy-kafka-dev/
    │   ├── app-of-apps.yaml
    │   ├── monitoring-app.yaml
    │   └── fluent-bit-app.yaml
    └── k3d-central/
        └── ...
```

**base configuration**

```yaml
# argocd/base/kustomization.yaml
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization

namespace: argocd

resources:
  - namespace.yaml
  - https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml

patches:
  - patch: |-
      apiVersion: apps/v1
      kind: Deployment
      metadata:
        name: argocd-server
      spec:
        template:
          spec:
            containers:
              - name: argocd-server
                command:
                  - argocd-server
                args:
                  - --insecure
    target:
      kind: Deployment
      name: argocd-server
```

It references the official manifest directly and adjusts it for a development environment with the --insecure option.

```yaml
overlay configuration

# argocd/overlays/k3d-alloy-kafka-dev/kustomization.yaml
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization

namespace: argocd

resources:
  - ../../base

patches:
  - target:
      kind: Service
      name: argocd-server
    patch: |-
      - op: replace
        path: /spec/type
        value: LoadBalancer

replicas:
  - name: argocd-server
    count: 1
  - name: argocd-repo-server
    count: 1
  - name: argocd-application-controller
    count: 1
```

The service type, replica counts, and similar settings can be set differently per environment.

Problems I ran into during installation

Problem 1: ArgoCD Server CrashLoopBackOff

```bash
Symptom

$ kubectl get pods -n argocd
NAME                             READY   STATUS             RESTARTS
argocd-server-56754b5dc-pm84v    0/1     CrashLoopBackOff   6 (2m ago)
argocd-dex-server-5888d77d45-z   0/1     CrashLoopBackOff   6 (92s ago)

Checking the logs

$ kubectl logs -n argocd deployment/argocd-server
Error: unknown command "/usr/local/bin/argocd-server" for "argocd-server"
```

Root cause analysis

The Deployment manifest in ArgoCD v3.1.9 looks like this.

```
spec:
  template:
    spec:
      containers:
        - name: argocd-server
          args:
            - /usr/local/bin/argocd-server  # original manifest
```

The patch I wrote was this.

```
patches:
  - patch: |-
      spec:
        template:
          spec:
            containers:
              - name: argocd-server
                command:
                  - argocd-server
                  - --insecure
```

The heart of the problem: setting command in Kubernetes does not fully replace the original args. The args stay in place and the command is added on top of them.
The result was the following.

- The command that actually ran

```
argocd-server --insecure /usr/local/bin/argocd-server
```

/usr/local/bin/argocd-server was treated as an argument, which produced the "unknown command" error.

Fix

Specify both command and args explicitly.

```
patches:
  - patch: |-
      apiVersion: apps/v1
      kind: Deployment
      metadata:
        name: argocd-server
      spec:
        template:
          spec:
            containers:
              - name: argocd-server
                command:
                  - argocd-server
                args:
                  - --insecure
    target:
      kind: Deployment
      name: argocd-server
```

Lesson: when using a Kustomize patch, you need an accurate understanding of the structure of the original manifest. You have to know exactly how command and args relate to each other to avoid unexpected behavior.

Problem 2: Port forwarding fails in WSL

Symptom

```
$ kubectl port-forward svc/argocd-server -n argocd 8080:443
Forwarding from 127.0.0.1:8080 -> 8080

# In another terminal
$ netstat -tuln | grep 8080
tcp  0  0  127.0.0.1:8080  0.0.0.0:*  LISTEN
```

Port forwarding started normally, but the connection failed when I opened http://localhost:8080 from a Windows browser.

Root cause analysis: WSL2 network architecture

```
Windows Host (192.168.0.100)
    ↓
┌────────────────────────────────┐
│  WSL2 virtual network          │
│  (192.168.164.143)             │
│                                │
│  kubectl port-forward          │
│    → binds to 127.0.0.1:8080   │  ← Not reachable from Windows!
│                                │
│  k3d cluster                   │
│    → Docker network            │
└────────────────────────────────┘
```

WSL2 uses a Hyper-V based virtual network. By default kubectl port-forward binds only to 127.0.0.1 (localhost), which is valid only inside WSL. It is a different network interface from localhost on the Windows host.

Fix 1: Use the --address option

```
$ kubectl port-forward svc/argocd-server -n argocd 8080:80 --address 0.0.0.0
Forwarding from 0.0.0.0:8080 -> 80

# Now reachable on every interface
$ netstat -tuln | grep 8080
tcp  0  0  0.0.0.0:8080  0.0.0.0:*  LISTEN
```

It is now reachable from Windows at the following addresses.
- http://localhost:8080 (WSL forwards the Windows port automatically)
- http://192.168.164.143:8080 (direct access to the WSL IP)

Fix 2: Trying a LoadBalancer

k3d provides a built-in LoadBalancer based on Traefik.

```
patches:
  - target:
      kind: Service
      name: argocd-server
    patch: |-
      - op: replace
        path: /spec/type
        value: LoadBalancer
```

However, the k3d LoadBalancer needs its port mapping at cluster creation time.

```
$ k3d cluster create mycluster -p "8080:80@loadbalancer"
```

On a cluster that already exists, the LoadBalancer port cannot be exposed without recreating the cluster, so in the end I went with the --address 0.0.0.0 approach.

```
kubectl port-forward svc/argocd-server -n argocd 8080:80 --address 0.0.0.0
```

Problem 3: Private GitHub repository authentication failure

Symptom

As soon as I deployed the Application, the following error appeared.

```
$ kubectl describe application app-of-apps -n argocd
...
Message: Failed to load target state: failed to generate manifest for source 1 of 1:
          rpc error: code = Unknown desc = failed to list refs:
          authentication required: Repository not found.
```

Root cause analysis: the Repo Server authentication process

```
Application Controller
    ↓ "Fetch the Git state"
Repo Server
    ↓ "Which Git address?"
Checks the Application's spec.source.repoURL
    ↓
Looks up Secrets (label: argocd.argoproj.io/secret-type=repository)
    ↓
Finds the credentials for the matching URL
    ↓
❌ No credentials → "Repository not found"
```

When accessing a Git repository, the ArgoCD Repo Server attempts authentication in the following order.

1. Look up Secrets that carry the argocd.argoproj.io/secret-type=repository label
2. Match the Secret's url field against the Application's repoURL
3. If they match, use the credentials in that Secret (SSH key or token)
4. If no Secret matches, attempt access without authentication → fails for a private repo

Fix: authentication with an SSH key

1. Generate an SSH key and register it on GitHub

```
$ ssh-keygen -t rsa -C "argocd@k3d"
$ cat ~/.ssh/id_rsa.pub
# Register the public key under GitHub Settings > Deploy keys > Add deploy key
```

2. Register the SSH credentials in ArgoCD

```
$ kubectl create secret generic github-repo-secret \
  --from-file=sshPrivateKey=$HOME/.ssh/id_rsa \
  --namespace argocd

$ kubectl label secret github-repo-secret \
  argocd.argoproj.io/secret-type=repository \
  --namespace argocd

$ kubectl patch secret github-repo-secret \
  --namespace argocd \
  --type merge \
  -p '{"stringData":{"type":"git","url":"git@github.com:dongjangoon/infrastructure-charts.git"}}'
```

The structure of the Secret is as follows.

```
apiVersion: v1
kind: Secret
metadata:
  name: github-repo-secret
  namespace: argocd
  labels:
    argocd.argoproj.io/secret-type: repository
stringData:
  type: git
  url: git@github.com:dongjangoon/infrastructure-charts.git
data:
  sshPrivateKey: <base64-encoded-private-key>
```

3. Match the format of the Application's repoURL

There was an important trap here. I first wrote the Application like this.

```
spec:
  source:
    repoURL: https://github.com/dongjangoon/infrastructure-charts.git
```

But the Secret had the SSH URL registered.

```
Secret: git@github.com:dongjangoon/infrastructure-charts.git
Application: https://github.com/dongjangoon/infrastructure-charts.git
```

If the URLs do not match exactly, ArgoCD cannot find the Secret.

The correction was this.

```
spec:
  source:
    repoURL: git@github.com:dongjangoon/infrastructure-charts.git  # changed to the SSH format
```

ArgoCD repository authentication works by URL string matching. HTTPS and SSH are treated as completely different URLs, so the Secret's URL and the Application's repoURL have to match exactly. You need to pick either SSH or HTTPS and use the same format consistently across every Application.

## Implementing the App of Apps pattern

When you manage dozens of Applications at work, deploying each one by hand is inefficient. The App of Apps pattern is the core ArgoCD pattern that solves this.

What is the App of Apps pattern?

```
app-of-apps (Application)
    ↓ References the applications/ directory in the Git repository
    ↓ That directory contains multiple Application YAML files
    ├─ monitoring-app.yaml (Application)
    │    ↓ References monitoring/overlays/k3d-alloy-kafka-dev
    │    ↓ Deploys Prometheus, Grafana, Jaeger, and others
    │
    ├─ fluent-bit-app.yaml (Application)
    │    ↓ References fluent-bit/overlays/k3d-alloy-kafka-dev
    │    ↓ Deploys the Fluent-bit DaemonSet
    │
    └─ (New Applications are detected and deployed automatically when added)
```

App of Apps Application definition

```
# applications/k3d-alloy-kafka-dev/app-of-apps.yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: app-of-apps
  namespace: argocd
  finalizers:
    - resources-finalizer.argocd.argoproj.io
spec:
  project: default

  source:
    repoURL: git@github.com:dongjangoon/infrastructure-charts.git
    targetRevision: main
    path: kustomization/applications/k3d-alloy-kafka-dev  # Manages every Application in this directory

  destination:
    server: https://kubernetes.default.svc
    namespace: argocd

  syncPolicy:
    automated:
      prune: true        # Applications deleted from Git are also deleted from the cluster
      selfHeal: true     # Automatically reverts manual changes
      allowEmpty: false
    syncOptions:
      - CreateNamespace=true
```

Child Application definition

```
# applications/k3d-alloy-kafka-dev/monitoring-app.yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: monitoring
  namespace: argocd
spec:
  project: default

  source:
    repoURL: git@github.com:dongjangoon/infrastructure-charts.git
    targetRevision: main
    path: kustomization/monitoring/overlays/k3d-alloy-kafka-dev

  destination:
    server: https://kubernetes.default.svc
    namespace: monitoring

  syncPolicy:
    automated:
      prune: true
      selfHeal: true
```

Deployment

```
# Deploy only a single Application
$ kubectl apply -f applications/k3d-alloy-kafka-dev/app-of-apps.yaml

# App of Apps deploys the child Applications automatically
$ kubectl get applications -n argocd
NAME          SYNC STATUS   HEALTH STATUS
app-of-apps   Synced        Healthy
monitoring    Synced        Healthy
fluent-bit    Synced        Healthy
```

Advantages of App of Apps

1. Single entry point: one deployment manages every Application
2. Declarative management: adding a new Application to Git is enough for it to be deployed automatically
3. Per-environment separation: split directories to build a different App of Apps for dev/staging/prod
4. GitOps end to end: the Application definitions themselves are also managed in Git

How it is used in practice

```
# 1. Add a new Application
$ vim applications/k3d-alloy-kafka-dev/elasticsearch-app.yaml
$ git add . && git commit -m "feat: add elasticsearch"
$ git push

# 2. ArgoCD detects it automatically (within 3 minutes)
# 3. app-of-apps detects OutOfSync
# 4. The elasticsearch Application is created and deployed automatically

# If you want a manual sync:
$ kubectl patch application app-of-apps -n argocd --type merge \
  -p '{"metadata":{"annotations":{"argocd.argoproj.io/refresh":"normal"}}}'
```

Key ArgoCD settings

This section collects the settings that are adjusted most often in practice.

1. syncPolicy.automated

```
syncPolicy:
  automated:
    prune: true        # Deleted from Git → also deleted from the cluster
    selfHeal: true     # Manual change in the cluster → reverted to the Git state
    allowEmpty: false  # Prevents syncing an empty directory
```

- With prune: false, cluster resources remain even after the file is deleted from Git (safe, but causes drift)
- With selfHeal: false, manual changes are kept (useful when debugging)
- In practice, production is often set to automated: false so that deployment happens after manual approval

2. syncOptions

```
syncOptions:
  - CreateNamespace=true       # Creates the namespace automatically
  - PrunePropagationPolicy=foreground  # Controls deletion order
  - PruneLast=true            # Deletion happens last
  - ApplyOutOfSyncOnly=true   # Applies only OutOfSync resources
```

- Without CreateNamespace=true, the namespace has to be created in advance
- PruneLast=true deletes old resources after the new ones are created (Blue-Green pattern)

3. retry policy

```
retry:
  limit: 5               # Maximum number of retries
  backoff:
    duration: 5s        # Initial wait time
    factor: 2           # Exponential backoff
    maxDuration: 3m    # Maximum wait time
```

It retries automatically on network instability or transient errors.

4. Application Controller settings

```
# argocd-cm ConfigMap
data:
  timeout.reconciliation: 180s  # Git polling interval (3 minutes by default)
  application.instanceLabelKey: argocd.argoproj.io/instance  # Label for resource tracking
```

Shortening the polling interval makes changes show up faster, but it increases the load on the Git server.

5. Resource Health checks

ArgoCD uses different criteria to judge Health for each resource type.

```
| Resource type | Healthy condition                                      |
|---------------|--------------------------------------------------------|
| Deployment    | availableReplicas == replicas                          |
| StatefulSet   | readyReplicas == replicas                              |
| Service       | Always Healthy                                         |
| Ingress       | loadBalancer.ingress exists                            |
| Pod           | phase == Running && containerStatuses[*].ready == true |
```

For custom CRDs, the Health check logic can be defined in argocd-cm.

## Closing thoughts

Once Git becomes the Single Source of Truth, the full history of infrastructure changes is traceable, a rollback takes a single git revert, and the same review process used for code can be applied to infrastructure.
