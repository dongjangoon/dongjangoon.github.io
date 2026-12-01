---
layout: single
title: "Setting Up vLLM GPU Serving on k3s"
date: 2026-01-11 00:00:00 +0000
last_modified_at: 2026-02-18
categories: [infrastructure, kubernetes]
tags: [vllm, kubernetes, k3s, gpu, nvidia, llm, deployment, container-toolkit]
excerpt: "A guide to deploying vLLM on a k3s cluster with an RTX 5070 Ti GPU. It covers the whole process, from configuring the NVIDIA Container Toolkit to monitoring."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

Kubernetes is a natural choice for deploying an LLM to production. It provides what operations need, such as scaling, health checks, and rolling updates. I chose Kubernetes and the environment below because I am already comfortable with Kubernetes and because I wanted to learn how LLM serving behaves on it.

This post walks through deploying **vLLM** with an **NVIDIA GPU** on **k3s** from start to finish. It is based on WSL2 + AlmaLinux 9 (CentOS-based), but the same steps apply to a regular Linux environment with few changes.

## Environment

```
OS: WSL2 + AlmaLinux 9
GPU: NVIDIA RTX 5070 Ti (16GB VRAM)
Kubernetes: k3s v1.34.3+k3s1
Container Runtime: containerd + nvidia-container-runtime
NVIDIA Container Toolkit: 1.18+
CUDA Driver: 591.59 (CUDA 13.1)
```

## Building the k3s + GPU cluster

### Installing k3s

Nobody builds a production Kubernetes and GPU environment on k3s and WSL, of course. This environment is for learning, and I picked this setup because it is quick to stand up. On WSL, and on macOS and Linux as well, Kubernetes installers such as kind, k3s, k3d, and kubespray make it very easy to get a Kubernetes environment running.

```bash
# Install k3s (with traefik disabled)
curl -sfL https://get.k3s.io | \
  INSTALL_K3S_SKIP_SELINUX_RPM=true \
  INSTALL_K3S_SELINUX_WARN=true \
  INSTALL_K3S_EXEC="--disable=traefik" sh -

# Set up kubeconfig
mkdir -p ~/.kube
sudo cp /etc/rancher/k3s/k3s.yaml ~/.kube/config
sudo chown $(id -u):$(id -g) ~/.kube/config
```

I disabled Traefik for two reasons.
- To keep resources focused on GPU work
- To pick and configure the network (Ingress/Gateway) component I want when I need one

### Installing the NVIDIA Container Toolkit

```bash
# Add the NVIDIA Container Toolkit repository
curl -s -L https://nvidia.github.io/libnvidia-container/stable/rpm/nvidia-container-toolkit.repo | \
  sudo tee /etc/yum.repos.d/nvidia-container-toolkit.repo

# Install
sudo dnf install -y nvidia-container-toolkit

# Add the nvidia runtime to containerd
sudo nvidia-ctk runtime configure --runtime=containerd
```

### Configuring the k3s containerd template

k3s uses its own containerd configuration, so the **template file** is what has to be edited.

```bash
sudo tee /var/lib/rancher/k3s/agent/etc/containerd/config.toml.tmpl << 'EOF'
{% raw %}{{ template "base" . }}{% endraw %}

[plugins.'io.containerd.cri.v1.runtime'.containerd]
  default_runtime_name = "nvidia"

[plugins.'io.containerd.cri.v1.runtime'.containerd.runtimes.nvidia]
  runtime_type = "io.containerd.runc.v2"

[plugins.'io.containerd.cri.v1.runtime'.containerd.runtimes.nvidia.options]
  BinaryName = "/usr/bin/nvidia-container-runtime"
  SystemdCgroup = true
EOF

# Restart k3s
sudo systemctl restart k3s
```

### Installing the NVIDIA Device Plugin

Kubernetes needs the NVIDIA Device Plugin to manage and schedule GPU resources. You can install the Device Plugin with its Helm chart or go with gpu-operator, but to keep this environment simple I used only the official yaml file.

For the Device Plugin to come up successfully, the NVIDIA Driver and the NVIDIA Container Toolkit installed above have to be in place first.

The Driver provides the kernel module and the CUDA libraries and talks to the GPU hardware directly. The Container Toolkit makes the GPU accessible from inside a container.


```bash
kubectl apply -f https://raw.githubusercontent.com/NVIDIA/k8s-device-plugin/v0.17.0/deployments/static/nvidia-device-plugin.yml
```

### Verifying GPU integration

If everything is configured correctly, the node shows nvidia.com/gpu and the nvidia-smi command prints its output from inside a Pod.

