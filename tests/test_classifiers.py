"""Word-boundary matching, the classifier traps it fixes, the policy order, and the reply style rules."""

import pytest

from karen_whisperer.policy.matching import contains_any
from karen_whisperer.policy.pipeline import evaluate_transcript
from karen_whisperer.policy.policy_engine import decide_policy
from karen_whisperer.policy.banned_phrases import count_sentences, find_banned_phrases
from karen_whisperer.policy.tone_classifier import classify_tone
from karen_whisperer.policy.intent_classifier import classify_intent


@pytest.mark.parametrize(
    ("text", "phrases", "expected"),
    [
        ("I have an issue", ["sue"], False),
        ("where is the lawn care", ["law"], False),
        ("I will sue you", ["sue"], True),
        ("what are your prices", ["price"], True),
        ("two managers ignored me", ["manager"], True),
        ("what do the laws say", ["law"], True),
        ("the glasses are broken", ["glass"], True),
        ("WHERE IS the coffee", ["where is"], True),
        ("nowhere is safe", ["where is"], False),
        ("I’m looking for coffee", ["i'm looking for"], True),
        ("I'm looking for coffee", ["i’m looking for"], True),
        ("how much (roughly)?", ["how much"], True),
        ("", ["anything"], False),
        ("anything", [], False),
    ],
)
def test_contains_any_matches_whole_words_with_plurals(text: str, phrases: list[str], expected: bool) -> None:
    assert contains_any(text, phrases) is expected


def test_an_issue_is_not_a_threat_to_sue() -> None:
    outcome = evaluate_transcript("i have an issue with my receipt")

    assert outcome.tone.tone == "neutral"
    assert outcome.decision.escalate is False


def test_lawn_care_is_a_product_question_not_a_legal_one() -> None:
    assert classify_intent("where is the lawn care stuff").intent == "product_question"
    assert classify_intent("lawn chairs would be nice").intent == "general_help"


def test_a_plain_question_is_neutral_not_confused() -> None:
    outcome = evaluate_transcript("Do you have any gluten free bread and where is it?")

    assert (outcome.intent.intent, outcome.tone.tone) == ("product_question", "neutral")


def test_anger_is_read_from_wording_without_an_exclamation_mark() -> None:
    assert classify_tone("this is unacceptable i am so mad right now").tone == "angry"
    assert classify_tone("Great, thanks!").tone == "neutral"


def test_tone_cues_by_wording() -> None:
    assert classify_tone("stop harassing me").tone == "hostile"
    assert classify_tone("this is taking so long").tone == "frustrated"
    assert classify_tone("it's my first time here").tone == "confused"
    assert classify_tone("").tone == "neutral"


def test_intent_rules_keep_their_precedence() -> None:
    assert classify_intent("I want your manager to fix this price").intent == "manager_request"
    assert classify_intent("where is the refund desk").intent == "pricing_issue"
    assert classify_intent("do you have beer").intent == "product_question"
    assert classify_intent("can you sell beer to my son").intent == "compliance_sensitive"
    assert classify_intent("i am going to sue this place").intent == "hostile_interaction"


def test_policy_checks_run_in_the_documented_order() -> None:
    manager = decide_policy("manager_request", "hostile", intent_confidence=0.1)
    compliance = decide_policy("compliance_sensitive", "hostile", intent_confidence=0.1)
    hostile = decide_policy("product_question", "hostile", intent_confidence=0.1)
    unsure = decide_policy("product_question", "neutral", intent_confidence=0.1)
    product = decide_policy("product_question", "angry", intent_confidence=0.9, tone_confidence=0.9)
    confused = decide_policy("general_help", "confused", intent_confidence=0.6, tone_confidence=0.75)

    assert (manager.policy, manager.escalate_target) == ("escalate_to_manager", "manager")
    assert (compliance.policy, compliance.escalate) == ("decline_and_escalate", True)
    assert (hostile.policy, hostile.escalate_target) == ("reassure_and_escalate", "manager")
    assert (unsure.policy, unsure.escalate_target) == ("route_to_staff", "staff")
    assert (product.policy, product.escalate) == ("clarify", False)
    assert (confused.policy, confused.escalate) == ("clarify", False)


def test_banned_phrases_are_found_in_list_order_with_curly_apostrophes() -> None:
    reply = "You need to wait. That’s not my fault, so CALM DOWN."

    assert find_banned_phrases(reply) == ["calm down", "that's not my fault", "you need to"]
    assert find_banned_phrases("Happy to help.") == []


@pytest.mark.parametrize(
    ("reply", "sentences"),
    [
        ("", 1),
        ("Aisle three", 1),
        ("It's in aisle three.", 1),
        ("It's $6.99 in aisle 1. Anything else?", 2),
        ("Sure! It's by the door. Want a bag? Great", 4),
        ("Really?! Yes...", 2),
    ],
)
def test_sentences_are_counted_without_splitting_prices(reply: str, sentences: int) -> None:
    assert count_sentences(reply) == sentences
