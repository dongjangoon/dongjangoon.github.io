---
layout: single
title: "Kubernetes Packet Flow: From Inside a Pod to Multi-Cluster"
date: 2026-02-07 12:00:00 +0900
categories: kubernetes
tags: [kubernetes, networking, cni, kube-proxy, iptables, ipvs, multi-cluster, transit-gateway, service-mesh, istio, ingress]
excerpt: "How does a packet travel through Kubernetes? This post follows the whole path in depth, from the network namespace inside a Pod, through the CNI's overlay and BGP routing and kube-proxy's DNAT, to multi-cluster packet flow built on Transit Gateway and a service mesh."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

"Exactly what path does this request take from the user's browser until it reaches the vLLM Pod in the GPU cluster?"

When something fails in a multi-cluster environment, the first job is to trace the packet path. Kubernetes networking stacks several abstraction layers on top of each other, though, and unless you understand how each layer handles a packet, the cause of the problem is hard to find.

This post starts with the smallest unit, communication inside a Pod, and widens the scope step by step: Pods on the same node, Pods on different nodes, access through a Service, external traffic coming in, and finally multi-cluster environments. At each step I follow the full path the packet takes.

## Basic principles of the Kubernetes network model

Before getting into packet flow, I want to go over the core requirements of the network model as the official Kubernetes documentation defines them.

1. **Every Pod must be able to communicate with every other Pod without NAT**
2. **Every node must be able to communicate with every Pod without NAT**
3. **The IP a Pod sees for itself must be the same IP other Pods see for it**

In traditional Docker networking, you had to map a host port (`-p 8080:80`) to reach a container. Kubernetes is different. Every Pod has its own IP and talks to other Pods directly on a flat network. Implementing this principle is the job of the CNI plugin.

## Network structure inside a Pod

I'll start with the smallest unit. In the [previous post](/kubernetes/2026/02/07/kubernetes-resource-creation-flow/), I said that kubelet runs `RunPodSandbox` first through CRI, and the network is the reason.

```
┌───────────────────────────────────────────────────────┐
│  Pod (Network Namespace)                              │
│                                                       │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐            │
│  │Container │  │Container │  │  pause   │            │
│  │   A      │  │   B      │  │container │            │
│  │          │  │          │  │(sandbox) │            │
│  │ :8080    │  │ :9090    │  │          │            │
│  └──────────┘  └──────────┘  └──────────┘            │
│       │              │              │                 │
│       └──────────────┴──────────────┘                 │
│                      │                                │
│                    eth0 (10.244.1.5)                   │
│                      │                                │
└──────────────────────┼────────────────────────────────┘
                       │
                   veth pair
                       │
              Host Network (Node)
```

**The pause container owns the network namespace**, and every container in the same Pod joins that namespace. That is why Container A can reach Container B at `localhost:9090`. As long as the ports differ, communication between containers in the same Pod has no network overhead at all.

## Pod-to-Pod communication on the same node

This is the path two Pods on the same node use to communicate.

```
┌───────────────────────────────────────────────────────────┐
│  Node 1                                                   │
│                                                           │
│  ┌─────────────┐              ┌─────────────┐            │
│  │   Pod A     │              │   Pod B     │            │
│  │ 10.244.1.5  │              │ 10.244.1.6  │            │
│  └──────┬──────┘              └──────┬──────┘            │
│         │ veth-a                      │ veth-b            │
│         │                             │                   │
│  ┌──────┴─────────────────────────────┴──────┐           │
│  │              cbr0 / cni0                   │           │
│  │          (Linux Bridge / vSwitch)          │           │
│  │              10.244.1.1                    │           │
│  └────────────────────┬──────────────────────┘           │
│                       │                                   │
│                    eth0 (Node IP: 192.168.1.10)           │
└───────────────────────┼───────────────────────────────────┘
```

The packet flow looks like this.

```
Pod A (10.244.1.5) → Pod B (10.244.1.6):

1. Pod A sends the packet from its eth0 (dst: 10.244.1.6)
2. The packet crosses the veth pair to veth-a on the host
3. The Linux Bridge (cbr0) looks up its MAC table
4. The packet is forwarded to veth-b
5. The packet arrives at Pod B's eth0
```

This is handled at L2, so no routing is needed and it is very fast. The packet goes through the kernel network stack but never touches the physical network.

## Pod-to-Pod communication across nodes

Communication with a Pod on another node is where the CNI plugin starts to matter. Each CNI plugin implements it differently, so I'll look at the two representative approaches.

