---
layout: single
title: "vCPU and Hyper-Threading: From Physical Cores to Kubernetes"
date: 2026-01-27 11:00:00 +0900
last_modified_at: 2026-01-29
categories: infrastructure
tags: [cpu, vcpu, hyperthreading, smt, kubernetes, cloud, virtualization, performance]
excerpt: "How many vCPUs does a 192-core server have? This post explains how Hyper-Threading, physical cores, logical cores, and vCPUs relate to each other, and how to use CPU resources properly in Kubernetes and cloud environments."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

"This server has 192 cores, so how many vCPUs is that?"

I hear this question often these days, while operating GPU clusters and working with cloud infrastructure. Physical cores, logical cores, vCPUs, Hyper-Threading... These concepts look alike but each means something different, and without a precise understanding of them it is easy to get resource sizing wrong.

In this post I start from the physical structure of a CPU, look at how Hyper-Threading works, and then cover how CPUs are handled in Kubernetes and cloud environments.

## CPU structure basics

I first go over the structure of a CPU and then look at why the concepts of Hyper-Threading and vCPU came about.

### Physical core

A **physical core** is an independent processing unit that actually exists on the CPU die.

```
┌─────────────────────────────────────────┐
│              CPU Package                │
│  ┌─────────┐ ┌─────────┐ ┌─────────┐    │
│  │ Core 0  │ │ Core 1  │ │ Core 2  │    │
│  │         │ │         │ │         │    │
│  │ ALU FPU │ │ ALU FPU │ │ ALU FPU │    │
│  │ L1 L2   │ │ L1 L2   │ │ L1 L2   │    │
│  └─────────┘ └─────────┘ └─────────┘    │
│                                         │
│           L3 Cache (shared)             │
└─────────────────────────────────────────┘
```

Each physical core contains the following.
- **ALU (Arithmetic Logic Unit)**: integer operations
- **FPU (Floating Point Unit)**: floating-point operations
- **L1/L2 cache**: caches dedicated to the core
- **Registers**: storage that can be accessed immediately

### Execution units inside a core

A modern CPU core has a **superscalar** design, with multiple execution units inside a single core.

```
┌────────────────────────────────────┐
│           Core internals           │
│                                    │
│  ┌────┐ ┌────┐ ┌────┐ ┌────┐       │
│  │ALU │ │ALU │ │FPU │ │Load│       │
│  │ 0  │ │ 1  │ │    │ │Store       │
│  └────┘ └────┘ └────┘ └────┘       │
│                                    │
│  A single thread does not keep     │
│  every unit 100% busy all the time │
└────────────────────────────────────┘
```

The problem is that **a single thread cannot use all of these execution units at the same time**. Memory waits, branch mispredictions, and similar events leave execution units idle for part of the time.

### Pipeline Stall vs Context Switching

This is a different concept from context switching in the OS.

**Pipeline Stall (idle execution units)**

This happens inside the CPU while a single thread is running.

```
While a single thread is running:

Clock 1: uses ALU → requests a memory read
Clock 2: (waiting) ← cache miss, fetching data from memory
Clock 3: (waiting) ← still waiting (can take 100~300 cycles)
...
Clock N: data arrives → next instruction executes

→ During this wait, execution units such as the ALU and FPU sit idle
```

The causes include cache misses (waiting on memory), branch mispredictions, and data dependencies (waiting for the result of a previous operation).

**Context Switching**

This is the OS replacing the running thread with another thread.

```
Thread A running → timer interrupt/system call
                  ↓
         OS scheduler steps in
                  ↓
         Save Thread A state (registers, PC, etc.)
         Restore Thread B state
                  ↓
         Thread B runs
```

It incurs overhead such as saving and restoring registers, TLB flushes, and cache pollution.

**Key differences**

| Aspect | Pipeline Stall | Context Switching |
|-----|--------------|-------------------|
| Level | Inside the CPU hardware | OS kernel |
| Cause | Memory waits, pipeline hazards | Timer, I/O, system calls |
| Thread count | One thread running | Threads being swapped |
| Time scale | A few to hundreds of cycles | Thousands to tens of thousands of cycles |

Hyper-Threading **solves the pipeline stall problem**. When Thread A is waiting on memory, the hardware immediately feeds Thread B's instructions into the execution units, with no OS involvement, and puts the idle time to use.

The next section looks at Hyper-Threading in more detail.

## Hyper-Threading

### What is SMT?

