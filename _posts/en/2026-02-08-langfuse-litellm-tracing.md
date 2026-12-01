---
layout: single
title: "Building LLM Tracing with Langfuse and LiteLLM: From Kubernetes Deployment to Grafana Tempo Integration"
date: 2026-02-08 10:00:00 +0900
last_modified_at: 2026-02-18
categories: llm-ops
tags: [langfuse, litellm, llm, tracing, observability, opentelemetry, grafana, tempo, kubernetes, helm]
excerpt: "Unlike traditional software, LLM applications are non-deterministic, their chained call structures are complex, and the quality of a prompt-response pair is hard to quantify. This post covers how to set up Langfuse and LiteLLM on Kubernetes and connect them to Grafana Tempo over OpenTelemetry, so that LLM tracing becomes part of an existing monitoring stack."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

When you operate an LLM-based service, there comes a point where traditional APM tools are not enough. You can see the response time and status code of an HTTP request, but not what happened inside it: which prompt went in, what the model answered, and how many tokens it consumed. LLMs are non-deterministic by nature, so the same input can produce different outputs, and tracking that quality quantitatively takes a dedicated tool.

I ran into this problem while operating an AI service built on Langchain and Langgraph in a real project. In an AgentGraph that calls several LLMs, I wanted to see at a glance where the bottleneck was, how the prompt was transformed before it went out in a given session, and how much each session cost in tokens. Langfuse and LiteLLM are what I adopted at that point.

In this post I look at what Langfuse and LiteLLM each do, deploy them with Helm on Kubernetes (k3s), and then connect them to Grafana Tempo through OpenTelemetry so that LLM tracing is integrated into the existing monitoring stack.

## Langfuse: an LLM observability platform

### What is Langfuse?

Langfuse is an open-source LLM engineering platform. It provides tools for debugging, analyzing, and improving LLM applications, and it has three core features.

**Observability**: It supports low-level tracing at the level of individual LLM calls. It tracks the prompt, response, token count, latency, and cost of each call, and it visualizes the chain structure of frameworks such as Langchain/Langgraph as a hierarchy. The retrieval step of RAG, embedding calls, and an agent's tool use are all captured.

**Prompts (prompt management)**: User, session, and input/output are all recorded, so you can track how a prompt is transformed and what it produces. Prompts can be versioned and deployed, tested directly in the Playground, and linked to traces so you can compare how each prompt version performs.

**Evaluation**: It measures output quality in several ways, including LLM-as-a-Judge, user feedback collection, and manual labeling. You can build a Dataset to test systematically and run an Experiment to compare the effect of a prompt or model change quantitatively.

### The Langfuse data model

To understand how Langfuse structures tracing, you need to know its core data model.

```
Session
└── Trace - the unit of work for handling one request
    ├── Span - a general unit of work (retrieval, preprocessing, etc.)
    │   └── Generation - an LLM call (model, tokens, and cost tracked automatically)
    ├── Generation - a direct LLM call
    └── Span
        ├── Span - can be nested
        └── Generation
```

**Trace**: The unit of work for handling one request. When a user asks a chatbot a question, the whole process from that question to the answer is one Trace.

**Observation**: An individual step inside a Trace. LLM calls (Generation), tool use, RAG retrieval, and so on are each recorded as an Observation, and they can be nested.

**Session**: Several Traces can be grouped into one session, as in a multi-turn conversation.

In the project, the work done by each node of the Langchain/Langgraph-based AgentGraph was recorded as an Observation, so I could see at a glance which node took a long time or consumed a lot of tokens.

![Langfuse Trace view](/assets/images/posts/langfuse_trace.png)

### Langfuse v3 architecture

Langfuse v3 moved to an event-driven asynchronous architecture to handle traffic at scale.

