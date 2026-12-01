---
layout: single
title: "Optimizing Kubernetes Operations: Storage, NTP Synchronization, and Health Probe Settings"
date: 2025-09-10 14:00:00 +0000
last_modified_at: 2025-09-14
categories: kubernetes
tags: [storage, ntp, health-probe, storageclass, liveness, readiness, startup-probe]
excerpt: "A guide to storage settings, time synchronization, and health probe tuning for running a Kubernetes cluster reliably"
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

# Optimizing Kubernetes Operations: Storage, NTP Synchronization, and Health Probe Settings

Running a production Kubernetes cluster reliably depends on getting the basic infrastructure right, including storage settings, time synchronization between nodes, and application health checks. In this post I look at these operational pieces from a practical point of view.

## StorageClass settings and data retention policy

### When should a StorageClass use Retain vs Delete?

In production, the risk of data loss makes `Retain` the default policy, while development/test environments use `Delete` to save cost.

**NAS-backed StorageClass (data retained)**
```yaml
# NAS Retain - for production environments
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
  name: nfs-retain-sc
parameters:
  server: 192.168.1.100  # NAS IP
  share: /nfs/production  # NAS Path
provisioner: nfs.csi.k8s.io
reclaimPolicy: Retain
volumeBindingMode: Immediate
```

**Cloud object storage integration**
```yaml
# S3-compatible object storage integration
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
  name: s3-storage-sc
provisioner: ch.ctrox.csi.s3-driver
parameters:
  mounter: rclone
  bucket: "my-k8s-storage"
  region: "ap-northeast-2"
  endpoint: "https://s3.ap-northeast-2.amazonaws.com"
```

### What about archiving when a retained PV is deleted?

Some storage provisioners offer an `archiveOnDelete` or `archived` parameter that archives the data when a PV is deleted instead of physically deleting it.

**NFS CSI Driver archive settings**
```yaml
# Move to an archive folder on delete
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
  name: nfs-archive-sc
provisioner: nfs.csi.k8s.io
parameters:
  server: 192.168.1.100
  share: /nfs/production
  archiveOnDelete: "true"  # archive when the PV is deleted
reclaimPolicy: Retain
```

With this setting, even if you delete a PV manually, the actual data is moved to an archive directory, which prevents it from being removed completely. This is useful when data has to be recovered.

### Why set volumeBindingMode to Immediate?

`volumeBindingMode: Immediate` binds the volume as soon as the PVC is created. Storage that is reachable regardless of node location, such as NAS or object storage, can be bound quickly, so this setting is used for it. Local storage or EBS in a specific availability zone, on the other hand, uses `WaitForFirstConsumer` so that binding happens after the Pod is scheduled.

## Cluster time synchronization (NTP) settings

### What goes wrong when node clocks drift apart?

Kubernetes manages its state through etcd, and a large time difference between nodes can cause problems in lease renewal, log timestamps, certificate validity checks, and more.

**Checking the time on each node**
```bash
# Check the heartbeat time of every node
kubectl get nodes -o custom-columns=NAME:.metadata.name,TIME:.status.conditions[0].lastHeartbeatTime
```

**Time synchronization settings on Ubuntu nodes**
```bash
# Install chrony and configure the AWS NTP servers
sudo apt-get update && sudo apt-get install -y chrony

# AWS-specific NTP servers (recommended)
sudo tee -a /etc/chrony/chrony.conf > /dev/null << 'EOF'
pool 0.amazon.pool.ntp.org iburst
pool 1.amazon.pool.ntp.org iburst
pool 2.amazon.pool.ntp.org iburst
pool 3.amazon.pool.ntp.org iburst

# Korean public NTP servers (backup)
pool kr.pool.ntp.org iburst
EOF

sudo systemctl restart chrony
sudo systemctl enable chrony

# Check the synchronization sources and status
chronyc sources
chronyc tracking
```

