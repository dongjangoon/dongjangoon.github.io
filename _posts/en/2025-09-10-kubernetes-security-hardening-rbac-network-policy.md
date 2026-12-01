---
layout: single
title: "Kubernetes Security Hardening: RBAC, Security Context, and Network Policy"
date: 2025-09-10 01:00:00 +0000
last_modified_at: 2025-09-14
categories: kubernetes
tags: [kubernetes, rbac, security, network-policy, pod-security, zero-trust]
excerpt: "A detailed look at configuring Kubernetes RBAC, Security Context, and Network Policy for a Zero Trust architecture, along with hardening strategies proven in production."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

# Kubernetes Security Hardening: RBAC, Security Context, and Network Policy

A Kubernetes cluster starts out with **"everything allowed"**. In production you have to harden it so that, following the **Zero Trust principle**, only what is explicitly allowed can run. In this post I cover a security hardening strategy that combines RBAC, Security Context, and Network Policy, based on hands-on experience.

<!--more-->

## Understanding the core security components

### RBAC (Role-Based Access Control)
The permission system that controls **"who can do what"**. It consists of ServiceAccount, Role/ClusterRole, and RoleBinding/ClusterRoleBinding, and it is how you implement the principle of least privilege.

### Security Context
Controls **"which security settings a Pod and its containers run with"**. It gives fine-grained control over user privileges, file system access, Linux Capabilities, and more.

### Network Policy
Defines **"how network traffic between Pods is restricted"**. Kubernetes allows all traffic by default, and Network Policy is how you implement microsegmentation at the network level.

### Pod Security Standards
**Standardized profiles for Pod security policy**, introduced in Kubernetes 1.23+. They define the security level in three tiers, Privileged, Baseline, and Restricted.

## Kubernetes security architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    Cluster Level                           │
│  ┌─────────────────┐    ┌─────────────────┐                │
│  │ RBAC            │    │ Pod Security    │                │
│  │ Authorization   │    │ Standards       │                │
│  └─────────────────┘    └─────────────────┘                │
└─────────────────────────────────────────────────────────────┘
           │                            │
           ▼                            ▼
┌─────────────────────────────────────────────────────────────┐
│                    Namespace Level                         │
│  ┌─────────────────┐    ┌─────────────────┐                │
│  │ Network Policy  │    │ Resource Quotas │                │
│  │ Micro-segment   │    │ Limits          │                │
│  └─────────────────┘    └─────────────────┘                │
└─────────────────────────────────────────────────────────────┘
           │                            │
           ▼                            ▼
┌─────────────────────────────────────────────────────────────┐
│                    Pod Level                               │
│  ┌─────────────────┐    ┌─────────────────┐                │
│  │ Security        │    │ Secret          │                │
│  │ Context         │    │ Management      │                │
│  └─────────────────┘    └─────────────────┘                │
└─────────────────────────────────────────────────────────────┘
```

## 1. RBAC configuration and the principle of least privilege

### ServiceAccount-based permission management

**A dedicated ServiceAccount per application with an explicit token mounting setting**

```yaml
apiVersion: v1
kind: ServiceAccount
metadata:
  name: app-service-account
  namespace: production
automountServiceAccountToken: true    # explicit setting (security consideration)
```

### Design principles for ClusterRole vs Role

**A ClusterRole with read-only access to Pod and node information across the whole cluster**

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata:
  name: pod-reader
rules:
- apiGroups: [""]
  resources: ["pods", "pods/log"]
  verbs: ["get", "list", "watch"]       # read-only permissions
- apiGroups: [""]
  resources: ["nodes"]
  verbs: ["get", "list"]
- apiGroups: ["apps"]
  resources: ["deployments", "replicasets"]
  verbs: ["get", "list", "watch"]
```

**A Role with permission to manage secrets and configuration within a specific namespace**

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  namespace: production
  name: secret-configmap-manager
rules:
- apiGroups: [""]
  resources: ["secrets"]
  verbs: ["get", "list", "create", "update", "patch", "delete"]
- apiGroups: [""]
  resources: ["configmaps"]
  verbs: ["get", "list", "create", "update", "patch"]
- apiGroups: [""]
  resources: ["pods"]
  verbs: ["get", "list", "watch", "create", "delete"]
