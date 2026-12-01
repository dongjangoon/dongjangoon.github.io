---
layout: single
title: "Designing a Multi-Cluster Ingress Architecture for Kubernetes"
date: 2025-09-10 00:30:00 +0000
last_modified_at: 2025-09-14
categories: kubernetes
tags: [kubernetes, ingress, multi-cluster, istio, nginx, cert-manager, tls]
excerpt: "How to design a multi-cluster Ingress architecture for large services and manage traffic with high availability using Istio and cert-manager, based on hands-on experience."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

# Designing a Multi-Cluster Ingress Architecture for Kubernetes

A large service eventually **outgrows a single cluster**. Geographic distribution, failure isolation, and traffic distribution have made multi-cluster environments a requirement. In this post I cover how to design an efficient Ingress architecture for a multi-cluster environment and how to implement it in practice with Istio and cert-manager.

<!--more-->

## Understanding the core components

### Ingress Controller
The **entry point that routes** HTTP/HTTPS traffic from outside the cluster to the services inside it. It provides load balancing, SSL termination, path-based routing, and similar features.

### Istio Service Mesh
An **infrastructure layer** that manages communication between microservices. In a multi-cluster environment it provides service discovery, mTLS, and traffic management in one place.

### cert-manager
A tool that **issues and renews TLS certificates automatically** in Kubernetes. It works with CAs such as Let's Encrypt to manage the certificate lifecycle.

## Multi-cluster Ingress design patterns

### 1. Anti-pattern: NodePort + external LB (avoid)

```
External LB → NodePort → kube-proxy → Service → Pod
     ↑         ↑           ↑
   SPOF    extra hop  node failure point
```

**Problems**
- The one external LB is a single point of failure (SPOF)
- An extra network hop through kube-proxy
- Every node can become a point of failure

### 2. Recommended: domain-based multi-LB setup

```
Internet
    ↓
┌─────────────────────────────────────────────┐
│               DNS Layer                     │
│  ┌─────────────┐    ┌─────────────┐        │
│  │ portal.com  │    │ api.com     │        │
│  └─────────────┘    └─────────────┘        │
└─────────────────────────────────────────────┘
    ↓                        ↓
┌─────────────────┐    ┌─────────────────┐
│  Gateway        │    │  API             │
│  Cluster        │    │  Cluster         │
│                 │    │                  │
│ ┌─────────────┐ │    │ ┌─────────────┐  │
│ │   Portal    │ │    │ │   API       │  │
│ │   Services  │ │    │ │   Services  │  │
│ └─────────────┘ │    │ └─────────────┘  │
└─────────────────┘    └─────────────────┘
```

**Advantages**
- Failure isolation per domain
- An independent LB per cluster
- Services can be told apart by URI path

## Istio multi-cluster setup

### Primary-Remote architecture

```
Cluster 1 (Primary HA)        Cluster 2 (Remote)
┌─────────────────────────────┐   ┌─────────────────┐
│  ┌─────────┐  ┌─────────┐   │   │                 │
│  │istiod-1 │  │istiod-2 │───┼───┼─► Envoy Proxies │
│  └─────────┘  └─────────┘   │   │                 │
│  │istiod-3 │                │   │                 │
│  └─────────┘                │   │                 │
│         Envoy Proxies       │   │                 │
└─────────────────────────────┘   └─────────────────┘
```

### Installing Istio on the primary cluster (HA setup)

```bash
# Install HA istiod (3 replicas)
istioctl install \
  --set values.pilot.env.ISTIOD_ENABLE_WORKLOAD_ENTRY_AUTOREGISTRATION=true \
  --set values.pilot.replicaCount=3 \
  --set values.global.meshID=mesh1

# Use anti-affinity to place each replica on a different node
kubectl patch deployment istiod -n istio-system -p '{
  "spec": {
    "template": {
      "spec": {
        "affinity": {
          "podAntiAffinity": {
            "requiredDuringSchedulingIgnoredDuringExecution": [
              {
                "labelSelector": {
                  "matchLabels": {
                    "app": "istiod"
                  }
                },
                "topologyKey": "kubernetes.io/hostname"
              }
            ]
          }
        }
      }
    }
  }
}'
```