```
SDK/Integration
    │
    │ HTTP (async ingestion)
    ▼
┌──────────────────┐
│  Langfuse Web    │ ← serves UI + API
│  (Application)   │
└────────┬─────────┘
         │ event queuing
         ▼
┌──────────────────┐     ┌──────────────────┐
│     Redis        │────▶│  Langfuse Worker │ ← async event processing
│  (Queue/Cache)   │     │  (Background)    │
└──────────────────┘     └────────┬─────────┘
                                  │ store
                  ┌───────────────┼──────────────┐
                  ▼               ▼              ▼
          ┌───────────────┐ ┌───────────┐ ┌─────────────┐
          │  PostgreSQL   │ │ClickHouse │ │  S3/MinIO   │
          │(transactional)│ │(analytics)│ │(large data) │
          └───────────────┘ └───────────┘ └─────────────┘
```

The main components are as follows.

| Component | Role |
|---------|------|
| Langfuse Web | The main application that serves the UI and API |
| Langfuse Worker | The worker that processes events asynchronously |
| PostgreSQL | Transactional data such as users and projects |
| ClickHouse | Analytical data such as Trace, Observation, and Score (OLAP) |
| Redis/Valkey | Event queuing and caching |
| S3/MinIO | Storage for large raw events and multimodal data |

v2 handled everything with a single PostgreSQL database, but performance bottlenecks appeared as millions of tracing records accumulated. v3 moved analytical queries to ClickHouse, asynchronous processing to Redis + Worker, and large data to S3, which lets it process hundreds of events per second reliably.

![Langfuse Dashboard](/assets/images/posts/langfuse_dash_custom.png)

## LiteLLM: an LLM Gateway

### What is LiteLLM?

LiteLLM is an open-source AI Gateway (proxy server) that unifies more than 100 LLM APIs behind an **OpenAI-compatible interface**. Whether the model is on OpenAI, Anthropic, Azure, Bedrock, vLLM, or Ollama, you call it with the same API format.

```
Application
    │
    │ OpenAI-compatible API
    │ POST /v1/chat/completions
    ▼
┌──────────────────────────────────────┐
│          LiteLLM Proxy               │
│                                      │
│  ┌────────────────────────────────┐  │
│  │ Unified interface              │  │
│  │ - Receives every request in    │  │
│  │   OpenAI format and converts   │  │
│  │   it to each provider's format │  │
│  └────────────────────────────────┘  │
│                                      │
│  ┌────────────────────────────────┐  │
│  │ Extra features                 │  │
│  │ - Load balancing (across       │  │
│  │   deployments of one model)    │  │
│  │ - Cost tracking per Virtual Key│  │
│  │ - Rate Limiting / Budget       │  │
│  │ - Callback (Langfuse, etc.)    │  │
│  └────────────────────────────────┘  │
└──────┬──────────┬──────────┬─────────┘
       │          │          │
       ▼          ▼          ▼
   OpenAI     Anthropic   vLLM
   Azure      Bedrock     Ollama
   ...        ...         ...
```

### Why use LiteLLM

Beyond unifying APIs, LiteLLM solves several problems in a production environment.

**Model routing and load balancing**: You register multiple deployments of the same model (for example, three vLLM instances), and LiteLLM distributes the load across them automatically. Limits based on RPM/TPM are also available.

**Access control with Virtual Keys**: You issue a Virtual Key per team or project, so cost and usage can be tracked separately without exposing the real LLM API keys.

**Observability through callbacks**: Once Langfuse is registered as a callback, every LLM call that passes through LiteLLM is traced to Langfuse automatically. No application code has to change.

### Architecture of the Langfuse + LiteLLM combination

Used together, the two tools form the following structure.

