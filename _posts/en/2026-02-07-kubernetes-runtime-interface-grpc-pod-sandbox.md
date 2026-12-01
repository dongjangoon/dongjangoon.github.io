---
layout: single
title: "The Kubernetes Runtime Interface: gRPC Communication and the Role of the Pod Sandbox"
date: 2026-02-07 14:00:00 +0900
categories: kubernetes
tags: [kubernetes, grpc, protobuf, http2, cri, pause-container, sandbox, container-runtime, namespace]
excerpt: "Why does kubelet use gRPC to talk to containerd? What exactly does the pause container, present in every pod, do? This post looks closely at gRPC and the Pod Sandbox, the two core technologies of the Kubernetes runtime layer, from the HTTP/2 protocol level down to Linux namespaces."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

In the post on the [Kubernetes resource creation flow](/kubernetes/kubernetes-resource-creation-flow), I said that kubelet creates containers through CRI in the order `RunPodSandbox → CreateContainer → StartContainer`. I also mentioned in passing that CRI is a gRPC interface and that the pause container owns the network namespace.

This post covers those two points in depth. I first look at why gRPC was chosen over a REST API, at the level of HTTP/2 and Protocol Buffers, and then dig into the structural role the Pod Sandbox (pause container) plays in the Kubernetes pod model, down to Linux namespaces.

## gRPC: the foundation of Kubernetes internal communication

### What is gRPC?

gRPC is a high-performance RPC (Remote Procedure Call) framework developed by Google. Where a traditional REST API is built on HTTP/1.1 + JSON, gRPC is designed around **HTTP/2 + Protocol Buffers (protobuf)**.

```
REST API:
┌──────────┐  HTTP/1.1 + JSON   ┌──────────┐
│  Client  │ ──────────────────▶ │  Server  │
│          │ ◀────────────────── │          │
└──────────┘  text serialization └──────────┘

gRPC:
┌──────────┐  HTTP/2 + protobuf  ┌──────────┐
│  Client  │ ════════════════════ │  Server  │
│  (Stub)  │ ◀══════════════════ │          │
└──────────┘ binary serialization └──────────┘
```

| Item | REST (HTTP/1.1 + JSON) | gRPC (HTTP/2 + protobuf) |
|-----|----------------------|-------------------------|
| Protocol | HTTP/1.1 (text) | HTTP/2 (binary frames) |
| Serialization | JSON (text) | Protocol Buffers (binary) |
| Schema definition | OpenAPI/Swagger (optional) | .proto file (required) |
| Code generation | Optional | Automatic (required) |
| Streaming | Limited (SSE, WebSocket) | Native bidirectional streaming |
| Payload size | Large (key-value text) | Small (binary, ~3-10x difference) |
| Browser support | Native | Limited (requires gRPC-Web) |

### Why HTTP/2 is the key

Much of gRPC's performance advantage comes from HTTP/2.

```
HTTP/1.1:
┌──────────────────────────────────────────────┐
│  Connection 1: Request A → Response A        │
│  Connection 2: Request B → Response B        │  one connection per request, or
│  Connection 3: Request C → Response C        │  sequential handling (Head-of-Line blocking)
└──────────────────────────────────────────────┘

HTTP/2:
┌──────────────────────────────────────────────┐
│  Single Connection:                          │
│    Stream 1: Request A ←→ Response A         │
│    Stream 2: Request B ←→ Response B         │  multiple streams handled
│    Stream 3: Request C ←→ Response C         │  concurrently on one connection
│                                              │
│  + Header Compression (HPACK)                │
│  + Server Push                               │
│  + Binary Framing                            │
└──────────────────────────────────────────────┘
```

**Multiplexing**: Multiple requests and responses are handled concurrently over a single TCP connection. HTTP/1.1 suffered from Head-of-Line blocking, where a connection that had sent a request could not send the next one until the response arrived. HTTP/2 solves this by treating each request/response as an independent stream.

**Binary Framing**: HTTP/1.1 is text-based (`GET /path HTTP/1.1\r\n...`), whereas HTTP/2 uses binary frames, which are faster to parse and less error-prone.