**Amazon Linux 2023 settings**
```bash
# Tune the chrony configuration
sudo tee /etc/chrony.conf > /dev/null << 'EOF'
driftfile /var/lib/chrony/drift
makestep 1.0 3
rtcsync

pool 0.amazon.pool.ntp.org iburst
pool 1.amazon.pool.ntp.org iburst
pool 2.amazon.pool.ntp.org iburst
pool 3.amazon.pool.ntp.org iburst
EOF

sudo systemctl enable chronyd
sudo systemctl restart chronyd

# Verify the synchronization status
sudo chronyc tracking
sudo chronyc sources -v
```

## Tuning health probe settings

### Why configure all three of the Startup, Liveness, and Readiness probes?

Each probe has a different job.
- **Startup**: confirms that an application with a long initial boot has finished starting
- **Liveness**: checks whether the application needs a restart because of a problem such as a deadlock or an infinite loop  
- **Readiness**: checks whether the application is ready to receive traffic (controls load balancer routing)

**A full health probe configuration**
```yaml
apiVersion: v1
kind: Pod
metadata:
  name: my-app-pod
  labels:
    app: my-app
spec:
  containers:
  - name: my-app-container
    image: my-app-image:latest
    ports:
    - name: management
      containerPort: 8081
    
    # Startup Probe: for applications with a long initial startup time
    startupProbe:
      httpGet:
        path: /health/startup
        port: management
        scheme: HTTP
      initialDelaySeconds: 10      # wait before the first check
      periodSeconds: 5             # check interval (every 5 seconds)
      timeoutSeconds: 3            # time to wait for a response
      successThreshold: 1          # consecutive successes that count as success
      failureThreshold: 30         # consecutive failures that count as failure (5 seconds * 30 = 150 seconds)
      
    # Liveness Probe: checks whether the application is alive
    livenessProbe:
      httpGet:
        path: /health/live
        port: management
        scheme: HTTP
      initialDelaySeconds: 30      # starts after the startup probe completes
      periodSeconds: 10            # check every 10 seconds
      timeoutSeconds: 5            # must respond within 5 seconds
      successThreshold: 1          # healthy after 1 success
      failureThreshold: 3          # restart after 3 consecutive failures
    
    # Readiness Probe: checks whether it is ready to receive traffic
    readinessProbe:
      httpGet:
        path: /health/ready
        port: management
        scheme: HTTP
      initialDelaySeconds: 5       # quick start
      periodSeconds: 5             # check every 5 seconds (more often)
      timeoutSeconds: 3            # respond within 3 seconds
      successThreshold: 1          # ready after 1 success
      failureThreshold: 3          # cut off traffic after 3 failures
```

### Why shouldn't failureThreshold be set too low?

A slow response caused by network latency or a temporary spike in load can be mistaken for a real failure. For the Liveness Probe in particular, it is important to leave enough headroom to prevent unwarranted restarts.

### What happens when a Readiness Probe fails?

When a Readiness Probe fails, the Pod is removed from the Service's endpoints and stops receiving traffic. The Pod itself is not restarted, though, so it can receive traffic again once the temporary problem is resolved.

## Operations checklist

### Storage checks
- [ ] Confirm that the PVC Retain policy is applied to production data
- [ ] Confirm that an object storage backup policy is configured
- [ ] Set up storage capacity monitoring and alerts

### Time synchronization checks  
- [ ] Confirm that NTP synchronization is healthy on every node
- [ ] Confirm that the chrony service is set to start automatically
- [ ] Set up monitoring for clock drift

### Health probe checks
- [ ] Set an appropriate probe timeout for each application
- [ ] Confirm that the Startup probe failureThreshold accounts for the real boot time  
- [ ] Review whether the Liveness probe is configured too sensitively
- [ ] Confirm that the Readiness probe endpoint reflects the actual readiness of the service

With this basic infrastructure in place, the stability and availability of a Kubernetes cluster improve considerably.