```
┌──────────────────────────────────────────────────────┐
│  AI Application (Langchain/Langgraph)                │
│                                                      │
│  Creates traces with the @observe() decorator        │
│  → Sets LiteLLM Proxy as the base_url                │
└──────────────────────┬───────────────────────────────┘
                       │ OpenAI-compatible API
                       ▼
┌──────────────────────────────────────────────────────┐
│  LiteLLM Proxy                                       │
│                                                      │
│  callbacks: ["langfuse"]                             │
│  → Sends every LLM call to Langfuse automatically    │
│  → Model routing, load balancing, cost tracking      │
└──────────────────────┬───────────────────────────────┘
                       │
              ┌────────┼────────┐
              ▼        ▼        ▼
           OpenAI   Anthropic  vLLM     ← actual LLM providers
              │        │        │
              └────────┼────────┘
                       │ tracing data
                       ▼
┌──────────────────────────────────────────────────────┐
│  Langfuse                                            │
│                                                      │
│  Visualized as Trace → Observation(Generation)       │
│  Records prompt, response, tokens, cost, latency     │
└──────────────────────────────────────────────────────┘
```

In our project, we used this structure to trace every LLM call of the Langchain/Langgraph-based service. We used it to check input/output quality in a specific user's session and to tune prompts while monitoring token consumption.

## Deploying on Kubernetes

I am building a test environment on a k3s cluster in local WSL (AlmaLinux 9). The real project was also deployed with Helm, and the steps below are a write-up of that process.

### Deploying the Langfuse Helm Chart

Langfuse provides an official Helm Chart. Deploying it with the default settings also deploys PostgreSQL, ClickHouse, Redis, and MinIO.

```bash
# Add the Helm repo
helm repo add langfuse https://langfuse.github.io/langfuse-k8s
helm repo update

# Create the namespace
kubectl create namespace langfuse
```

Next, write `values.yaml`. Since this is a local test environment, it keeps resources to a minimum and uses the bundled data stores.

```yaml
# langfuse-values.yaml
langfuse:
  # Settings shared by Langfuse Web/Worker
  salt:
    value: "your-random-salt-string-here"  # random string
  nextauth:
    secret:
      value: "your-nextauth-secret-here"    # random string
    url: "http://langfuse.local"            # Langfuse access URL

  # Ingress settings (using k3s Traefik)
  ingress:
    enabled: true
    className: traefik
    hosts:
      - host: langfuse.local
        paths:
          - path: /
            pathType: Prefix

# Bundled PostgreSQL
postgresql:
  deploy: true
  auth:
    password: "langfuse-pg-password"

# Bundled ClickHouse
clickhouse:
  deploy: true
  shards: 1
  replicaCount: 1                    # one is enough locally
  auth:
    username: default
    password: "clickhouse-password"
  persistence:
    size: 10Gi                       # for local testing

# Bundled Redis
redis:
  deploy: true
  architecture: standalone           # standalone locally

# Bundled MinIO (S3-compatible storage)
minio:
  deploy: true
```

```bash
# Deploy
helm install langfuse langfuse/langfuse \
  -f langfuse-values.yaml \
  -n langfuse

# Check pod status
kubectl get pods -n langfuse
```

When the deployment succeeds, the following pods are running.

```
NAME                               READY   STATUS    RESTARTS
langfuse-web-xxxxx                 1/1     Running   0
langfuse-worker-xxxxx              1/1     Running   0
langfuse-postgresql-0              1/1     Running   0
langfuse-clickhouse-shard0-0       1/1     Running   0
langfuse-redis-master-0            1/1     Running   0
langfuse-minio-xxxxx               1/1     Running   0
```

Add `langfuse.local` to `/etc/hosts` and open it in a browser to see the Langfuse UI. In the initial setup, create a project and generate a Public Key and Secret Key under **Settings → API Keys**. These keys are needed for the LiteLLM and SDK integrations.

### Deploying LiteLLM Proxy

LiteLLM is deployed as a Deployment + ConfigMap.

