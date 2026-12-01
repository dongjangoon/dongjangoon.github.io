---
layout: single
title: "Does Restarting containerd Restart Your Pods?"
date: 2025-11-08 09:00:00 +0900
categories: kubernetes
tags: [kubernetes, system, containerd]
excerpt: "I looked into why restarting containerd on Kubernetes does not interrupt running Pods."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

### How it started

To fix [an OpenSearch configuration (memlock) problem](https://dongjangoon.github.io/infrastructure/2025/09/15/opensearch-ulimit-troubleshooting/), I had added a setting to the containerd systemd unit on a worker node, and I needed to restart containerd for it to take effect.

Going in, I expected the Pods to restart and the service to see a brief interruption.

I was able to go ahead because the work fell in a window when developers were not using the cluster. But when I checked afterwards whether the Pods on that worker node had restarted, they had not, contrary to what I expected.

To find out why, I read up on containerd and CRI.

## containerd architecture

containerd does not manage every container directly as a single daemon. Instead, it manages containers through a layered structure.
```
containerd (daemon) → containerd-shim (process) → runc (OCI runtime) → container process
```

A separate `containerd-shim` process is created for each container, and this shim acts as the parent process of the actual container process.

### What containerd-shim does

containerd-shim has the following important responsibilities.

1. **STDIO management**: keeps the container's standard I/O streams open
2. **Signal forwarding**: delivers signals such as SIGTERM and SIGKILL to the container
3. **Exit status reporting**: reports the exit code to containerd when the container exits
4. **Zombie process prevention**: takes care of reaping the container process

The most important point is that containerd-shim **runs independently of the containerd daemon**.

## What happens when containerd restarts

Here is how containerd starts a container.

1. containerd forks to create a containerd-shim process
2. containerd-shim calls runc to create the container
3. runc starts the container process and exits
4. containerd-shim remains as the parent process of the container process

After that, the process tree looks like this.
```bash
systemd
  └─ containerd-shim
       └─ container process
```

When the containerd daemon restarts, the following happens.

1. Only the containerd daemon process exits and restarts
2. The containerd-shim processes become orphan processes and are reparented as children of systemd
3. Each container process keeps running normally under its shim parent
4. Once containerd has finished restarting, it reads its state information from locations such as `/run/containerd` and reconnects to the existing containers

### Checking how the process tree changes

You can observe this behavior by looking at the actual process tree.
```bash
# while containerd is running
pstree -p | grep containerd
# systemd(1)───containerd(1234)─┬─containerd-shim(5678)───nginx(9012)
#                                └─containerd-shim(5679)───redis(9013)

# after restarting containerd
pstree -p | grep containerd
# systemd(1)───containerd(1235)  (new PID)
# systemd(1)─┬─containerd-shim(5678)───nginx(9012)  (existing shim, child of systemd)
#            └─containerd-shim(5679)───redis(9013)
```

## How Kubernetes relates to CRI

In Kubernetes, the container runtime is reached through CRI (Container Runtime Interface).
```
kubelet ←[CRI gRPC]→ containerd ←→ containerd-shim ←→ container
```

### CRI (Container Runtime Interface)

CRI is the standard interface Kubernetes created so that it could support a variety of container runtimes. kubelet only needs to know the CRI interface, and the actual implementation can be swapped out.

**Major CRI implementations**

- **containerd**: a CNCF project, currently the most widely used
- **CRI-O**: led by Red Hat, the default runtime for OpenShift
- **Docker Engine**: used through dockershim (removed in Kubernetes 1.24)

### Impact of restarting containerd on Kubernetes

When containerd is restarted, the following happens.

1. The CRI connection between kubelet and containerd is briefly lost
2. Container processes keep running under their shims
3. After containerd finishes restarting, kubelet reconnects and normal operation resumes

**Limitations during the restart**

- New Pods cannot be created
- Container images cannot be pulled
- Commands such as `kubectl exec` and `kubectl logs` cannot be run
- Container log collection is temporarily paused

However, the applications in containers that were already running are not affected.

## kubelet's role and impact

For comparison, let's also look at what happens when kubelet restarts.

### What kubelet does

kubelet is the Kubernetes agent that runs on each node, and it does the following.

1. **Pod management**: receives Pod specs from the API server and runs them
2. **Status reporting**: continuously reports Pod/Node status to the API server
3. **Health checks**: runs liveness/readiness probes
4. **Resource management**: monitors CPU/Memory usage

### Impact of restarting kubelet
```bash
# stop kubelet
systemctl stop kubelet

# containers keep running, but
kubectl get pods  # still in Running state

# node status changes after about 40 seconds
kubectl get nodes
# NAME       STATUS     ROLES    AGE   VERSION
# worker-1   NotReady   <none>   10d   v1.28.0

# limitations
# - new Pods cannot be scheduled
# - kubectl exec/logs cannot be run
# - liveness/readiness probes stop working
# - Pod Eviction starts after about 5 minutes (rescheduled to other nodes)
```

## Real-world operations scenarios

### Upgrading containerd without downtime

Thanks to this design, containerd can be upgraded without downtime even in production. The OpenSearch work I mentioned at the start should also have begun by cordoning the node, as shown below.

```bash
# 1. cordon the node to prevent new Pods from being scheduled
kubectl cordon worker-1

# 2. upgrade containerd
apt-get update && apt-get install -y containerd

# 3. restart containerd
systemctl restart containerd

# 4. verify, then uncordon
kubectl get pods -o wide | grep worker-1  # check Pod status
kubectl uncordon worker-1
```

### Understanding daemons and process management

It helps to think of containerd as a "manager" or "coordinator". It is similar to the Kubernetes Operator pattern.
```
Operator down → managed resources keep running → Operator restarts → management resumes
containerd down → shims and containers keep running → containerd restarts → management resumes
```

**The traditional approach (early Docker)**
```
dockerd → container process
```
When dockerd died, every container went down with it.

**The modern approach (containerd + shim)**
```
containerd → containerd-shim → container process
(restarted)  (kept alive)
```
Even if containerd dies, the containers keep running.

## Summary

Restarting containerd does not restart Pods for the following reasons.

1. An intermediate process called containerd-shim manages each container directly
2. containerd only acts as a manager and has no direct parent-child relationship with the actual container process
3. When containerd restarts, the shims and containers keep running independently
4. Once containerd is back up, it recovers the existing state and resumes management

This design makes it possible to upgrade the container runtime without downtime and supports stable operations in production.

## References

- [Kubernetes CRI (Container Runtime Interface)](https://kubernetes.io/docs/concepts/architecture/cri/)
- [containerd GitHub Repository](https://github.com/containerd/containerd)
- [Kubernetes Components - kubelet](https://kubernetes.io/docs/concepts/overview/components/#kubelet)