### Overlay network (Flannel VXLAN, Calico IPIP)

```
┌──────────────┐                           ┌──────────────┐
│    Node 1    │                           │    Node 2    │
│              │                           │              │
│  Pod A       │                           │  Pod C       │
│  10.244.1.5  │                           │  10.244.2.3  │
│      │       │                           │      │       │
│   Bridge     │                           │   Bridge     │
│      │       │                           │      │       │
│  ┌───┴────┐  │                           │  ┌───┴────┐  │
│  │ VXLAN  │  │    Underlay Network       │  │ VXLAN  │  │
│  │ vtep   │──┼───── 192.168.1.0/24 ──────┼──│ vtep   │  │
│  └────────┘  │                           │  └────────┘  │
│ 192.168.1.10 │                           │ 192.168.1.11 │
└──────────────┘                           └──────────────┘
```

The original packet is **encapsulated** in an outer UDP packet and sent between nodes.

```
Packet structure (VXLAN encapsulation):
┌──────────────────────────────────────────────────────────┐
│ Outer Ethernet │ Outer IP          │ UDP    │ VXLAN      │
│ dst: Node2 MAC │ src: 192.168.1.10 │ :4789  │ VNI:1      │
│                │ dst: 192.168.1.11 │        │            │
├──────────────────────────────────────────────────────────┤
│ Inner Ethernet │ Inner IP          │ Payload             │
│                │ src: 10.244.1.5   │                     │
│                │ dst: 10.244.2.3   │                     │
└──────────────────────────────────────────────────────────┘
```

The advantage is that the existing network infrastructure does not have to change. The cost is encapsulation and decapsulation overhead and a smaller MTU (the original 1500 minus the 50-byte VXLAN header leaves 1450).

### Native Routing (Calico BGP, Cilium native)

```
┌────────────────┐                         ┌────────────────┐
│     Node 1     │                         │     Node 2     │
│                │                         │                │
│  Pod A         │                         │  Pod C         │
│  10.244.1.5    │                         │  10.244.2.3    │
│      │         │                         │      │         │
│   Bridge       │                         │   Bridge       │
│      │         │                         │      │         │
│  Routing       │                         │  Routing       │
│  Table:        │                         │  Table:        │
│  10.244.2.0/24 │       BGP peering       │  10.244.1.0/24 │
│  → 192.168.1.11│◄───────────────────────►│  → 192.168.1.10│
│                │                         │                │
│  192.168.1.10  │                         │  192.168.1.11  │
└────────────────┘                         └────────────────┘
```

Each node uses **BGP (Border Gateway Protocol)** to exchange routing information for its Pod CIDR. Traffic uses standard IP routing with no encapsulation, so the overhead is low, but the network infrastructure (ToR switches and so on) has to support BGP.

The table below summarizes the differences between the approaches.

| Approach | Pros | Cons | Suitable environment |
|-----|------|------|-----------|
| Overlay (VXLAN) | No changes to the existing network | Encapsulation overhead, smaller MTU | Cloud, existing infrastructure |
| Native Routing (BGP) | No overhead, high performance | Network infrastructure must support BGP | On-premises, high performance requirements |
| eBPF (Cilium) | Kernel-level optimization, high observability | Kernel version requirements | Large scale, high performance |

## Service packet flow: the role of kube-proxy

Real applications do not talk to Pod IPs directly. A Pod's IP changes every time the Pod is created or deleted, so applications reach Pods through a stable abstraction layer called a **Service**.

### Packet flow of a ClusterIP Service