```yaml
# litellm-config.yaml (config to mount as a ConfigMap)
apiVersion: v1
kind: ConfigMap
metadata:
  name: litellm-config
  namespace: langfuse
data:
  config.yaml: |
    model_list:
      - model_name: gpt-4o
        litellm_params:
          model: openai/gpt-4o
          api_key: os.environ/OPENAI_API_KEY
      - model_name: claude-sonnet
        litellm_params:
          model: anthropic/claude-sonnet-4-20250514
          api_key: os.environ/ANTHROPIC_API_KEY
      # Example of a local vLLM model
      - model_name: local-llm
        litellm_params:
          model: openai/my-model
          api_base: http://vllm-service:8000/v1
          api_key: "no-key"

    litellm_settings:
      callbacks: ["langfuse"]   # Langfuse integration

    general_settings:
      master_key: os.environ/LITELLM_MASTER_KEY
```

```yaml
# litellm-deployment.yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: litellm
  namespace: langfuse
spec:
  replicas: 1
  selector:
    matchLabels:
      app: litellm
  template:
    metadata:
      labels:
        app: litellm
    spec:
      containers:
      - name: litellm
        image: ghcr.io/berriai/litellm:main-latest
        ports:
        - containerPort: 4000
        env:
        - name: LITELLM_MASTER_KEY
          valueFrom:
            secretKeyRef:
              name: litellm-secrets
              key: master-key
        - name: OPENAI_API_KEY
          valueFrom:
            secretKeyRef:
              name: litellm-secrets
              key: openai-api-key
        - name: ANTHROPIC_API_KEY
          valueFrom:
            secretKeyRef:
              name: litellm-secrets
              key: anthropic-api-key
        # Environment variables for the Langfuse integration
        - name: LANGFUSE_PUBLIC_KEY
          valueFrom:
            secretKeyRef:
              name: litellm-secrets
              key: langfuse-public-key
        - name: LANGFUSE_SECRET_KEY
          valueFrom:
            secretKeyRef:
              name: litellm-secrets
              key: langfuse-secret-key
        - name: LANGFUSE_HOST
          value: "http://langfuse-web.langfuse.svc.cluster.local:3000"
        volumeMounts:
        - name: config
          mountPath: /app/config.yaml
          subPath: config.yaml
        args: ["--config", "/app/config.yaml", "--port", "4000"]
      volumes:
      - name: config
        configMap:
          name: litellm-config
---
apiVersion: v1
kind: Service
metadata:
  name: litellm
  namespace: langfuse
spec:
  selector:
    app: litellm
  ports:
  - port: 4000
    targetPort: 4000
```

```bash
# Create the Secret (replace with real values)
kubectl create secret generic litellm-secrets -n langfuse \
  --from-literal=master-key="sk-litellm-master-key" \
  --from-literal=openai-api-key="sk-..." \
  --from-literal=anthropic-api-key="sk-ant-..." \
  --from-literal=langfuse-public-key="pk-lf-..." \
  --from-literal=langfuse-secret-key="sk-lf-..."

# Deploy
kubectl apply -f litellm-config.yaml
kubectl apply -f litellm-deployment.yaml
```

After deploying, check that LiteLLM Proxy works.

```bash
# Port forwarding
kubectl port-forward svc/litellm 4000:4000 -n langfuse

# Test request
curl http://localhost:4000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-litellm-master-key" \
  -d '{
    "model": "gpt-4o",
    "messages": [{"role": "user", "content": "Hello!"}]
  }'
```

If the response comes back normally, check the Traces tab in the Langfuse UI. With the `callbacks: ["langfuse"]` setting, every request that passes through LiteLLM should already be traced in Langfuse.

## Tracing with the SDK

The LiteLLM Proxy callback alone traces LLM calls automatically, but when you need finer-grained tracing at the application level, you use the Langfuse SDK directly.

### Python SDK: the @observe decorator

The `@observe()` decorator in the Langfuse Python SDK enables tracing per function.

```bash
pip install langfuse openai
```

