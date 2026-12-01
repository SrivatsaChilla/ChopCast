"""Load severity-mapping rules from `configs/labeling.yaml`.

Rules are versioned. A change to the rules file is a content-breaking
change that requires a new feature-store version.

See `docs/MODULE_DESIGN.md` §4.1.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml

from chopcast.errors import LabelingError


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------
CombinationStrategy = Literal["max", "min", "first"]


@dataclass(frozen=True)
class LabelingRules:
    """The in-memory shape of `configs/labeling.yaml`."""

    version: str
    none_patterns: tuple[tuple[str, re.Pattern[str]], ...]
    light_patterns: tuple[tuple[str, re.Pattern[str]], ...]
    moderate_patterns: tuple[tuple[str, re.Pattern[str]], ...]
    severe_patterns: tuple[tuple[str, re.Pattern[str]], ...]
    combination_strategy: CombinationStrategy
    chop_only_label: Literal["none", "light"]
    unknown_strategy: Literal["none", "moderate"]
    # A /TB value that only describes icing ("LT RIME") says nothing about
    # turbulence, so the mapper skips it unless a turbulence word is also present.
    icing_patterns: tuple[tuple[str, re.Pattern[str]], ...] = ()
    turbulence_word_patterns: tuple[tuple[str, re.Pattern[str]], ...] = ()

    @property
    def all_patterns(self) -> dict[str, tuple[tuple[str, re.Pattern[str]], ...]]:
        return {
            "None": self.none_patterns,
            "Light": self.light_patterns,
            "Moderate": self.moderate_patterns,
            "Severe": self.severe_patterns,
        }


# ---------------------------------------------------------------------------
# Loader
# ---------------------------------------------------------------------------
def _compile(name: str, raw_pattern: str) -> tuple[str, re.Pattern[str]]:
    """Wrap a raw YAML pattern string with case-insensitive, whole-token
    anchoring so substring matches don't bleed across word boundaries.
    """
    pattern = re.escape(raw_pattern)
    return raw_pattern, re.compile(pattern, re.IGNORECASE)


def _compile_word(raw_pattern: str) -> tuple[str, re.Pattern[str]]:
    """Whole-word match: "LT" hits "LT CHOP" but not "ALT" or "FLT"."""
    return raw_pattern, re.compile(rf"(?<![A-Z]){re.escape(raw_pattern)}(?![A-Z])", re.IGNORECASE)


def _load_patterns(
    section: list[str] | None, words: list[str] | None = None
) -> tuple[tuple[str, re.Pattern[str]], ...]:
    """Substring patterns from `section`, plus whole-word patterns from `words`."""
    return tuple(_compile(p, p) for p in section or ()) + tuple(_compile_word(w) for w in words or ())


def load_rules(path: Path) -> LabelingRules:
    """Load and validate the labeling rules file. Raises `LabelingError`."""
    if not path.exists():
        raise LabelingError(f"labeling rules file not found: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise LabelingError(f"invalid YAML in {path}: {e}") from e
    if not isinstance(data, dict):
        raise LabelingError(f"labeling rules must be a mapping, got {type(data).__name__}")

    version = data.get("version")
    if not isinstance(version, str):
        raise LabelingError("labeling rules missing 'version' string")

    strategy = data.get("combination_strategy", "max")
    if strategy not in ("max", "min", "first"):
        raise LabelingError(
            f"combination_strategy must be one of max|min|first, got {strategy!r}"
        )

    chop_only = data.get("chop_only_label", "light")
    if chop_only not in ("none", "light"):
        raise LabelingError(
            f"chop_only_label must be one of none|light, got {chop_only!r}"
        )

    unknown = data.get("unknown_strategy", "none")
    if unknown not in ("none", "moderate"):
        raise LabelingError(
            f"unknown_strategy must be one of none|moderate, got {unknown!r}"
        )

    words = data.get("whole_words") or {}
    if not isinstance(words, dict):
        raise LabelingError("whole_words must be a mapping of class -> list of words")

    return LabelingRules(
        version=version,
        none_patterns=_load_patterns(data.get("none"), words.get("none")),
        light_patterns=_load_patterns(data.get("light"), words.get("light")),
        moderate_patterns=_load_patterns(data.get("moderate"), words.get("moderate")),
        severe_patterns=_load_patterns(data.get("severe"), words.get("severe")),
        combination_strategy=strategy,
        chop_only_label=chop_only,  # type: ignore[arg-type]
        unknown_strategy=unknown,  # type: ignore[arg-type]
        icing_patterns=_load_patterns(None, data.get("icing_words")),
        turbulence_word_patterns=_load_patterns(None, data.get("turbulence_words")),
    )


__all__ = ["CombinationStrategy", "LabelingRules", "load_rules"]