**SMT (Simultaneous Multi-Threading)** is a technology that lets a single physical core process multiple threads at the same time. Intel markets it under the brand name **Hyper-Threading Technology (HTT)**. 

I only learned this while researching for this post, but SMT is the concept and Hyper-Threading is the name Intel gave to its implementation of SMT.

```
┌─────────────────────────────────────────┐
│        Core without SMT (1C/1T)         │
│                                         │
│  Thread A: ████░░██░░████░░██           │
│            run   wait run   wait        │
│                                         │
│  Execution unit utilization: ~50%       │
└─────────────────────────────────────────┘

┌─────────────────────────────────────────┐
│          Core with SMT (1C/2T)          │
│                                         │
│  Thread A: ████░░██░░████░░██           │
│  Thread B: ░░████░░██░░████░░           │
│            ↓                            │
│  Combined: ██████████████████           │
│                                         │
│  Execution unit utilization: ~70-80%    │
└─────────────────────────────────────────┘
```

### How Hyper-Threading works

As the diagram above shows, Hyper-Threading does not give you a whole extra core. It makes more efficient use of capacity that would otherwise sit partly empty.

Split into what is duplicated and what is shared, it looks like this.

**Duplicated (cheap)**
- Architectural state (register set)
- Program counter
- Stack pointer

**Shared (expensive)**
- Execution units (ALU, FPU)
- Caches (L1, L2)
- Branch predictor

```
┌─────────────────────────────────────┐
│    Hyper-Threading core structure   │
│                                     │
│  ┌─────────┐     ┌─────────┐        │
│  │Thread 0 │     │Thread 1 │        │
│  │Registers│     │Registers│        │
│  │   PC    │     │   PC    │        │
│  └────┬────┘     └────┬────┘        │
│       │               │             │
│       └───────┬───────┘             │
│               ▼                     │
│  ┌─────────────────────────┐        │
│  │ Shared execution units  │        │
│  │  ALU  ALU  FPU  Load    │        │
│  └─────────────────────────┘        │
│               │                     │
│  ┌─────────────────────────┐        │
│  │      Shared cache       │        │
│  └─────────────────────────┘        │
└─────────────────────────────────────┘
```

### SMT configurations

| Configuration | Description | Examples |
|-----|------|-----|
| SMT-2 | 2 threads per core | Intel Core, AMD Ryzen |
| SMT-4 | 4 threads per core | IBM POWER8/9 |
| SMT-8 | 8 threads per core | IBM POWER10 |

Most x86 servers use **SMT-2**.

```bash
# 192 physical cores + SMT-2
192 physical cores × 2 = 384 logical cores
```

## Physical cores, logical cores, and vCPUs

### Terminology

| Term | Definition | How to check |
|-----|------|----------|
| **Physical core** | Number of actual hardware cores | `Core(s) per socket` in `lscpu` × number of sockets |
| **Logical core** | Number of CPUs the OS sees | `CPU(s)` in `lscpu`, or `nproc` |
| **vCPU** | CPU allocated in a virtualized environment | Depends on the hypervisor/cloud definition |

### Reading lscpu output

```bash
$ lscpu
Architecture:          x86_64
CPU(s):                384        # logical cores (CPUs the OS sees)
Thread(s) per core:    2          # SMT-2 (Hyper-Threading)
Core(s) per socket:    96         # physical cores per socket
Socket(s):             2          # number of CPU sockets
NUMA node(s):          4          # number of NUMA nodes

# Calculation: 96 cores × 2 sockets = 192 physical cores
# Calculation: 192 physical cores × 2 threads = 384 logical cores
```

### Checking with /proc/cpuinfo

```bash
# Number of logical cores
$ grep -c processor /proc/cpuinfo
384

# Number of physical cores (count of unique core ids)
$ cat /proc/cpuinfo | grep "core id" | sort -u | wc -l
192

# Number of sockets
$ cat /proc/cpuinfo | grep "physical id" | sort -u | wc -l
2
```

## Real-world performance of Hyper-Threading

### 2x cores ≠ 2x performance

Hyper-Threading doubles the number of logical cores, but it does not double performance.

```
┌─────────────────────────────────────────────┐
│      SMT performance gain by workload       │
├─────────────────────────────────────────────┤
│                                             │
│  CPU-bound (compute-intensive)              │
│  ████████████░░░░░░░░  10-30% gain          │
│                                             │
│  I/O-bound (lots of waiting)                │
│  ████████████████████░░░░  30-50% gain      │
│                                             │
│  Memory-bound (waiting on memory)           │
│  ████████████████░░░░░░  20-40% gain        │
│                                             │
│  Mixed workloads                            │
│  ████████████████░░░░░░  avg. 25-30% gain   │
│                                             │
└─────────────────────────────────────────────┘
```