```python
import os
from langfuse.decorators import observe, langfuse_context
from openai import OpenAI

# Set environment variables
os.environ["LANGFUSE_PUBLIC_KEY"] = "pk-lf-..."
os.environ["LANGFUSE_SECRET_KEY"] = "sk-lf-..."
os.environ["LANGFUSE_HOST"] = "http://langfuse.local"  # Self-hosted URL

# Use LiteLLM Proxy as the base_url
client = OpenAI(
    api_key="sk-litellm-master-key",
    base_url="http://localhost:4000/v1"  # LiteLLM Proxy
)

@observe()
def retrieve_context(query: str) -> str:
    """RAG retrieval step, recorded as a Span"""
    # In practice, a vector DB search
    return f"Related documents: context for {query}"

@observe()
def generate_answer(query: str, context: str) -> str:
    """LLM call step, recorded as a Generation"""
    response = client.chat.completions.create(
        model="gpt-4o",
        messages=[
            {"role": "system", "content": f"Answer based on the following context: {context}"},
            {"role": "user", "content": query}
        ]
    )
    return response.choices[0].message.content

@observe()
def rag_pipeline(query: str) -> str:
    """Full RAG pipeline, the top-level Trace"""
    context = retrieve_context(query)
    answer = generate_answer(query, context)
    return answer

# Run
result = rag_pipeline("How does Pod networking work in Kubernetes?")
print(result)
```

A function decorated with `@observe()` is recorded as a Langfuse Trace/Span automatically. Nested function calls are linked as parent and child, so the Langfuse UI shows the following hierarchy.

```
Trace: rag_pipeline
├── Span: retrieve_context (23ms)
└── Generation: generate_answer (1,247ms)
    ├── Model: gpt-4o
    ├── Input tokens: 156
    ├── Output tokens: 342
    ├── Cost: $0.0089
    └── Latency: 1,247ms
```

### Distributed tracing: linking Traces across services (Propagation)

In a microservice environment, following the full flow of a request that crosses several services requires **Trace Context Propagation**. The Langfuse SDK supports the W3C Trace Context standard, so calls between services can also produce traces linked by the same `trace_id`.

```
┌─────────────────────────────────────────────────────────────────────┐
│  Service A (Frontend API)                                           │
│                                                                     │
│  @observe() ──┬── creates trace_id: abc-123                         │
│               │                                                     │
│               │ HTTP request (with traceparent header)              │
│               │ traceparent: 00-abc123-def456-01                    │
│               ▼                                                     │
│  ┌───────────────────────────────────────────────────────────────┐  │
│  │  Service B (RAG Service)                                      │  │
│  │                                                               │  │
│  │  @observe() ── extracts trace_id from the traceparent header  │  │
│  │            ── creates a span with the same trace_id           │  │
│  │                                                               │  │
│  │                    ▼ HTTP request                             │  │
│  │  ┌─────────────────────────────────────────────────────────┐  │  │
│  │  │  Service C (LLM Gateway)                                │  │  │
│  │  │                                                         │  │  │
│  │  │  @observe() ── records generation with same trace_id    │  │  │
│  │  └─────────────────────────────────────────────────────────┘  │  │
│  └───────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────┘

Visualized as a single Trace in the Langfuse UI:
  Trace: abc-123
  ├── Span: Service A - handle_request (total 2,450ms)
  │   └── Span: Service B - rag_search (1,890ms)
  │       ├── Span: vector_search (120ms)
  │       └── Generation: Service C - llm_call (1,650ms)
```

**Service A (starting the request)**

```python
from langfuse.decorators import observe, langfuse_context
import httpx

@observe()
def handle_user_request(query: str) -> str:
    """Handle the user request and call the RAG service"""

    # Propagate the current trace context as HTTP headers
    trace_id = langfuse_context.get_current_trace_id()
    observation_id = langfuse_context.get_current_observation_id()

    headers = {
        "X-Langfuse-Trace-Id": trace_id,
        "X-Langfuse-Parent-Observation-Id": observation_id,
    }

    # Call another service
    response = httpx.post(
        "http://rag-service/search",
        json={"query": query},
        headers=headers
    )
    return response.json()["answer"]
```