```bash
# Check cluster status
kubectl get nodes -o wide

# Check GPU resources (shows nvidia.com/gpu: 1)
kubectl describe node | grep -A 10 "Capacity:"

# Run a GPU test Pod
cat <<EOF | kubectl apply -f -
apiVersion: v1
kind: Pod
metadata:
  name: gpu-test
spec:
  restartPolicy: Never
  containers:
  - name: gpu-test
    image: nvidia/cuda:12.8.0-base-ubi9
    command: ["nvidia-smi"]
    resources:
      limits:
        nvidia.com/gpu: 1
EOF

# Check the result
kubectl logs gpu-test
```

## Deploying vLLM

### Creating the namespace and PVC

```yaml
# namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: vllm
---
# pvc.yaml
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: vllm-model-cache
  namespace: vllm
spec:
  accessModes:
    - ReadWriteOnce
  resources:
    requests:
      storage: 50Gi
```

With a PVC for the model cache, the model does not have to be downloaded again when the Pod restarts.

### Writing the Deployment

```yaml
# deployment.yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: vllm-mistral
  namespace: vllm
spec:
  strategy:
    type: Recreate  # Required on a single GPU; the default is Rolling
  replicas: 1
  selector:
    matchLabels:
      app: vllm-mistral
  template:
    metadata:
      labels:
        app: vllm-mistral
    spec:
      containers:
      - name: vllm
        image: vllm/vllm-openai:latest
        args:
        - "--model"
        - "TheBloke/Mistral-7B-Instruct-v0.2-AWQ"
        - "--quantization"
        - "awq"
        - "--gpu-memory-utilization"
        - "0.90"
        - "--max-model-len"
        - "8192"
        - "--enforce-eager"
        resources:
          limits:
            nvidia.com/gpu: 1
        ports:
        - containerPort: 8000
        volumeMounts:
        - name: model-cache
          mountPath: /root/.cache/huggingface
        - name: shm
          mountPath: /dev/shm
      volumes:
      - name: model-cache
        persistentVolumeClaim:
          claimName: vllm-model-cache
      - name: shm
        emptyDir:
          medium: Memory
          sizeLimit: 4Gi
```

### Key vLLM parameters and settings

| Setting | Value | Reason |
|------|-----|------|
| `strategy: Recreate` | - | With RollingUpdate on a single GPU, the new Pod cannot get the GPU |
| `--gpu-memory-utilization` | 0.90 | Use up to 90% of VRAM (the rest is reserved for the system) |
| `--max-model-len` | 8192 | Maximum context length the model can process at once (input + output tokens) |
| `--enforce-eager` | - | Disables torch.compile (WSL compatibility) |
| `/dev/shm` | 4Gi | Shared memory for PyTorch multiprocessing |
| `quantization` | awq | 4-bit quantization here (awq, gptq, fp8) |
| `--dtype` | auto (default) | Model precision (auto, bfloat16, float16, float32) |
| `--tensor-parallel-size` | 1 (default) | Distributes the model across multiple GPUs; TP=2 splits the model over 2 GPUs. GPU communication adds overhead, but throughput grows as the request volume grows |
| `--max-num-seqs` | 256 (default) | Number of requests that can be loaded into GPU memory at the same time |
| `--max-num-batched-tokens` | max-model-len (default) | Maximum number of tokens processed in one iteration (the sum of tokens across all sequences) |

### Writing the Service

```yaml
# service.yaml
apiVersion: v1
kind: Service
metadata:
  name: vllm-mistral
  namespace: vllm
spec:
  selector:
    app: vllm-mistral
  ports:
  - port: 8000
    targetPort: 8000
  type: ClusterIP
```

### Deploying and verifying

```bash
# Deploy
kubectl apply -f namespace.yaml
kubectl apply -f pvc.yaml
kubectl apply -f deployment.yaml
kubectl apply -f service.yaml

# Check Pod status
kubectl get pods -n vllm -w

# Check logs
kubectl logs -f -n vllm deployment/vllm-mistral

# Test the API (port-forward)
kubectl port-forward -n vllm svc/vllm-mistral 8000:8000 &
curl http://localhost:8000/v1/models
```

### Parameter interactions and performance trade-offs

Among the vLLM parameters above, `max-model-len`, `max-num-seqs`, and `max-num-batched-tokens` are tightly coupled because they compete for GPU memory. KV cache memory is roughly proportional to `max-model-len × max-num-seqs × layer_size`, so a large `max-model-len` lets the server handle long documents but reduces the number of requests it can process concurrently (`max-num-seqs`). A small `max-model-len` does the opposite. More requests fit at the same time and throughput goes up, but long contexts can no longer be handled.

From a performance optimization standpoint, when **high throughput** is what you need, for example a chatbot service answering short questions from many users, set something like `max-model-len=4096`, `max-num-seqs=512`, `max-num-batched-tokens=16384` so that many requests are processed at once. GPU utilization rises and requests per second are maximized, but time spent waiting in the queue can get longer.

