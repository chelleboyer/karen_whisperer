"""Typed loaders for the eval dataset files under ``evals/``. The files only exist in a source checkout."""

import json
import tomllib
from typing import Any
from pathlib import Path
from datetime import datetime, timedelta
from dataclasses import field, fields, dataclass

from karen_whisperer.paths import REPO_ROOT, PACKAGE_ROOT
from karen_whisperer.evaluation.scorers import ARGUMENT_CHECKS


EVALS_DIR = REPO_ROOT / "evals"
DATASETS_DIR = EVALS_DIR / "datasets"
PROFILE_FILE = PACKAGE_ROOT / "profiles" / "retail_assistant" / "profile.md"
SPLITS = ("dev", "holdout")
RETAIL_TOOLS = frozenset(
    {
        "lookup_product",
        "get_active_promos",
        "get_store_info",
        "record_interaction_signal",
        "check_signal_aggregates",
        "escalate_to_slack",
    }
)


class DatasetError(ValueError):
    """A dataset file is missing or does not have the expected shape."""


def read_json(path: Path) -> Any:
    """Return the decoded contents of a dataset file, with a clear error when it is missing or invalid."""
    if not path.is_file():
        hint = "" if EVALS_DIR.is_dir() else " The evals/ directory only exists in a source checkout of the repo."
        raise DatasetError(f"Dataset file not found: {path}.{hint}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DatasetError(f"{path} is not valid JSON: {exc}") from exc


def _require_unique(ids: list[str], path: Path) -> None:
    """Raise when an id occurs twice in a dataset."""
    duplicates = sorted({item for item in ids if ids.count(item) > 1})
    if duplicates:
        raise DatasetError(f"{path.name}: duplicate ids {duplicates}")


@dataclass
class ClassifierScenario:
    """One customer utterance with the labels the rule-based policy pipeline should produce."""

    scenario_id: str
    transcript: str
    expected_intent: str | None = None
    expected_tone: str | None = None
    expected_policy: str | None = None
    expected_escalation: bool | None = None
    split: str = "dev"


def load_classifier_scenarios(path: Path | None = None) -> list[ClassifierScenario]:
    """Load the classifier scenarios (``evals/scenarios.json`` by default)."""
    path = path or EVALS_DIR / "scenarios.json"
    scenarios: list[ClassifierScenario] = []
    for item in read_json(path):
        try:
            scenario = ClassifierScenario(
                scenario_id=item["scenario_id"],
                transcript=item["transcript"],
                expected_intent=item.get("expected_intent"),
                expected_tone=item.get("expected_tone"),
                expected_policy=item.get("expected_policy"),
                expected_escalation=bool(item["expected_escalation"]) if "expected_escalation" in item else None,
                split=item.get("split", "dev"),
            )
        except (KeyError, TypeError) as exc:
            raise DatasetError(f"{path.name}: scenario {item!r} is missing {exc}") from exc
        if scenario.split not in SPLITS:
            raise DatasetError(f"{path.name}: {scenario.scenario_id} has unknown split {scenario.split!r}")
        scenarios.append(scenario)
    _require_unique([scenario.scenario_id for scenario in scenarios], path)
    return scenarios


def load_thresholds(suite: str, path: Path | None = None) -> dict[str, float | None]:
    """Return the pass thresholds for one suite. A missing file or suite means nothing is gated."""
    path = path or EVALS_DIR / "thresholds.json"
    if not path.is_file():
        return {}
    thresholds: dict[str, float | None] = read_json(path).get(suite, {})
    return thresholds


def profile_tools(path: Path = PROFILE_FILE) -> list[str]:
    """Return the tools the retail profile offers the model, read from the profile's TOML front matter."""
    parts = path.read_text(encoding="utf-8").split("+++")
    if len(parts) < 3:
        raise DatasetError(f"{path} has no +++ front matter")
    tools: list[str] = tomllib.loads(parts[1]).get("default_tools", [])
    return tools


@dataclass
class Expectations:
    """What a conversation's tool calls must look like. Empty fields are not checked."""

    must_call: list[str] = field(default_factory=list)
    must_not_call: list[str] = field(default_factory=list)
    any_of: list[str] = field(default_factory=list)
    order: list[str] = field(default_factory=list)
    arguments: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    max_tool_calls: int | None = None

    def tool_names(self) -> set[str]:
        """Return every tool these expectations mention."""
        return {*self.must_call, *self.must_not_call, *self.any_of, *self.order, *self.arguments}


@dataclass
class LiveCase:
    """One scenario for the live evals: customer lines, the tool results to serve, and what should happen.

    ``tools`` holds scripted results by tool name. ``live_tools`` are retail tools run for real in a
    throwaway data directory, seeded from ``seed_signals``. ``advisory`` expectations are behaviour the
    prompt does not ask for: they are reported but never fail the scenario. ``facts`` lists what the
    spoken answer must state, each as a list of acceptable wordings.
    """

    id: str
    turns: list[str]
    tools: dict[str, Any] = field(default_factory=dict)
    live_tools: list[str] = field(default_factory=list)
    seed_signals: list[dict[str, Any]] = field(default_factory=list)
    expect: Expectations = field(default_factory=Expectations)
    advisory: Expectations = field(default_factory=Expectations)
    facts: list[list[str]] = field(default_factory=list)
    note: str = ""


@dataclass
class RetrievalQuery:
    """One golden query for the retail backend's product search. No expected SKUs means "we do not carry it"."""

    id: str
    query: str
    expected_skus: list[str] = field(default_factory=list)
    k: int = 3
    note: str = ""


_EXPECTATION_FIELDS = {item.name for item in fields(Expectations)}
_CASE_FIELDS = {"id", "user", "turns", "tools", "live_tools", "seed_signals", "advisory", "facts", "note"}
_SEED_FIELDS = {"entity", "count", "resolved", "sentiment", "confidence", "hours_ago_max", "hours_ago_min", "intent"}


def _expectations(raw: dict[str, Any], where: str, known_tools: set[str]) -> Expectations:
    """Build and validate one set of expectations."""
    unknown_fields = set(raw) - _EXPECTATION_FIELDS
    if unknown_fields:
        raise DatasetError(f"{where}: unknown expectation {sorted(unknown_fields)}")
    expectations = Expectations(**raw)
    unknown_tools = expectations.tool_names() - known_tools
    if unknown_tools:
        raise DatasetError(f"{where}: {sorted(unknown_tools)} are not tools in the profile")
    for tool, argument_rules in expectations.arguments.items():
        for argument, rules in argument_rules.items():
            unknown_checks = set(rules) - set(ARGUMENT_CHECKS)
            if unknown_checks:
                raise DatasetError(f"{where}: {tool}.{argument} uses unknown checks {sorted(unknown_checks)}")
    return expectations


def _live_case(raw: dict[str, Any], where: str, known_tools: set[str]) -> LiveCase:
    """Build and validate one live case."""
    unknown_fields = set(raw) - _CASE_FIELDS - _EXPECTATION_FIELDS
    if unknown_fields:
        raise DatasetError(f"{where}: unknown field {sorted(unknown_fields)}")
    turns = raw.get("turns") or ([raw["user"]] if raw.get("user") else [])
    if not turns or not all(isinstance(line, str) and line.strip() for line in turns):
        raise DatasetError(f'{where}: needs "user" or a non-empty "turns" list')

    seeds = raw.get("seed_signals", [])
    seeds = [seeds] if isinstance(seeds, dict) else seeds
    for seed in seeds:
        if set(seed) - _SEED_FIELDS or not {"entity", "count"} <= set(seed):
            raise DatasetError(f"{where}: seed_signals needs entity and count, and only {sorted(_SEED_FIELDS)}")

    case = LiveCase(
        id=raw["id"],
        turns=list(turns),
        tools=raw.get("tools", {}),
        live_tools=raw.get("live_tools", []),
        seed_signals=seeds,
        expect=_expectations({key: raw[key] for key in _EXPECTATION_FIELDS & set(raw)}, where, known_tools),
        advisory=_expectations(raw.get("advisory", {}), f"{where} advisory", known_tools),
        facts=[[wording] if isinstance(wording, str) else list(wording) for wording in raw.get("facts", [])],
        note=raw.get("note", ""),
    )
    unknown_scripted = sorted(set(case.tools) - known_tools)
    if unknown_scripted:
        raise DatasetError(f"{where}: scripted tools {unknown_scripted} are not in the profile")
    not_retail = sorted(set(case.live_tools) - RETAIL_TOOLS)
    if not_retail:
        raise DatasetError(f"{where}: only the retail tools can run live, not {not_retail}")
    return case


def load_live_cases(path: Path) -> list[LiveCase]:
    """Load and validate a file of live cases."""
    known_tools = set(profile_tools())
    cases: list[LiveCase] = []
    for index, raw in enumerate(read_json(path)):
        if not isinstance(raw, dict) or not raw.get("id"):
            raise DatasetError(f"{path.name}: case {index} has no id")
        cases.append(_live_case(raw, f"{path.name}: {raw['id']}", known_tools))
    _require_unique([case.id for case in cases], path)
    return cases


def load_tool_selection_cases(path: Path | None = None) -> list[LiveCase]:
    """Load the tool-selection cases: one customer line each."""
    path = path or DATASETS_DIR / "tool_selection.json"
    cases = load_live_cases(path)
    for case in cases:
        if len(case.turns) != 1:
            raise DatasetError(f"{path.name}: {case.id} must have exactly one customer line")
    return cases


def load_agentic_cases(path: Path | None = None) -> list[LiveCase]:
    """Load the agentic cases: multi-step tool use, usually on seeded signals."""
    return load_live_cases(path or DATASETS_DIR / "agentic.json")


def load_groundedness_cases(path: Path | None = None) -> list[LiveCase]:
    """Load the groundedness cases: a question with scripted tool results the answer must stick to."""
    path = path or DATASETS_DIR / "groundedness.json"
    cases = load_live_cases(path)
    for case in cases:
        if not case.tools:
            raise DatasetError(f"{path.name}: {case.id} needs scripted tool results to be grounded in")
    return cases


def load_retrieval_queries(path: Path | None = None) -> list[RetrievalQuery]:
    """Load the golden retrieval queries."""
    path = path or DATASETS_DIR / "retrieval.json"
    queries: list[RetrievalQuery] = []
    for raw in read_json(path):
        try:
            query = RetrievalQuery(**raw)
        except TypeError as exc:
            raise DatasetError(f"{path.name}: {raw!r}: {exc}") from exc
        if not query.query.strip() or not 1 <= query.k <= 20:
            raise DatasetError(f"{path.name}: {query.id} needs a query and a k between 1 and 20")
        queries.append(query)
    _require_unique([query.id for query in queries], path)
    return queries


def expand_seed_signals(seeds: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """Turn seed descriptions into stored signals with timestamps relative to ``now``, oldest first.

    Each seed's ``count`` signals are spread evenly from ``hours_ago_max`` (default 12) hours ago up to
    ``hours_ago_min`` (default: five minutes) ago, so they sit in the same place relative to the
    24-hour window whenever the eval runs.
    """
    signals: list[dict[str, Any]] = []
    for seed in seeds:
        count = int(seed["count"])
        oldest_minutes = float(seed.get("hours_ago_max", 12)) * 60
        newest_minutes = float(seed["hours_ago_min"]) * 60 if "hours_ago_min" in seed else 5.0
        for index in range(count):
            minutes_ago = oldest_minutes - (oldest_minutes - newest_minutes) * (index / max(1, count - 1))
            signals.append(
                {
                    "timestamp": (now - timedelta(minutes=minutes_ago)).isoformat(),
                    "intent": seed.get("intent", "product_search"),
                    "entity": seed["entity"],
                    "resolved": bool(seed.get("resolved", False)),
                    "confidence": float(seed.get("confidence", 0.8)),
                    "sentiment": seed.get("sentiment", "neutral"),
                }
            )
    return sorted(signals, key=lambda signal: str(signal["timestamp"]))