**Service B (receiving the request and propagating)**

```python
from langfuse.decorators import observe, langfuse_context
from flask import Flask, request

app = Flask(__name__)

@app.route("/search", methods=["POST"])
def search():
    # Extract the trace context propagated from the upstream service
    trace_id = request.headers.get("X-Langfuse-Trace-Id")
    parent_observation_id = request.headers.get("X-Langfuse-Parent-Observation-Id")

    # Set the trace context to attach to the same trace
    with langfuse_context.configure(
        trace_id=trace_id,
        parent_observation_id=parent_observation_id
    ):
        result = process_query(request.json["query"])

    return {"answer": result}

@observe()
def process_query(query: str) -> str:
    """RAG processing and LLM call"""
    context = retrieve_documents(query)
    return generate_response(query, context)
```

**Using the OpenTelemetry standard**

Langfuse also integrates with OpenTelemetry. If you already have OTEL infrastructure, you can use W3C Trace Context (the `traceparent` header).

```python
from opentelemetry import trace
from opentelemetry.propagate import inject, extract

# Sender: inject the trace context into the headers
headers = {}
inject(headers)  # adds the traceparent and tracestate headers
response = httpx.post(url, headers=headers)

# Receiver: extract the trace context from the headers
context = extract(request.headers)
with trace.get_tracer(__name__).start_as_current_span("process", context=context):
    process_request()
```

With this structure, the full request flow from API Gateway → Backend → RAG Service → LLM Gateway is visualized in Langfuse as one connected Trace. You can see at a glance which service introduced the delay and what share of the total response time the LLM call takes.

### Langchain/Langgraph integration

If you use Langchain, a callback handler makes the integration simpler.

```python
from langfuse.callback import CallbackHandler
from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate

# Langfuse callback handler
langfuse_handler = CallbackHandler(
    public_key="pk-lf-...",
    secret_key="sk-lf-...",
    host="http://langfuse.local"
)

# LLM call through LiteLLM Proxy
llm = ChatOpenAI(
    model="gpt-4o",
    openai_api_key="sk-litellm-master-key",
    openai_api_base="http://localhost:4000/v1"
)

prompt = ChatPromptTemplate.from_template(
    "Explain the following topic concisely: {topic}"
)

chain = prompt | llm

# Pass the callback handler at invocation
response = chain.invoke(
    {"topic": "Kubernetes Service load balancing"},
    config={"callbacks": [langfuse_handler]}
)
```

Langchain passes every event that occurs during chain execution (LLM calls, tool use, chain steps, and so on) to Langfuse through the callback handler. A Langgraph AgentGraph works the same way: the execution of each node is recorded as an Observation, so the execution flow of the whole graph can be visualized.

### Using metadata

Adding metadata to traces makes later analysis and filtering much easier.

```python
from langfuse.decorators import observe, langfuse_context

@observe()
def process_request(user_id: str, session_id: str, query: str) -> str:
    # Add metadata to the trace
    langfuse_context.update_current_trace(
        user_id=user_id,
        session_id=session_id,
        tags=["production", "chatbot", "v2"],
        metadata={
            "environment": "production",
            "version": "2.1.0"
        }
    )

    return generate_response(query)
```

In the Langfuse UI, this enables cost analysis per user_id, conversation flow tracking per session_id, and performance comparison per tag. In the project, I used this metadata to follow the whole conversation of a specific user session and tuned prompts while checking input/output quality.

## Grafana Tempo integration: bringing LLM tracing into the existing monitoring stack

Langfuse tracing alone gives enough observability at the LLM level, but in real operations you have to work out whether a slow LLM call is a network problem, a model problem, or an infrastructure problem. To do that, I integrate LLM traces into the existing distributed tracing system (Grafana Tempo).

The earlier project used Jaeger, but here I explain it with Tempo from the Grafana stack. The principle is the same. The key piece is OpenTelemetry.

### Overall architecture

