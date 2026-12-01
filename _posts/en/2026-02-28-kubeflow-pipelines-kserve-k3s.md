---
layout: single
title: "Running Kubeflow Pipelines and KServe on k3s: A Local Look at the Two Pillars of an ML Platform"
date: 2026-02-28 10:00:00 +0900
categories: mlops
tags: [kubeflow, kserve, kubeflow-pipelines, knative, istio, k3s, ml-platform, model-serving, wsl2]
excerpt: "The fastest way to understand an ML platform is to install one yourself. This post walks through building a training pipeline with Kubeflow Pipelines and serving a model with KServe on k3s under WSL2, from start to finish. Along with the troubleshooting cases I hit during installation, it takes a close look at where the two components sit in the Kubernetes ecosystem."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

Anyone doing ML engineering runs into two questions sooner or later.

> "How do I automate the training pipeline?"
> "How do I serve the trained model reliably?"

Building a model in a Jupyter Notebook is the data scientist's territory. Before that model handles real inference requests in production, though, it has to get past a set of engineering problems, namely pipeline orchestration, artifact management, model deployment, and autoscaling.

**Kubeflow Pipelines** and **KServe** are the tools that cover these two pillars in a Kubernetes-native way. Kubeflow Pipelines defines the ML workflow of "load data → preprocess → train → evaluate" as a DAG, and KServe serves the trained model in a serverless fashion.

In this post I install both components on a k3s cluster running on WSL2, run a simple ML pipeline, and then serve the trained model with KServe. I also share the errors I actually ran into during installation and how I resolved them.

## Overall architecture

First, here is the full stack built in this post at a glance.

```
┌──────────────────────────────────────────────────────────────────────┐
│                          k3s Cluster (WSL2)                          │
│                                                                      │
│  ┌────────────────────────────────────────────────────────────────┐  │
│  │                    Kubeflow Pipelines 2.15.0                   │  │
│  │  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────────┐  │  │
│  │  │ Pipeline │  │  Argo    │  │ Metadata │  │  SeaweedFS   │  │  │
│  │  │ API/UI   │  │ Workflow │  │  Store   │  │ (S3-compat)  │  │  │
│  │  │          │  │Controller│  │ (gRPC)   │  │              │  │  │
│  │  └──────────┘  └──────────┘  └──────────┘  └──────────────┘  │  │
│  │  ┌──────────┐  ┌──────────┐                                   │  │
│  │  │  MySQL   │  │ Pipeline │                                   │  │
│  │  │  (meta)  │  │Persistence│                                  │  │
│  │  └──────────┘  └──────────┘                                   │  │
│  └────────────────────────────────────────────────────────────────┘  │
│                                                                      │
│  ┌────────────────────────────────────────────────────────────────┐  │
│  │                      KServe Stack                              │  │
│  │  ┌──────────┐  ┌──────────────┐  ┌──────────────────────┐    │  │
│  │  │  KServe  │  │   Knative    │  │    cert-manager      │    │  │
│  │  │Controller│  │   Serving    │  │    (TLS certs)       │    │  │
│  │  │ (v0.15.1)│  │  (v1.17.0)   │  │    (v1.17.1)         │    │  │
│  │  └──────────┘  └──────────────┘  └──────────────────────┘    │  │
│  └────────────────────────────────────────────────────────────────┘  │
│                                                                      │
│  ┌────────────────────────────────────────────────────────────────┐  │
│  │                    Istio Service Mesh                          │  │
│  │           (Ingress Gateway + mTLS + Traffic Routing)           │  │
│  └────────────────────────────────────────────────────────────────┘  │
│                                                                      │
│                         Kubernetes (k3s v1.34)                       │
└──────────────────────────────────────────────────────────────────────┘
```

The dependencies look like this.

```
KServe ──▶ Knative Serving ──▶ Istio (networking)
                              ──▶ cert-manager (TLS)

Kubeflow Pipelines ──▶ Argo Workflows (workflow engine)
                     ──▶ MySQL (metadata)
                     ──▶ SeaweedFS (artifact storage)
```