### Network and Gateway configuration

**A cross-network Gateway for mTLS between clusters, and exposing istiod externally**

```yaml
# Network configuration for the primary cluster
apiVersion: networking.istio.io/v1alpha3
kind: Gateway
metadata:
  name: cross-network-gateway
  namespace: istio-system
spec:
  selector:
    istio: eastwestgateway
  servers:
  - port:
      number: 15443
      name: tls
      protocol: TLS
    tls:
      mode: ISTIO_MUTUAL
    hosts:
    - "*.local"
---
# Expose istiod to the remote cluster
apiVersion: networking.istio.io/v1alpha3
kind: Gateway
metadata:
  name: istiod-gateway
  namespace: istio-system
spec:
  selector:
    istio: ingressgateway
  servers:
  - port:
      number: 15012
      name: grpc-istiod
      protocol: GRPC
    hosts:
    - "*"
---
apiVersion: networking.istio.io/v1alpha3
kind: VirtualService
metadata:
  name: istiod-virtualservice
  namespace: istio-system
spec:
  hosts:
  - "*"
  gateways:
  - istiod-gateway
  http:
  - match:
    - port: 15012
    route:
    - destination:
        host: istiod
        port:
          number: 15012
```

### Configuring the remote cluster

```bash
# Extract the primary cluster's CA certificate and copy it over
kubectl get configmap istio-ca-root-cert -n istio-system -o yaml > ca-root-cert.yaml
kubectl apply -f ca-root-cert.yaml --context=cluster2

# Look up the primary cluster's istiod address
DISCOVERY_ADDRESS=$(kubectl get svc istio-ingressgateway -n istio-system \
  -o jsonpath='{.status.loadBalancer.ingress[0].ip}')

# Install Istio on the remote cluster
istioctl install --context=cluster2 \
  --set values.istiodRemote.enabled=true \
  --set values.pilot.env.EXTERNAL_ISTIOD=true \
  --set values.global.meshID=mesh1 \
  --set values.global.network=network2 \
  --set values.global.remotePilotAddress=${DISCOVERY_ADDRESS} \
  --set values.gateways.istio-ingressgateway.enabled=false

# Secret that lets the primary cluster access the remote cluster
kubectl create secret generic cluster2-secret \
  --from-file=cluster2=/path/to/cluster2/kubeconfig \
  -n istio-system
kubectl label secret cluster2-secret istio/cluster=cluster2 -n istio-system

# Network label for the remote cluster
kubectl label namespace istio-system topology.istio.io/network=network2 --context=cluster2
```

### So istiod does not run in the remote cluster?

Correct. In the Primary-Remote architecture, the remote cluster has no istiod of its own and is managed by the istiod in the primary cluster. This leaves fewer things to manage, centralizes certificate management, and makes it easier to keep service discovery in sync. The remote cluster runs only the Envoy proxies (the data plane).

### PDB for high availability

**A PDB that keeps at least 2 of the 3 istiod replicas running at all times**

```yaml
apiVersion: policy/v1
kind: PodDisruptionBudget
metadata:
  name: istiod-pdb
  namespace: istio-system
spec:
  minAvailable: 2                # keep at least 2 of 3
  selector:
    matchLabels:
      app: istiod
```

## TLS certificate management strategy

### Multi-cluster cert-manager checklist

- [ ] cert-manager is installed in every cluster
- [ ] The DNS provider Secret exists in every cluster  
- [ ] The ClusterIssuer is Ready in every cluster
- [ ] The Certificate was issued successfully (Ready=True)
- [ ] The Secret was created and contains certificate data
- [ ] The Ingress references the correct Secret
- [ ] DNS records point to each cluster's LoadBalancer
- [ ] The site is reachable over HTTPS and the certificate is valid

### Wildcard certificates with the DNS-01 challenge

The HTTP-01 challenge gets complicated in a multi-cluster environment, so I recommend DNS-01.