**Header Compression (HPACK)**: Repeated headers are compressed. In an environment like Kubernetes internals, where requests of the same shape repeat constantly, this saves network bandwidth.

When kubelet calls `CreateContainer` on containerd hundreds of times, HTTP/1.1 would require opening a new connection each time or handling the calls sequentially, while HTTP/2 can handle them concurrently on a single connection.

### Protocol Buffers (protobuf)

protobuf, gRPC's serialization format, works by **defining a schema and then generating code from it**. Here is the actual `.proto` definition of the Kubernetes CRI.

```protobuf
// CRI .proto definition (core parts, simplified)
syntax = "proto3";

service RuntimeService {
    rpc RunPodSandbox(RunPodSandboxRequest)
        returns (RunPodSandboxResponse) {}
    rpc CreateContainer(CreateContainerRequest)
        returns (CreateContainerResponse) {}
    rpc StartContainer(StartContainerRequest)
        returns (StartContainerResponse) {}
    rpc StopContainer(StopContainerRequest)
        returns (StopContainerResponse) {}
}

message RunPodSandboxRequest {
    PodSandboxConfig config = 1;     // field number = 1
    string runtime_handler = 2;       // field number = 2
}

message PodSandboxConfig {
    PodSandboxMetadata metadata = 1;
    string hostname = 2;
    string log_directory = 3;
    DNSConfig dns_config = 4;
    repeated PortMapping port_mappings = 5;
    LinuxPodSandboxConfig linux = 6;
}
```

Client and server code for Go, Python, Java and other languages is generated automatically from this `.proto` file.

```
.proto file
    │
    ▼
protoc (compiler)
    │
    ├─ Go code generation: runtime_service.pb.go
    │    - structs (RunPodSandboxRequest, etc.)
    │    - serialization/deserialization methods
    │    - client Stub
    │    - server interface
    │
    ├─ Python code generation: runtime_service_pb2.py
    └─ Java code generation: RuntimeService.java
```

#### protobuf binary serialization

Let's compare how JSON and protobuf serialize the same data.

```
JSON (text, 58 bytes):
{"hostname":"pod-abc","logDirectory":"/var/log",
 "dnsConfig":{"servers":["10.96.0.10"]}}

protobuf (binary, ~23 bytes):
0a 07 70 6f 64 2d 61 62 63 12 08 2f 76 61 72
2f 6c 6f 67 22 05 0a 03 ...
```

protobuf uses **field numbers** instead of field names. The `= 1` and `= 2` in the `.proto` file are those numbers. Because the 9-byte string `hostname` is encoded as a 1-byte field number instead, the binary is 3 to 10 times smaller than JSON and also faster to parse.

Using field numbers is not just an optimization. It also matters for **compatibility**. As long as existing numbers are left alone when a new field is added, backward compatibility is preserved automatically. Even if kubelet and containerd are on different versions, each side can ignore the fields it does not know, which makes gradual upgrades possible.

### The four gRPC communication patterns

gRPC supports four communication patterns.

```
1. Unary (single request-response):
   Client ──Request──▶ Server
   Client ◀──Response── Server

   Example: kubelet → containerd: RunPodSandbox()

2. Server Streaming (server → client stream):
   Client ──Request──▶ Server
   Client ◀──Response 1── Server
   Client ◀──Response 2── Server
   Client ◀──Response 3── Server

   Example: API Server Watch (streaming change events)

3. Client Streaming (client → server stream):
   Client ──Request 1──▶ Server
   Client ──Request 2──▶ Server
   Client ──Request 3──▶ Server
   Client ◀──Response── Server

4. Bidirectional Streaming (both directions):
   Client ════════════════ Server
   ◀──▶ simultaneous streaming in both directions
```

The most important pattern in Kubernetes is **Server Streaming**. The API Server's Watch mechanism, covered in the previous post, is exactly this pattern. A controller sends a single Watch request, and the API Server keeps streaming change events for as long as the connection stays open. On HTTP/1.1 this would have required a separate mechanism such as Long Polling or WebSocket.