You may wonder why KServe depends on Knative and Istio. KServe's core features, **serverless autoscaling (Scale-to-zero)** and **Canary deployment**, run on top of Knative Serving's Revision management and Istio's traffic routing. KServe is an abstraction layer specialized for ML model serving, and the two platforms underneath it do the heavy lifting at the infrastructure level.

## Kubeflow Pipelines: ML workflow orchestration

### What Kubeflow Pipelines does

Kubeflow Pipelines (KFP from here on) is an orchestration platform that defines and runs ML workflows as a **DAG (Directed Acyclic Graph)**. You declare the flow of "load data → preprocess → train → evaluate" in code, and each step runs as an independent container (pod).

```
┌─────────────────────────────────────────────────────────────────┐
│                    Kubeflow Pipelines                            │
│                                                                  │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐       │
│  │   Pipeline   │───▶│ Argo Workflow │───▶│   Pods       │       │
│  │   Compiler   │    │  Controller   │    │ (Components) │       │
│  └──────────────┘    └──────────────┘    └──────────────┘       │
│         │                    │                   │               │
│         ▼                    ▼                   ▼               │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐       │
│  │   Pipeline   │    │   Metadata   │    │   Artifact   │       │
│  │   Store (DB) │    │    Store     │    │    Store     │       │
│  └──────────────┘    └──────────────┘    └──────────────┘       │
│                                                                  │
│  ┌──────────────────────────────────────────────────────┐       │
│  │                    Pipeline UI                        │       │
│  └──────────────────────────────────────────────────────┘       │
└─────────────────────────────────────────────────────────────────┘
```

The engine inside KFP is **Argo Workflows**. Argo Workflows itself is a general-purpose workflow engine, and KFP adds ML-specific abstractions on top of it. If you have operated Argo Workflows or ArgoCD before, the infrastructure layer of KFP will feel familiar.

| Argo Workflows | Kubeflow Pipelines |
|----------------|-------------------|
| General-purpose workflow engine | Specialized for ML workflows |
| Written directly in YAML | Python SDK (`kfp`) |
| Simple execution tracking | Automatic Artifact/Metadata tracking |
| - | Experiment comparison UI |

### Four core concepts

There are four concepts to know when you first pick up KFP.

**Pipeline**: The full DAG of an ML workflow. You define it with the Python SDK, it compiles to YAML, and that YAML is turned into an Argo Workflow.

**Component**: A single step of a Pipeline. Each Component runs as an independent container (pod) and has a defined input/output interface, so it can be reused in other Pipelines.

**Run**: An execution instance of a Pipeline. It is the result of running a Pipeline with a specific set of parameters, and you can monitor and compare Runs in the UI.

**Experiment**: A logical group of Runs. It lets you manage experiments such as "which is better, learning_rate=0.01 or 0.001?" in an organized way.

### From MinIO to SeaweedFS

KFP 2.15.0 has one change worth noting. The artifact store was **switched from MinIO to SeaweedFS**.

SeaweedFS is a lightweight object store that provides an S3-compatible API while using less memory than MinIO. Data passed between Pipeline Components (Dataset, Model, Metrics, and so on) goes through this artifact storage. When Component A saves training data as a CSV, it is uploaded to SeaweedFS, and Component B downloads it from there to use it.

## Installing Kubeflow Pipelines on k3s

### Environment

- **OS**: WSL2 + AlmaLinux 9.6
- **K8s**: k3s v1.34.3
- **Memory**: 24GB (allocated to WSL)
- **Existing infrastructure**: Istio service mesh already set up

### Installation

KFP Standalone is installed from kustomize manifests.

```bash
export PIPELINE_VERSION=2.15.0

# 1. Cluster-scoped resources (CRDs, etc.)
kubectl apply -k \
  "github.com/kubeflow/pipelines/manifests/kustomize/cluster-scoped-resources?ref=$PIPELINE_VERSION"

# Wait until the CRD is registered
kubectl wait --for condition=established --timeout=60s crd/applications.app.k8s.io

# 2. Install KFP itself (dev profile)
kubectl apply -k \
  "github.com/kubeflow/pipelines/manifests/kustomize/env/dev?ref=$PIPELINE_VERSION"
```

`env/dev` is a lightweight development profile with the GCP-only components removed. It is enough for a local environment.

