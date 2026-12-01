---
layout: single
title: "Kubernetes Networking in Depth: BGP Routing and iptables/IPVS Load Balancing"
date: 2026-02-07 18:46:00 +0900
categories: kubernetes
tags: [kubernetes, networking, bgp, calico, iptables, ipvs, kube-proxy, netfilter, metallb]
excerpt: "What happens inside the node when a packet reaches a Kubernetes Service? This post walks through iptables and its probability-based distribution along the Netfilter chains, IPVS and its hash-table load balancing, and how Calico BGP advertises Pod CIDRs to the physical network."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

In the [previous post](/kubernetes/kubernetes-packet-flow-multicluster) I followed the Kubernetes packet flow end to end, from inside a Pod out to multiple clusters. Along the way I mentioned that "kube-proxy performs DNAT with iptables/IPVS rules" and that "Calico advertises Pod CIDRs over BGP", but I did not get into how either of them works internally.

This post covers those two topics in depth. I first look at how the two kube-proxy modes, iptables and IPVS, each implement Service load balancing at the level of the Netfilter chains, and then at the role BGP plays in Kubernetes networking, using Calico and MetalLB as examples.

## iptables mode: Netfilter-based Service load balancing

### Netfilter chain structure

iptables is a tool that controls the **Netfilter framework** in the Linux kernel. Netfilter provides **hook points (chains)** along the path a packet takes through the kernel network stack, and rules registered on each chain can filter or rewrite packets.

```
Packet received
    │
    ▼
┌──────────┐     ┌──────────┐     ┌──────────┐
│PREROUTING│────▶│ ROUTING  │────▶│ FORWARD  │───▶ Forwarded to another Pod/node
│          │     │ DECISION │     │          │
└──────────┘     └────┬─────┘     └──────────┘
                      │
                      │ (destined for a local process)
                      ▼
                ┌──────────┐     ┌───────────┐
                │  INPUT   │────▶│  LOCAL    │
                │          │     │  PROCESS  │
                └──────────┘     └─────┬─────┘
                                       │
                                       ▼
                                 ┌──────────┐     ┌────────────┐
                                 │  OUTPUT  │────▶│POSTROUTING │───▶ External
                                 └──────────┘     └────────────┘
```

kube-proxy implements Service load balancing by adding custom chains such as **KUBE-SERVICES**, **KUBE-SVC-***, and **KUBE-SEP-*** to this structure. When a packet passes through the PREROUTING chain, the rules match the Service's ClusterIP and DNAT rewrites it to an actual Pod IP.

### The iptables rules kube-proxy creates

Here are the rules generated for a Service `my-svc` (ClusterIP: 10.96.0.100:80) with 3 Endpoints.

```bash
# KUBE-SERVICES chain: match the Service IP
-A KUBE-SERVICES -d 10.96.0.100/32 -p tcp --dport 80 \
    -j KUBE-SVC-XXXX

# KUBE-SVC-XXXX chain: pick an Endpoint (probability-based load balancing)
-A KUBE-SVC-XXXX -m statistic --mode random --probability 0.3333 \
    -j KUBE-SEP-AAA
-A KUBE-SVC-XXXX -m statistic --mode random --probability 0.5000 \
    -j KUBE-SEP-BBB
-A KUBE-SVC-XXXX \
    -j KUBE-SEP-CCC

# KUBE-SEP-AAA: the actual DNAT (Endpoint 1)
-A KUBE-SEP-AAA -p tcp \
    -j DNAT --to-destination 10.244.1.10:8080

# KUBE-SEP-BBB: the actual DNAT (Endpoint 2)
-A KUBE-SEP-BBB -p tcp \
    -j DNAT --to-destination 10.244.2.20:8080

# KUBE-SEP-CCC: the actual DNAT (Endpoint 3)
-A KUBE-SEP-CCC -p tcp \
    -j DNAT --to-destination 10.244.3.30:8080
```

### How probability-based load balancing works

Distribution with the iptables `--probability` option is not obvious at first glance. Here is how it spreads traffic evenly across 3 Endpoints.

