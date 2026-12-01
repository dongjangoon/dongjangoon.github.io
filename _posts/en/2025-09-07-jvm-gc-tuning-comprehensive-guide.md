---
layout: single
title: "JVM Settings and GC Tuning Notes"
date: 2025-09-07 13:00:00 +0000
last_modified_at: 2025-09-14
categories: development
tags: [jvm, gc, garbage-collection, java-tuning, parallel-gc, g1-gc, cms-gc, memory-management]
excerpt: "A practical guide to JVM settings and garbage collection tuning for Java application performance, with configuration examples from real projects."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

Two of the factors that most affect the performance of a Java application are its **JVM (Java Virtual Machine) settings** and its **garbage collection (GC) tuning**. 

In this post I go through JVM configurations used in real production environments, then look at the characteristics of each GC algorithm and how to choose between them.

## JVM settings from real projects

### Example 1: a traditional server environment (Project A)

```bash
#!/bin/bash

export SPRING_BOOT_PROFILE=dev

export JVM_HEAP_SIZE=1024
export JVM_METASPACE_SIZE=512

JVM_OPTS="${JVM_OPTS} -XX:MaxMetaspaceSize=${JVM_METASPACE_SIZE}m"
JVM_OPTS="${JVM_OPTS} -XX:+UseParallelGC"

# Disable the GC's adaptive sizing policy
# The developer controls the sizes of the heap areas explicitly
JVM_OPTS="${JVM_OPTS} -XX:-UseAdaptiveSizePolicy"

# When an explicit GC call (System.gc()) happens, run it as a concurrent GC
JVM_OPTS="${JVM_OPTS} -XX:+ExplicitGCInvokesConcurrent"

# Create a heap dump file automatically when an OutOfMemoryError occurs
JVM_OPTS="${JVM_OPTS} -XX:+HeapDumpOnOutOfMemoryError"

# GC logging (commented out)
#JVM_OPTS="${JVM_OPTS} -verbose:gc"
#JVM_OPTS="${JVM_OPTS} -XX:+PrintGCDetails"

java $JVM_OPTS -Dspring.profiles.active=${SPRING_BOOT_PROFILE} -jar app.jar
```

**Key characteristics**
- **Fixed-size heap**: a clear memory limit
- **Parallel GC**: suited to batch jobs where high throughput matters
- **Developer control**: predictable behavior because adaptive sizing is disabled

### Example 2: a container environment (Project B)

```bash
#!/bin/sh

# Set the initial and maximum heap to 80% of the memory allocated to the container
# This is the approach for managing memory in a container environment
JAVA_OPTS="${JAVA_OPTS} -XX:InitialRAMPercentage=80.0 -XX:MaxRAMPercentage=80.0"

# Limit the maximum metaspace size to 256MB
# Prevents memory leaks from class metadata
JAVA_OPTS="${JAVA_OPTS} -XX:MaxMetaspaceSize=256m"

# Make the random number generator used for cryptographic work use /dev/urandom
# Instead of /dev/random, to avoid blocking when the entropy pool is exhausted
JAVA_OPTS="${JAVA_OPTS} -Djava.security.egd=file:/dev/./urandom"

# Disable Spring Boot's background pre-initialization feature
JAVA_OPTS="${JAVA_OPTS} -Dspring.backgroundpreinitializer.ignore=true"

# Set GC logging to debug level and write it to /var/log/app/gc.log
JAVA_OPTS="${JAVA_OPTS} -Xlog:gc*=debug:file=/var/log/app/gc.log:time,level,tags"

exec java ${JAVA_OPTS} -jar /app/boot.jar
```

**Key characteristics**
- **Container-optimized**: heap size is set as a percentage of the allocated memory
- **Startup time optimization**: the random number generator and background initialization settings
- **More logging**: detailed GC logs are collected

## Spring Boot background pre-initialization

### How it works

1. **When the application starts, it creates a separate background thread**
2. **That thread initializes some Spring components (e.g. validators, message converters) ahead of time, in parallel with the main application startup**
3. **When the main application needs those components, they are already initialized, so overall startup time is shorter**

### Pros and cons

**Pros**
- Better CPU usage on multi-core systems
- Shorter overall application startup time

**Cons**
- Memory usage increases in some (resource-constrained) environments
- Problems such as thread contention or deadlocks can occur in certain situations

**Why it is disabled**
In container environments, stability and predictable behavior matter more, so it is often disabled.

## Comparing garbage collection algorithms

### 1. Parallel GC (throughput first)

**Characteristics**
- **The default GC in JDK 8**
- Uses multiple threads to do the collection work in parallel
- Works as a **stop-the-world (STW)** collector, so all application threads are paused during collection

**Pros**
- **High throughput**: overall throughput is excellent
- **Efficient on multi-core CPUs**: makes full use of CPU resources
- **High memory utilization**: uses heap space efficiently

**Cons**
- **Long pause times**: responsiveness suffers because of STW pauses

**Usage example**
```bash
JVM_OPTS="${JVM_OPTS} -XX:+UseParallelGC"
JVM_OPTS="${JVM_OPTS} -XX:-UseAdaptiveSizePolicy"  # Disable the sizing policy
```