Once installation finishes, 12 or more pods come up in the `kubeflow` namespace.

```
$ kubectl get pods -n kubeflow

cache-deployer-deployment-...       Running
cache-server-...                    Running
controller-manager-...              Running
metadata-envoy-deployment-...       Running
metadata-grpc-deployment-...        Running
metadata-writer-...                 Running
ml-pipeline-...                     Running
ml-pipeline-persistenceagent-...    Running
ml-pipeline-scheduledworkflow-...   Running
ml-pipeline-ui-...                  Running
ml-pipeline-viewer-crd-...          Running
ml-pipeline-visualizationserver-... Running
mysql-...                           Running
seaweedfs-...                       Running
```

In practice, though, it does not go cleanly on the first try. Here are the problems I ran into.

### Troubleshooting 1: metadata-grpc CrashLoopBackOff

Right after installation, the `metadata-grpc-deployment` pod went into CrashLoopBackOff.

```
MySQL database was not initialized
```

**Cause**: The MySQL 8.4 pod was Running, but metadata-grpc tried to connect while schema creation and permission setup were still in progress inside it. This is the common "startup order between services" problem in Kubernetes.

**Fix**: Restarting metadata-grpc after MySQL finishes initializing brings it back to normal.

```bash
# After confirming "ready for connections" in the MySQL logs
kubectl rollout restart deployment/metadata-grpc-deployment -n kubeflow
```

In production I would prevent this up front with an Init Container or a readiness probe, but for a local exercise this is enough.

### Troubleshooting 2: proxy-agent tries to reach the GCP metadata server

```
Get "http://metadata.google.internal/...": dial tcp: lookup metadata.google.internal: no such host
```

A pod called `proxy-agent` was trying to reach the GCP metadata server and failing. As the name suggests, it is a component meant only for GCP environments. It is not needed on local k3s, so you can simply scale it down to zero.

```bash
kubectl scale deployment proxy-agent -n kubeflow --replicas=0
```

## Writing and running an ML pipeline

### Defining a Pipeline with the Python SDK

Now for an actual pipeline. It uses the `@dsl.component` and `@dsl.pipeline` decorators from the KFP SDK (v2). It is a four-step pipeline that trains a simple classification model on the Iris dataset.

First, the Component that loads the data.

```python
from kfp import dsl, compiler
from kfp.dsl import Input, Output, Dataset, Model, Metrics


@dsl.component(
    base_image="python:3.12-slim",
    packages_to_install=["pandas", "scikit-learn"]
)
def load_data(output_data: Output[Dataset]):
    """Load the data"""
    import pandas as pd
    from sklearn.datasets import load_iris

    iris = load_iris(as_frame=True)
    df = iris.frame
    df.to_csv(output_data.path, index=False)
    output_data.metadata["num_samples"] = len(df)
    output_data.metadata["num_features"] = len(iris.feature_names)
    print(f"Loaded {len(df)} samples with {len(iris.feature_names)} features")
```

`Output[Dataset]` is the key part here. KFP assigns a SeaweedFS path automatically and passes it to the next Component's `Input[Dataset]`. The developer does not have to manage storage paths by hand.

The preprocessing Component takes one input and produces two outputs (train/test).

```python
@dsl.component(
    base_image="python:3.12-slim",
    packages_to_install=["pandas", "scikit-learn"]
)
def preprocess_data(
    input_data: Input[Dataset],
    train_data: Output[Dataset],
    test_data: Output[Dataset],
    test_size: float = 0.2,
):
    """Split into train/test"""
    import pandas as pd
    from sklearn.model_selection import train_test_split

    df = pd.read_csv(input_data.path)
    X = df.drop("target", axis=1)
    y = df["target"]

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=test_size, random_state=42
    )

    train_df = pd.concat([X_train, y_train], axis=1)
    test_df = pd.concat([X_test, y_test], axis=1)
    train_df.to_csv(train_data.path, index=False)
    test_df.to_csv(test_data.path, index=False)

    train_data.metadata["num_samples"] = len(train_df)
    test_data.metadata["num_samples"] = len(test_df)
```

The training Component uses `joblib` to serialize the model. It is the serialization method scikit-learn officially recommends.

