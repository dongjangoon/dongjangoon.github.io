---
layout: single
title: "CORS (Cross-Origin Resource Sharing) and Reverse Proxies"
date: 2025-09-07 10:00:00 +0000
last_modified_at: 2025-09-14
categories: development
tags: [cors, reverse-proxy, web-security, same-origin-policy, csrf, xss]
excerpt: "A look at the CORS problem that appeared as web application architecture moved from MVC to CSR, and at how a reverse proxy solves it."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

In modern web application development, splitting the frontend and the backend has become a common pattern. With that structure, though, the **CORS (Cross-Origin Resource Sharing)** problem inevitably comes up.

In this post I look at the historical background of why CORS appeared, and present a practical solution based on a reverse proxy.

## Why did CORS come about?

### MVC-style web applications

Early web applications were mostly built on the **MVC (Model-View-Controller)** pattern.

**How it worked**
1. **Server-side rendering (SSR)**: the backend server generates the HTML itself and delivers it to the client (JSP, Thymeleaf)
2. **Same-origin requests**: page loads and data requests both go to the same server (domain)
3. **Form submission**: many interactions happen through a full page reload

→ **Instead of API calls from JavaScript, the server fetches the data and delivers it merged into the HTML, and even when there are AJAX calls, they mostly stay within the same domain**

In this era the CORS problem almost never came up.

### The arrival of CSR, CSRF, and XSS

As **AJAX appeared** and asynchronous requests using the `XMLHttpRequest` object became popular (jQuery in 2006), the paradigm of web applications changed. But at the same time, security threats that abused this began to appear.

#### CSRF (Cross-Site Request Forgery)

- An attack in which, when an authenticated user visits the attacker's site, that site sends requests to another site (for example, a bank) without the user knowing
- If the attacker obtains session and cookie information and gets a malicious script to run, actions the user did not intend are performed (a password change, for example)
- **Mitigation**: a CSRF token that verifies that the HTTP request was made through the user interface (UI), and checking for a cookie that carries the CSRF token in addition to the authentication cookie

#### XSS (Cross-Site Scripting)

An attack that injects a malicious script into a website and has it run in the user's browser.

## CORS (Cross-Origin Resource Sharing)

### What is CORS?

- An **HTTP-header based mechanism** by which a server permits the browser to load resources from an origin (domain, scheme, port) other than its own
- For security reasons, browsers restrict cross-origin HTTP requests initiated from scripts
- `fetch` and `XMLHttpRequest`, the API call functions used in JavaScript, both follow the **same-origin policy**

### How CORS works

- It relies on a **preflight mechanism**, a request the browser sends to find out whether the server will permit the actual request
- In the preflight, the browser sends headers that describe the HTTP method and headers the actual request will use
- CORS has to be explicitly allowed on the backend server

### An example

**Scenario**
- Frontend domain: `http://example.com`
- Backend server: `http://backend-server.com`

**Problem**
- Without a reverse proxy, the backend needs a CORS configuration that allows requests coming from the frontend domain

**Solution**
- With a reverse proxy, the browser sees both the page load and the API requests as coming from the same domain, so the backend and the frontend can be deployed without any CORS configuration

## The reverse proxy solution

### What is a reverse proxy?

A reverse proxy is an intermediate server that receives client requests, forwards them to internal servers, and returns the responses to the client.

### How it solves the CORS problem

**Existing structure (CORS error occurs)**
```
Browser (http://example.com) 
    ↓ CORS error occurs
Backend server (http://backend-server.com)
```

**Reverse proxy structure (CORS problem solved)**
```
Browser (http://example.com)
    ↓ seen as the same origin
Reverse proxy (http://example.com)
    ↓ internal network communication
Backend server (http://backend-server.com)
```

### Advantages of a reverse proxy

1. **Solves the CORS problem at the root**: the browser sees every request as the same origin
2. **Stronger security**: the backend server is protected from direct outside access
3. **Load balancing**: requests are distributed across multiple backend servers
4. **SSL termination**: the proxy takes care of HTTPS
5. **Static file serving**: frontend static files are served efficiently

### Implementation example with NGINX

```nginx
server {
    listen 80;
    server_name example.com;
    
    # Serve the frontend static files
    location / {
        root /var/www/frontend;
        try_files $uri $uri/ /index.html;
    }
    
    # Proxy API requests to the backend
    location /api/ {
        proxy_pass http://backend-server.com;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

## How app environments differ

Mobile apps have different properties from the web.

- **No CORS restriction**: API calls can go directly to the backend server
- **Native code**: unlike the web, an app consists of native code that the operating system runs directly
- **App permission model**: the user approves permissions such as internet access, location, and camera
- **App store review**: only apps the user explicitly installed are run, and they go through the app store's review

## Conclusion

CORS is a security mechanism that inevitably appeared as web applications moved from MVC to a CSR structure. Rather than simply setting CORS headers on the backend, **solving it at the architecture level with a reverse proxy is safer and more efficient**.

The reverse proxy approach does the following.
- It solves the CORS problem at the root
- It strengthens security
- It provides additional infrastructure features

In modern web application development, a reverse proxy has become a requirement rather than an option.

## References

- [MDN - CORS](https://developer.mozilla.org/ko/docs/Web/HTTP/CORS)