```
┌─────────────────────────────────────────────────────────────────┐
│  AI Application                                                 │
│  (Langchain + @observe + OpenTelemetry SDK)                    │
│                                                                 │
│  → Creates a Langfuse trace                                     │
│  → Creates an OpenTelemetry Span (same trace_id)                │
└──────────────┬──────────────────────┬───────────────────────────┘
               │                      │
               │ OTLP                 │ Langfuse SDK
               ▼                      ▼
┌──────────────────────┐  ┌──────────────────────────────────┐
│  OpenTelemetry       │  │  Langfuse                        │
│  Collector           │  │  (LLM tracing UI)                │
│                      │  │                                  │
│  receivers:          │  │  Visualizes Trace → Generation   │
│    otlp (gRPC/HTTP)  │  │  Prompt, token, cost analysis    │
│                      │  │                                  │
│  exporters:          │  └──────────────────────────────────┘
│    otlp → Tempo      │
│    otlphttp → Langfuse (optional)
└──────────┬───────────┘
           │ OTLP
           ▼
┌──────────────────────┐     ┌──────────────────────────────┐
│  Grafana Tempo       │────▶│  Grafana                     │
│  (trace storage)     │     │  (unified dashboard)         │
│                      │     │                              │
│  All service traces  │     │  Tempo: distributed tracing  │
│  including LLM calls │     │  Prometheus: metrics         │
│                      │     │  Loki: logs                  │
└──────────────────────┘     └──────────────────────────────┘
```

### Deploying the OpenTelemetry Collector

The OpenTelemetry Collector collects the application's traces and sends them to both Tempo and Langfuse.

```yaml
# otel-collector-config.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: otel-collector-config
  namespace: monitoring
data:
  config.yaml: |
    receivers:
      otlp:
        protocols:
          grpc:
            endpoint: 0.0.0.0:4317
          http:
            endpoint: 0.0.0.0:4318

    processors:
      batch:
        timeout: 5s
        send_batch_size: 1024

    exporters:
      # Send to Grafana Tempo
      otlp/tempo:
        endpoint: tempo.monitoring.svc.cluster.local:4317
        tls:
          insecure: true

      # Send to the Langfuse OTEL endpoint (optional)
      otlphttp/langfuse:
        endpoint: "http://langfuse-web.langfuse.svc.cluster.local:3000/api/public/otel"
        headers:
          Authorization: "Basic <base64(LANGFUSE_PUBLIC_KEY:LANGFUSE_SECRET_KEY)>"

    service:
      pipelines:
        traces:
          receivers: [otlp]
          processors: [batch]
          exporters: [otlp/tempo, otlphttp/langfuse]
```

### Deploying Grafana Tempo

```bash
helm repo add grafana https://grafana.github.io/helm-charts
helm repo update

helm install tempo grafana/tempo \
  -n monitoring \
  --create-namespace \
  -f tempo-values.yaml
```

```yaml
# tempo-values.yaml (simplified local config)
tempo:
  receivers:
    otlp:
      protocols:
        grpc:
          endpoint: 0.0.0.0:4317
  storage:
    trace:
      backend: local
      local:
        path: /var/tempo/traces
  retention:
    trace: 72h

persistence:
  enabled: true
  size: 10Gi
```

### Adding the Tempo data source in Grafana

Once Tempo is added as a data source in Grafana, service-wide tracing and LLM tracing can be viewed in one dashboard.

```yaml
# Grafana data source config (provisioning)
apiVersion: 1
datasources:
  - name: Tempo
    type: tempo
    access: proxy
    url: http://tempo.monitoring.svc.cluster.local:3100
    jsonData:
      tracesToLogs:
        datasourceUid: loki
      serviceMap:
        datasourceUid: prometheus
```

In Grafana's Explore view, you can query LLM-related traces with TraceQL.