```
┌──────────────────────────────────────────────────────────────┐
│  Client Pod (10.244.1.5)                                     │
│                                                              │
│  curl http://my-svc.default.svc.cluster.local:80             │
│       │                                                      │
│       ▼                                                      │
│  1. DNS lookup (CoreDNS)                                     │
│     my-svc.default.svc.cluster.local → 10.96.0.100           │
│       │                                                      │
│       ▼                                                      │
│  2. Send packet: dst = 10.96.0.100:80 (ClusterIP)            │
└───────┼──────────────────────────────────────────────────────┘
        │
        ▼
┌──────────────────────────────────────────────────────────────┐
│  Node's Netfilter / eBPF                                     │
│                                                              │
│  3. Rules installed by kube-proxy intercept the packet       │
│                                                              │
│  iptables mode:                                              │
│    PREROUTING → KUBE-SERVICES                                │
│    → KUBE-SVC-XXXX (Service match)                           │
│    → KUBE-SEP-YYYY (Endpoint selection, DNAT)                │
│                                                              │
│  IPVS mode:                                                  │
│    Virtual Server: 10.96.0.100:80                            │
│    → Real Server: 10.244.1.10:8080 (weight: 1)               │
│    → Real Server: 10.244.2.20:8080 (weight: 1)               │
│    → Real Server: 10.244.3.30:8080 (weight: 1)               │
│                                                              │
│  4. DNAT: rewrite dst                                        │
│     10.96.0.100:80 → 10.244.2.20:8080                        │
└───────┼──────────────────────────────────────────────────────┘
        │
        ▼
┌──────────────────────────────────────────────────────────────┐
│  5. Deliver the packet to the actual Pod                     │
│     (Bridge if on the same node, CNI path if on another)     │
│                                                              │
│  Backend Pod (10.244.2.20:8080)                              │
└──────────────────────────────────────────────────────────────┘
```

The key point is that **the ClusterIP (10.96.0.100) is a virtual IP**. It is not bound to any network interface. The iptables/IPVS rules on each node are the only thing that turns it into a real Pod IP, through DNAT (Destination NAT).

### iptables vs IPVS

| Item | iptables | IPVS |
|-----|---------|------|
| Lookup complexity | O(n) chain traversal | O(1) hash table |
| Load balancing | random (probability-based) | rr, lc, wrr, sh, and others |
| Performance with 1000 Services | Noticeable latency | Negligible impact |
| Debugging | `iptables -t nat -L` | `ipvsadm -Ln` |

In a large cluster, as the number of Services and Endpoints grows, the O(n) chain traversal of iptables becomes a performance bottleneck. IPVS is based on hash tables, so its performance stays constant regardless of scale.

### How kube-proxy updates rules

kube-proxy also works with the Informer pattern covered in the [previous post](/kubernetes/2026/02/07/kubernetes-resource-creation-flow/). It watches Service, Endpoints, and EndpointSlice resources and updates the iptables/IPVS rules when it detects a change. When a Pod becomes Ready and is registered as an Endpoint, kube-proxy notices and traffic starts being routed to that Pod. When the Pod is removed, it drops out of the rules.

## External traffic ingress: NodePort, LoadBalancer, Ingress

Next is the path traffic takes from outside into the cluster. The three Service types stack on top of each other in layers.

```
Internet user
    │
    ▼
┌──────────────────────────────────────────────────────┐
│  External Load Balancer (L4)                         │
│  (AWS NLB/ALB, on-premises F5, MetalLB, etc.)        │
│  Public IP: 203.0.113.10                             │
└────────────────────┬─────────────────────────────────┘
                     │
                     ▼
┌──────────────────────────────────────────────────────┐
│  NodePort (ports 30000-32767 on every node)          │
│                                                      │
│  Node 1:30080  ←─┐                                   │
│  Node 2:30080  ←─┼── distributed by the LB           │
│  Node 3:30080  ←─┘                                   │
└────────────────────┬─────────────────────────────────┘
                     │
                     ▼
┌──────────────────────────────────────────────────────┐
│  Ingress Controller Pod (nginx, envoy, etc.)         │
│                                                      │
│  L7 routing:                                         │
│  - Host: api.example.com → Service A                 │
│  - Path: /v1/* → Service A                           │
│  - Path: /v2/* → Service B                           │
│  - TLS Termination                                   │
└────────────────────┬─────────────────────────────────┘
                     │
                     ▼
┌──────────────────────────────────────────────────────┐
│  ClusterIP Service → Pod                             │
│  (same as the Service packet flow above)             │
└──────────────────────────────────────────────────────┘
```

### The effect of externalTrafficPolicy

The packet path changes a lot depending on the `externalTrafficPolicy` setting. This setting is a trade-off between performance and availability.

In **Cluster mode (the default)**, traffic is distributed to Pods across the whole cluster no matter which node it arrives on. It can be forwarded to another node, which adds a hop, and in that process the source IP is SNATed to the node IP, so the original client IP is lost.

In **Local mode**, traffic is delivered only when the node it arrived on has a matching Pod. There is no extra hop and the source IP is preserved, but traffic that arrives on a node without a Pod is dropped.

| Item | Cluster | Local |
|-----|---------|-------|
| Source IP preserved | ❌ SNATed | ✅ Preserved |
| Load distribution | Even | Uneven (depends on Pod placement) |
| Extra hop | Possible | None |
| Availability | Any node responds | Only nodes with a Pod |