```yaml
# Let's Encrypt ClusterIssuer that uses the Route53 DNS-01 challenge
apiVersion: cert-manager.io/v1
kind: ClusterIssuer
metadata:
  name: letsencrypt-wildcard
spec:
  acme:
    server: https://acme-v02.api.letsencrypt.org/directory
    email: admin@example.com
    privateKeySecretRef:
      name: letsencrypt-wildcard
    solvers:
    - dns01:
        route53:                # when using AWS Route53
          region: us-east-1
          accessKeyID: AKIA...
          secretAccessKeySecretRef:
            name: route53-secret
            key: secret-access-key
```

### Wildcard certificate usage patterns

**Pattern 1: managing it with a Certificate resource**

***.example.com wildcard certificate, created once and shared by multiple Ingresses**

```yaml
# Create the certificate
apiVersion: cert-manager.io/v1
kind: Certificate
metadata:
  name: wildcard-cert
  namespace: shared-certs
spec:
  secretName: wildcard-tls
  issuerRef:
    name: letsencrypt-wildcard
    kind: ClusterIssuer
  dnsNames:
  - "*.example.com"
  - "example.com"
---
# Share it across multiple Ingresses
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: api-ingress
  namespace: api
spec:
  tls:
  - hosts:
    - api.example.com
    - admin.example.com
    secretName: wildcard-tls    # reference the shared certificate
  rules:
  - host: api.example.com
    http:
      paths:
      - path: /v1
        pathType: Prefix
        backend:
          service:
            name: api-v1-service
            port:
              number: 80
```

**Pattern 2: automatic creation through an Ingress annotation**

**Automatic certificate creation with the cert-manager.io/cluster-issuer annotation**

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: auto-cert-ingress
  annotations:
    cert-manager.io/cluster-issuer: "letsencrypt-wildcard"  # automatic certificate creation
spec:
  tls:
  - hosts:
    - myapp.example.com
    secretName: myapp-tls       # created automatically by cert-manager
  rules:
  - host: myapp.example.com
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: myapp-service
            port:
              number: 80
```

### Which is better, the cert-manager annotation approach or the Certificate resource approach?

Both have trade-offs. The annotation approach is simple, but it makes it hard to share a certificate across multiple Ingresses and gives limited control over the certificate lifecycle. The Certificate resource approach lets you manage certificates centrally, share them across namespaces, and express complex configurations. For large environments I recommend the Certificate resource approach.

## Hardening Ingress security

### NGINX Ingress Controller security settings

**An Ingress hardened across the board with HTTPS redirect, rate limiting, WAF, and more**

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: secure-ingress
  annotations:
    # Force HTTPS redirect
    nginx.ingress.kubernetes.io/ssl-redirect: "true"
    
    # HSTS header
    nginx.ingress.kubernetes.io/server-snippet: |
      add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    
    # Rate Limiting
    nginx.ingress.kubernetes.io/rate-limit: "100"            # 100 requests per minute
    nginx.ingress.kubernetes.io/rate-limit-window: "1m"
    nginx.ingress.kubernetes.io/rate-limit-rps: "10"         # 10 requests per second
    nginx.ingress.kubernetes.io/rate-limit-connections: "20" # 20 concurrent connections
    
    # Different limits per path
    nginx.ingress.kubernetes.io/server-snippet: |
      location /api/ {
        limit_req zone=api burst=50 nodelay;
      }
      location /upload/ {
        limit_req zone=upload burst=5 nodelay;
      }
    
    # IP whitelist
    nginx.ingress.kubernetes.io/whitelist-source-range: "10.0.0.0/8,172.16.0.0/12"
    
    # Enable WAF (ModSecurity)
    nginx.ingress.kubernetes.io/enable-modsecurity: "true"
    nginx.ingress.kubernetes.io/modsecurity-snippet: |
      SecRuleEngine On
      SecRule ARGS "@detectSQLi" "id:1001,phase:2,block"
      SecRule ARGS "@detectXSS" "id:1002,phase:2,block"
spec:
  tls:
  - hosts:
    - secure.example.com
    secretName: secure-tls
  rules:
  - host: secure.example.com
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: secure-service
            port:
              number: 80
```