### Where Kubernetes uses gRPC

```
┌──────────────────────────────────────────────────────┐
│  gRPC communication inside Kubernetes                │
│                                                      │
│  kubelet ──gRPC──▶ containerd/CRI-O    (CRI)        │
│  kubelet ──gRPC──▶ CSI Driver           (CSI)        │
│  kubelet ──gRPC──▶ Device Plugin        (GPU etc.)   │
│                                                      │
│  kube-apiserver ──gRPC──▶ etcd                       │
│  kube-apiserver ──gRPC──▶ Aggregated API Server      │
│                                                      │
│  istiod ──gRPC──▶ Envoy sidecar        (xDS API)    │
└──────────────────────────────────────────────────────┘
```

Plugin interfaces such as CRI, CSI and Device Plugin are all defined in gRPC because it allows a **language-independent interface definition**. containerd is written in Go, and if a runtime implemented in Rust appears in the future, it only has to implement the same `.proto` interface to be compatible with kubelet right away. The interface definition and the implementation are completely separated.

### The CRI gRPC flow in detail

The previous post touched on CRI communication briefly. Here it is at the gRPC level.

```
kubelet                              containerd
  │                                       │
  │  gRPC: RunPodSandbox()               │
  │  (Unix Domain Socket:                │
  │   /run/containerd/containerd.sock)   │
  │──────────────────────────────────────▶│
  │                                       │ create the pause container
  │                                       │ set up the network namespace
  │                                       │ call CNI
  │◀──────────────────────────────────────│
  │  Response: sandbox_id                 │
  │                                       │
  │  gRPC: CreateContainer()             │
  │  (sandbox_id + container config)     │
  │──────────────────────────────────────▶│
  │                                       │ prepare the container image layers
  │                                       │ mount the rootfs
  │◀──────────────────────────────────────│
  │  Response: container_id              │
  │                                       │
  │  gRPC: StartContainer()              │
  │  (container_id)                      │
  │──────────────────────────────────────▶│
  │                                       │ run the process
  │◀──────────────────────────────────────│
  │  Response: success                   │
```

kubelet and containerd communicate over a **Unix Domain Socket**, not TCP. Since this is communication between processes on the same node, there is no need to go through the network stack, and access can be controlled with the permissions on the socket file. gRPC can use a Unix Domain Socket as its transport as well as TCP.

## Pod Sandbox (pause container): the infrastructure foundation of a pod

### The role of the sandbox

In Kubernetes, the **sandbox** is an infrastructure container that provides the pod's isolated environment. The actual implementation is the **pause container**, and the CRI spec defines it through the `PodSandbox` abstraction.

```
The first thing created when a pod is created:

kubelet → CRI: RunPodSandbox()
                    │
                    ▼
            ┌──────────────────┐
            │  pause container │
            │  (Sandbox)       │
            │                  │
            │  Roles:          │
            │  1. Owns and     │
            │     keeps the    │
            │     network      │
            │     namespace    │
            │                  │
            │  2. Reaps zombie │
            │     processes    │
            │     as PID 1     │
            │                  │
            │  3. Base shared  │
            │     by the other │
            │     containers   │
            └──────────────────┘
```

### Inside the pause container

The source code of the pause container is surprisingly simple.

```c
// Kubernetes pause container source code (core parts, simplified)
#include <signal.h>
#include <unistd.h>

static void sigdown(int signo) {
    _exit(0);
}

static void sigreap(int signo) {
    while (waitpid(-1, NULL, WNOHANG) > 0);  // clean up zombie processes
}

int main() {
    signal(SIGINT, sigdown);
    signal(SIGTERM, sigdown);
    signal(SIGCHLD, sigreap);  // clean up when a child process exits

    for (;;)
        pause();  // wait forever until a signal arrives

    return 0;
}
```

That is all there is. It waits indefinitely in the `pause()` system call and only handles signals. It consumes almost no resources (about 700KB of memory). Its core function is simply **to exist while doing nothing**.