```
A packet enters the KUBE-SVC-XXXX chain:

First rule: probability 1/3 (0.3333)
  → Endpoint 1 is chosen with 33.3% probability → jump to KUBE-SEP-AAA

  (the 66.7% not chosen move on to the next rule)

Second rule: probability 1/2 (0.5000)
  → 50% of the remaining 66.7% = Endpoint 2 is chosen with 33.3% probability

  (the 33.3% not chosen move on to the next rule)

Third rule: (no probability, everything that is left)
  → Endpoint 3 is chosen with 33.3% probability

Result: roughly 1/3 goes to each Endpoint, an even split
```

With N Endpoints, the probability on the k-th rule is `1/(N-k+1)`. This guarantees an even split mathematically, but it has a limit: **it is a probabilistic approximation, not a real load balancing algorithm**. It does not take the current number of connections or response times into account.

### The performance problem with iptables

iptables rules are **matched sequentially** (O(n)). As the number of Services and Endpoints grows, the number of rules grows in proportion.

```
Rule count growth by number of Services:

10 Services × 3 Endpoints  = ~90 rules
100 Services × 3 Endpoints = ~900 rules
1,000 Services × 10 Endpoints = ~30,000 rules
10,000 Services × 10 Endpoints = ~300,000 rules
```

Rule matching is a sequential scan from the top, so with 300,000 rules the worst case takes 300,000 comparisons. Rule updates also replace the entire rule set atomically, so on a large cluster the update itself takes time.

### Debugging iptables

```bash
# Check the NAT rules for a Service
$ iptables -t nat -L KUBE-SERVICES -n | grep 10.96.0.100
KUBE-SVC-XXXX  tcp  --  0.0.0.0/0  10.96.0.100  tcp dpt:80

# Check the Endpoint rules for a specific Service
$ iptables -t nat -L KUBE-SVC-XXXX -n
KUBE-SEP-AAA  all  --  0.0.0.0/0  0.0.0.0/0  statistic mode random probability 0.33333
KUBE-SEP-BBB  all  --  0.0.0.0/0  0.0.0.0/0  statistic mode random probability 0.50000
KUBE-SEP-CCC  all  --  0.0.0.0/0  0.0.0.0/0

# Check the DNAT target
$ iptables -t nat -L KUBE-SEP-AAA -n
DNAT  tcp  --  0.0.0.0/0  0.0.0.0/0  tcp to:10.244.1.10:8080

# Count the total number of rules
$ iptables -t nat -L | wc -l
```

## IPVS mode: a kernel-level L4 load balancer

### What is IPVS?

IPVS (IP Virtual Server) is an **L4 load balancer** built into the Linux kernel. It is part of the LVS (Linux Virtual Server) project and was designed for high-performance load balancing from the start. iptables is a general-purpose packet filtering tool, while IPVS is specialized for load balancing.

### IPVS architecture

```
Packet received
    │
    ▼
PREROUTING (Netfilter)
    │
    ▼
┌────────────────────────────────────────────┐
│  IPVS (kernel module: ip_vs)               │
│                                            │
│  Virtual Server Table (hash table):        │
│  ┌──────────────────┬────────────────┐     │
│  │ VIP:Port         │ Real Servers   │     │
│  ├──────────────────┼────────────────┤     │
│  │ 10.96.0.100:80   │ 10.244.1.10    │     │
│  │                  │ 10.244.2.20    │     │  ← O(1) hash lookup
│  │                  │ 10.244.3.30    │     │
│  ├──────────────────┼────────────────┤     │
│  │ 10.96.0.200:443  │ 10.244.1.50    │     │
│  │                  │ 10.244.3.60    │     │
│  └──────────────────┴────────────────┘     │
│                                            │
│  LB algorithm selects a Real Server        │
│  → Applies DNAT                            │
└────────────────────────────────────────────┘
    │
    ▼
FORWARD / LOCAL (normal routing)
```

The biggest difference from iptables is the **hash-table lookup (O(1))**. Lookup time stays constant whether there are 10,000 Services or 100,000.

### IPVS load balancing algorithms

Unlike the probability-based distribution in iptables, IPVS provides real load balancing algorithms.

| Algorithm | Abbreviation | How it works | Good fit |
|---------|------|----------|-----------|
| Round Robin | rr | Distributes in turn | Default, uniform requests |
| Least Connection | lc | Picks the server with the fewest active connections | Request processing times vary |
| Destination Hashing | dh | Hash of the destination IP | Cache servers |
| Source Hashing | sh | Hash of the source IP | Session affinity |
| Weighted Round Robin | wrr | Distributes in turn by weight | Servers differ in capacity |
| Shortest Expected Delay | sed | Picks the server with the lowest expected delay | Latency optimization |

