---
layout: single
title: "The Evolution of HTTP: From 1.0 to 3.0"
date: 2025-09-07 11:00:00 +0000
last_modified_at: 2025-09-14
categories: development
tags: [http, http2, http3, web-protocols, performance, multiplexing, quic]
excerpt: "A walk through the evolution of web protocols from HTTP 1.0 to 3.0, with the main features and improvements of each version."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

HTTP (HyperText Transfer Protocol) is the communication protocol that the web is built on. Since it started as HTTP/0.9 in the early 1990s, it has kept evolving along with the web.

In this post I walk through the development from HTTP 1.0 to 3.0, and look at the problems each version set out to solve and the innovations it introduced.

## HTTP 1.0 - the beginning of the web

### Characteristics

HTTP 1.0 is the early HTTP standard defined in 1996.

- **Non-persistent connections**: every request needs a new TCP connection
- **Basic properties**: a simple set of headers (Content-Type, User-Agent, Server, and so on)
- **Basic methods**: GET, POST, HEAD
- **Limited caching**: basic cache mechanisms (Expires, Last-Modified)

### Limitations

- **A new connection has to be set up for each resource**: TCP 3-way handshake overhead
- **No header compression**: every header is sent as plain text
- **Limited support for virtual hosting**: there was no `Host` option in the headers, so one IP could serve only one domain

### Connection model

```
Client              Server
    |                  |
    |-- TCP connect -->|
    |-- HTTP request ->|
    |<- HTTP response -|
    |-- TCP close ---->|
    |                  |
    |-- TCP connect -->| (for a new request)
    |-- HTTP request ->|
    |<- HTTP response -|
    |-- TCP close ---->|
```

## HTTP 1.1 - the growth of the web

### Main improvements

HTTP 1.1 was introduced in 1997 and is the version that has been in use the longest.

#### 1. Persistent connections (Keep-Alive)
- **Keep-Alive supported by default**: one TCP connection is reused for multiple requests
- It was optional in HTTP 1.0 and became the default in 1.1

#### 2. Virtual hosting
- **Host header**: support for virtual hosting (multiple domains on the same IP)
- This cut the cost of web hosting considerably

#### 3. Pipelining
- **Multiple requests can be sent without waiting for responses**
- A performance gain in theory, but real implementations had many problems

#### 4. Chunked transfer encoding
- **Data can be sent without knowing the content size**
- Data is sent in chunks whose size is announced in advance
- Specified with `Transfer-Encoding: chunked`

#### 5. Additional HTTP methods
- **New methods**: OPTIONS, PUT, DELETE, TRACE, CONNECT

#### 6. Improved caching
- **Cache-Control**: finer-grained cache control
- **ETag (Entity Tag)**: an identifier for a specific version of a resource
- **Conditional requests**: If-Modified-Since, If-None-Match, and so on

### Limitations

HTTP 1.1 still had problems.

- **Overhead from text-based headers**: every header is sent as plain text
- **Pipelining problems in real implementations**: implementation complexity in browsers and servers
- **HOL (Head-of-Line) blocking**: requests and responses are processed in sequence

### How Keep-Alive works

```
Client                Server
    |                    |
    |-- TCP connect ---->|
    |-- HTTP request 1 ->|
    |<- HTTP response 1 -|
    |-- HTTP request 2 ->| (same connection reused)
    |<- HTTP response 2 -|
    |-- HTTP request 3 ->|
    |<- HTTP response 3 -|
    |-- TCP close ------>| (after a set time or an explicit close)
```

## HTTP 2.0 - a revolution in performance

### Main improvements

HTTP 2.0 was introduced in 2015 and improved web performance dramatically.

#### 1. Binary protocol
- **Converted from text to a binary format**
- Faster parsing and a lower error rate

#### 2. Multiplexing
- **Multiple requests and responses handled concurrently on a single TCP connection**
- Solves the HOL blocking problem
- Each request/response is handled as an independent stream

```
HTTP/1.1 (sequential processing):
Request 1 → Response 1 → Request 2 → Response 2 → Request 3 → Response 3

HTTP/2.0 (parallel processing):
Request 1 ↘
Request 2 → single TCP connection → ↗ Response 1
Request 3 ↗                         ↘ Response 2
                                    ↗ Response 3
```

#### 3. Header compression (HPACK)
- **Less overhead through HTTP header compression**
- Duplicate header fields are removed
- Header information from earlier requests is referenced for better efficiency

#### 4. Server push
- **Resources can be sent without a client request**
- When an HTML file is requested, the CSS and JS files it needs are sent ahead of time
- In practice it is not used much because of its complexity

#### 5. Stream prioritization
- **A priority can be assigned to each request/response stream**
- Important resources are sent first

### Limitations

- **Fundamental limits of being TCP-based**: packet loss affects the whole connection
- **Complexity of server push**: the benefit in real environments is smaller than expected
- **HOL blocking remains at the TCP level**: solved at the application level, but still present at the TCP level

## HTTP 3.0 - the next-generation web protocol

### Main improvements

HTTP 3.0 was defined in 2020 and made a fundamental shift.

#### 1. Based on QUIC
- **Uses the UDP-based QUIC protocol instead of TCP**
- Shorter connection setup time (0-RTT connection setup is possible)
- Packet loss is handled per individual stream

#### 2. Built-in TLS
- **TLS 1.3 is built into the protocol**
- Encryption is the default and needs no separate configuration

#### 3. Connection migration
- **The connection is kept even when the network changes**
- The connection persists even when a mobile device switches from WiFi to cellular

#### 4. HOL blocking fully solved
- **Because it is UDP-based, packet loss does not affect other streams**
- Each stream is handled completely independently

### The QUIC innovation

```
HTTP/2 (TCP):
Packet loss → whole connection blocked → all streams wait

HTTP/3 (QUIC/UDP):
Packet loss → only that stream is affected → other streams proceed normally
```

#### 5. 0-RTT connections
- **Data is sent immediately using information from a previous connection**
- Connection setup and data transfer happen at the same time

### Challenges

- **Firewall/NAT issues from being UDP-based**: blocked by some network equipment
- **Implementation complexity**: the complexity of the QUIC protocol stack
- **Ecosystem maturity**: a standard that is still developing

## Performance comparison and future direction

### Number of connections

```
HTTP/1.0: 1 connection per resource (connect → request → response → close)
HTTP/1.1: 6-8 connections per domain (reused with Keep-Alive)
HTTP/2.0: 1 connection per domain (multiplexing)
HTTP/3.0: 1 connection per domain (QUIC-based, faster setup)
```

### Latency improvements

- **HTTP/1.1 → HTTP/2**: 20-50% better performance
- **HTTP/2 → HTTP/3**: up to 2x better performance in environments with packet loss

## Conclusion

The evolution of the HTTP protocol is closely tied to the development of the web.

- **HTTP 1.0**: simple document transfer
- **HTTP 1.1**: a response to the growing complexity of websites
- **HTTP 2.0**: meets the performance requirements of rich web applications
- **HTTP 3.0**: a response to the era of mobile and real-time applications

Each version solved the limits of the one before it and also raised new challenges. HTTP 3.0 is now being widely adopted, but as the requirements of the web keep changing, the protocol will keep developing too.

For a web developer, understanding and using the properties of these protocols is essential for optimizing performance and improving the user experience.
