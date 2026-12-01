---
layout: single
title: "Troubleshooting fsGroup with an OpenStack Cinder StorageClass"
date: 2025-09-14 09:51:00 +0900
categories: infrastructure
tags: [openstack, storageclass, k8s, troubleshooting]
excerpt: "A troubleshooting story from using the OpenStack Cinder CSI Driver behind a StorageClass."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

### About OpenStack

The environment I currently operate is a private cloud built on OpenStack. OpenStack is an open source cloud platform jointly developed by Rackspace and NASA in the United States, in response to the rise of cloud computing and the spread of commercial clouds such as AWS.

OpenStack is an IaaS (Infrastructure as a Service) platform centered on VMs. It virtualizes infrastructure resources such as servers, storage, and networks and provides them as a service, in the amount the user needs.

Many companies use OpenStack when they build a cloud environment in their own data centers. It is no exaggeration to say that, rather than developing a cloud service from scratch, most of them build their cloud platform on top of OpenStack.

Below, I look at how the two systems relate through a problem that came up between Kubernetes and a cloud environment built on OpenStack.

## The problem

### What is fsGroup?

fsGroup is a security setting in Kubernetes that lets a container access a volume it has no permission on. It works as part of the Pod's security context (SecurityContext).

For details on SecurityContext, see the [official Kubernetes documentation](https://kubernetes.io/docs/tasks/configure-pod-container/security-context/).

The following example shows how it works.

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: security-context-demo
spec:
  securityContext:
    runAsUser: 1000
    runAsGroup: 3000
    fsGroup: 2000
  volumes:
  - name: sec-ctx-vol
    emptyDir: {}
  containers:
  - name: sec-ctx-demo
    image: busybox:1.28
    command: [ "sh", "-c", "sleep 1h" ]
    volumeMounts:
    - name: sec-ctx-vol
      mountPath: /data/demo
    securityContext:
      allowPrivilegeEscalation: false
```

With the settings above, every process in the `sec-ctx-demo` container runs with the following IDs.
- **uid**: 1000 (runAsUser)
- **gid**: 3000 (runAsGroup)

The mounted volume `/data/demo` and all files in it are owned by GID 2000, the value given as fsGroup. The uid 1000 user also becomes a member of group 2000, so every process in the container can access the volume.

```bash
drwxrwsrwx 2 root 2000 4096 Jun  6 20:08 demo
```

This is how Kubernetes follows the principle of least privilege, granting and managing a Pod's access only to the volumes it needs.

### The fsGroup setting was not applied

The problem was that the fsGroup setting was not actually applied to the volume.

I currently run Kubernetes on a private cloud built on OpenStack. Kubernetes provides a standard interface for storage management called **CSI (Container Storage Interface)**, and behind it sits the actual implementation, a CSI Driver, which receives storage requests from Kubernetes and carries out the infrastructure-level work.

OpenStack provides a Cinder CSI Driver that Kubernetes can use. When this driver receives a request, it calls the OpenStack Cinder API to create the actual block storage and mounts it as a Kubernetes PV (Persistent Volume) so that Pods can use it.

Here is the YAML for a StorageClass that uses the Cinder CSI Driver.

```yaml
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
  name: cinder-csi
provisioner: cinder.csi.openstack.org
reclaimPolicy: Delete
volumeBindingMode: Immediate
parameters:
  type: "General SSD"
```

This is where the problem occurred. When I created the Pod shown earlier with this StorageClass, the following error occurred.

**Permission Denied**

If a process accesses the volume during initialization, the Pod itself is not created properly, so you cannot get into the container either. To check the actual state of the volume, you have to go to the Worker Node where the volume lives and diagnose the problem there.

**The core problem**: the group of the mounted volume should have changed to the fsGroup, but it stayed as it was
(for example, even with fsGroup set to 3000, the owner of the mounted directory remained root)

## Working toward a fix

When I looked up the volume permissions under `/var/lib/kubelet/...`, where volumes are created on the Worker Node, the GID of the directory was still root, even though I had set fsGroup to 2000.

```bash
drwxr-xr-x 2 root root 4096 Jun  6 20:08 demo
```

After a lot of trial and error and searching, I finally found the related GitHub issue.

https://github.com/kubernetes/cloud-provider-openstack/issues/1362

## The fix

In the end, for fsGroup to work correctly with Cinder CSI Driver version 1.21, the StorageClass has to be configured as follows.

```yaml
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
  name: cinder-csi
provisioner: cinder.csi.openstack.org
reclaimPolicy: Delete
volumeBindingMode: Immediate
parameters:
  type: "General SSD"
  fsType: "xfs"
```

**The key is adding the `fsType` parameter**. The filesystem type does not have to be xfs. Other filesystems such as ext4 work too. The problem occurred because the source code is written so that fsGroup only takes effect when fsType is specified.

After applying this change and redeploying the Deployment, I confirmed that it worked correctly.

For reference, the Cinder CSI Driver is now at version 1.33.1, and the issue above has already been resolved.

## Closing thoughts

CSI is a convenient interface that lets Kubernetes manage storage in a consistent way no matter which CSI Driver is used. But as this experience showed, problems can occur in the implementation, so I think it is important to understand the infrastructure level as well as Kubernetes.

Problems like this often come from version-specific issues or implementation details, so it helps to keep checking the official documentation and community issues.