```python
@dsl.component(
    base_image="python:3.12-slim",
    packages_to_install=["pandas", "scikit-learn", "joblib"]
)
def train_model(
    train_data: Input[Dataset],
    model_output: Output[Model],
    learning_rate: float = 0.01,
    max_iter: int = 200,
):
    """Train LogisticRegression"""
    import pandas as pd
    import joblib
    from sklearn.linear_model import LogisticRegression

    df = pd.read_csv(train_data.path)
    X = df.drop("target", axis=1)
    y = df["target"]

    model = LogisticRegression(
        C=1 / learning_rate, max_iter=max_iter, random_state=42
    )
    model.fit(X, y)
    joblib.dump(model, model_output.path)

    train_acc = model.score(X, y)
    model_output.metadata["train_accuracy"] = float(train_acc)
    model_output.metadata["framework"] = "sklearn"
```

The evaluation Component uses `Output[Metrics]` to record accuracy, precision, and recall. These metrics are visualized in the KFP UI.

```python
@dsl.component(
    base_image="python:3.12-slim",
    packages_to_install=["pandas", "scikit-learn", "joblib"]
)
def evaluate_model(
    model_input: Input[Model],
    test_data: Input[Dataset],
    metrics_output: Output[Metrics],
) -> float:
    """Evaluate accuracy, precision, and recall"""
    import pandas as pd
    import joblib
    from sklearn.metrics import accuracy_score, precision_score, recall_score

    model = joblib.load(model_input.path)
    df = pd.read_csv(test_data.path)
    X = df.drop("target", axis=1)
    y = df["target"]
    y_pred = model.predict(X)

    accuracy = accuracy_score(y, y_pred)
    precision = precision_score(y, y_pred, average="weighted")
    recall = recall_score(y, y_pred, average="weighted")

    metrics_output.log_metric("accuracy", float(accuracy))
    metrics_output.log_metric("precision", float(precision))
    metrics_output.log_metric("recall", float(recall))
    return float(accuracy)
```

Finally, define the Pipeline and wire the Components together.

```python
@dsl.pipeline(
    name="Simple ML Pipeline",
    description="Iris classification: load → preprocess → train → evaluate",
)
def simple_ml_pipeline(
    learning_rate: float = 0.01,
    test_size: float = 0.2,
    max_iter: int = 200,
):
    load_task = load_data()

    preprocess_task = preprocess_data(
        input_data=load_task.outputs["output_data"],
        test_size=test_size,
    )

    train_task = train_model(
        train_data=preprocess_task.outputs["train_data"],
        learning_rate=learning_rate,
        max_iter=max_iter,
    )

    evaluate_model(
        model_input=train_task.outputs["model_output"],
        test_data=preprocess_task.outputs["test_data"],
    )
```

The DAG dependency is set up automatically just by `preprocess_task` referencing `load_task.outputs["output_data"]`. KFP analyzes these relationships and guarantees the correct execution order.

### Compiling and submitting

```python
if __name__ == "__main__":
    # Compile to YAML (generates the Argo Workflow YAML)
    compiler.Compiler().compile(simple_ml_pipeline, "simple_ml_pipeline.yaml")

    # Submit directly through the KFP API
    import kfp
    client = kfp.Client(host="http://localhost:8888")

    run = client.create_run_from_pipeline_func(
        simple_ml_pipeline,
        arguments={"learning_rate": 0.01, "test_size": 0.2, "max_iter": 200},
        experiment_name="ml-interview-prep",
    )
    print(f"Run URL: http://localhost:8080/#/runs/details/{run.run_id}")
```

### What happens internally after submission

Once the Pipeline is submitted, the following flow runs internally.

```
Python Pipeline definition
       │
       ▼ (kfp compiler)
Argo Workflow YAML
       │
       ▼ (KFP API Server)
Argo Workflow CR created
       │
       ▼ (Argo Workflow Controller)
Pod created per Component
       │
       ├── load_data Pod
       │     └── Run → upload Output to SeaweedFS
       │
       ├── preprocess_data Pod (after load_data completes)
       │     └── Download Input from SeaweedFS → run → upload Output
       │
       ├── train_model Pod (after preprocess completes)
       │     └── Download train_data → train → upload model
       │
       └── evaluate_model Pod (after train completes)
             └── Download model + test_data → evaluate → record metrics
```