```bash
# kube-proxy IPVS scheduler settings
--proxy-mode=ipvs
--ipvs-scheduler=rr  # default
```

With `lc` (Least Connection), more traffic goes to the Pods that currently have fewer active connections, which spreads the actual load evenly. The probability-based distribution in iptables cannot do this.

### Checking IPVS state

```bash
$ ipvsadm -Ln

IP Virtual Server version 1.2.1
Prot LocalAddress:Port Scheduler Flags
  -> RemoteAddress:Port           Forward Weight ActiveConn InActConn

TCP  10.96.0.100:80 rr
  -> 10.244.1.10:8080             Masq    1      3          12
  -> 10.244.2.20:8080             Masq    1      2          8
  -> 10.244.3.30:8080             Masq    1      4          15

TCP  10.96.0.200:443 rr
  -> 10.244.1.50:8443             Masq    1      1          5
  -> 10.244.3.60:8443             Masq    1      2          7
```

Unlike iptables, IPVS shows **the current number of active and inactive connections** directly, which makes troubleshooting much easier. I can see right away whether connections are piling up on one Pod, or whether connections remain after a Pod has been removed from the Endpoints.

### How IPVS and iptables work together

iptables does not disappear completely in IPVS mode.

```
What IPVS handles:
  - Service ClusterIP → Endpoint Pod IP DNAT (the core of load balancing)
  - Applying the load balancing algorithm
  - Connection tracking

What iptables still handles:
  - SNAT (masquerade): source IP translation when leaving the node
  - NodePort: part of the node port mapping
  - externalTrafficPolicy handling
  - Packet marking (preprocessing to hand packets to IPVS)
```

When kube-proxy runs in IPVS mode, `iptables -t nat -L` still shows rules, but the per-Service chains (KUBE-SVC-*, KUBE-SEP-*) are gone and IPVS does that job instead.

### The dummy interface and ClusterIP

One thing worth noting in IPVS mode is a dummy network interface named **kube-ipvs0**.

```bash
$ ip addr show kube-ipvs0
kube-ipvs0: <BROADCAST,NOARP> mtu 1500
    inet 10.96.0.1/32 scope global kube-ipvs0       # kubernetes Service
    inet 10.96.0.10/32 scope global kube-ipvs0      # kube-dns Service
    inet 10.96.0.100/32 scope global kube-ipvs0     # my-svc Service
    inet 10.96.0.200/32 scope global kube-ipvs0     # another-svc Service
```

IPVS can only intercept packets if the Virtual Server's VIP is bound to a local interface. kube-proxy binds the ClusterIP of every Service to this dummy interface so that IPVS can handle them. iptables mode does not need this interface, because Netfilter can match a ClusterIP without any interface binding.

## iptables vs IPVS: final comparison

| Item | iptables | IPVS |
|-----|---------|------|
| Service lookup | O(n) sequential chain scan | O(1) hash table |
| Load balancing | Probability-based (random) | rr, lc, wrr, sh, sed, and others |
| Rule updates | Full replacement (atomic replace) | Incremental updates (individual add/delete) |
| Session affinity | iptables recent module | Built into IPVS (persistent connection) |
| Connection state | Not available | Visible immediately with `ipvsadm -Ln` |
| 1,000 Services | Noticeable latency | Negligible impact |
| 10,000 Services | Severe performance degradation | Negligible impact |
| Kernel requirements | Built in by default | Requires the `ip_vs` kernel module |
| Debugging | `iptables -t nat -L` | `ipvsadm -Ln` |

IPVS mode is recommended for large clusters (several hundred Services or more). iptables is enough in smaller environments, but the easier debugging and the choice of load balancing algorithms in IPVS are still an advantage.

## BGP (Border Gateway Protocol): advertising Pod CIDRs to the physical network

### What is BGP?

BGP is **the routing protocol of the internet**. It tells the tens of thousands of ASes (Autonomous Systems) that make up the internet "which IP ranges live where".

