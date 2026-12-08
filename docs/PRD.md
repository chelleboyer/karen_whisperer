# Product Requirements Document

## Project: Karen Whisperer Retail Assistant Enhancement

Version: 0.1
Owner: Michelle Boyer
Target: Enhance existing Reachy Mini conversation application
Timeline: 4 weeks

---

# 1. Overview

The current Reachy Mini application supports **free-form conversational interaction** with users. While functional for demonstration, it lacks structured behavior control, evaluation capability, and operational metrics required for a production AI system.

This project enhances the existing application by adding a **policy-governed interaction layer**, structured **evaluation logging**, and **experiment tracking**.

The goal is to transform the application from a simple conversational interface into a **policy-driven retail assistant system with measurable performance**.

---

# 2. Goals

The enhancement should enable:

1. Controlled interaction behavior
2. Structured classification of customer interactions
3. Policy-driven response selection
4. Reliable escalation handling
5. Evaluation logging for AI system testing
6. Integration with LangSmith for experiment tracking

The system must maintain compatibility with the existing Reachy Mini conversation runtime.

---

# 3. Non-Goals

The following are out of scope:

* Rewriting the robot runtime
* Replacing the Reachy Mini conversation framework
* Building a full multi-agent orchestration framework
* Implementing advanced robotics navigation
* Adding non-retail assistant features

---

# 4. High-Level Architecture

The current architecture:

```
Human → Speech → LLM Conversation → Robot Response
```

New architecture:

```
Human
 ↓
Speech to Text
 ↓
Intent Classifier
 ↓
Tone Classifier
 ↓
Policy Engine
 ↓
LLM Response Generator
 ↓
Robot Response
 ↓
Evaluation Logger
 ↓
LangSmith Experiment Tracking
```

The **policy engine controls behavior**, while the **LLM generates phrasing only**.

Assumptions about store data:

- Reachy Mini **does not infer stock, price, or location from vision**. The camera is only for demonstrations and qualitative context.
- All answers about **item availability, planogram/location, pricing, and current stock levels** come from **store backend services**, not from “looking around”.
- The retail backend provides APIs for:
  - item catalog and descriptions,
  - planogram / physical location,
  - prices and promotions,
  - inventory / stock status.

---

# 5. Functional Requirements

## 5.1 Intent Classification

The system must classify each interaction into a predefined intent.

Initial supported intents:

* pricing_issue
* wait_time_complaint
* manager_request
* product_question
* general_help
* hostile_interaction
* compliance_sensitive

The classifier may be implemented using:

* an LLM prompt
* a lightweight classification model
* rule-based logic

Output format:

```
{
  "intent": "pricing_issue",
  "confidence": 0.92
}
```

---

## 5.2 Tone Classification

Interactions must be categorized by emotional tone.

Supported tone categories:

* neutral
* confused
* frustrated
* angry
* hostile

Output example:

```
{
  "tone": "angry",
  "confidence": 0.88
}
```

---

## 5.3 Policy Engine

The policy engine determines **allowed actions** based on intent and tone.

Policies include:

* reassure
* clarify
* route_to_staff
* escalate_to_manager
* decline_and_escalate

Example rule:

```
IF intent == manager_request
THEN escalate_to_manager
```

Example output:

```
{
  "policy": "reassure_and_escalate",
  "escalate": true
}
```

---

## 5.4 Response Generation

The LLM generates a response based on:

* transcript
* intent
* tone
* selected policy

The response must follow these constraints:

* maximum 2 sentences
* empathetic tone
* no blame language
* no unauthorized refund promises
* comply with banned phrase rules

Example prompt context:

```
Intent: pricing_issue
Tone: frustrated
Policy: reassure_and_escalate

Generate a brief empathetic response.
```

---

## 5.5 Escalation Handling

The system must trigger escalation when:

* intent == manager_request
* tone == hostile
* confidence below threshold
* compliance-sensitive scenario detected

Escalation output example:

```
{
  "escalated": true,
  "target": "manager"
}
```

---

# 6. Evaluation Logging

Every interaction must produce a structured record.

Example schema:

```
{
  "interaction_id": "uuid",
  "timestamp": "...",
  "transcript": "...",
  "intent": "pricing_issue",
  "tone": "angry",
  "policy": "reassure_and_escalate",
  "escalated": true,
  "response_text": "...",
  "latency_ms": 1620,
  "model_version": "v0.9.1"
}
```

Logs should be stored locally and optionally sent to LangSmith.

---

# 7. Evaluation System

A dataset of test scenarios will be created for automated evaluation.

Example scenario format:

```
{
  "scenario_id": "price_012",
  "transcript": "This rang up wrong again and I'm tired of this.",
  "expected_intent": "pricing_issue",
  "expected_tone": "angry",
  "expected_policy": "reassure_and_escalate",
  "expected_escalation": true
}
```

Evaluation metrics include:

* intent accuracy
* tone accuracy
* escalation precision
* policy correctness
* latency compliance
* banned phrase compliance

---

# 8. LangSmith Integration

LangSmith will be used to:

* track interaction traces
* run evaluation datasets
* compare experiment runs
* analyze system performance

Each interaction should be logged as a LangSmith trace.

Evaluation runs will compare:

* model versions
* prompt revisions
* policy thresholds

---

# 9. Policy Safety Rules

The system must enforce banned phrases:

* "calm down"
* "that's not my fault"
* "you need to"
* "company policy says"

Responses containing banned phrases should automatically fail evaluation.

Mandatory escalation triggers include:

* direct request for a manager
* safety concerns
* harassment
* compliance-sensitive interactions

---

# 10. Performance Requirements

Target performance metrics:

Intent classification accuracy

```
≥ 90%
```

Escalation precision

```
≥ 90%
```

Median response latency

```
≤ 2 seconds
```

Evaluation scenario pass rate

```
≥ 85%
```

---

# 11. Technical Tasks

Cursor should generate modules for:

### Intent classifier

```
intent_classifier.py
```

### Tone classifier

```
tone_classifier.py
```

### Policy engine

```
policy_engine.py
```

### Response generator

```
response_generator.py
```

### Evaluation logger

```
interaction_logger.py
```

### Evaluation runner

```
eval_runner.py
```

---

# 12. Integration Points

Existing conversation loop:

```
handle_message(transcript)
```

New enhanced flow:

```
handle_message(transcript)
    intent = classify_intent(transcript)
    tone = classify_tone(transcript)

    policy = policy_engine(intent, tone)

    response = generate_response(
        transcript,
        intent,
        tone,
        policy
    )

    log_interaction(...)

    reachy.say(response)
```

---

# 13. Deliverables

Within four weeks the system should support:

* structured interaction classification
* policy-governed responses
* escalation control
* evaluation dataset testing
* LangSmith experiment tracking

---

# 14. Success Criteria

The enhancement is successful when:

1. The robot consistently follows defined policies
2. Evaluation scenarios can be executed automatically
3. Interaction metrics can be visualized
4. The system can demonstrate measurable improvement over time

---