Each Component pod runs a **main** container that executes the user code, together with a **launcher** sidecar that handles uploading data to and downloading data from SeaweedFS. The developer does not need to know about this complexity. Declaring `Input[Dataset]` and `Output[Dataset]` is all it takes, and KFP handles the rest.

### Troubleshooting 3: argoexec runAsNonRoot error

When I submitted the Pipeline, the pod did not start.

```
container has runAsNonRoot and image will run as root
```

**Cause**: The security policy of k3s v1.34 conflicted with the Argo Workflow executor (`argoexec:v3.7.3`). argoexec has to run as root, but the pod's securityContext was rejecting that.

**Fix**: Override the executor's securityContext in workflow-controller-configmap.

```bash
kubectl patch configmap workflow-controller-configmap -n kubeflow \
  --type merge \
  -p '{"data": {"executor": "imagePullPolicy: IfNotPresent\nsecurityContext:\n  runAsNonRoot: false\n  runAsUser: 0\n"}}'

kubectl rollout restart deployment/workflow-controller -n kubeflow
```

### Troubleshooting 4: SeaweedFS S3 port mapping problem

I ran it again, and this time the launcher failed with a timeout.

```
dial tcp 10.43.x.x:9000: i/o timeout
```

**Cause**: The launcher tried to reach SeaweedFS over the S3 protocol (port 9000), but the SeaweedFS Service had no port 9000 defined. The actual S3 API was running on port 8333. A compatibility Service called `minio-service` was doing the 9000→8333 mapping, but the launcher was using the hostname `seaweedfs`, so that mapping never applied.

This looks like a compatibility issue from the MinIO→SeaweedFS transition period in KFP 2.x.

**Fix**: Add a port 9000→8333 mapping to the SeaweedFS Service.

```bash
kubectl patch svc seaweedfs -n kubeflow --type='json' \
  -p='[{"op": "add", "path": "/spec/ports/-",
        "value": {"name": "s3-compat", "port": 9000,
                  "protocol": "TCP", "targetPort": 8333}}]'
```

### Run results

With all of these issues resolved, running it again completes the pipeline successfully.

```
load_data     → 150 samples, 4 features
preprocess    → Train: 120, Test: 30
train_model   → Train accuracy: 0.9750
evaluate      → Accuracy: 1.0000, Precision: 1.0000, Recall: 1.0000
```

