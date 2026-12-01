---
layout: single
title: "Linux systemd: Understanding the Core of Process Management"
date: 2026-01-27 10:00:00 +0900
last_modified_at: 2026-01-29
categories: linux
tags: [linux, systemd, process, init, daemon, cgroups, service-management]
excerpt: "How does a process started from a terminal differ from a service registered with systemd? This post walks through systemd, the heart of Linux, and the core concepts of process management."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

When you run an application on a server, what is the difference between starting it with a plain `./app` command and registering it as a systemd service?

Have you ever connected to a server over SSH, started a program, and found the process gone after you logged out? Or been caught off guard when a server rebooted and the application did not come back up on its own?

In this post I look at what **systemd**, the core of a Linux system, actually is, how an ordinary process differs from a systemd service, and the CS concepts that show up along the way.

## Ordinary processes vs. systemd services

### A process started directly from a terminal

What happens when you run a program from a terminal?

```bash
# Run directly from a terminal
python app.py
```

A process started this way has the following characteristics.

1. **Tied to the terminal session**: the parent of the process is the current shell (bash, zsh, and so on)
2. **Terminated on logout**: when the SSH session drops, it receives a SIGHUP signal and exits
3. **Managed by hand**: restarts, status checks and the like are up to you

### The process hierarchy

On Linux, every process is part of a tree connected by parent-child relationships.

```
systemd (PID 1)
├── sshd
│   └── bash (SSH session)
│       └── python app.py  ← it sits here
├── kubelet
├── containerd
└── ...
```

A process started from a terminal becomes a child of the shell, so it exits when the shell exits. This is where the concepts of **process groups** and **sessions** come in.

### The limits of nohup and &

Many people work around this problem with `nohup` and `&`.

```bash
nohup python app.py &
```

- `nohup`: makes the process ignore the SIGHUP signal
- `&`: runs it in the background

This approach still has limits.

| Item | nohup approach | systemd service |
|------|-----------|---------------|
| Automatic start | Not possible (must be started by hand) | Starts automatically at boot |
| Crash recovery | Restart by hand | Automatic restart available |
| Log management | Piles up in nohup.out | Managed centrally through journald |
| Status check | Check directly with ps, pgrep | Check with systemctl status |
| Dependency management | Order things yourself | Defined declaratively |
| Resource limits | Set ulimit by hand | Fine-grained control with cgroups |

## What is systemd?

### The role of the init system

When a computer boots, there is one process the kernel runs before any other. This is the **init system**, and it is always assigned **PID 1**.

```bash
$ ps -p 1
  PID TTY          TIME CMD
    1 ?        00:01:23 systemd
```

The process with PID 1 carries special responsibilities.

1. **Ancestor of every process**: the starting point of all other processes
2. **Adopting orphan processes**: it takes in processes whose parent exited first
3. **System initialization**: mounting filesystems, configuring the network, starting services

### A history of init systems

Linux init systems fall roughly into three generations.

**Generation 1: SysVinit (1983 onward)**
```bash
# Shell script based
/etc/init.d/nginx start
/etc/init.d/nginx stop
```
- Sequential execution makes boot slow
- Scripts have to be written by hand
- Dependency management is difficult

**Generation 2: Upstart (2006 onward)**
- Originated in Ubuntu
- Introduced an event-based design
- Supports parallel execution

**Generation 3: systemd (2010 onward)**
- Fast boot through parallel execution
- Declarative configuration files
- Integrated logging, networking, and time synchronization

Today most major distributions (RHEL, Ubuntu, Debian, Fedora, and others) have adopted systemd as the standard.

### Systemd components

Systemd is not just an init system. It is a collection of several daemons.

| Component | Role |
|---------|-----|
| **systemd** | Service management (PID 1) |
| **journald** | Centralized log collection |
| **networkd** | Network configuration management |
| **resolved** | DNS resolver |
| **timesyncd** | NTP time synchronization |
| **logind** | User session management |

## Understanding unit files

### The unit concept

Systemd abstracts everything it manages into an entity called a **Unit**.

| Unit type | Extension | Purpose |
|----------|--------|-----|
| Service | .service | Daemons, applications |
| Socket | .socket | Socket-based activation |
| Timer | .timer | Scheduling (cron replacement) |
| Mount | .mount | Filesystem mounts |
| Target | .target | Grouping units |

### Structure of a service unit

A service unit file consists of three sections.

```ini
[Unit]
# Metadata and dependency definitions
Description=My Application Server
Documentation=https://example.com/docs
After=network.target postgresql.service
Requires=postgresql.service

[Service]
# How the process is run
Type=simple
User=appuser
Group=appgroup
WorkingDirectory=/opt/myapp
ExecStart=/opt/myapp/bin/server
ExecReload=/bin/kill -HUP $MAINPID
Restart=on-failure
RestartSec=5

[Install]
# Behavior when enabled
WantedBy=multi-user.target
```

### The [Unit] section in detail

**Dependency management directives**

```ini
# Ordering only (start after the given unit)
After=network.target

# Dependency + ordering (required, fails together on failure)
Requires=postgresql.service

# Weak dependency (nice to have, fine without it)
Wants=redis.service
```

It is important to understand the difference between `After` and `Requires`.

- `After=A`: start after A has started (ordering only)
- `Requires=A`: startup fails if A is absent (dependency)
- The two are usually used together: `After=A` + `Requires=A`

### The [Service] section in detail

