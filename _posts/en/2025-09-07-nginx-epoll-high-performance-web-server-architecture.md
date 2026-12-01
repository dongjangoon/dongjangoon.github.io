---
layout: single
title: "NGINX and epoll: How a High-Performance Web Server Works"
date: 2025-09-07 12:00:00 +0000
last_modified_at: 2025-09-14
categories: development
tags: [nginx, epoll, non-blocking-io, event-driven, web-server, performance]
excerpt: "A look at how NGINX uses epoll to reach high performance and scalability, and at the core principles of its event-driven asynchronous architecture."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

NGINX is one of the most widely used web servers in the world today. Unlike Apache HTTP Server, NGINX adopts an **event-driven asynchronous architecture**, which lets it handle high concurrency with little memory.

In this post I take a close look at how a high-performance web server works, centered on the two core technologies of NGINX, **epoll** and **Non-blocking I/O**.

## NGINX architecture overview

### Key characteristics

- **Event-driven asynchronous architecture**: requests are handled as events
- **Non-blocking I/O**: the process is not blocked during I/O operations
- **High performance and scalability**: many concurrent connections handled with few resources

### The NGINX process model

#### 1. Master-worker process structure

**Master Process**
- Reads and validates the configuration file
- Creates and manages worker processes
- Handles signals (reload, shutdown, and so on)

**Worker Process**
- Handles the actual client requests
- Usually one is created per CPU core
- Each worker runs independently, with no state shared between processes

#### 2. Event loop

Each worker process runs an **event loop** on a **single thread**.

```
while (true) {
    // 1. Wait for events with epoll_wait()
    events = epoll_wait(epfd, events, maxevents, timeout);
    
    // 2. Handle the events that fired, one by one
    for (event in events) {
        handle_event(event);
    }
    
    // 3. Process timers, cleanup work, and so on
    process_timers();
}
```

#### 3. Non-blocking I/O

NGINX handles every I/O operation in a **non-blocking** way.

- **Accepting client connections**: the `accept()` call returns immediately
- **Reading and writing data**: the `read()` and `write()` calls return immediately
- **File I/O**: disk reads and writes are also handled without blocking

### Event handling flow

1. **Client connection**: when a new TCP connection comes in, an `accept` event fires
2. **Request parsing**: the HTTP request headers are read without blocking and parsed
3. **Resource handling**: a static file is served, or the request is proxied to an upstream server
4. **Response transmission**: the response data is sent to the client
5. **Connection management**: Keep-Alive or connection close is handled

## epoll: high-performance I/O multiplexing on Linux

### What is epoll?

**epoll** is an I/O event notification mechanism introduced in Linux 2.6. It **fixed the performance problem of the earlier `select`/`poll`, improving it from O(n) to O(1)**.

### Limits of the earlier approach

**Problems with select/poll**
- **O(n) complexity**: every file descriptor is checked in sequence
- **Limit on the number of file descriptors**: select is capped at FD_SETSIZE (usually 1024)
- **Data copies between kernel and user space**: the whole fd set is copied on every call

**How epoll solves them**
- **O(1) complexity**: only the fds with events are returned
- **Scalability**: hundreds of thousands of concurrent connections can be handled
- **Efficient memory use**: data is passed only when an event fires

### epoll system calls

#### 1. epoll_create()
```c
int epfd = epoll_create1(EPOLL_CLOEXEC);
```
- **Creates an epoll instance**
- The kernel initializes the data structures for epoll
- Returns a file descriptor

#### 2. epoll_ctl()
```c
struct epoll_event event;
event.events = EPOLLIN | EPOLLET;  // Edge-triggered mode
event.data.fd = sockfd;

epoll_ctl(epfd, EPOLL_CTL_ADD, sockfd, &event);
```
- **Registers, modifies, or removes a socket (fd) to monitor**
- `EPOLL_CTL_ADD`: registers a new fd
- `EPOLL_CTL_MOD`: modifies the event mask of an existing fd
- `EPOLL_CTL_DEL`: removes an fd

#### 3. epoll_wait()
```c
int nfds = epoll_wait(epfd, events, MAX_EVENTS, timeout);

for (int i = 0; i < nfds; i++) {
    if (events[i].events & EPOLLIN) {
        // Data is available to read
        handle_read(events[i].data.fd);
    }
    if (events[i].events & EPOLLOUT) {
        // Ready for writing
        handle_write(events[i].data.fd);
    }
}
```
- **Waits until an event fires**
- When events fire, returns an array of the corresponding fds
- A timeout can be set

### An example of epoll at work

Here is how a high-performance web server handles an HTTP request.

#### Step 1: accepting the client connection
```
1. The client requests a TCP connection
2. An EPOLLIN event fires on the server socket
3. epoll_wait() returns the server socket
4. accept() creates a new client socket (socket A)
5. Socket A is registered with epoll (monitoring EPOLLIN events)
```