If you need audit logs based on the client IP, you have to choose Local mode.

## Multi-cluster network architecture

From here the scope widens to multi-cluster environments. There are many reasons to run multiple clusters, including environment separation (Dev/Staging/Prod), geographic distribution, separation by team or function, fault isolation, and regulatory compliance.

The ways of connecting networks between clusters fall into roughly three layers.

```
┌──────────────────────────────────────────────────────────┐
│  Layer 1: Network connectivity (infrastructure level)    │
│  - VPC Peering / Transit Gateway / VPN / dedicated line  │
│  - Establishes network reachability between clusters     │
├──────────────────────────────────────────────────────────┤
│  Layer 2: Service discovery (platform level)             │
│  - How services in other clusters are discovered         │
│  - DNS-based / Service Mesh / API Gateway                │
├──────────────────────────────────────────────────────────┤
│  Layer 3: Traffic management (application level)         │
│  - Load balancing, failover, routing policies            │
│  - Global Load Balancer / Service Mesh policies          │
└──────────────────────────────────────────────────────────┘
```

In practice these layers are used in combination. I'll go through four representative patterns in order.

## Pattern 1: API Gateway-based (L7 routing)

This is the simplest pattern and the one that keeps clusters most independent of each other.

```
                        Internet
                           │
                           ▼
                ┌──────────────────┐
                │  Global Load     │
                │  Balancer        │
                │  (AWS ALB /      │
                │   Cloudflare /   │
                │   NGINX Plus)    │
                └────────┬─────────┘
                         │
              ┌──────────┼──────────┐
              ▼                     ▼
┌─────────────────────┐  ┌─────────────────────┐
│  Cluster A (Seoul)  │  │  Cluster B (Tokyo)  │
│                     │  │                     │
│  ┌───────────────┐  │  │  ┌───────────────┐  │
│  │Ingress        │  │  │  │Ingress        │  │
│  │Controller     │  │  │  │Controller     │  │
│  └───────┬───────┘  │  │  └───────┬───────┘  │
│          │          │  │          │          │
│  ┌───────▼───────┐  │  │  ┌───────▼───────┐  │
│  │  Service A    │  │  │  │  Service A    │  │
│  │  (ClusterIP)  │  │  │  │  (ClusterIP)  │  │
│  └───────┬───────┘  │  │  └───────┬───────┘  │
│          │          │  │          │          │
│  ┌───────▼───────┐  │  │  ┌───────▼───────┐  │
│  │  Pod Pod Pod  │  │  │  │  Pod Pod Pod  │  │
│  └───────────────┘  │  │  └───────────────┘  │
└─────────────────────┘  └─────────────────────┘
```

Each cluster keeps its own independent network. The Global Load Balancer distributes traffic per cluster based on geo-routing or health checks, and inside each cluster the traffic follows the ordinary Service packet flow. A big advantage is that overlapping Pod CIDRs are not a problem, but direct Pod-to-Pod communication between clusters is impossible.

## Pattern 2: Transit Gateway + Internal LB (connecting VPCs)

This pattern is for cases where Pods in different clusters need to communicate directly, or have to call a service in another VPC.

### Infrastructure-level connectivity (on AWS)

```
┌──────────────────────────────────────────────────────────────┐
│                      AWS Transit Gateway                      │
│                                                              │
│  ┌──────────────────────┐    ┌──────────────────────┐       │
│  │  VPC A               │    │  VPC B               │       │
│  │  CIDR: 10.0.0.0/16  │    │  CIDR: 10.1.0.0/16  │       │
│  │                      │    │                      │       │
│  │  ┌────────────────┐  │    │  ┌────────────────┐  │       │
│  │  │ EKS Cluster A  │  │    │  │ EKS Cluster B  │  │       │
│  │  │                │  │    │  │                │  │       │
│  │  │ Node CIDR:     │  │    │  │ Node CIDR:     │  │       │
│  │  │ 10.0.1.0/24    │  │    │  │ 10.1.1.0/24    │  │       │
│  │  │                │  │    │  │                │  │       │
│  │  │ Pod CIDR:      │  │    │  │ Pod CIDR:      │  │       │
│  │  │ 10.0.64.0/18   │  │    │  │ 10.1.64.0/18   │  │       │
│  │  └────────────────┘  │    │  └────────────────┘  │       │
│  │                      │    │                      │       │
│  │  TGW Attachment ─────┼────┼──── TGW Attachment   │       │
│  └──────────────────────┘    └──────────────────────┘       │
│                                                              │
│  Route Tables:                                               │
│  10.0.0.0/16 → VPC A attachment                              │
│  10.1.0.0/16 → VPC B attachment                              │
│  10.0.64.0/18 → VPC A attachment  (Pod CIDR)                 │
│  10.1.64.0/18 → VPC B attachment  (Pod CIDR)                 │
└──────────────────────────────────────────────────────────────┘
```

