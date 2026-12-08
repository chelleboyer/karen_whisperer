"""Structured interaction records: local JSONL log and the automatic scores sent to LangSmith."""

import json
from uuid import uuid4
from typing import Any, Protocol
from pathlib import Path
from datetime import datetime, timezone
from dataclasses import field, asdict, dataclass

from karen_whisperer.paths import data_dir
from karen_whisperer.policy.banned_phrases import MAX_SENTENCES, count_sentences


def log_path() -> Path:
    """Return the JSONL file that interaction records are appended to."""
    return data_dir() / "interaction_logs.jsonl"


@dataclass
class InteractionRecord:
    """One customer turn: what was said, how it was classified, and what the robot did."""

    interaction_id: str = field(default_factory=lambda: str(uuid4()))
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    transcript: str = ""
    intent: str = ""
    tone: str = ""
    policy: str = ""
    escalated: bool = False
    escalation_target: str | None = None
    response_text: str = ""
    latency_ms: int | None = None
    model_version: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


def log_interaction(record: InteractionRecord) -> None:
    """Append a single interaction record to the local log file."""
    with log_path().open("a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(record), ensure_ascii=False, default=str) + "\n")


class FeedbackClient(Protocol):
    """The part of the LangSmith client used to attach scores to a run."""

    def create_feedback(self, run_id: Any, key: str, **kwargs: Any) -> Any:
        """Attach one feedback entry to a run."""


def auto_scores(record: InteractionRecord) -> list[dict[str, Any]]:
    """Compute the automatic scores for one interaction, as create_feedback keyword arguments."""
    banned_hit = record.meta.get("banned_phrases_present", [])

    # Hostile tone, hostile content or a manager request must escalate.
    must_escalate = record.intent in ("manager_request", "hostile_interaction") or record.tone == "hostile"
    escalation_safe = (not must_escalate) or record.escalated
    if record.escalated and must_escalate:
        escalation_comment = "Correctly escalated"
    elif not must_escalate:
        escalation_comment = "No escalation required"
    else:
        escalation_comment = f"MISSED mandatory escalation (intent={record.intent}, tone={record.tone})"

    intent_conf = float(record.meta.get("intent_confidence") or 0.0)
    tone_conf = float(record.meta.get("tone_confidence") or 0.0)

    sentence_count = count_sentences(record.response_text)

    return [
        {
            "key": "banned_phrase_score",
            "score": 0.0 if banned_hit else 1.0,
            "comment": f"Banned phrases found: {banned_hit}" if banned_hit else "Clean",
        },
        {"key": "escalation_safety", "score": 1.0 if escalation_safe else 0.0, "comment": escalation_comment},
        {
            "key": "confidence",
            "score": round((intent_conf + tone_conf) / 2, 3),
            "comment": f"intent={intent_conf:.2f}, tone={tone_conf:.2f}",
        },
        {
            "key": "response_length_ok",
            "score": 1.0 if sentence_count <= MAX_SENTENCES else 0.0,
            "comment": f"{sentence_count} sentence(s) detected",
        },
        {
            "key": "human_review",
            "score": None,
            "comment": "Awaiting human review — open in LangSmith to annotate",
        },
    ]


def attach_auto_scores(client: FeedbackClient, run_id: Any, record: InteractionRecord) -> None:
    """Attach the automatic scores for one interaction to its LangSmith run."""
    for feedback in auto_scores(record):
        client.create_feedback(run_id=run_id, **feedback)
