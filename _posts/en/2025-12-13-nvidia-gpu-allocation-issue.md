---
layout: single
title: "What Happens When You Don't Specify nvidia.com/gpu"
date: 2025-12-13 00:00:00 +0000
categories: [kubernetes]
tags: [gpu, nvidia, kubernetes, troubleshooting, device-plugin, container-toolkit]
excerpt: "Why a process shows up on every GPU card when nvidia.com/gpu is set to 0 or left out in Kubernetes, and how to fix it"
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Problem

- When I set `nvidia.com/gpu: 0` on a Pod that normally uses GPUs so that it would not use any, I saw its process running on every GPU card
- The container image itself had `NVIDIA_VISIBLE_DEVICES=all` set (this parameter takes GPU card indexes: 1 selects card 1, and an empty value or -1 means no allocation)
- In that state, the same process was running on all 8 GPU cards

## Cause

Before getting to the cause, I need to go over what the NVIDIA Container Toolkit and the NVIDIA Device Plugin each do. In this environment both are deployed together through gpu-operator.

### NVIDIA Device Plugin

It handles scheduling and resource management on the Kubernetes side, and has the two roles below.

#### 1. GPU resource discovery

- **Role**: It detects the presence and number of GPU cards installed on the node and reports them to the Kubernetes Control Plane as an extended resource named `nvidia.com/gpu`
- **Result**: The Kubernetes scheduler uses this information to place Pods that request GPUs on nodes that have them

#### 2. GPU allocation and isolation

- **Role**: When a Pod requests a GPU, it assigns a specific available GPU to that Pod and passes that information to the container runtime
- **Result**: The Pod sees and can use only the GPUs assigned to it, which prevents GPU resource conflicts with other Pods (**this step is where it takes part in setting the `NVIDIA_VISIBLE_DEVICES` environment variable**)

### NVIDIA Container Toolkit

It sets up the environment so that the GPU hardware can be reached from inside a container. It is a tool used by the container runtime (docker, containerd, and so on).

#### 1. Providing the runtime

- **Role**: It provides a special container runtime (usually called `nvidia-container-runtime`) that can recognize GPUs and run containers with them
- **Result**: GPU devices that the ordinary container runtime (`runc`) cannot reach become accessible

#### 2. Mounting GPU devices and libraries

- **Role**: When a Pod starts up to use a GPU, it automatically mounts the required GPU device files and the NVIDIA driver libraries installed on the host machine into the container
- **Result**: CUDA and deep learning applications inside the container can talk to the actual GPU hardware

### How they interact

1. **Pod request**: The Pod requests `nvidia.com/gpu: 1`

2. **Plugin decision**: The NVIDIA Device Plugin decides to assign GPU 1 on the node and passes that information to the container runtime

3. **Toolkit execution**: The container runtime uses the NVIDIA Container Toolkit to run the container. Based on the information it received (use GPU 1), the Toolkit mounts the device file for GPU 1 and the required driver files into the container

## How the problem occurred

Given the flow above, I believe the problem came about through the following sequence.

### 1. GPU allocation is skipped

When a request is sent with `nvidia.com/gpu: 0` in the Pod's resource spec, or with no GPU set at all, the NVIDIA Device Plugin decides that **the number of GPUs needed is 0, so there is nothing to allocate**. As a result it skips the step of selecting a specific GPU and determining `NVIDIA_VISIBLE_DEVICES`.

### 2. Treated as an ordinary container

The allocation information is passed to the container runtime (containerd) in this state, and it contains no GPU-related settings. In other words, the container runtime behaves as if it were starting an **ordinary container**.

### 3. The NVIDIA runtime is applied

However, the containerd configuration `config.toml` on the GPU nodes has `default_runtime_name = "nvidia"`, so even ordinary containers get the runtime class "nvidia" rather than "runc".

### 4. The isolation mechanism does not kick in

Because the Device Plugin's **isolation mechanism that blocks GPU access** did not run earlier, the container starts with the defaults baked into the container image, and it runs with `NVIDIA_VISIBLE_DEVICES=all` while every GPU is accessible.

### 5. Access to every GPU

The application inside the container sees all of the mounted GPUs, and its process ends up running on every one of them.

## Solutions

### Option 1: Specify the GPU resource explicitly

For Pods that use GPUs, state clearly that they use a GPU.

```yaml
resources:
  limits:
    nvidia.com/gpu: 1  # specify explicitly
```

### Option 2: Use a Mutating Webhook

Another option is to use something like a Mutating Webhook so that when a Pod that does not use GPUs lands on a GPU node, the environment variable `NVIDIA_VISIBLE_DEVICES: ""` is injected.

```yaml
env:
  - name: NVIDIA_VISIBLE_DEVICES
    value: ""  # empty value blocks GPU access
```

## Conclusion

When using NVIDIA GPUs on Kubernetes, it is important to make resource requests explicit. If `nvidia.com/gpu` is set to 0 or omitted, the Device Plugin's isolation mechanism does not run, and the container unintentionally gets access to every GPU. This happens because containerd on the GPU nodes is configured to use the NVIDIA runtime by default.