**Key requirement**: Transit Gateway works on IP routing, so the VPC CIDRs and the Pod CIDRs of the clusters **must not overlap**. This CIDR plan is the first thing to do in a multi-cluster design.

### Packet flow for cross-cluster communication

```
Pod in Cluster A (10.0.64.5) → Pod in Cluster B (10.1.64.10)

① Pod A sends the packet
   src: 10.0.64.5, dst: 10.1.64.10

② CNI: the destination is not in the local Pod CIDR
   → handed to the node's default routing table

③ Node routing table:
   10.1.0.0/16 → VPC Router (default gateway)

④ VPC Router → Transit Gateway
   TGW routing: 10.1.64.0/18 → VPC B attachment

⑤ Transit Gateway → VPC B Router

⑥ VPC B Router → Cluster B Node
   (AWS VPC CNI: the Pod IP is assigned directly as a Secondary IP of the ENI)

⑦ Cluster B Node → Pod (10.1.64.10)
```

With the VPC CNI on AWS EKS, Pod IPs are allocated from the VPC's real IP range, so Transit Gateway can route Pod IPs directly. This is why multi-cluster communication is relatively simple on AWS.

The most common approach in practice is to **go through an Internal LoadBalancer instead of routing to Pods directly**.

```yaml
# Expose the service through an Internal NLB in Cluster B
apiVersion: v1
kind: Service
metadata:
  name: llm-inference
  namespace: ai
  annotations:
    service.beta.kubernetes.io/aws-load-balancer-internal: "true"
    service.beta.kubernetes.io/aws-load-balancer-type: "nlb"
spec:
  type: LoadBalancer
  ports:
  - port: 8000
    targetPort: 8000
  selector:
    app: vllm
```

```
Cluster A Pod → Internal NLB (10.1.0.50:8000) → Cluster B Node → vLLM Pod
```

This approach is preferred because it needs no Pod CIDR routing configuration, the NLB provides health checks and load balancing, and access can be controlled with Security Groups.

## Pattern 3: Service Mesh-based multi-cluster (Istio)

With a service mesh, multi-cluster communication can be abstracted transparently at the service level.

### Istio Multi-Primary architecture

```
┌──────────────────────────────────────────────────────────────┐
│                                                              │
│  ┌─────────────────────┐    ┌──────────────────────┐         │
│  │  Cluster A          │    │  Cluster B           │         │
│  │                     │    │                      │         │
│  │  ┌───────────────┐  │    │  ┌───────────────┐   │         │
│  │  │    istiod A   │  │    │  │    istiod B   │   │         │
│  │  └───────┬───────┘  │    │  └───────┬───────┘   │         │
│  │          │          │    │          │           │         │
│  │  Manages own Envoys │    │  Manages own Envoys  │         │
│  │                     │    │                      │         │
│  │  Remote Secret ─────┼────┼───► Cluster B's      │         │
│  │  (Cluster B's       │    │     API Server       │         │
│  │   kubeconfig)       │    │     reachable        │         │
│  │                     │    │                      │         │
│  │  East-West Gateway ─┼────┼── East-West Gateway  │         │
│  └─────────────────────┘    └──────────────────────┘         │
│                                                              │
└──────────────────────────────────────────────────────────────┘
```

The istiod in each cluster reaches the other cluster's API Server through a **Remote Secret** and watches its Service/Endpoint information. It merges what it collects into a unified Service Registry and gives the Envoy sidecars the endpoint information for every cluster.

### Packet flow through the East-West Gateway

When the networks are not directly connected, the East-West Gateway relays traffic between clusters.