### Characteristics by workload

**Where SMT is effective**
- Web servers (a lot of I/O waiting)
- Databases (lock waits, I/O)
- Container orchestration (many lightweight processes)

**Where SMT helps little**
- HPC computation (CPU at 100%)
- Real-time systems (latency must be predictable)
- Certain cryptographic operations (disabled for security reasons)

**GPU workloads (LLM inference and the like)**
- The CPU handles preprocessing and postprocessing
- The GPU is the bottleneck, so CPU SMT has little effect

### When SMT needs to be disabled

```bash
# Mitigating security vulnerabilities (Spectre, MDS, etc.)
# Disable in the BIOS or with a kernel parameter

# Disable with a kernel parameter
nosmt=force

# Disable at runtime
echo off > /sys/devices/system/cpu/smt/control
```

## vCPUs in cloud environments

### How each cloud vendor defines a vCPU

Every major cloud vendor defines **vCPU = 1 hyperthread**.

| Cloud | vCPU definition | Physical core equivalent |
|---------|----------|--------------|
| AWS EC2 | 1 hyperthread | 2 vCPU ≈ 1 physical core |
| GCP Compute | 1 hyperthread | 2 vCPU ≈ 1 physical core |
| Azure VM | 1 hyperthread | 2 vCPU ≈ 1 physical core |

```
┌─────────────────────────────────────────────────┐
│          Cloud vCPU allocation example          │
│                                                 │
│  Physical server: 96 cores × SMT-2 = 192 vCPU   │
│                                                 │
│  ┌─────────┐ ┌─────────┐ ┌─────────┐            │
│  │ VM A    │ │ VM B    │ │ VM C    │            │
│  │ 8 vCPU  │ │ 16 vCPU │ │ 4 vCPU  │            │
│  └─────────┘ └─────────┘ └─────────┘            │
│                                                 │
│  Actual physical cores: 4, 8, 2                 │
└─────────────────────────────────────────────────┘
```

### AWS EC2 instance example

```bash
# c5.4xlarge
vCPU: 16
Physical cores: 8 (16 ÷ 2)
Memory: 32GB

# SMT can be disabled on a Dedicated Host
aws ec2 modify-instance-attribute \
    --instance-id i-1234567890abcdef0 \
    --cpu-options "CoreCount=8,ThreadsPerCore=1"
```

### vCPU overcommit

In a virtualized environment you can allocate more vCPUs than there are physical resources.

```
┌─────────────────────────────────────────────┐
│               vCPU overcommit               │
│                                             │
│  Physical: 192 logical cores                │
│                                             │
│  VM 1: 64 vCPU  ┐                           │
│  VM 2: 64 vCPU  │                           │
│  VM 3: 64 vCPU  ├─ 320 vCPU allocated total │
│  VM 4: 64 vCPU  │  (overcommit ratio 1.67)  │
│  VM 5: 64 vCPU  ┘                           │
│                                             │
│  Not every VM runs at 100% at the same      │
│  time, so moderate overcommit is efficient  │
└─────────────────────────────────────────────┘
```

**Default overcommit ratios in OpenStack/VMware**
- CPU: 16:1 (default, adjustable)
- Memory: 1.5:1

## CPU management in Kubernetes

### CPU resource units

`resources.cpu` in Kubernetes is expressed in **logical cores (vCPUs)**.

```yaml
apiVersion: v1
kind: Pod
spec:
  containers:
  - name: app
    resources:
      requests:
        cpu: "2"        # 2 logical cores (= 2 vCPU)
        memory: "4Gi"
      limits:
        cpu: "4"        # at most 4 logical cores
        memory: "8Gi"
```

**Millicore units**
```yaml
resources:
  requests:
    cpu: "500m"    # 0.5 logical cores
  limits:
    cpu: "1500m"   # 1.5 logical cores
```

### CPU capacity of a node

```bash
$ kubectl describe node worker-01

Capacity:
  cpu:                384        # number of logical cores (SMT included)
  memory:             512Gi
  nvidia.com/gpu:     8

Allocatable:
  cpu:                380        # excluding the system reservation
  memory:             500Gi
  nvidia.com/gpu:     8
```

Kubernetes has no notion of physical cores. It uses the number of logical CPUs reported by the OS as is.