- apiGroups: ["apps"]
  resources: ["deployments"]
  verbs: ["get", "list", "watch", "create", "update", "patch", "delete"]
  resourceNames: ["my-deployment"]      # restrict to specific resources only
```

### Permission binding strategy

**A ClusterRoleBinding that covers a ServiceAccount, a user, and a group**

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRoleBinding
metadata:
  name: pod-reader-binding
subjects:
- kind: ServiceAccount
  name: app-service-account
  namespace: production
- kind: User
  name: jane@example.com              # OIDC user
  apiGroup: rbac.authorization.k8s.io
- kind: Group
  name: developers                    # OIDC group
  apiGroup: rbac.authorization.k8s.io
roleRef:
  kind: ClusterRole
  name: pod-reader
  apiGroup: rbac.authorization.k8s.io
```

**Granting namespace-scoped permissions to a specific user and ServiceAccount**

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: secret-manager-binding
  namespace: production
subjects:
- kind: ServiceAccount
  name: app-service-account
  namespace: production
- kind: User
  name: admin@example.com
  apiGroup: rbac.authorization.k8s.io
roleRef:
  kind: Role
  name: secret-configmap-manager
  apiGroup: rbac.authorization.k8s.io
```

### Does a ClusterRole have to be bound only with a ClusterRoleBinding?

The matching names might suggest so, but no. In fact, a ClusterRole is often bound with a RoleBinding so that it can be reused within a specific namespace. 

## 2. Container security with Security Context

### A production Deployment with full security settings applied

**Hardened security settings: non-root execution, a read-only file system, and all Capabilities dropped**

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: secure-webapp
  namespace: production
spec:
  replicas: 3
  selector:
    matchLabels:
      app: secure-webapp
  template:
    metadata:
      labels:
        app: secure-webapp
    spec:
      serviceAccountName: app-service-account
      
      # Pod Security Context - security settings for the whole Pod
      securityContext:
        runAsNonRoot: true                # force a non-root user
        runAsUser: 1000                   # set a specific user ID
        runAsGroup: 1000                  # set a specific group ID
        fsGroup: 2000                     # group that owns the file system
        seccompProfile:
          type: RuntimeDefault            # apply the seccomp profile
          
      containers:
      - name: webapp
        image: registry.example.com/webapp:v1.2.3
        
        # Container Security Context - per-container security settings
        securityContext:
          readOnlyRootFilesystem: true            # read-only root file system
          allowPrivilegeEscalation: false         # prevent privilege escalation
          privileged: false                       # forbid privileged containers
          capabilities: 
            drop: 
            - ALL                                 # drop all Linux Capabilities
          runAsUser: 1001                        # per-container user (overrides the Pod setting)
          runAsGroup: 1001
          
        # Load environment variables safely from a Secret
        envFrom:
        - secretRef:
            name: app-secrets
            
        # Mounts required for a read-only file system
        volumeMounts:
        - name: tmp-volume 
          mountPath: /tmp                         # writable area for temporary files
        - name: app-data
          mountPath: /app/data                    # for application data
          
      volumes:
      - name: tmp-volume
        emptyDir: {}
      - name: app-data
        emptyDir: {}
```

### Security Context settings guide

| Setting | Effect | Recommended value |
|------|------|---------|
| `runAsNonRoot` | Prevents running as root | `true` |
| `readOnlyRootFilesystem` | Prevents file system tampering | `true` |
| `allowPrivilegeEscalation` | Prevents privilege escalation | `false` |
| `capabilities.drop` | Removes unnecessary privileges | `["ALL"]` |
| `seccompProfile.type` | Restricts system calls | `RuntimeDefault` |

### Will the application still work with readOnlyRootFilesystem set to true?

Many applications create temporary files under `/tmp`, `/var/log`, and similar paths, so they can fail on a read-only file system. You can solve this by mounting `emptyDir` volumes. Mounting `/tmp` and `/app/data` as separate volumes, as in the example above, gives the application write access only where it needs it.

## 3. Implementing Pod Security Standards

### Applying security profiles per environment

**Development: a flexible policy that only shows warnings**

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: development
  labels:
    pod-security.kubernetes.io/warn: baseline      # show warnings only
    pod-security.kubernetes.io/audit: restricted   # keep audit logging strict
```

**Production: a strict security policy that is enforced**

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: production
  labels:
    pod-security.kubernetes.io/enforce: restricted  # enforce the policy
    pod-security.kubernetes.io/warn: restricted
    pod-security.kubernetes.io/audit: restricted
```