```
Service X in Cluster A → calls Service Y in Cluster B

┌─ Cluster A ──────────────────────────────────────────┐
│                                                      │
│  Pod (Service X)                                     │
│    │                                                 │
│    │ ① App: "http://service-y.ns.svc.cluster.local"  │
│    ▼                                                 │
│  Envoy Sidecar                                       │
│    │                                                 │
│    │ ② Checks the config received from istiod:       │
│    │    "service-y has endpoints in Cluster B"       │
│    │    "send to Cluster B's East-West Gateway"      │
│    │                                                 │
│    │ ③ mTLS encryption + sets the SNI header         │
│    ▼                                                 │
│  East-West Gateway                                   │
│    │                                                 │
│    │ ④ Sends the packet out (LoadBalancer Service)   │
└────┼─────────────────────────────────────────────────┘
     │
     │  ⑤ Network transit (Transit Gateway / VPN / Internet)
     │
┌────┼─────────────────────────────────────────────────┐
│    ▼                                                 │
│  East-West Gateway (Cluster B)                       │
│    │                                                 │
│    │ ⑥ SNI-based routing:                            │
│    │    reads the destination service from SNI       │
│    ▼                                                 │
│  Envoy Sidecar (Pod of Service Y)                    │
│    │                                                 │
│    │ ⑦ mTLS verification + decryption                │
│    ▼                                                 │
│  Pod (Service Y) → handles the request               │
└──────────────────────────────────────────────────────┘
```

The East-West Gateway uses the TLS **SNI (Server Name Indication) header** to route traffic for many services from a single gateway endpoint. It only inspects the SNI without decrypting the packet, so mTLS stays end-to-end.

Istio also supports **Locality-aware Load Balancing**, which prefers Pods in the same zone and fails over to Pods in another region only when there is a failure.

## Pattern 4: DMZ + subnet separation + Transit Gateway hybrid

Patterns 1 to 3 are rarely used on their own. In practice they are usually combined. Here is a real production architecture of the kind commonly seen in enterprise environments.

### Overall architecture

```
                         Internet
                            │
┌───────────────────────────┼──────────────────────────────────────┐
│  DMZ Zone                 │                                      │
│                           ▼                                      │
│                    ┌─────────────┐                               │
│                    │    WAF      │  (L7 security: SQL Injection, │
│                    │             │   XSS, Bot detection, etc.)   │
│                    └──────┬──────┘                               │
│                           │                                      │
│                    ┌──────▼──────┐                               │
│                    │ Dedicated LB│  (L4/L7, has a public IP)     │
│                    │  (for DMZ)  │  acts as the entry point      │
│                    └──────┬──────┘                               │
└───────────────────────────┼──────────────────────────────────────┘
                            │
┌───────────────────────────┼──────────────────────────────────────────┐
│  VPC A (main)             │                                          │
│                           │                                          │
│  ┌────────────────────────┼────────────────────────────────────┐     │
│  │Subnet 1 (Web)          ▼                                    │     │
│  │              ┌──────────────┐  ┌──────────────────────┐     │     │
│  │              │  L4 LB ①     │─▶│ ingress-nginx-ctrl   │     │     │
│  │              └──────────────┘  │ (Cluster 1: Web)     │     │     │
│  │                                └──────────┬───────────┘     │     │
│  │                                       Web Pods              │     │
│  └─────────────────────────────────────────────────────────────┘     │
│                                                                      │
│  ┌─────────────────────────────────────────────────────────────┐     │
│  │Subnet 2 (WAS)                                               │     │
│  │              ┌──────────────┐  ┌──────────────────────┐     │     │
│  │              │  L4 LB ②     │─▶│ ingress-nginx-ctrl   │     │     │
│  │              └──────────────┘  │ (Cluster 2: WAS)     │     │     │
│  │                                └──────────┬───────────┘     │     │
│  │                                       WAS Pods              │     │
│  └─────────────────────────────────────────────────────────────┘     │
│                                                                      │
│  ┌─────────────────────────────────────────────────────────────┐     │
│  │Subnet 3 (AI services)                                       │     │
│  │              ┌──────────────┐  ┌──────────────────────┐     │     │
│  │              │  L4 LB ③     │─▶│ ingress-nginx-ctrl   │     │     │
│  │              └──────────────┘  │ (Cluster 3: AI App)  │     │     │
│  │                                └──────────┬───────────┘     │     │
│  │                                      AI App Pods            │     │
│  └─────────────────────────────────────────────────────────────┘     │
│                                                                      │
│  ┌─────────────────────────────────────────────────────────────┐     │
│  │Subnet 4~8 (Infra, Monitoring, others ...)                   │     │
│  │              each with L4 LB + ingress-nginx-controller     │     │
│  └─────────────────────────────────────────────────────────────┘     │
│                                                                      │
│        Between subnets: VPC-internal routing (direct communication)  │
└──────────────────────────────┬───────────────────────────────────────┘
                               │
                        Transit Gateway
                               │
┌──────────────────────────────┴───────────────────────────────────────┐
│  VPC B (GPU only)                                                    │
│                                                                      │
│  ┌────────────────────────────────────────────────────────────┐      │
│  │          ┌──────────────────┐  ┌──────────────────────┐    │      │
│  │          │ L4 LB (internal) │─▶│ GPU Cluster          │    │      │
│  │          └──────────────────┘  │ (B200 Farm)          │    │      │
│  │                                │ vLLM inference server│    │      │
│  │                                └──────────────────────┘    │      │
│  └────────────────────────────────────────────────────────────┘      │
└──────────────────────────────────────────────────────────────────────┘
```