**Type options**

```ini
# simple (default): ExecStart is the main process
Type=simple

# forking: fork() and exit the parent, like a traditional daemon
Type=forking
PIDFile=/var/run/myapp.pid

# oneshot: a task that runs and then exits
Type=oneshot

# notify: notifies systemd when it is ready
Type=notify
```

**Restart policy**

```ini
# Restart conditions
Restart=no              # Never restart
Restart=on-failure      # Only on abnormal exit
Restart=always          # Always restart
Restart=on-abnormal     # Signal/timeout/watchdog

# Wait time before restart
RestartSec=5
```

**Environment variables**

```ini
# Set directly
Environment="NODE_ENV=production"
Environment="PORT=8080"

# Read from a file
EnvironmentFile=/etc/myapp/config.env

# Multiple files (no error if missing)
EnvironmentFile=-/etc/myapp/optional.env
```

## Cgroups: the core of resource control

### What are cgroups?

**Control Groups (cgroups)**, which also come up often when explaining what a container is, are a Linux kernel feature that limits and monitors the resource usage of a group of processes. Systemd runs each service in its own cgroup.

```bash
# Check a service's cgroup
$ systemctl status myapp
● myapp.service - My Application
     Loaded: loaded
     Active: active (running)
   Main PID: 1234 (myapp)
      Tasks: 4 (limit: 4915)
     Memory: 128.5M (limit: 512.0M)
        CPU: 1min 23s
     CGroup: /system.slice/myapp.service
             └─1234 /opt/myapp/bin/server
```

### Setting resource limits

```ini
[Service]
# Memory limits
MemoryMax=512M
MemoryHigh=400M  # Soft limit (throttled when exceeded)

# CPU limits
CPUQuota=200%    # Equivalent to 2 cores
CPUWeight=100    # Relative weight

# File descriptor limit
LimitNOFILE=65535

# Process count limit
LimitNPROC=4096

# I/O limits
IOWeight=100
IOReadBandwidthMax=/dev/sda 100M
```

### Cgroups in practice

Resource limits on a Kubernetes Pod are also implemented with cgroups.

```yaml
# Kubernetes Pod spec
resources:
  limits:
    memory: "512Mi"
    cpu: "1000m"
```

On the node, this setting ends up translated into cgroup limits like the following.

```bash
# /sys/fs/cgroup/memory/kubepods/pod-xxx/memory.limit_in_bytes
536870912  # 512Mi

# /sys/fs/cgroup/cpu/kubepods/pod-xxx/cpu.cfs_quota_us
100000  # 1 CPU
```

## Journald: an integrated logging system

### Problems with traditional logging

The traditional syslog approach had its limits.

- Text-based, so hard to parse
- Logs could be lost
- Hard to collect logs from early boot

### Features of journald

```bash
# View logs for a specific service
journalctl -u myapp.service

# Stream logs in real time
journalctl -u myapp.service -f

# Specify a time range
journalctl -u myapp.service --since "2025-01-27 09:00" --until "2025-01-27 10:00"

# Only logs since boot
journalctl -u myapp.service -b

# JSON output
journalctl -u myapp.service -o json-pretty
```

### Log metadata

Journald automatically attaches metadata to each log entry.

```json
{
  "_PID": "1234",
  "_UID": "1000",
  "_GID": "1000",
  "_COMM": "myapp",
  "_EXE": "/opt/myapp/bin/server",
  "_SYSTEMD_UNIT": "myapp.service",
  "_HOSTNAME": "server01",
  "MESSAGE": "Application started on port 8080"
}
```

## Security hardening options

Systemd provides a range of security options for isolating services.

```ini
[Service]
# Prevent privilege escalation
NoNewPrivileges=true

# Filesystem protection
ProtectSystem=strict    # /usr, /boot, /etc read-only
ProtectHome=true        # No access to /home, /root, /run/user
PrivateTmp=true         # Use a separate /tmp

# Network isolation
PrivateNetwork=true     # Isolated network namespace

# Restrict device access
PrivateDevices=true     # Restrict access to /dev devices

# Prevent changes to kernel settings
ProtectKernelTunables=true
ProtectKernelModules=true

# Allow writes only to specific paths
ReadWritePaths=/var/lib/myapp
ReadOnlyPaths=/etc/myapp
```

## How systemd relates to Kubernetes

On a Kubernetes node, systemd plays a central role.

```
systemd (PID 1)
├── kubelet.service      ← the node's agent
├── containerd.service   ← container runtime
└── ...
```

### Kubelet is a systemd service too

```bash
# Check kubelet status
systemctl status kubelet

# Check kubelet logs
journalctl -u kubelet -f
```

When a node has a problem in Kubernetes, the first thing to check is the state of the kubelet service.

```bash
# When a node is in the NotReady state
journalctl -u kubelet --since "10 minutes ago" | grep -i error
```

## Conclusion

Systemd is more than a service management tool. It is core infrastructure of a Linux system. The differences between an ordinary process and a systemd service are as follows.

### Summary of the key differences

| Aspect | Ordinary process | systemd service |
|-----|-------------|---------------|
| Lifecycle | Tied to the session | Tied to the system |
| Start at boot | Manual | Automatic |
| Failure recovery | Manual | Automatic restart |
| Logging | Managed by hand | Integrated with journald |
| Resource limits | ulimit | cgroups |
| Dependencies | Manual ordering | Declarative definition |