### 2. Concurrent Mark Sweep GC (CMS, response time first)

**Characteristics**
- **Does most of the garbage collection work concurrently with the running application**
- Deprecated since JDK 9 and **removed in JDK 14**

**Pros**
- **Short pause times**: suited to applications where responsiveness matters

**Cons**
- **Uses more CPU resources**: overhead from concurrent collection
- **Memory fragmentation**: there is no compaction phase

### 3. Garbage-First GC (G1 GC)

**Characteristics**
- **The default GC in JDK 9 and later**
- **Divides the heap into equally sized regions and manages it region by region**
- Collects the regions with the most garbage first
- Some work runs concurrently and some runs in STW pauses

**Pros**
- **Predictable pause times**: a target can be set with the `-XX:MaxGCPauseMillis` option
- **Efficient on large heaps too**: performs very well in environments with a lot of memory
- **Prevents fragmentation through compaction**: better memory efficiency

**Cons**
- **Extra memory overhead**: metadata for managing regions
- **Inefficient on very small heaps**: the overhead is relatively large

**Configuration example**
```bash
# Enable G1 GC and set the target pause time
-XX:+UseG1GC
-XX:MaxGCPauseMillis=200
```

## Guidelines for choosing a GC

### 1. Choosing by application characteristics

| Application type | Recommended GC | Reason |
|---|---|---|
| **Batch processing** | Parallel GC | High throughput matters, pause time matters less |
| **Web application** | G1 GC | Needs predictable response times |
| **Real-time service** | G1 GC or ZGC | Requires very short pause times |
| **Microservice** | G1 GC | Adapts to varied memory usage patterns |

### 2. Choosing by heap size

- **< 100MB**: Serial GC or Parallel GC
- **100MB ~ 4GB**: Parallel GC or G1 GC
- **4GB+**: G1 GC or ZGC

### 3. Defaults by JDK version

- **JDK 8**: Parallel GC
- **JDK 9+**: G1 GC

## A practical JVM tuning checklist

### 1. Memory settings

```bash
# Heap memory settings (recommended: 70-80% of physical memory)
-Xms4g -Xmx4g  # or
-XX:InitialRAMPercentage=70.0 -XX:MaxRAMPercentage=70.0

# Metaspace settings (class metadata)
-XX:MaxMetaspaceSize=256m

# Direct memory settings (if needed)
-XX:MaxDirectMemorySize=1g
```

### 2. GC settings

```bash
# G1 GC configuration example
-XX:+UseG1GC
-XX:MaxGCPauseMillis=200
-XX:G1HeapRegionSize=16m

# Parallel GC configuration example
-XX:+UseParallelGC
-XX:ParallelGCThreads=4
```

### 3. Debugging and monitoring

```bash
# Generate heap dumps
-XX:+HeapDumpOnOutOfMemoryError
-XX:HeapDumpPath=/var/log/app/heapdumps/

# GC logging (JDK 11+)
-Xlog:gc*:gc.log:time,tags

# JFR (Java Flight Recorder)
-XX:+FlightRecorder
-XX:StartFlightRecording=duration=60s,filename=app.jfr
```

### 4. Performance optimization

```bash
# String deduplication (G1 GC)
-XX:+UseStringDeduplication

# Use large pages (better memory access performance)
-XX:+UseLargePages

# Compiler optimizations
-XX:+UseCompressedOops
-XX:+UseCompressedClassPointers
```

## Monitoring and analysis tools

### 1. GC log analysis
```bash
# GC log format (G1 GC example)
[2025-09-07T10:30:15.123+0000][gc] GC(123) Pause Young (Normal) 45M->32M(512M) 12.456ms
```

### 2. Recommended tools
- **GCViewer**: GC log visualization
- **VisualVM**: JVM monitoring and profiling
- **JProfiler**: a commercial profiler
- **Grafana + Micrometer**: real-time monitoring

### 3. Key metrics
- **Throughput**: application run time as a share of total time
- **Latency**: GC pause time
- **Footprint**: memory usage

## Practical tips and caveats

### 1. Things to watch in container environments
```bash
# Setting that makes the JVM aware of container memory
-XX:+UseContainerSupport  # Default in JDK 10+

# Percentage-based memory settings are recommended
-XX:MaxRAMPercentage=70.0
```

### 2. Considerations for performance testing
- **Warm-up**: give the JIT compiler time to optimize
- **Stabilization**: keep the load running for long enough
- **Varied scenarios**: test with different memory usage patterns

### 3. Checks before a production deployment
- [ ] Memory leak test
- [ ] Long-running load test
- [ ] GC log analysis
- [ ] OOM scenario test

## Conclusion

JVM tuning and GC selection have to weigh the application's **characteristics**, **environment**, and **requirements** together.

### Key points

1. **Understand the application's characteristics**: throughput vs. responsiveness
2. **Consider the environment**: containers, physical servers, cloud
3. **Monitor continuously**: adjust based on real operational data
4. **Optimize in stages**: start from the default settings and improve gradually

For modern Java applications, **G1 GC** is the most balanced choice, and in container environments I recommend **percentage-based memory settings**. 

What matters most is to keep improving through **measurement and analysis in the actual production environment**.