In industry terms, this structure is classified as a **Zone-based Security Architecture** layered on a **Hub-and-Spoke topology**.

- **DMZ Zone**: the WAF and the dedicated LB are the point of contact with the public network (Hub)
- **Service Zone**: 8 clusters, separated by function, each placed in its own subnet (Spoke)
- **GPU Zone**: an inference-only cluster isolated in a separate VPC (isolated Spoke)

### The core packet flow: user → LLM inference

This is the full path a user's AI service request takes to reach the GPU cluster in this architecture.

```
User (Internet)
    │
    │ ① HTTPS: api.example.com/v1/chat
    ▼
DMZ - WAF
    │ ② Filters malicious requests (L7 inspection, pattern matching)
    ▼
DMZ - Dedicated LB
    │ ③ L4/L7 routing → forwards to the Subnet 1 LB in VPC A
    ▼
VPC A - Subnet 1 - L4 LB ①
    │ ④ L4 load balancing → ingress-nginx-controller Pod
    ▼
Cluster 1 - ingress-nginx-controller
    │ ⑤ L7 routing: Host/Path → ClusterIP Service → Web Pod
    ▼
Web Pod
    │ ⑥ Calls the WAS cluster API
    │    dst: L4 LB ② address (same VPC, routing between subnets)
    │
    │    Packet: Pod → Node → VPC Router → Subnet 2
    │    → L4 LB ② → Cluster 2 Ingress → WAS Pod
    ▼
WAS Pod
    │ ⑦ Calls inference on the GPU cluster
    │    dst: GPU Cluster Internal LB address
    │
    │    Packet: Pod → Node → VPC A Router
    │    → Transit Gateway (routing between VPCs)
    │    → VPC B Router → GPU Node → vLLM Pod
    ▼
GPU Cluster - vLLM Pod
    │ ⑧ Runs inference, streaming response (SSE)
    │    (the response returns along the reverse path)
    ▼
... → WAS → Web → Ingress → LB → DMZ LB → WAF → User
```

### Characteristics of the cross-cluster paths

**Inside VPC A (between subnets)**: This is a single VPC, so no Transit Gateway is needed. The VPC Router handles routing between subnets directly. Each cluster has its own LB, however, so traffic does not go Pod-to-Pod directly and takes the **LB → Ingress** path instead.

```
Cross-cluster communication path:

Direct (X):       Cluster 1 Pod → Cluster 2 Pod
Actual path (O):  Cluster 1 Pod → L4 LB ② → Cluster 2 Ingress → Pod

Reason: keeps the security boundary + guarantees each cluster's independence
```

This is by design. Forcing traffic through each cluster's entry point (LB + Ingress) makes access control, traffic monitoring, and fault isolation possible. If one cluster has a problem, only its LB is affected and the other clusters keep working normally.

**VPC A → VPC B (via Transit Gateway)**: The GPU cluster sits in a separate VPC for cost management (isolating expensive GPU nodes), security isolation (restricting access to the inference service), and network bandwidth separation (isolating large tensor transfer traffic). The VPCs are connected through Transit Gateway, and Security Groups restrict access to the GPU cluster to specific subnets in VPC A.

### Monitoring flow

Monitoring metric collection in this architecture follows the network paths as well.

```
Prometheus in each cluster (local scraping)
    │
    │ Remote Write (VPC-internal routing)
    ▼
Thanos Receive in the Monitoring Cluster (Subnet N)
    │
    │ Thanos Store → Thanos Query
    ▼
Grafana dashboards

Prometheus in the GPU Cluster
    │
    │ Remote Write (via Transit Gateway)
    ▼
Thanos Receive in the Monitoring Cluster
```