**System monitoring: privileged containers allowed**

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: system-monitoring
  labels:
    pod-security.kubernetes.io/enforce: privileged  # for system components
```

### Security profile levels

| Level | Description | Use cases |
|------|------|-----------|
| **Privileged** | No restrictions | System components, monitoring tools |
| **Baseline** | Basic security applied | Development environments, legacy applications |
| **Restricted** | Strict security applied | Production environments, sensitive workloads |

### How do Pod Security Standards work?

Security validation runs at Pod creation time, according to the labels set on the namespace. `enforce` blocks Pod creation when the policy is violated, `warn` only shows a warning, and `audit` records violations in the audit log. This approach is much simpler and easier to manage than the older PSP (Pod Security Policy).

## 4. Network security with Network Policy

### Baseline security: a least-privilege network policy

**A baseline policy that allows only DNS and HTTPS and controls in-cluster traffic**

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: essential-security
  namespace: production
spec:
  podSelector: {}                    # applies to every Pod in the namespace
  policyTypes:
  - Egress
  egress:
  # Allow in-cluster traffic
  - to:
    - namespaceSelector: {}
  # Allow DNS (required)
  - to: []
    ports:
    - protocol: UDP
      port: 53
  # Allow outbound HTTPS traffic
  - to: []
    ports:
    - protocol: TCP
      port: 443
```

### Controlling traffic between microservices

**A policy that allows traffic to the backend API only from the frontend**

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: backend-access-policy
  namespace: production
spec:
  podSelector:
    matchLabels:
      app: backend-api              # select the backend API Pods
  policyTypes:
  - Ingress
  ingress:
  - from:
    - podSelector:
        matchLabels:
          app: frontend             # allow access only from the frontend
    ports:
    - protocol: TCP
      port: 8080
```

**A policy that restricts database access**

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: database-access-policy
  namespace: production
spec:
  podSelector:
    matchLabels:
      app: postgresql
  policyTypes:
  - Ingress
  ingress:
  - from:
    - podSelector:
        matchLabels:
          role: backend             # allow only Pods with the backend role
    ports:
    - protocol: TCP
      port: 5432
```

### Controlling traffic between namespaces

**A policy that allows access only from specific namespaces**

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: cross-namespace-policy
  namespace: shared-services
spec:
  podSelector:
    matchLabels:
      app: redis
  policyTypes:
  - Ingress
  ingress:
  - from:
    - namespaceSelector:
        matchLabels:
          name: production          # allow only the production namespace
    - namespaceSelector:
        matchLabels:
          name: staging             # allow only the staging namespace
    ports:
    - protocol: TCP
      port: 6379
```

### What happens without a Network Policy?

By default Kubernetes is a "flat network" in which all Pod-to-Pod traffic is allowed. Without a Network Policy, an attacker who takes over a single Pod can reach every service in the cluster, which leaves the cluster highly exposed to lateral movement attacks. In a Zero Trust environment you therefore have to implement microsegmentation with Network Policy.

## 5. Secret management and security

### Managing different types of Secrets

**A general-purpose Secret for application configuration**

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: app-secrets
  namespace: production
type: Opaque
data:
  # base64-encoded sensitive data
  database-url: cG9zdGdyZXNxbDovL3VzZXI6cGFzc0BkYi5leGFtcGxlLmNvbS9teWRi
  api-key: YWJjZGVmZ2hpams=
stringData:
  # plain-text input (base64-encoded automatically)
  redis-url: "redis://redis.example.com:6379"
  smtp-host: "smtp.gmail.com"
```

**A TLS certificate Secret**

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: tls-secret
  namespace: production
type: kubernetes.io/tls
data:
  tls.crt: LS0tLS1CRUdJTi...        # base64-encoded certificate
  tls.key: LS0tLS1CRUdJTi...        # base64-encoded private key
```

**A Secret for accessing a private container registry**

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: docker-registry-secret
  namespace: production
type: kubernetes.io/dockerconfigjson
data:
  .dockerconfigjson: eyJhdXRocyI6eyJyZWdpc3RyeS5leGFtcGxlLmNvbSI6eyJ1c2VybmFtZSI6InVzZXIiLCJwYXNzd29yZCI6InBhc3MiLCJhdXRoIjoiZFhObGNqcHdZWE56In19fQ==
```