In Kubernetes, Calico, MetalLB, and similar projects use BGP to **advertise Pod CIDRs or Service IPs to the physical network**. What I introduced in the [previous post](/kubernetes/kubernetes-packet-flow-multicluster) as the CNI's Native Routing approach is this BGP-based routing.

```
Internet level:
┌─────────────┐          ┌─────────────┐
│   AS 64500  │   BGP    │   AS 64501  │
│   (ISP A)   │◄────────►│   (ISP B)   │
│             │advertises│             │
│ "I have     │ 203.0.113│             │
│ 203.0.113   │ .0/24    │             │
│ .0/24"      │          │             │
└─────────────┘          └─────────────┘

Kubernetes level:
┌─────────────┐          ┌─────────────┐
│   Node 1    │   BGP    │  ToR Switch │
│   (Calico)  │◄────────►│  (network)  │
│             │advertises│             │
│ "I have the │ 10.244.1 │ adds it to  │
│ 10.244.1    │ .0/24    │ its routing │
│ .0/24 Pods" │          │ table       │
└─────────────┘          └─────────────┘
```

The principle is the same. Just as an ISP advertises its own IP ranges over BGP on the internet, a Kubernetes node advertises its own Pod CIDR over BGP.

### Key BGP terms

| Term | Meaning | Kubernetes context |
|-----|------|----------------|
| **AS (Autonomous System)** | A single administrative domain | A cluster or a DC |
| **AS Number (ASN)** | Unique number of an AS (16-bit or 32-bit) | Set in the Calico configuration |
| **Prefix** | The IP range being advertised | Pod CIDR (10.244.1.0/24) |
| **Peer** | The other end of a BGP session | ToR switch, other nodes |
| **iBGP** | BGP inside the same AS | Between nodes (full-mesh) |
| **eBGP** | BGP between different ASes | Cluster ↔ DC network |
| **BIRD** | BGP routing daemon | The BGP implementation Calico uses |

### How Calico BGP mode works

Calico runs the **BIRD** BGP daemon on every node.

```
┌────────────────────────────────────────────────────────────┐
│  Kubernetes Cluster (AS 64512)                             │
│                                                            │
│  ┌─────────────┐    iBGP      ┌─────────────┐              │
│  │   Node 1    │◄────────────►│   Node 2    │              │
│  │             │              │             │              │
│  │ Pod CIDR:   │              │ Pod CIDR:   │              │
│  │ 10.244.1/24 │              │ 10.244.2/24 │              │
│  │             │              │             │              │
│  │ BIRD daemon │              │ BIRD daemon │              │
│  │(BGP speaker)│              │(BGP speaker)│              │
│  └──────┬──────┘              └──────┬──────┘              │
│         │ eBGP                       │ eBGP                │
└─────────┼────────────────────────────┼─────────────────────┘
          │                            │
          ▼                            ▼
┌──────────────────────────────────────────────────────────┐
│  ToR Switch (Top of Rack) / DC Router (AS 64500)         │
│                                                          │
│  Routes received over BGP:                               │
│  10.244.1.0/24 → next-hop: Node 1 (192.168.1.10)         │
│  10.244.2.0/24 → next-hop: Node 2 (192.168.1.11)         │
│                                                          │
│  → Propagated across the entire DC network               │
│  → Pods directly reachable from other racks and clusters │
└──────────────────────────────────────────────────────────┘
```

When BIRD advertises the node's Pod CIDR over BGP, the ToR switch adds it to its routing table. After that, a packet sent to that Pod CIDR from another node or from outside reaches the right node through standard IP routing. No encapsulation such as VXLAN is needed, so there is no overhead.

### iBGP full-mesh and Route Reflector

There are two ways to run iBGP between nodes.

**Full-mesh (default)**: every node opens a BGP session directly with every other node.

```
       Node 1
      / | \
     /  |  \
Node 2  |  Node 4
     \  |  /
      \ | /
       Node 3

N nodes → sessions: N×(N-1)/2
100 nodes → 4,950 sessions → more management overhead
```

**Route Reflector**: on large clusters, a few nodes are designated as Route Reflectors to cut the number of sessions.