In the KFP UI (http://localhost:8080) you can see the DAG visualization, the logs of each Component, and the Artifacts (Dataset, Model, Metrics).

## KServe: serverless model serving

### What KServe does

So far I have **trained** a model with Kubeflow Pipelines. Now it is time to **serve** the trained model. KServe manages model deployment, autoscaling, and Canary deployment declaratively through a single CRD called `InferenceService`.

```
┌─────────────────────────────────────────────────────────────────────┐
│                        InferenceService                              │
│                                                                      │
│  ┌───────────────┐    ┌───────────────┐    ┌───────────────┐        │
│  │  Transformer  │───▶│   Predictor   │───▶│   Explainer   │        │
│  │  (preprocess) │    │  (inference)  │    │  (explain)    │        │
│  └───────────────┘    └───────────────┘    └───────────────┘        │
│                                                                      │
│                       Knative Serving                                │
│                 (Autoscaling, Revision, Traffic Split)               │
│                                                                      │
│                       Istio Service Mesh                             │
│                   (Ingress, mTLS, Routing)                           │
└─────────────────────────────────────────────────────────────────────┘
```

An InferenceService can have three components.
- **Predictor**: The core inference logic (required)
- **Transformer**: Preprocessing/postprocessing (optional)
- **Explainer**: Model explanation (optional)

In most cases only the Predictor is used.

### Built-in Serving Runtimes

KServe ships with runtimes for the major ML frameworks. You only specify the framework name in `modelFormat`, and the appropriate `ClusterServingRuntime` is matched automatically.

| Runtime | Purpose |
|---------|------|
| **kserve-sklearnserver** | Scikit-learn models |
| **kserve-lgbserver** | LightGBM |
| **kserve-xgbserver** | XGBoost |
| **kserve-pytorchserver** | PyTorch (based on TorchServe) |
| **kserve-tritonserver** | NVIDIA Triton (multi-framework) |
| **kserve-huggingfaceserver** | HuggingFace Transformers |

### Installing KServe on k3s

KServe has to be installed in dependency order, which is cert-manager → Knative Serving → KServe.

```bash
# 1. cert-manager (manages TLS certificates for the Webhook)
kubectl apply -f \
  https://github.com/cert-manager/cert-manager/releases/download/v1.17.1/cert-manager.yaml
kubectl wait --for=condition=Available deployment --all -n cert-manager --timeout=120s

# 2. Knative Serving (serverless platform)
kubectl apply -f \
  https://github.com/knative/serving/releases/download/knative-v1.17.0/serving-crds.yaml
kubectl apply -f \
  https://github.com/knative/serving/releases/download/knative-v1.17.0/serving-core.yaml

# Knative + Istio networking integration
kubectl apply -f \
  https://github.com/knative/net-istio/releases/download/knative-v1.17.0/net-istio.yaml

# 3. KServe itself
kubectl apply -f \
  https://github.com/kserve/kserve/releases/download/v0.15.1/kserve.yaml
kubectl wait --for=condition=Available \
  deployment/kserve-controller-manager -n kserve --timeout=120s

# Register the ClusterServingRuntimes (sklearn, pytorch, triton, etc.)
kubectl apply -f \
  https://github.com/kserve/kserve/releases/download/v0.15.1/kserve-cluster-resources.yaml
```

One thing to watch out for is that applying `kserve-cluster-resources.yaml` can **fail because the webhook is not ready yet**. Retrying after the KServe controller pod is fully Running works.

### Deploying an InferenceService

Next I serve an sklearn Iris model, using the official KServe example model.

```yaml
apiVersion: serving.kserve.io/v1beta1
kind: InferenceService
metadata:
  name: sklearn-iris
  namespace: default
spec:
  predictor:
    model:
      modelFormat:
        name: sklearn
      storageUri: "gs://kfserving-examples/models/sklearn/1.0/model"
      resources:
        requests:
          cpu: 100m
          memory: 256Mi
        limits:
          cpu: 500m
          memory: 512Mi
```

The YAML is very short. When you put the model path in `storageUri`, KServe's **Storage Initializer** Init Container downloads the model automatically. It supports a range of storage backends, including S3, GCS, Azure Blob, PVC, and HTTP.

```bash
kubectl apply -f sklearn-iris-isvc.yaml

# Check the status
kubectl get inferenceservice sklearn-iris

NAME           URL                                             READY   LATEST   AGE
sklearn-iris   http://sklearn-iris.default.svc.cluster.local   True    100      2m
```

Once it shows `READY: True`, the service is ready to serve.

### Sending an inference request

```bash
kubectl run curl-test --rm -i --restart=Never --image=curlimages/curl -- \
  curl -s -X POST \
  http://sklearn-iris-predictor.default.svc.cluster.local/v1/models/sklearn-iris:predict \
  -H "Content-Type: application/json" \
  -d '{"instances": [[6.8, 2.8, 4.8, 1.4], [6.0, 3.4, 4.5, 1.6]]}'
```

```json
{"predictions": [1, 1]}
```

Both were correctly classified as class 1 (Versicolor) of the Iris dataset.

### What happens behind a single kubectl apply

When you apply the InferenceService YAML, quite a lot of work happens automatically under the hood.

```
InferenceService CR created
       │
       ▼ (KServe Controller)
Knative Service created
       │
       ├── Storage Initializer (Init Container)
       │     └── Download the model from storageUri
       │
       ├── Predictor Container (kserve-sklearnserver)
       │     └── Load the model → start the HTTP server
       │
       ▼ (Knative Serving)
Revision created + Autoscaler configured
       │
       ▼ (Istio)
VirtualService + Gateway configured automatically
       │
       ▼
Ready to receive inference requests
```

When you deploy vLLM directly as a Deployment, you have to set all of this up by hand (Deployment → Service → HPA → Istio VirtualService). KServe abstracts the whole thing into a single InferenceService.

## KServe vs. deploying vLLM directly

Having seen how convenient KServe is, you might think, "So why not always use KServe?" The short answer is that **it depends on the situation**.

| Aspect | KServe | Direct vLLM deployment |
|------|--------|---------------|
| **Infrastructure complexity** | High (Knative and Istio required) | Low (basic K8s resources) |
| **Resource overhead** | ~2Gi of additional memory | None |
| **Deployment declaration** | InferenceService CRD | Deployment + Service |
| **Canary deployment** | Built in (canaryTrafficPercent) | Configure Istio VirtualService yourself |
| **Autoscaling** | Knative KPA (concurrency-based) | K8s HPA (custom metrics) |
| **Scale-to-zero** | Supported | Not supported (HPA min=1) |
| **vLLM parameters** | Limited (requires modifying the Runtime) | Full control |

### When direct vLLM deployment fits

In an environment with heavy traffic and strict SLAs, deploying vLLM directly has the advantage. You get full control over fine-grained parameters such as `tensor_parallel_size`, `chunked_prefill`, `prefix_caching`, and `speculative_decoding`, and you can minimize latency without Knative/KServe in the path.

### When KServe fits

KServe is a good fit when you need to manage a variety of models (sklearn, pytorch, triton, and so on) in one place, when you want to cut costs in a development environment with Scale-to-zero, or when you need a standardized MLOps pipeline.

### A realistic approach

In practice a **hybrid approach** is common. The core LLM is deployed directly with vLLM to maximize performance, while auxiliary models (classification, embedding, scoring, and so on) are managed with KServe for operational convenience.

## Scale-to-zero and GPU models

**Scale-to-zero** is one of KServe's signature features, so it deserves a bit more discussion.

Knative Serving scales pods down to zero when there are no requests and creates them automatically when a request arrives.

```
No requests: 0 Pods (zero cost)
       │
       ▼ (request arrives)
Activator buffers the request and waits
       │
       ▼ (Autoscaler creates a Pod)
Pod starts → model loads → request is handled
       │
       ▼ (no requests for a while)
Scaled down to 0 Pods
```

It is an attractive feature, but **it calls for caution with GPU models**. For a large LLM, the cold start takes tens of seconds to several minutes just to load the model into GPU memory.

In production, a realistic configuration looks like this.

```yaml
metadata:
  annotations:
    autoscaling.knative.dev/minScale: "1"    # Always keep at least 1 Pod
    autoscaling.knative.dev/maxScale: "5"    # Scale out to at most 5
    autoscaling.knative.dev/target: "10"     # Scale based on 10 concurrent requests
```

If you need to optimize cost, proper instance sizing, time-of-day scheduling (scaling down outside business hours), or spot instances are more effective than Scale-to-zero.

## Closing thoughts

I installed Kubeflow Pipelines and KServe on k3s under WSL2 and went through one full cycle, from running an ML pipeline to serving a model.

Here is the summary.

**Kubeflow Pipelines** abstracts ML workflows with a Python SDK on top of Argo Workflows. It automates data passing between Components, metadata tracking, and experiment comparison, so the developer can focus only on the business logic of each Component.

**KServe** manages model serving declaratively on top of Knative Serving + Istio. A single InferenceService YAML covers model deployment, autoscaling, and Canary deployment, and it supports a range of ML frameworks through Built-in Runtimes.

Both components are designed **around Kubernetes CRDs**, so they integrate naturally with existing Kubernetes infrastructure (Istio, Prometheus, ArgoCD, and so on). If you already operate Kubernetes, extending it into an ML platform is relatively easy.

The problems I hit during installation (MySQL initialization order, SeaweedFS port mapping, the Argo executor securityContext) are typical of Kubernetes-based platforms. Reading the error messages carefully and understanding the dependencies between components resolves most of them.

Once you understand these two components, the whole "training → serving" picture of the ML lifecycle starts to come into view. Kubeflow Pipelines orchestrates training, KServe handles serving, and a Model Registry connects the two. That is the typical pattern of a modern ML platform.

```
Data ──▶ Kubeflow Pipelines ──▶ Model Registry ──▶ KServe ──▶ Inference requests
         (training pipeline)    (model store)  (model serving)
```