## Key considerations for multi-cluster network design

### CIDR planning

The first thing to do in a multi-cluster setup is to prevent IP range conflicts.

```
# Example CIDR plan

VPC CIDR:
  VPC A (main): 10.0.0.0/16
  VPC B (GPU): 10.1.0.0/16

Node Subnet (inside VPC A):
  Subnet 1 (Web):   10.0.1.0/24
  Subnet 2 (WAS):   10.0.2.0/24
  Subnet 3 (AI):    10.0.3.0/24
  ...

Pod CIDR:
  Cluster 1: 10.0.64.0/18   (16,384 IPs)
  Cluster 2: 10.0.128.0/18
  Cluster 3: 10.0.192.0/18
  ...
  GPU Cluster: 10.1.64.0/18

Service CIDR:
  Separate per cluster (172.20.0.0/16, 172.21.0.0/16, ...)
  (ClusterIPs are cluster-internal, so they may overlap, but keeping them distinct is recommended)
```

### Security: defense at each layer

```
┌──────────────────────────────────────────────────────────────────────┐
│  Network Level:                                                      │
│  - Security Group: allow only the ports needed between clusters      │
│  - Network Policy: Pod-level traffic control                         │
│  - TGW Route Table: route only allowed CIDRs                         │
│                                                                      │
│  Transport Level:                                                    │
│  - mTLS: mutual authentication + encryption between services (Istio) │
│  - TLS: transport encryption at a minimum                            │
│                                                                      │
│  Application Level:                                                  │
│  - API Key / JWT: service authentication                             │
│  - Authorization Policy: L7 access control                           │
└──────────────────────────────────────────────────────────────────────┘
```

### DNS strategy

```
In-cluster DNS (CoreDNS):
  service-a.ns.svc.cluster.local → ClusterIP

Cross-cluster DNS options:
  1. External DNS + Route53:
     service-a.cluster-a.internal.example.com → Internal NLB IP

  2. CoreDNS Forward:
     *.cluster-b.local → forwarded to Cluster B's CoreDNS

  3. Service Mesh:
     routed transparently under the same service name
```

## Summary

This post followed Kubernetes packet flow outward, from inside a Pod to multi-cluster.

| Level | Core mechanism | Main components |
|-----|------------|-------------|
| Inside a Pod | Shared network namespace | pause container, localhost communication |
| Pods on the same node | Linux Bridge (L2) | veth pair, cbr0/cni0 |
| Pods on different nodes | CNI plugin (Overlay/BGP) | VXLAN, Calico BGP, Cilium eBPF |
| Service access | DNAT (iptables/IPVS) | kube-proxy, ClusterIP |
| External ingress | NodePort + LB + Ingress | Ingress Controller, L7 routing |
| Multi-cluster | TGW + LB or Service Mesh | VPC Peering, Istio East-West GW |

The criteria for choosing a multi-cluster connectivity pattern are summarized below as well.

| Pattern | Complexity | Direct Pod communication | Suitable environment |
|-----|-------|-------------|-----------|
| API Gateway-based | Low | ❌ | Independent services, overlapping CIDRs allowed |
| Transit GW + Internal LB | Medium | △ (via LB) | Typical AWS multi-cluster setup |
| Service Mesh (Istio) | High | ✅ (transparent) | Complex service-to-service communication, mTLS required |
| DMZ + subnet separation + TGW | Medium | Via LB | Enterprise, environments that require security boundaries |

If you understand each stage of the packet flow, you can quickly narrow down which segment a failure occurred in. Whether you can tell apart "the DNS resolution stage, the kube-proxy DNAT stage, or the Transit Gateway routing stage" determines how fast you troubleshoot.

## References

- [Kubernetes Cluster Networking](https://kubernetes.io/docs/concepts/cluster-administration/networking/)
- [The Kubernetes Network Model](https://kubernetes.io/docs/concepts/services-networking/)
- [CNI (Container Network Interface)](https://github.com/containernetworking/cni)
- [kube-proxy](https://kubernetes.io/docs/reference/command-line-tools-reference/kube-proxy/)
- [Service](https://kubernetes.io/docs/concepts/services-networking/service/)
- [Ingress](https://kubernetes.io/docs/concepts/services-networking/ingress/)
- [Istio Multi-cluster Installation](https://istio.io/latest/docs/setup/install/multicluster/)
- [AWS Transit Gateway](https://docs.aws.amazon.com/vpc/latest/tgw/what-is-transit-gateway.html)