### Security considerations when using Secrets

```yaml
# Using a Secret safely in a Deployment
spec:
  template:
    spec:
      containers:
      - name: app
        # Load the whole Secret as environment variables
        envFrom:
        - secretRef:
            name: app-secrets
        # Load only a specific key as an environment variable  
        env:
        - name: DB_PASSWORD
          valueFrom:
            secretKeyRef:
              name: app-secrets
              key: database-password
        # Mount as files (safer)
        volumeMounts:
        - name: secret-volume
          mountPath: "/etc/secrets"
          readOnly: true
      volumes:
      - name: secret-volume
        secret:
          secretName: app-secrets
          defaultMode: 0400              # read-only permission
```

### Which is safer, using a Secret as environment variables or mounting it as files?

Mounting it as files is safer. Environment variables can be exposed through the `ps` command or process information, and they can end up in logs by mistake. With a file mount, on the other hand, you can control access with file permissions (0400), and the data exists only in memory, which makes it safer. The application does have to support reading from files.

## 6. Integrated security monitoring

### Monitoring security events

**Prometheus rules that detect RBAC permission violations and security policy violations**

```yaml
groups:
- name: kubernetes-security
  rules:
  - alert: UnauthorizedAPIAccess
    expr: increase(apiserver_audit_total{verb!~"get|list|watch"}[5m]) > 10
    for: 2m
    labels:
      severity: warning
    annotations:
      summary: "Unusual API access pattern detected"
      
  - alert: PrivilegedPodCreated
    expr: increase(kube_pod_container_status_restarts_total{container=~".*privileged.*"}[5m]) > 0
    for: 0m
    labels:
      severity: critical
    annotations:
      summary: "Privileged container detected"
      
  - alert: NetworkPolicyViolation
    expr: increase(network_policy_drop_total[5m]) > 50
    for: 1m
    labels:
      severity: warning
    annotations:
      summary: "High number of network policy violations"
```

### Security audit checklist

#### 📋 **RBAC security checks**
- [ ] Grant explicit permissions to every ServiceAccount
- [ ] Remove unnecessary cluster-admin permissions
- [ ] Separate permissions per namespace
- [ ] Review and clean up permissions regularly

#### 📋 **Pod security checks**
- [ ] Run every container as non-root
- [ ] Apply readOnlyRootFilesystem
- [ ] Drop all Capabilities (drop: ALL)
- [ ] Apply Pod Security Standards

#### 📋 **Network security checks**
- [ ] Implement a default-deny NetworkPolicy
- [ ] Restrict traffic between microservices
- [ ] Minimize external traffic (DNS and HTTPS only)
- [ ] Isolate namespaces from each other

#### 📋 **Secret management checks**
- [ ] Prefer mounting Secrets as files
- [ ] Minimize access permissions to Secrets
- [ ] Rotate Secrets regularly
- [ ] Verify that Secrets are stored encrypted

## Troubleshooting in practice

### Resolving permission problems

```bash
# Check ServiceAccount permissions
kubectl auth can-i create pods --as=system:serviceaccount:production:app-service-account

# Check user permissions
kubectl auth can-i get secrets --as=jane@example.com -n production

# Debug RBAC permissions
kubectl describe clusterrolebinding pod-reader-binding
```

### Debugging Network Policy

```bash
# Check NetworkPolicy status
kubectl get networkpolicy -A

# Test traffic between Pods
kubectl exec -it frontend-pod -- curl backend-service:8080

# Check the network plugin logs (Calico example)
kubectl logs -n kube-system -l k8s-app=calico-node
```

## Conclusion

Kubernetes security has to be approached as a **Defense in Depth** strategy.

### Core security principles
1. **Least privilege**: grant only the minimum permissions required
2. **Network segmentation**: limit how far an attack can spread with microsegmentation  
3. **Runtime security**: harden security at container run time
4. **Continuous monitoring**: detect security events in real time

### Implementation priorities
1. Apply **Pod Security Standards** → establish baseline security
2. Implement **RBAC** → permission-based access control
3. Configure **Network Policy** → network-level isolation
4. Harden **Security Context** → deeper container security

Implementing the Zero Trust principle of **"never trust, always verify"** in a Kubernetes environment is the core of a modern security strategy.

In the next post I will cover **"Optimizing Kubernetes Operations: Storage, NTP Synchronization, and Health Probe Settings"**.
