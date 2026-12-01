---
layout: single
title: "Log Collection and Optimization with Fluent Bit and OpenSearch: Lifecycle Management with ISM"
date: 2025-09-07 15:00:00 +0000
last_modified_at: 2026-02-18
categories: monitoring
tags: [fluentbit, opensearch, logging, ism, kubernetes]
excerpt: "For a logging architecture that combines Fluent Bit and OpenSearch, this post covers efficient index lifecycle management with Index State Management (ISM) and a log retention policy that accounts for legal requirements."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

# Log Collection and Optimization with Fluent Bit and OpenSearch: Lifecycle Management with ISM

Managing large volumes of logs efficiently in a Kubernetes environment requires proper index lifecycle management. In particular, setting a log retention policy that satisfies both legal requirements and cost efficiency takes a lot of thought. In this post I share automated log management with OpenSearch Index State Management (ISM) and the questions I faced in practice when setting a retention policy.

## Overview of OpenSearch Index State Management (ISM)

### Core concepts of ISM

[Index State Management (ISM) in OpenSearch](https://docs.aws.amazon.com/ko_kr/opensearch-service/latest/developerguide/ism.html) is a policy-based system that manages the index lifecycle automatically. ISM provides the following core features.

- **Automated policy execution**: Automates periodic operations on indices
- **User-defined management policies**: Custom policies defined to match business requirements
- **Movement between storage stages**: Automatic movement between storage tiers such as hot, warm, and cold

An ISM policy runs every 5-8 minutes, checks the defined conditions, and performs the required actions.

### Structure of an ISM policy

An ISM policy consists of the following components.

- **States**: Define the stages of the index lifecycle
- **Transitions**: Set the conditions for moving between states
- **Actions**: Specify the operations to perform in each state

## Implementing an ISM policy

### A four-stage Hot-Warm-Cold-Delete policy

```json
{
  "policy": {
    "description": "Log index lifecycle management policy",
    "default_state": "hot",
    "states": [
      {
        "name": "hot",                    // Stage where new logs are actively indexed
        "actions": [
          {
            "rollover": {                 // Create a new index based on index size or age
              "min_size": "30gb",         // Roll over at 30GB
              "min_doc_count": 50000000,  // Roll over at 50 million documents
              "min_index_age": "1d"       // Roll over after 1 day
            }
          }
        ],
        "transitions": [
          {
            "state_name": "warm",         // Transition to the next stage
            "conditions": {
              "min_index_age": "7d"       // Move to the warm stage after 7 days
            }
          }
        ]
      },
      {
        "name": "warm",                   // Optimization stage for logs that are searched less often
        "actions": [
          {
            "replica_count": {            // Keep the replica count (for availability)
              "number_of_replicas": 1
            }
          },
          {
            "force_merge": {              // Merge segments to improve search performance
              "max_num_segments": 1       // Merge all segments into 1
            }
          }
        ],
        "transitions": [
          {
            "state_name": "cold",
            "conditions": {
              "min_index_age": "30d"      // Move to the cold stage after 30 days
            }
          }
        ]
      },
      {
        "name": "cold",                   // Long-term retention stage with minimal resource usage
        "actions": [
          {
            "replica_count": {            // Remove replicas to save storage cost
              "number_of_replicas": 0     // No replicas (cost optimization)
            }
          }
        ],
        "transitions": [
          {
            "state_name": "delete",
            "conditions": {
              "min_index_age": "365d"     // Delete after 1 year (adjust to legal requirements)
            }
          }
        ]
      },
      {
        "name": "delete",                 // Automatically delete logs whose retention period has expired
        "actions": [
          {
            "delete": {}                  // Delete the index completely
          }
        ]
      }
    ],
    "ism_template": {                     // Index patterns the policy applies to
      "index_patterns": ["logs-*"],      // Applies to every index that starts with logs-
      "priority": 100                    // Policy priority
    }
  }
}
```

### How to apply the ISM policy

```bash
# 1. Create the ISM policy - register the lifecycle policy defined above in OpenSearch
PUT _plugins/_ism/policies/logs-policy
{
  "policy": {
    # Put the full policy body from above here
  }
}

# 2. Apply the ISM policy to an index template - newly created indices get the policy automatically
PUT _index_template/logs-template
{
  "index_patterns": ["logs-*"],         // Applies to indices matching logs-*
  "template": {
    "settings": {
      "opendistro.index_state_management.policy_id": "logs-policy",     // ID of the policy to apply
      "opendistro.index_state_management.rollover_alias": "logs-active" // Alias used for rollover
    }
  }
}

# 3. Check the ISM policy state - monitor whether the policy is applied and running correctly
GET _plugins/_ism/explain/logs-*
```

## A log retention policy that accounts for legal requirements

### The questions I faced when setting a retention policy

The part I struggled with most while operating a large system was **how to set a log retention policy that satisfies legal requirements and cost efficiency at the same time**. Keeping every log indefinitely is not realistic in terms of storage cost, while a retention period that is too short can bring legal risk and limit failure analysis.

### Log retention requirements under the Personal Information Protection Act

**Logs related to personal information**
- **Retention period**: **2 years** for large-scale processors (systems that process the personal information of 50,000 or more people, or that process unique identification information or sensitive information), with an extension to **5 years** planned (January 2025 amendment)
- **Required record items**
  - Account of the accessing user
  - Access date and time
  - Access source information
  - Information on the data subject whose data was processed
  - Task performed

**General system logs**
- Retention period: Set according to internal standards (1 year or more is usually recommended)
- Items included
  - System event logs (start, stop, status, error)
  - Network event logs (IP address allocation, traffic)
  - Security system logs (administrator access, policy changes)
  - Security audit logs (user access, authentication, file access)

### Optimizing the retention policy from a practical point of view

When setting a policy that meets the legal requirements and still considers operational efficiency, I worked through the following questions.

1. **The need for differentiated retention**: Do all logs need to be kept for the same period?
2. **Tiering by access frequency**: Recent logs need fast search, but is it enough to keep old logs for compliance purposes only?
3. **Cost versus benefit**: Where is the balance point between storage cost and legal risk?

### An ISM policy that reflects the legal requirements

This is the 5-year retention policy I set based on those questions.

```json
{
  "policy": {
    "description": "Log retention policy compliant with the Personal Information Protection Act (5-year retention)",
    "default_state": "hot",
    "states": [
      {
        "name": "hot",                    // Most recent 1 month: fast search and real-time analysis
        "actions": [
          {
            "rollover": {
              "min_size": "30gb",         // Daily rollover for easier management
              "min_index_age": "1d"
            }
          }
        ],
        "transitions": [
          {
            "state_name": "warm",
            "conditions": {
              "min_index_age": "30d"      // Move to warm after 1 month
            }
          }
        ]
      },
      {
        "name": "warm",                   // 1-3 months: for periodic analysis, performance optimization
        "actions": [
          {
            "replica_count": {
              "number_of_replicas": 1     // Keep availability while considering cost
            }
          },
          {
            "force_merge": {
              "max_num_segments": 1       // Optimize search performance
            }
          }
        ],
        "transitions": [
          {
            "state_name": "cold",
            "conditions": {
              "min_index_age": "90d"      // Move to cold after 3 months
            }
          }
        ]
      },
      {
        "name": "cold",                   // 3 months-5 years: retention for compliance
        "actions": [
          {
            "replica_count": {
              "number_of_replicas": 0     // Remove replicas to save 50% of storage cost
            }
          }
        ],
        "transitions": [
          {
            "state_name": "delete",
            "conditions": {
              "min_index_age": "1825d"    // Delete after 5 years (5 × 365 days)
            }
          }
        ]
      },
      {
        "name": "delete",
        "actions": [
          {
            "delete": {}                  // Delete automatically once the legal retention period expires
          }
        ]
      }
    ]
  }
}
```

## Capacity estimation and storage planning

### The difficulty of capacity planning in practice

One of the hardest parts of designing the log system was **predicting capacity accurately and planning storage with future growth in mind**. I had to consider the following variables.

- Log growth rate as the service grows
- A realistic estimate of the compression ratio
- The possibility that retention periods are extended when legal requirements change
- Budget constraints and storage cost optimization

### Capacity calculation for 5-year retention

The following is a realistic capacity estimation example based on a hypothetical scenario. Actual numbers vary widely between environments, so use it only as a reference model.

```yaml
# Baseline assumptions (example scenario)
daily_log_volume: 80GB                    # Example value - adjust to your environment
retention_period: 5 years (1,825 days)    # Reflects the legal requirement
max_storage_utilization: 70%              # For operational stability

# Baseline calculation without compression
total_log_volume: 80GB × 1,825 days = 146,000GB (142.6TB)
capacity_with_safety_margin: 146,000GB ÷ 0.7 = 208,571GB (203.7TB)

# Apply a realistic compression ratio (based on operating experience)
text_log_compression_ratio: 85%           # Based on typical gzip compression
final_estimated_capacity: 203.7TB × 0.15 = 30.6TB

# Phased expansion plan under budget constraints
year_1_target: 6TB                        # Minimize the initial build cost
year_3_target: 18TB                       # Mid-term expansion
year_5_final: 30TB                        # Final target capacity
```

### A realistic approach to cost optimization

Instead of securing the maximum capacity up front, I aimed for **cost efficiency through phased expansion and policy optimization**.

1. **First year**: Start with a conservative 6TB and learn the actual usage pattern
2. **Policy adjustment**: Optimize the ISM policy based on the actual compression ratio and log growth rate
3. **Phased expansion**: Add capacity gradually in line with the budget plan

```yaml
# Realistic 1-year plan (example)
daily_log_volume: 80GB
annual_total_volume: 29,200GB (28.5TB)
estimated_capacity_after_compression: 4.3TB   # 85% compression ratio applied
capacity_with_safety_margin: 6TB              # 40% headroom

# This provides the following advantages:
# - Lower initial investment
# - Optimization based on actual usage patterns
# - Flexibility in budget planning
```

## Monitoring and managing ISM policies

### Monitoring ISM state

These are the monitoring commands for checking that a policy works correctly.

```bash
# Check the ISM state of all indices - see policy coverage and the state of each stage at a glance
GET _plugins/_ism/explain

# Check the ISM state of indices matching a pattern - see the lifecycle stage of the logs-* indices
GET _plugins/_ism/explain/logs-*

# List ISM policies - see every registered policy
GET _plugins/_ism/policies

# Details of a specific policy - see the policy settings and how it is applied
GET _plugins/_ism/policies/logs-policy
```

### Updating an ISM policy

These cover the cases where a policy has to be modified or managed manually during operation.

```bash
# Modify an existing policy - use when changing the retention period or tuning transition conditions
PUT _plugins/_ism/policies/logs-policy
{
  "policy": {
    "description": "Updated log policy - retention period changed to 3 years",
    # Modified policy body
  }
}

# Apply a policy to an index manually - apply a new policy to an existing index
POST _plugins/_ism/add/logs-2025.01.13
{
  "policy_id": "logs-policy"
}

# Force policy changes to run - for when an index urgently needs to move to a specific stage
POST _plugins/_ism/retry/logs-2025.01.13
{
  "state": "warm"                       # Transition to the warm stage immediately
}
```

## Conclusion

Automated index lifecycle management with OpenSearch ISM is more than a technical implementation. Its core is **policy design that balances business requirements, legal compliance, and cost efficiency**.

These are the main lessons I took from practice.

1. **Balancing legal compliance and cost efficiency**: Keep logs related to personal information for at least 5 years, and optimize cost with staged tiering
2. **The importance of an incremental approach**: Incremental optimization based on measured data is more effective than a perfect plan
3. **The value of automation**: ISM policies overcome the limits of manual management and give consistent lifecycle management
4. **Monitoring and adjustment**: Continuous monitoring and adjustment are still needed after the policy is set

Above all, I learned that **"a reasonable start and continuous improvement matter more than a perfect first design."** Adjusting the policy based on real data and usage patterns was far more effective than theoretical calculation.

The next post will cover **"OpenSearch cluster security settings and access control"**.

---

**References**
- [Amazon OpenSearch Service - Index State Management](https://docs.aws.amazon.com/ko_kr/opensearch-service/latest/developerguide/ism.html)
- [OpenSearch Documentation - ISM Plugin](https://docs.opensearch.org/latest/im-plugin/ism/index/)