### CPU Manager and Topology Manager

For workloads that need high performance, CPU pinning and NUMA-aware scheduling matter.

CPU pinning means fixing a specific process or thread so that it runs only on designated CPU cores, and it is tied to QoS in Kubernetes.

```yaml
# kubelet configuration (/var/lib/kubelet/config.yaml)
cpuManagerPolicy: static          # enable CPU pinning
topologyManagerPolicy: best-effort # NUMA-aware scheduling
reservedSystemCPUs: "0-3"         # reserve CPUs for the system
```

**CPU Manager policies**

| Policy | Behavior |
|-----|-----|
| `none` | Default, delegates to the CFS scheduler |
| `static` | Allocates dedicated CPUs to Guaranteed QoS Pods |

```yaml
# To get dedicated CPUs under the static policy
# 1. Guaranteed QoS (requests = limits)
# 2. CPU in whole-number units
apiVersion: v1
kind: Pod
spec:
  containers:
  - name: latency-sensitive-app
    resources:
      requests:
        cpu: "4"        # whole number
        memory: "8Gi"
      limits:
        cpu: "4"        # same as requests
        memory: "8Gi"
```

### Taking NUMA topology into account

On large servers you need to understand the NUMA (Non-Uniform Memory Access) layout.

In a layout like the one below, if the processes of a single Pod land on different NUMA nodes, they pay a corresponding overhead for communication between NUMA nodes. 

```
┌──────────────────────────────────────────────────────────┐
│             NUMA layout of a 2-socket server             │
│                                                          │
│  ┌────────────────────────┐  ┌────────────────────────┐  │
│  │      NUMA Node 0       │  │      NUMA Node 1       │  │
│  │                        │  │                        │  │
│  │  CPU 0-95              │  │  CPU 96-191            │  │
│  │  (48 cores × 2 threads)│  │  (48 cores × 2 threads)│  │
│  │                        │  │                        │  │
│  │  Memory 256GB          │  │  Memory 256GB          │  │
│  │                        │  │                        │  │
│  │  GPU 0,1,2,3           │  │  GPU 4,5,6,7           │  │
│  └───────────┬────────────┘  └───────────┬────────────┘  │
│              │          QPI/UPI          │               │
│              └───────────────────────────┘               │
│          (communication between nodes is slow)           │
└──────────────────────────────────────────────────────────┘
```

**NUMA-aware scheduling with Topology Manager**

```yaml
# kubelet configuration
topologyManagerPolicy: single-numa-node  # allocate on a single NUMA node
topologyManagerScope: pod                # apply per Pod
```

With this configuration the GPU and CPU are allocated on the same NUMA node, which improves performance.


## Troubleshooting guide

CPU throttling, where CPU usage spikes and requests that need CPU back up, happens very often during performance tests or when a service is under heavy use.

### 1. Checking CPU throttling

```bash
# Check CPU throttling for a Pod
kubectl exec -it <pod> -- cat /sys/fs/cgroup/cpu/cpu.stat

# nr_throttled: number of times throttling occurred
# throttled_time: total throttling time (nanoseconds)
```

When a container exceeds its limits, the CFS scheduler applies throttling.

### 2. Checking CPU allocation

```bash
# CPU allocation status of a node
kubectl describe node <node> | grep -A 5 "Allocated resources"

# Check CPU pinning of a Guaranteed Pod (static policy)
kubectl exec -it <pod> -- taskset -p 1
```

### 3. Checking for NUMA imbalance

```bash
# Check NUMA statistics on the node
numastat

# If memory usage is badly imbalanced across NUMA nodes,
# the Topology Manager configuration needs a review
```

## Summary

### Key concepts at a glance

| Concept | Definition | Relationship |
|-----|------|-----|
| Physical core | Actual hardware core | Baseline |
| Logical core | CPU the OS sees | Physical cores × SMT multiplier |
| vCPU | CPU unit in a virtualized environment | Generally = logical core |

### CPU math by environment

```
Bare-metal server (192 cores, SMT-2):
├── Physical cores: 192
├── Logical cores: 384
└── Kubernetes Allocatable: ~380 (excluding system reservation)

Cloud VM (16 vCPU):
├── vCPU: 16
├── Physical core equivalent: ~8
└── Actual performance: depends on the workload
```

Managing CPU resources is not just a matter of making the numbers add up. You have to consider workload characteristics and hardware topology together. When serving LLMs on a GPU cluster in particular, GPU memory and NUMA placement often matter more than the CPU.