```
         ┌─────────────────┐
         │ Route Reflector │
         │ (Node 1)        │
         └───┬───┬───┬─────┘
             │   │   │
       ┌─────┘   │   └─────┐
       ▼         ▼         ▼
    Node 2    Node 3    Node 4
    Node 5    Node 6    ...

Each node has a session only with the RR → sessions: N
The RR reflects route information to all of its clients
```

```yaml
# Calico BGPConfiguration
apiVersion: crd.projectcalico.org/v1
kind: BGPConfiguration
metadata:
  name: default
spec:
  asNumber: 64512
  nodeToNodeMeshEnabled: false  # disable full-mesh (when using an RR)
```

```yaml
# Designate the node that acts as the Route Reflector
apiVersion: crd.projectcalico.org/v1
kind: BGPPeer
metadata:
  name: route-reflector
spec:
  peerIP: 192.168.1.10          # RR node IP
  asNumber: 64512
  nodeSelector: "!route-reflector"  # peer from every node that is not an RR
```

### BGP peering configuration: connecting to the ToR switch

To connect to the network outside the cluster, set up eBGP peering with the ToR switch.

```yaml
# BGP peering with the ToR switch
apiVersion: crd.projectcalico.org/v1
kind: BGPPeer
metadata:
  name: tor-switch
spec:
  peerIP: 192.168.1.1           # ToR switch IP
  asNumber: 64500               # AS number of the switch
  nodeSelector: all()           # peer from every node
```

With this configuration, BIRD on each node opens a BGP session with the ToR switch (192.168.1.1) and advertises its own Pod CIDR. The ToR switch propagates this information into the DC routing infrastructure, so Pods can be reached directly from anywhere in the DC.

### MetalLB BGP mode

BGP is also used on-premises to advertise the External IP of a LoadBalancer-type Service. MetalLB is the best-known example.

```
┌──────────────────────────────────────┐
│  Kubernetes Cluster                  │
│                                      │
│  Service (type: LoadBalancer)        │
│  External IP: 10.10.10.100           │
│                                      │
│  MetalLB Speaker (BGP mode)          │
│  → Advertises 10.10.10.100/32 via BGP│
└──────────────┬───────────────────────┘
               │ BGP
               ▼
┌──────────────────────────────────────┐
│  Network router                      │
│                                      │
│  Routing table:                      │
│  10.10.10.100/32 → Node X (next-hop) │
│                                      │
│  External traffic to 10.10.10.100    │
│  is routed to Node X                 │
└──────────────────────────────────────┘
```

In the cloud, the provider provisions a LoadBalancer automatically, but on-premises there is no such infrastructure. MetalLB uses BGP to advertise the Service's External IP to the network router, which makes LoadBalancer-type Services usable on-premises as well.

```yaml
# MetalLB BGP configuration
apiVersion: metallb.io/v1beta2
kind: BGPPeer
metadata:
  name: router
  namespace: metallb-system
spec:
  myASN: 64512
  peerASN: 64500
  peerAddress: 192.168.1.1

---
apiVersion: metallb.io/v1beta1
kind: IPAddressPool
metadata:
  name: external-pool
  namespace: metallb-system
spec:
  addresses:
  - 10.10.10.0/24               # External IP pool to allocate from

---
apiVersion: metallb.io/v1beta1
kind: BGPAdvertisement
metadata:
  name: external
  namespace: metallb-system
spec:
  ipAddressPools:
  - external-pool
```

## Summary

The table below sums up the core technologies behind Service load balancing and Pod network routing in Kubernetes.

| Technology | Role | Core mechanism | Suitable environment |
|-----|------|------------|-----------|
| iptables | Service → Pod DNAT | Netfilter chains + probabilistic distribution | Small clusters |
| IPVS | Service → Pod DNAT | Hash table + LB algorithms | Large clusters |
| Calico BGP | Advertises Pod CIDR routes | Propagates routes to the physical network over BGP | On-premises, high performance |
| MetalLB BGP | Advertises External IP routes | Propagates LB IPs to the network over BGP | On-premises LB |

To place these technologies in the packet flow from the previous post: when a request to a Service arrives, **kube-proxy (iptables/IPVS) decides the Pod IP through DNAT**, and if that Pod is on another node, the packet follows **the routing table set up by the CNI (Calico BGP)** to the right node. The two work together, each at its own layer, to complete the Kubernetes network abstraction that "a request to a Service name reaches any Pod on any node".