### Why the sandbox is needed, 1: a stable owner of the network namespace

The most fundamental reason the sandbox exists is **stable ownership of the network namespace**.

What would happen if an app container owned the network namespace, with no sandbox?

```
Without a sandbox (the problem):

Pod starts:
  Container A created → owns the network namespace
  Container B created → joins A's namespace

Container A crashes:
  The network namespace is destroyed! → Container B loses its network too
  Pod IP is lost → unreachable from outside
```

```
With a sandbox (the fix):

Pod starts:
  pause container created → owns the network namespace (always present)
  Container A created → joins pause's namespace
  Container B created → joins pause's namespace

Container A crashes → restarts:
  pause container still alive → network namespace kept
  Container B unaffected
  Container A restarts → rejoins the same namespace
  Pod IP does not change!
```

No matter how many times an app container crashes and restarts, **the pod's network identity (IP, network namespace) is preserved**. This is the mechanism that guarantees, at the runtime level, the core assumption of the Kubernetes network model ("every pod has its own unique IP").

### Why the sandbox is needed, 2: the basis for sharing Linux namespaces

Linux containers are isolated by several kinds of namespaces. The pause container owns some of them, and the other containers share those.

```
┌──────────────────────────────────────────────────┐
│  Pod                                             │
│                                                  │
│  Namespaces owned by the pause container:        │
│  ├─ Network namespace (eth0, IP, port space)     │
│  ├─ IPC namespace (shared memory, semaphores)    │
│  └─ UTS namespace (hostname)                     │
│                                                  │
│  What each container keeps on its own:           │
│  ├─ PID namespace (process isolation)            │
│  ├─ Mount namespace (filesystem)                 │
│  └─ User namespace (optional)                    │
│                                                  │
│  Container A: joins pause's net/ipc/uts          │
│  Container B: joins pause's net/ipc/uts          │
│                                                  │
│  Result:                                         │
│  - A and B share an IP (can talk via localhost)  │
│  - A and B have the same hostname                │
│  - A and B can communicate over IPC              │
│  - But filesystems and processes stay isolated   │
└──────────────────────────────────────────────────┘
```

Which namespaces are shared and which are isolated determines how a pod behaves.

**Shared network namespace**: Containers in the same pod can talk to each other over `localhost`. If Container A serves on `:8080`, Container B can reach it at `localhost:8080`. This is the basis of the sidecar pattern (for example, an Envoy proxy intercepting app traffic through localhost).

**Shared IPC namespace**: Containers can use shared memory, semaphores and the like for high-performance inter-process communication.

**Isolated PID namespace**: By default, each container has its own PID space. Container B's processes do not show up in Container A's process list. However, setting `shareProcessNamespace: true` in the pod spec makes the PID namespace shared as well.

### Why the sandbox is needed, 3: PID 1 and zombie process reaping

On Linux, when a process exits, its parent has to call the `wait()` system call to collect the exit status. If the parent does not collect it, the kernel keeps holding the process information, and that is a **zombie process**.

```
Process tree:

pause (PID 1)
├── app-container (PID 2)
│   └── worker-thread (PID 3)  ← if this process's parent (PID 2) exits first,
│                                  PID 3 becomes an orphan
└── sidecar (PID 4)

Handling an orphan process:
  The parent of worker-thread (PID 3) exits
  → the Linux kernel reassigns PID 3's parent to PID 1 (pause)
  → when PID 3 exits, pause collects it with waitpid()
  → no zombie process
```

The `sigreap` handler in the pause container does exactly this. When it receives a `SIGCHLD` signal, it calls `waitpid(-1, NULL, WNOHANG)` to collect the status of every child process that has exited.

An ordinary application process usually manages only the child processes it created itself and does not bother with collecting orphans. Because the pause container takes on this responsibility as PID 1, app containers do not have to worry about managing zombie processes.

### The full sandbox creation flow

The kubelet section of the previous post covered this flow briefly. Here it is in more detail, centered on the sandbox.

