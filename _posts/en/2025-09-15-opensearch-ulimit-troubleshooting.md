---
layout: single
title: "Troubleshooting memlock for OpenSearch on Kubernetes"
date: 2025-09-15 11:01:00 +0900
last_modified_at: 2025-09-19
categories: infrastructure
tags: [opensearch, kubernetes, memlock, containerd, troubleshooting]
excerpt: "How I resolved a JVM memory lock error that occurred when running OpenSearch on Kubernetes."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

### About OpenSearch

OpenSearch is an open source search and analytics engine developed under the Apache 2.0 license. It was forked from Elasticsearch 7.10.2, its development is led by AWS, and it is used for log analysis, real-time monitoring, security analytics, and more.

It is widely used on Kubernetes as an alternative to the ELK stack, and to optimize search performance it offers a memory lock feature that pins the JVM heap to physical memory.

In this post I go through a memory lock error that occurred when running OpenSearch in a Kubernetes Pod, and how I resolved it.

## The problem

### What is memory locking (memlock)?

Memory locking prevents the JVM heap from being swapped out to disk. In OpenSearch it is enabled with the `bootstrap.memory_lock: true` setting.

Memory locking has the following advantages.
- **Consistent performance**: memory is never swapped, so response times stay stable
- **Sustained high performance**: fast processing through memory access alone, with no disk I/O
- **Predictable latency**: no sudden performance drops caused by swapping

To use this feature, however, the system needs the `IPC_LOCK` and `SYS_RESOURCE` capabilities and an appropriate `RLIMIT_MEMLOCK` setting.

### The memlock error

When I ran the OpenSearch Pod on Kubernetes, the following error occurred.

```
WARNING: A terminally deprecated method in java.lang.System has been called
WARNING: System::setSecurityManager has been called by org.opensearch.bootstrap.OpenSearch
WARNING: Please consider reporting this to the maintainers of org.opensearch.bootstrap.OpenSearch
WARNING: System::setSecurityManager will be removed in a future release
[sxa-sts-os-0] Unable to lock JVM Memory: error=12, reason=Cannot allocate memory
```

**The core problem**: OpenSearch tried to lock the JVM memory but failed because it lacked system privileges

Because of this error, the OpenSearch Pod did not start properly. When I checked with `ulimit -l` inside the Pod, the memory lock limit was set very low.

```bash
$ ulimit -l
65536  # limited to 64KB
```

## Working toward a fix

At first I tried Kubernetes-native approaches.

### What I tried

**1. SecurityContext settings**
```yaml
securityContext:
  capabilities:
    add:
      - IPC_LOCK
      - SYS_RESOURCE
```

**2. Using an Init Container**
```yaml
initContainers:
- name: configure-sysctl
  securityContext:
    privileged: true
  command: ['sh', '-c', 'ulimit -l unlimited']
```

**3. Disabling memory locking**
```yaml
env:
- name: bootstrap.memory_lock
  value: "false"
```

The first and second approaches failed because of the cluster's security policies or permission restrictions, and the third was only a stopgap that was undesirable for performance.

### Finding the real fix

After a lot of trial and error, I found that the fix was to modify the systemd service configuration of containerd.

## The fix

In the end, the most effective solution was to add a setting to the containerd systemd service that removes the memory lock limit.

### Modifying the containerd service configuration

```bash
# create an override file for the containerd service
sudo systemctl edit containerd
```

Or create the file directly.

```bash
sudo vi /etc/systemd/system/containerd.service.d/override.conf
```

Add the following content.

```ini
[Service]
LimitMEMLOCK=infinity
```

### Applying it to the system

```bash
# reload the systemd daemon
sudo systemctl daemon-reload

# restart the containerd service
sudo systemctl restart containerd
```

### Verification

After restarting the Pod, I checked the memory lock limit.

```bash
$ kubectl exec -it opensearch-pod -- ulimit -l
unlimited  # success!
```

In the OpenSearch logs, the memory lock errors were gone and the node started normally.

```
[opensearch-node] loaded [], sites []
[opensearch-node] initialized
[opensearch-node] starting ...
[opensearch-node] started
```

## Performance comparison

### Memory locking enabled vs. disabled

| Item | memory_lock: true | memory_lock: false |
|------|-------------------|-------------------|
| Query response time | 10-50ms (consistent) | 10ms-2000ms+ (high variance) |
| Indexing performance | Stable | Intermittent sharp drops |
| Memory usage | Pinned to physical memory | Can be swapped |
| System stability | Predictable | Unstable when memory runs low |

In a real production environment, enabling memory locking is far better for both performance and stability.

### Final OpenSearch configuration

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: opensearch-config
data:
  opensearch.yml: |
    cluster.name: opensearch-cluster
    node.name: opensearch-node
    bootstrap.memory_lock: true  # enable memory locking
    discovery.type: single-node
    
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: opensearch
spec:
  template:
    spec:
      containers:
      - name: opensearch
        image: opensearchproject/opensearch:2.10.0
        env:
        - name: "OPENSEARCH_JAVA_OPTS"
          value: "-Xms2g -Xmx2g"
        resources:
          limits:
            memory: "4Gi"
          requests:
            memory: "4Gi"
```

## Closing thoughts

At first I tried to solve this by editing `/etc/security/limits.conf` on the worker nodes, but that did not work. limits.conf applies only to new user sessions and has no effect on systemd services that are already running (containerd) or on Pods. So the systemd configuration of the containerd service itself had to be changed. (For reference, the worker nodes were running Ubuntu 22.04.)

I also confirmed that running a search engine like OpenSearch requires both of the following system settings.
- **vm.max_map_count**: lifts the limit on memory map areas
- **LimitMEMLOCK**: lifts the memory lock limit

Approaches such as the Kubernetes SecurityContext or an Init Container work in theory, but in real production environments they often fail because of security policies or permission restrictions. A systemd service setting, by contrast, applies consistently to every container at the system level, which makes it more reliable.

When running memory-intensive applications such as OpenSearch or Elasticsearch in particular, this kind of system-level optimization can have a large effect on performance. I think it is important to consider tuning at the infrastructure level together with application-level settings.

### References

- [Kubernetes Security Context](https://kubernetes.io/docs/tasks/configure-pod-container/security-context/)
- [containerd systemd configuration](https://github.com/containerd/containerd/blob/main/docs/ops.md#systemd)