#### Step 2: receiving the HTTP request
```
6. The client sends an HTTP request
7. The kernel receives the network data
8. An EPOLLIN event fires on socket A
9. The kernel adds socket A to the ready list
10. Socket A is returned when epoll_wait() is called
```

#### Step 3: asynchronous file handling
```
11. The HTTP request is read from socket A (GET /index.html)
12. Reading the requested file from disk begins (non-blocking)
13. A separate fd (B) is created for file I/O and registered with epoll
14. The worker moves on to other socket events (it does not block)
```

#### Step 4: sending the response
```
15. The file read completes → an EPOLLIN event fires on fd B
16. The kernel adds fd B to the ready list
17. fd B is returned on the next epoll_wait() call
18. The file data is sent to the client through socket A
19. After the send completes, the connection is cleaned up or kept alive
```

### Edge-Triggered vs Level-Triggered

#### Level-Triggered (LT) mode
- **State-based**: events keep firing as long as data is present
- **Safe**: a missed event is reported again on the next epoll_wait()
- **Relatively many system calls**: events fire repeatedly for the same fd

#### Edge-Triggered (ET) mode
- **Change-based**: an event fires only when the state changes
- **High performance**: fewer unnecessary system calls
- **Complex to implement**: care is needed so that no event is missed

**NGINX uses ET mode** to get the best performance.

## Why multiprocessing rather than multithreading?

NGINX chose multiprocessing over multithreading for the following reasons.

### 1. Minimizing context-switching overhead
- **Processes**: one is placed per CPU core, which minimizes context switching
- **Threads**: frequent thread switches degrade performance

### 2. Avoiding shared-memory contention
- **Processes**: each worker uses its own memory space
- **Threads**: shared memory brings lock contention and synchronization overhead

### 3. Minimizing IPC (Inter-Process Communication)
- Each worker process runs independently, so communication between processes is almost unnecessary
- IPC is used in a limited way, only for configuration changes or for sharing statistics

### 4. Stability
- If one worker process crashes, the other workers keep running normally
- The master process automatically restarts the dead worker

## Additional optimization techniques in NGINX

### 1. MIME type management

**Types hash table**
- An internal data structure NGINX uses to store MIME type mappings and look them up quickly
- Used to find the mapping between a file extension and a MIME type quickly
- When a `.html` file comes in, the `text/html` MIME type is determined immediately

**Preventing MIME type sniffing**
- Prevents the web browser from guessing the MIME type of the content it received from the server
- The server sends an accurate Content-Type header, which minimizes the security risk

### 2. Connection management optimization

**Keep-Alive settings**
```nginx
http {
    keepalive_timeout 65;
    keepalive_requests 1000;
}
```

**Separate Keep-Alive times for the client and the backend**
- **Client connections**: set a suitable time so that the browser can load resources quickly
- **Backend connections**: set a longer time so that connections can be reused when handling requests from other clients

### 3. Upstream connection pool

```nginx
upstream backend {
    server backend1.example.com;
    server backend2.example.com;
    keepalive 32;  # Size of the connection pool to the backend
}
```

Reusing connections to the backend servers efficiently improves performance.

## Performance benchmarks

### Apache vs NGINX

**Concurrent connections**
- **Apache (prefork)**: ~4,000 concurrent connections (limited by running out of memory)
- **NGINX**: ~10,000+ concurrent connections (solves the C10K problem)

**Memory usage**
- **Apache**: ~8MB per connection (process/thread based)
- **NGINX**: ~2.5KB per connection (event based)

**CPU efficiency**
- **NGINX**: handles more requests with lower CPU usage
- The performance advantage is overwhelming for static file serving in particular

## Considerations for production

### 1. Setting the number of worker processes
```nginx
worker_processes auto;  # Set automatically to match the number of CPU cores
worker_connections 1024;  # Maximum connections per worker
```

### 2. File descriptor limits
```bash
# System-level setting
echo "fs.file-max = 2097152" >> /etc/sysctl.conf

# Per-process limit
ulimit -n 65536
```

### 3. Caching optimization
```nginx
location ~* \.(jpg|jpeg|png|css|js)$ {
    expires 1y;
    add_header Cache-Control "public, immutable";
}
```

## Conclusion

The outstanding performance of NGINX comes from the combination of an **epoll-based event-driven architecture** and **Non-blocking I/O**.

### Key success factors

1. **Event-driven processing**: overcomes the limits of the traditional thread-based model
2. **Use of epoll**: builds on the high-performance I/O multiplexing of the Linux kernel
3. **Non-blocking I/O**: minimizes blocking in every I/O operation
4. **Multi-process model**: the best balance point between stability and performance

### Significance today

The NGINX architecture has become a pattern that many high-performance systems now adopt.
- **Node.js**: single-threaded event loop
- **Redis**: single thread + epoll
- **Go**: goroutine-based asynchronous I/O

With the performance requirements on web servers still growing, the combination of NGINX and epoll is still one of the most effective solutions.