```
kubelet: receives the Pod spec
    │
    ▼
1. RunPodSandbox (CRI gRPC call)
    │
    ▼
containerd:
    ├─ pull the pause container image (registry.k8s.io/pause:3.9)
    ├─ create new Linux namespaces:
    │    ├─ Network namespace
    │    ├─ IPC namespace
    │    └─ UTS namespace (set the hostname)
    ├─ run the pause process (PID 1)
    └─ return sandbox_id
    │
    ▼
2. CNI call (kubelet → CNI plugin)
    │
    ├─ attach a veth pair to the Network namespace just created
    ├─ assign the Pod IP (IPAM)
    ├─ set up routing rules
    └─ network ready
    │
    ▼
3. CreateContainer (CRI gRPC, app container)
    │
    ├─ pass sandbox_id to say "join this Sandbox"
    ├─ containerd: create the app container
    │    ├─ join pause's Network namespace
    │    ├─ join pause's IPC namespace
    │    └─ its own PID and Mount namespaces stay independent
    └─ return container_id
    │
    ▼
4. StartContainer (CRI gRPC)
    │
    └─ run the app process
        → the network is already set up, so it can communicate immediately
```

Passing `sandbox_id` in step 3 is the key. When the app container is created, the instruction is not "create new namespaces" but "join the namespaces of this sandbox". This is what lets multiple containers share the same network environment.

### The sandbox and the pod lifecycle

The sandbox maps 1:1 to the pod's lifecycle.

```
Pod created → Sandbox created → app containers created/started
    │
    │ (Pod running)
    │
    │ app container crashes → kubelet restarts it (Sandbox kept)
    │ app container crashes → kubelet restarts it (Sandbox kept)
    │ ...
    │
Pod deleted → app containers stopped/deleted → Sandbox deleted
```

The sandbox is deleted only when the pod terminates completely. Restarts of individual app containers do not affect it.

```bash
# Check the pause container of a running Pod
$ crictl pods
POD ID         CREATED       STATE   NAME              NAMESPACE
a1b2c3d4e5f6   5 hours ago   Ready   my-app-pod-xxx    production

# Containers in that Pod (pause + app containers)
$ crictl ps --pod a1b2c3d4e5f6
CONTAINER ID   IMAGE                    STATE    NAME
f1e2d3c4b5a6   registry.k8s.io/pause   Running  POD          # Sandbox
a6b5c4d3e2f1   my-app:latest           Running  my-app       # app container
b7c6d5e4f3a2   envoy:latest            Running  envoy-proxy  # sidecar
```

Checking with `crictl` shows that a pause container named `POD` is always there.

## How gRPC and the sandbox relate

gRPC and the sandbox, as covered in this post, are independent technologies, but they are closely tied together in the Kubernetes pod creation process.

```
kubelet
    │
    │ ① gRPC: RunPodSandbox()
    │    → create the Sandbox (pause container)
    │    → obtain the network namespace
    │
    │ ② gRPC: CreateContainer()
    │    → join the namespaces by referencing sandbox_id
    │
    │ ③ gRPC: StartContainer()
    │    → run the app process
    │
    ▼
Pod running normally
```

gRPC is the **means of communication** in this process, and the sandbox is the **infrastructure foundation** created during it. Thanks to the CRI interface defined in a gRPC `.proto` file, kubelet can create sandboxes and manage containers the same way on any runtime, whether containerd or CRI-O.

## Summary

The two core technologies of the Kubernetes runtime layer come down to the following.

| Technology | Role | Core mechanism |
|-----|------|------------|
| **gRPC** | High-performance communication between components | HTTP/2 multiplexing + protobuf binary serialization |
| **Pod Sandbox** | Preserving the pod's network identity | The pause container owns the namespaces and app containers join them |

gRPC was chosen for performance (HTTP/2 + protobuf) and interface independence (.proto-based code generation), and the sandbox exists to keep the pod's network identity stable regardless of app container crashes. Both technologies play a central part in achieving the Kubernetes design goal of "providing a stable pod abstraction that is independent of the container runtime".