```
# Query only LLM Generation traces
{ span.gen_ai.system = "openai" }

# Slow calls of a specific model
{ span.gen_ai.request.model = "gpt-4o" && duration > 3s }

# Traces of a specific user
{ resource.langfuse.user.id = "user-123" }
```

### What the integration gives you

Once this setup is in place, you can track down a problem with the following flow.

```
Grafana dashboard: "API response time spike detected"
    │
    │ Query traces for that time window in Tempo
    ▼
Tempo trace:
  user-request (total 4,200ms)
  ├── api-gateway (12ms)
  ├── auth-service (45ms)
  ├── rag-pipeline (4,100ms)                ← bottleneck found
  │   ├── vector-search (120ms)
  │   └── llm-generation (3,950ms)          ← the LLM call is the cause
  │       ├── model: gpt-4o
  │       └── tokens: 2,847
  └── response-format (43ms)
    │
    │ Look up the details in Langfuse by trace_id
    ▼
Langfuse trace:
  llm-generation details:
  ├── Input: [system prompt + context + query]
  ├── Output: [full response text]
  ├── Token usage: prompt=1,203 / completion=1,644
  ├── Cost: $0.047
  └── Latency breakdown: TTFT=890ms, total=3,950ms
```

You find the infrastructure-level bottleneck in Grafana and check the LLM-level details in Langfuse. Because both share the same `trace_id`, it is easy to move from Grafana to Langfuse and from Langfuse to Grafana. In the earlier project, I built this same structure with Jaeger + Grafana and viewed infrastructure tracing and LLM tracing together in a single Grafana dashboard.

![Grafana Tempo trace](/assets/images/posts/grafana_trace.png)

## What you can see in Langfuse

These are the main features I actually use in the Langfuse UI once deployment and integration are done.

### Traces view

It shows the list of all traces and a detailed timeline for each one. Filters such as user, session, tag, and time range let you query only the traces that match specific conditions. For each Generation you can check the actual prompt and full response, token count, cost, and latency.

### Sessions view

It groups multi-turn conversations by session. You can follow a user's whole conversation in chronological order and track how the prompt is transformed as the conversation progresses.

### Dashboard

It provides project-wide metrics as a dashboard. Cost (per model, per user), latency (P50, P90, P99), and call counts are available as time series. You can compare metrics before and after the point where a prompt version or model was changed.

### Cost tracking

When integrated with LiteLLM, the per-model token price is applied automatically, so the cost per request is calculated automatically. Cost can be analyzed per user, per session, and per feature.

## Summary

| Component | Role | Notes |
|---------|------|------|
| **Langfuse** | LLM tracing, prompt management, evaluation | Open source, deployed with Helm |
| **LiteLLM** | LLM Gateway, unified model interface | Automatic Langfuse integration through a callback |
| **OpenTelemetry** | Standard for trace collection/propagation | Langfuse v3 is OTEL-based |
| **Grafana Tempo** | Distributed tracing storage | Integrated into the existing monitoring stack |

The Langfuse and LiteLLM combination covers everything from the most basic need, "I want to trace LLM calls," to the more advanced one, "I want prompt version management and quality evaluation in production." In particular, with **Trace Context Propagation** between services, the full request flow can be tracked as one connected trace even in a microservice environment.

What this post covered is only basic use of Langfuse's Observability feature. There is much more to use: deploying prompts without code changes through Prompt Management, automatically evaluating the quality of production traces with LLM-as-a-Judge, and running systematic offline tests with Dataset and Experiment.

## References

- [Langfuse Documentation](https://langfuse.com/docs)
- [Langfuse Python SDK - Decorators](https://langfuse.com/docs/sdk/python/decorators)
- [LiteLLM Documentation](https://docs.litellm.ai/)
- [LiteLLM + Langfuse Integration](https://docs.litellm.ai/docs/observability/langfuse_integration)
- [OpenTelemetry - Context Propagation](https://opentelemetry.io/docs/concepts/context-propagation/)
- [Grafana Tempo](https://grafana.com/docs/tempo/latest/)