## Traffic routing strategy

### Host-based routing (recommended)

**A multi-host Ingress that separates the admin, user, and API services by subdomain**

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: multi-service-ingress
spec:
  tls:
  - hosts:
    - admin.example.com
    - user.example.com
    - api.example.com
    secretName: wildcard-example-tls
  rules:
  # Admin service
  - host: admin.example.com
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: admin-service
            port:
              number: 80
  # User service  
  - host: user.example.com
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: user-service
            port:
              number: 80
  # API service (split further by path)
  - host: api.example.com
    http:
      paths:
      - path: /v1
        pathType: Prefix
        backend:
          service:
            name: api-v1-service
            port:
              number: 80
      - path: /v2
        pathType: Prefix
        backend:
          service:
            name: api-v2-service
            port:
              number: 80
```

## Monitoring and management

### Istio monitoring

```yaml
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: istiod-monitor
  namespace: istio-system
spec:
  selector:
    matchLabels:
      app: istiod
  endpoints:
  - port: http-monitoring
    interval: 15s
    path: /stats/prometheus
```

### Operational commands

```bash
# Check Istio connection status
istioctl proxy-status

# Check the remote cluster connection
kubectl get endpoints -n istio-system

# Check certificate status
kubectl get certificates -A
kubectl describe certificate wildcard-cert

# Check Ingress status
kubectl get ingress -A
kubectl describe ingress secure-ingress
```

### Troubleshooting guide

**Problem 1: the remote cluster fails to connect to istiod**
```bash
# Check the istiod service in the primary cluster
kubectl get svc -n istio-system | grep istiod

# Check the remote cluster logs
kubectl logs -l app=istio-proxy -n istio-system --context=cluster2

# Test network connectivity
kubectl exec -it <pod-name> -n istio-system -- curl -v istiod.istio-system:15010/ready
```

**Problem 2: certificate issuance fails**
```bash
# Check the Certificate resource status
kubectl describe certificate <cert-name>

# Check the cert-manager logs
kubectl logs -n cert-manager deployment/cert-manager

# Check the DNS challenge
kubectl get challenges
kubectl describe challenge <challenge-name>
```

**Problem 3: Ingress traffic routing issues**
```bash
# Check the Ingress Controller logs
kubectl logs -n ingress-nginx deployment/nginx-ingress-controller

# Check the backend service status
kubectl get endpoints <service-name>

# Check the DNS records
nslookup <hostname>
```

## Cost and performance optimization

### Resource efficiency

```yaml
# Ingress Controller resource optimization
resources:
  requests:
    cpu: "500m"
    memory: "512Mi"
  limits:
    cpu: "1000m" 
    memory: "1Gi"

# HPA configuration
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: nginx-ingress-hpa
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: nginx-ingress-controller
  minReplicas: 3
  maxReplicas: 10
  metrics:
  - type: Resource
    resource:
      name: cpu
      target:
        type: Utilization
        averageUtilization: 70
```

### Caching strategy

```yaml
annotations:
  # Cache static resources
  nginx.ingress.kubernetes.io/server-snippet: |
    location ~* \.(jpg|jpeg|png|gif|ico|css|js)$ {
      expires 1y;
      add_header Cache-Control "public, immutable";
    }
    
    # Cache API responses
    location /api/v1/static/ {
      expires 1h;
      add_header Cache-Control "public";
    }
```

### Won't a rate limit that is set too low block legitimate users as well?

It will. Rate limiting values should come from an analysis of real traffic patterns. The "100 requests per minute, 10 requests per second" in the example above is a general guideline, and it is better to set different values per API endpoint. For example, image uploads can get a stricter limit and static resources a more lenient one. The burst parameter also lets you allow temporary traffic spikes.

In the next post I will cover **"Kubernetes Security Hardening: RBAC, Security Context, and Network Policy"**.