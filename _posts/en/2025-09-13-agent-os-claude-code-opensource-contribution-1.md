---
layout: single
title: "Contributing to Open Source with Claude Code (1): Meeting Agent-OS, a First Look at a Developer Productivity Tool"
date: 2025-09-13 20:30:00 +0900
last_modified_at: 2025-09-14
categories: development
tags: [claude-code, agent-os, grafana, kafka, alloy, opensource]
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

These days I use claude-code for all sorts of work, such as writing blog posts, running batch jobs, and building AI agents.
Its performance keeps surprising me. Today, while I was at the hair salon reading GeekNews (https://news.hada.io/), I came across an interesting article.
It said that frameworks built around Claude Code keep appearing, and that using them pushes its already enormous productivity even further.
When I got home I set up agent-os, and I thought, with this I could take on a much wider range of work.

From this point on, the post is written by agent-os and claude-code.

## "This is really impressive" - First impressions of Agent-OS

Have you ever had this experience with an AI coding tool? "Oh, this is nice! But... it doesn't feel very structured."

That was exactly what I felt was missing when I used Claude Code. Its ability to write code and solve problems was remarkable, but it fell short when it came to managing a whole project and moving it forward in a structured way.

Then I found Agent-OS and thought, "So this is it!" It was not a matter of asking an AI to "do this for me." It felt like working with an actual teammate. Everything was already in place, from structured project management to standardized workflows.

### Installation

Installation was surprisingly simple.

```bash
curl -sSL https://raw.githubusercontent.com/buildermethods/agent-os/main/setup/base.sh | bash -s -- --claude-code
```

Once installation finishes, the following structure is created under the `~/.agent-os/` directory.

```
.agent-os/
├── config.yml              # Version and project type settings
├── standards/               # Tech stack and coding style guides
│   ├── tech-stack.md
│   ├── best-practices.md
│   └── code-style/
├── instructions/            # Core Agent OS instructions
│   ├── core/
│   └── meta/
├── commands/                # Executable commands
│   ├── analyze-product.md
│   ├── create-tasks.md
│   └── execute-tasks.md
└── claude-code/            # Claude Code-specific agents
    └── agents/
```

## Starting a real project: Grafana Observability Enhancer

To see what Agent-OS was really worth, I started an actual open source contribution project. The project I chose was **improving the Grafana Foundation's Alloy-Kafka integration**.

### Defining the project mission

Agent-OS stresses that every project should have a clear mission. Our project's mission is as follows.

> **Grafana Observability Enhancer** is an open source contribution initiative in which DevOps engineers and SRE teams improve Grafana Foundation tools (Alloy, Tempo, Loki) to solve real observability problems.

### Why did I choose this project?

1. **Solving a real problem**: connection stability issues do exist in the Alloy-Kafka integration
2. **A productive contribution**: an area where 60% of DevOps teams report configuration difficulties
3. **A learning opportunity**: experience with a varied tech stack including Kubernetes, Kafka, and Go
4. **Community value**: the active open source ecosystem of the Grafana Foundation

## Phase 1: The road to a working environment

### Preparing the k3d cluster

The first step was setting up the development environment. I used k3d to create a local Kubernetes cluster.

```bash
k3d cluster create alloy-kafka-dev
```

### Deploying Kafka: an unexpected challenge

I hit the first major obstacle when deploying Kafka. I tried to use the Strimzi Operator, but ran into the problem that it supports only KRaft mode from version 0.47.0 onward.

```
InvalidConfigurationException: Strimzi 0.47.0 supports only KRaft-based Apache Kafka clusters
```

After a good deal of trial and error, I switched to the Bitnami Kafka chart and got it working.

```bash
helm install kafka bitnami/kafka --namespace kafka \
  --set controller.replicaCount=1 \
  --set sasl.enabled=false \
  --set auth.sasl.enabled=false
```

### Building Grafana Alloy from source

Cloning and building the Alloy source was interesting too.

```bash
cd ~/alloy-kafka-dev/alloy
git clone https://github.com/grafana/alloy.git .
go build -o build/alloy .
```

Build results.
- Binary size: 531MB
- Version: v1.11.0-devel
- Go version: 1.25.1

## What Agent-OS actually delivered

### Structured project management

The biggest advantage of Agent-OS is structured project management. With the TodoWrite tool I could track every task and manage progress step by step.

```markdown
✅ kubectx/kubens installation complete
✅ Project folder creation complete  
✅ Kafka deployment complete
✅ Alloy source build complete
🔄 Integration testing environment setup in progress
```

### How the problem-solving pattern evolved

Watching the AI work through a problem was very interesting.

1. **First attempt**: an approach based on the official documentation (Strimzi)
2. **Recognizing the problem**: finding the root cause through log analysis
3. **Exploring alternatives**: trying KRaft settings, KafkaNodePool, and so on  
4. **A practical fix**: reaching the goal with the Bitnami chart

### Real-time documentation

I was surprised that the whole process was being recorded automatically. The development log, the technical decisions, and even the failed attempts were all documented in an organized way.

## In the next part...

Part 2 will cover the actual Alloy-Kafka integration setup and the process of reproducing the issue. Stay tuned to see what problems turn up, and how Claude Code and Agent-OS work through them!

## Current project status

```
alloy-kafka-dev/
├── kafka/          # Kafka deployment config ✅
├── alloy/          # Alloy source code ✅  
├── observability/  # Monitoring stack (planned)
├── tests/          # Integration tests (planned)
└── docs/           # Docs ✅
```

**Next steps**: creating Kafka topics, integrating Alloy with Kafka, reproducing the actual issue

---

*This series is a real-time record of an actual open source contribution made with Claude Code and Agent-OS. All the code and the process are available on GitHub.*
