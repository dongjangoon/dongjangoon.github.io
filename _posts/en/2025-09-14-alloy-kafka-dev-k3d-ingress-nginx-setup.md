---
layout: single
title: "Contributing to Open Source with Claude Code (2): Building a Local Development Environment with a k3d Cluster and Ingress-Nginx"
date: 2025-09-14 13:45:00 +0900
categories: monitoring
tags: [k3d, ingress-nginx, kubernetes, claude-code, agent-os, alloy-kafka]
excerpt: "A detailed walkthrough of building a local Kubernetes development environment on WSL2 by creating a k3d cluster and installing ingress-nginx."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

In [part 1]({% post_url 2025-09-13-agent-os-claude-code-opensource-contribution-1 %}), I started building an Alloy-Kafka development environment with Agent-OS. This post covers how I turned it into a complete local development environment that can be reached from outside the cluster.

### Environment
- **OS**: Windows 11 + WSL2
- **WSL Distribution**: AlmaLinux 9
- **Container Runtime**: Docker
- **Kubernetes**: k3d (based on k3s)

## Checking the current state of the k3d cluster

I first checked the state of the cluster I had already created.

```bash
# Check the current cluster context
kubectl config current-context
# k3d-alloy-kafka-dev

# Cluster node status
kubectl get nodes
# NAME                           STATUS   ROLES                  AGE   VERSION
# k3d-alloy-kafka-dev-server-0   Ready    control-plane,master   17h   v1.31.5+k3s1

# Check the status of all Pods
kubectl get pods --all-namespaces
```

The existing cluster already had the following components deployed.

- **Kafka**: a single-node cluster in the `kafka` namespace
- **Alloy**: the log collector in the `default` namespace
- **Monitoring Stack**: Prometheus, Grafana, and Loki in the `monitoring` namespace

However, the dashboards could not be reached from outside.

## Analyzing the problem: the limits of external access

A k3d cluster runs inside Docker containers by default, so its services are hard to reach directly from outside. On WSL in particular, a request has to pass through the following network layers.

```
Windows browser → WSL2 → Docker → k3d cluster → Kubernetes service
```

k3d provides a Traefik load balancer on port 8080 by default, but I decided to install ingress-nginx as well for more flexible routing.

## Installing the Ingress-Nginx Controller

### Setting up the Helm repository

```bash
# Add the ingress-nginx Helm repository
helm repo add ingress-nginx https://kubernetes.github.io/ingress-nginx

# Update the repositories
helm repo update
```

### Installing with NodePort

To allow external access on WSL, I installed ingress-nginx with the NodePort service type.

```bash
helm install ingress-nginx ingress-nginx/ingress-nginx \
  --namespace ingress-nginx \
  --create-namespace \
  --set controller.service.type=NodePort \
  --set controller.service.nodePorts.http=30080 \
  --set controller.service.nodePorts.https=30443
```

### Verifying the installation

```bash
# Check Pod status
kubectl get pods -n ingress-nginx

# Wait until ready
kubectl wait --for=condition=ready pod \
  -l app.kubernetes.io/name=ingress-nginx \
  -n ingress-nginx --timeout=300s
```

## Creating an Ingress resource for each service

### Identifying the services

I first checked which services were currently deployed.

```bash
# Services in the monitoring namespace
kubectl get svc -n monitoring

# The alloy service in the default namespace  
kubectl get svc -n default | grep alloy
```

The main services were as follows.
- **Grafana**: `prometheus-grafana` (port 80)
- **Prometheus**: `prometheus-kube-prometheus-prometheus` (port 9090) 
- **Alloy**: `alloy` (port 12345)

### Creating the Grafana Ingress

```yaml
# grafana-ingress.yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: grafana-ingress
  namespace: monitoring
  annotations:
    nginx.ingress.kubernetes.io/rewrite-target: /
spec:
  ingressClassName: nginx
  rules:
  - host: grafana.local
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: prometheus-grafana
            port:
              number: 80
```

### Creating the Prometheus Ingress

```yaml
# prometheus-ingress.yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: prometheus-ingress
  namespace: monitoring
  annotations:
    nginx.ingress.kubernetes.io/rewrite-target: /
spec:
  ingressClassName: nginx
  rules:
  - host: prometheus.local
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: prometheus-kube-prometheus-prometheus
            port:
              number: 9090
```

### Creating the Alloy Ingress

