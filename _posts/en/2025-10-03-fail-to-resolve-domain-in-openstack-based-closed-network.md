---
layout: single
title: "Troubleshooting Kubernetes DNS Resolution Failures in Alpine-Based Containers"
date: 2025-10-03 14:30:00 +0900
last_modified_at: 2025-10-04
categories: infrastructure
tags: [kubernetes, alpine, dns, musl, coredns, troubleshooting]
excerpt: "How I analyzed and fixed external domain DNS resolution failures in Alpine-based containers on Kubernetes in an air-gapped network."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## The problem

DNS resolution started failing in an air-gapped cloud environment built on OpenStack.

**Environment**
- A multi-cluster Kubernetes environment built on a managed service (similar to EKS)
- An air-gapped network where clusters talk to each other through an internal DNS server
- The CoreDNS `forward` setting points at the internal DNS server

**Symptoms**

DNS resolution failed when a Pod in one cluster sent a request to another cluster. Running `nslookup` in the affected Pod gave the following results.
- External DNS resolution: failed
- Kubernetes internal DNS resolution: worked

The Pod's `/etc/resolv.conf` looked like this.

```bash
search  example-namespace.svc.cluster.local svc.cluster.local cluster.local openstacklocal
nameserver 10.xxx.x.xx  # CoreDNS IP
options ndots:5
```

Running `nslookup` against an external domain failed with the error `server can't find openstacklocal: NXDOMAIN`.

## Root cause analysis

This turned out to be an issue the community already knew about.
- [k3s #6132](https://github.com/k3s-io/k3s/issues/6132)
- [kubernetes #112135](https://github.com/kubernetes/kubernetes/issues/112135)

**The root cause: how musl libc handles DNS**

Alpine Linux uses `musl libc` instead of `glibc` to stay small. The two libraries handle search domains differently.

- **musl libc (Alpine)**: when it gets `NXDOMAIN` for the `openstacklocal` domain, it stops searching immediately and returns an error
- **glibc (typical Linux)**: even if `openstacklocal` does not exist, it queries the original domain once more and succeeds

So `openstacklocal` had to be removed from the search list in `/etc/resolv.conf`.

## Fix 1: set dnsConfig directly

The most direct fix is to set `dnsConfig` and `dnsPolicy` in the Deployment.

```yaml
# add under spec.template.spec
dnsConfig:
  nameservers: 
    - 10.xxx.x.xx  # CoreDNS IP
  searches:
    - example-namespace.svc.cluster.local
    - svc.cluster.local
    - cluster.local
  options:
    - name: ndots
      value: "5"
dnsPolicy: None
```

**Caution: dnsPolicy must be set to None**

The default `dnsPolicy` is `ClusterFirst`. With it, the resolver goes through the Pod's search domains and then also goes through the search domains in the node's `/etc/resolv.conf`. The node still has `openstacklocal`, so the same problem occurs.

With `dnsPolicy: None`, only the Pod's search list is tried and then the FQDN is queried right away.

**Limitations**
- Every Alpine-based image has to be identified
- The setting has to be edited in each namespace
- If the CoreDNS IP differs per cluster, it has to be changed one by one
- It does not scale

## Fix 2: change the kubelet configuration

A more fundamental fix is to manage this globally through the kubelet configuration on the nodes.

**How a Pod's /etc/resolv.conf is generated**

```bash
Pod creation request (namespace: production)
    ↓
kubelet DNS configurer runs
    ↓
Step 1: build the cluster search list
  - production.svc.cluster.local
  - svc.cluster.local
  - cluster.local
    ↓
Step 2: append the node search list ← this part is controlled through kubelet
  - openstacklocal
  - internal.company.com
    ↓
Final search:
  production.svc.cluster.local svc.cluster.local cluster.local openstacklocal internal.company.com
```

**Using the kubelet --resolv-conf parameter**

When kubelet is started by systemd, the `--resolv-conf` parameter specifies which resolv.conf file it reads.

1. Create a separate resolv.conf file without `openstacklocal` (for example, `/etc/resolv-k8s.conf`)
2. Change the kubelet configuration to read that file
3. Add this setting to the cloud-init script so it is applied automatically when a node is created

This keeps the node's default `/etc/resolv.conf` as it is and applies the modified DNS settings only to Pods.

## Why does the node need openstacklocal?

A natural question is "Why not just remove `openstacklocal` from the node's `/etc/resolv.conf`?"

That is not an option. The reason is **Cluster Autoscaling**.

- The cloud is currently built on OpenStack
- Beyond Pod-level HPA, Cluster Autoscaling is used to scale the worker nodes themselves
- In an OpenStack environment, nodes identify and number one another through the `openstacklocal` domain
- Without this domain, Cluster Autoscaling does not work properly

So the kubelet configuration approach was the best option, because it **fixed only the Pod-level DNS problem while keeping node-level autoscaling intact**.

## Fix 3: policy management with Kyverno

As another alternative, I also considered cluster-wide policy management with Kyverno.

**What is Kyverno?**

Kyverno is a CNCF project, an open source tool that implements Kubernetes Mutating/Validating Webhooks declaratively. It lets you set cluster-wide policies with YAML alone, without writing code.

**Kubernetes resource creation flow**

```
kubectl apply
    ↓
API Server receives the request
    ↓
Authentication
    ↓
Authorization
    ↓
┌─────────────────────────────┐
│  Admission Control stage    │
│  (Kyverno runs here)        │
│                             │
│  → Mutating Webhooks        │  ← Kyverno mutates the resource
│  → Validating Webhooks      │  ← Kyverno validates
└─────────────────────────────┘
    ↓
Validation (schema validation)
    ↓
Stored in etcd
    ↓
Controller starts the rollout
```

**Kyverno configuration example**

```yaml
# policy that applies dnsConfig
apiVersion: kyverno.io/v1
kind: ClusterPolicy
metadata:
  name: set-dns-config
spec:
  rules:
    - name: enforce-dns-config
      match:
        resources:
          kinds:
            - Pod
      mutate:
        patchStrategicMerge:
          spec:
            dnsConfig:
              searches:
                - "{{request.object.metadata.namespace}}.svc.cluster.local"
                - svc.cluster.local
                - cluster.local
              options:
                - name: ndots
                  value: "5"
```

```yaml
# policy that applies dnsPolicy
apiVersion: kyverno.io/v1
kind: ClusterPolicy
metadata:
  name: force-dns-policy-none
spec:
  rules:
    - name: set-dns-policy-none
      match:
        resources:
          kinds:
            - Pod
      mutate:
        patchStrategicMerge:
          spec:
            dnsPolicy: None
```

**Advantages of Kyverno**
- Managed per cluster, with no per-node configuration
- Declarative management through YAML
- Easy to version and to automate deployment

## Closing thoughts

The DNS resolution problem in Alpine-based containers comes from how `musl libc` behaves, and there are three ways to fix it.

1. **Set dnsConfig directly**: fast, but scales poorly
2. **Change the kubelet configuration**: managed at the node level, compatible with autoscaling
3. **Apply a Kyverno policy**: declarative, easy to maintain

Which one fits depends on the environment and requirements. With Cluster Autoscaling in mind, my team went with **the kubelet configuration change**. `Kyverno` is a somewhat more convenient solution, but it is open source and I felt we had not reviewed it enough, so adopting it is on hold.

I hope this post helps anyone running multiple clusters in an air-gapped environment.