When **low latency** matters, as in real-time conversation or a coding assistant where fast responses are required, set them small, such as `max-model-len=2048`, `max-num-seqs=16`, `max-num-batched-tokens=2048`. Each request is processed quickly, so time to first token (TTFT) and total response time get shorter, but overall throughput drops and GPU utilization is lower.

When long context is a requirement, as in document summarization or a RAG service, set something like `max-model-len=16384`, `max-num-seqs=64`, and use as much memory as possible with `gpu-memory-utilization=0.95` to avoid running out. If memory is short, vLLM lowers `max-num-seqs` automatically, so the number of requests actually processed concurrently can be smaller than the configured value.

For a typical production environment, `max-model-len=8192`, `max-num-seqs=128`, `max-num-batched-tokens=8192` is a reasonably balanced configuration. It is better to start conservatively and adjust step by step while watching actual memory usage and processing performance through the vLLM logs and the `/metrics` endpoint.


## Troubleshooting

### torch.compile error

```
subprocess.CalledProcessError: Command '['which', 'c++']' returned non-zero
```

**Fix:** Add the `--enforce-eager` flag

### Pending state on redeploy

This happens when the default RollingUpdate strategy is used on a single GPU.

**Fix:** Set `strategy: type: Recreate`

### /dev/shm running out

```
RuntimeError: unable to mmap ... No space left on device
```

**Fix:** Increase the shm volume size (default 64MB → 4Gi)

## Monitoring setup

### vLLM metrics

vLLM exposes Prometheus metrics on the `/metrics` endpoint.

| Metric | Description |
|--------|------|
| `vllm:num_requests_running` | Number of requests currently being processed |
| `vllm:num_requests_waiting` | Number of requests waiting |
| `vllm:gpu_cache_usage_perc` | KV cache usage |
| `vllm:avg_generation_throughput_toks_per_s` | Average generation throughput |

### Prometheus configuration

```yaml
# prometheus-config.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: prometheus-config
  namespace: monitoring
data:
  prometheus.yml: |
    global:
      scrape_interval: 15s
    scrape_configs:
      - job_name: 'vllm'
        static_configs:
          - targets: ['vllm-mistral.vllm.svc:8000']
      - job_name: 'dcgm'
        static_configs:
          - targets: ['dcgm-exporter.monitoring.svc:9400']
```

### GPU metrics (DCGM Exporter)

```yaml
# dcgm-exporter.yaml
apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: dcgm-exporter
  namespace: monitoring
spec:
  selector:
    matchLabels:
      app: dcgm-exporter
  template:
    metadata:
      labels:
        app: dcgm-exporter
    spec:
      containers:
      - name: dcgm-exporter
        image: nvcr.io/nvidia/k8s/dcgm-exporter:3.3.5-3.4.0-ubuntu22.04
        ports:
        - containerPort: 9400
        securityContext:
          privileged: true
        volumeMounts:
        - name: device-plugin
          mountPath: /var/lib/kubelet/device-plugins
      volumes:
      - name: device-plugin
        hostPath:
          path: /var/lib/kubelet/device-plugins
```

Key DCGM metrics

| Metric | Description |
|--------|------|
| `DCGM_FI_DEV_GPU_UTIL` | GPU utilization (%) |
| `DCGM_FI_DEV_FB_USED` | GPU memory used (MB) |
| `DCGM_FI_DEV_GPU_TEMP` | GPU temperature (°C) |
| `DCGM_FI_DEV_POWER_USAGE` | Power usage (W) |

## API usage examples

### Listing models

```bash
curl http://localhost:8000/v1/models
```

### Chat Completion

```bash
curl http://localhost:8000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "TheBloke/Mistral-7B-Instruct-v0.2-AWQ",
    "messages": [
      {"role": "user", "content": "Please implement the Fibonacci sequence in Python."}
    ],
    "max_tokens": 200
  }'
```

### Python client

```python
from openai import OpenAI

client = OpenAI(
    base_url="http://localhost:8000/v1",
    api_key="not-needed"
)

response = client.chat.completions.create(
    model="TheBloke/Mistral-7B-Instruct-v0.2-AWQ",
    messages=[
        {"role": "user", "content": "Please explain microservice architecture."}
    ],
    max_tokens=200
)

print(response.choices[0].message.content)
```

## Conclusion

Combining k3s and vLLM gives you a lightweight LLM serving environment. On top of it you can go on to set up load testing, performance tuning, autoscaling, and more. It is hard to build meaningful LLM features on this setup, but it is well worth having for looking at how an LLM behaves and how it works internally.

## Reference

- [vLLM Documentation](https://docs.vllm.ai/en/latest/)
- [k3s Documentation](https://docs.k3s.io/)
- [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/)
- [NVIDIA k8s-device-plugin](https://github.com/NVIDIA/k8s-device-plugin)
- [DCGM Exporter](https://github.com/NVIDIA/dcgm-exporter)