```yaml
# alloy-ingress.yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: alloy-ingress
  namespace: default
  annotations:
    nginx.ingress.kubernetes.io/rewrite-target: /
spec:
  ingressClassName: nginx
  rules:
  - host: alloy.local
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: alloy
            port:
              number: 12345
```

### Applying and verifying the Ingresses

```bash
# Apply all ingress resources
kubectl apply -f grafana-ingress.yaml
kubectl apply -f prometheus-ingress.yaml  
kubectl apply -f alloy-ingress.yaml

# Check status
kubectl get ingress --all-namespaces
```

```
NAMESPACE    NAME                 CLASS   HOSTS              ADDRESS         PORTS   AGE
default      alloy-ingress        nginx   alloy.local        10.43.164.167   80      5s
monitoring   grafana-ingress      nginx   grafana.local      10.43.164.167   80      37s
monitoring   prometheus-ingress   nginx   prometheus.local   10.43.164.167   80      20s
```

## Setting up access from a Windows browser to WSL

### Understanding the network layout

WSL2 uses its own network interface, so reaching it from Windows requires knowing the WSL IP address.

```bash
# Check the WSL IP address
hostname -I
# 192.168.164.143 172.17.0.1 172.18.0.1

# Check the WSL gateway
ip route show | grep default
# default via 192.168.160.1 dev eth0 proto kernel
```

### NodePort port forwarding

The k3d cluster does not expose NodePort 30080 directly, so port forwarding is needed.

```bash
# ingress-nginx port forwarding (background)
kubectl port-forward -n ingress-nginx \
  svc/ingress-nginx-controller 30080:80 --address 0.0.0.0 &
```

This command does the following.
- `--address 0.0.0.0`: accepts connections on all interfaces
- `30080:80`: forwards local port 30080 to port 80 of ingress-nginx
- `&`: runs in the background

### Configuring the Windows hosts file

To reach the services by domain name from Windows, I edited the hosts file.

**File location**: `C:\Windows\System32\drivers\etc\hosts`

**Open Notepad as administrator and add the following lines.**
```
192.168.164.143 grafana.local
192.168.164.143 prometheus.local
192.168.164.143 alloy.local
```

### Verifying access

The services are now reachable from a Windows browser at the following URLs.

- **Grafana**: http://grafana.local:30080
- **Prometheus**: http://prometheus.local:30080
- **Alloy**: http://alloy.local:30080

## Managing the port forward

### Checking background processes

```bash
# Check background jobs
jobs

# Bring the port forwarding process to the foreground
fg

# Stop it (while in the foreground)
# Ctrl + C
```

### Checking port usage

```bash
# Check which process is using port 30080
netstat -tlnp | grep 30080

# Get detailed information with sudo
sudo netstat -tlnp | grep 30080
```

## A better solution: recreating the k3d cluster

The current port forwarding approach is a temporary workaround. For a permanent fix, it is better to recreate the k3d cluster with port mappings.

```bash
# Delete the current cluster (warning: all data is lost)
k3d cluster delete alloy-kafka-dev

# Recreate the cluster with port mappings
k3d cluster create alloy-kafka-dev \
  --port "30080:30080@server:0" \
  --port "30443:30443@server:0" \
  --port "8080:80@loadbalancer"
```

With this in place, NodePort services can be reached directly without port forwarding.

## Troubleshooting tips

### Checking the Windows firewall

Check the firewall rules from Windows PowerShell.
```powershell
Get-NetFirewallRule -DisplayName "*30080*"
```

### Checking the WSL firewall

```bash
# Check UFW status
sudo ufw status

# Allow the port if needed
sudo ufw allow 30080
```

### Checking the Docker port mappings

```bash
# Check the port mappings of the k3d containers
docker ps | grep k3d
```

## Closing thoughts

In this post, I installed ingress-nginx on a k3d cluster and set up an environment on WSL that can be reached from a Windows browser. 

**Key points**
- Installing ingress-nginx with the NodePort type
- Creating an Ingress resource for each service
- Setting up port forwarding based on the WSL IP
- Editing the Windows hosts file

**In the next part**
- Accessing the actual Prometheus and Grafana dashboards
- Checking log data in Loki
- Setting up monitoring for the Alloy-Kafka integration

All configuration files and commands are available in the [GitHub repository](https://github.com/dongjangoon/alloy-kafka-dev).

---

*This series is a real-time record of an actual open source contribution made with Claude Code and Agent-OS. Every step is carried out in collaboration with AI.*
