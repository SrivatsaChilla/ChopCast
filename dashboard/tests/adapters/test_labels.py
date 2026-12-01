from __future__ import annotations

from adapters.labels import LabelService
from adapters.settings import AdapterSettings
from adapters.types import SourceState


def test_distribution_and_rules(full_settings):
    service = LabelService(full_settings)
    result = service.distribution()
    assert result.data is not None
    distribution = result.data
    assert distribution.total == 6
    assert distribution.labelled == 4
    assert distribution.unlabelled == 2
    assert distribution.rules_version == "v1"
    assert distribution.combined == {"None": 1, "Light": 1, "Moderate": 1, "Severe": 1}
    assert {item.mapped for item in distribution.primary} == {"None", "Light", "Moderate", "Severe"}
    assert distribution.warnings


def test_trainable_variants(full_settings):
    variants = LabelService(full_settings).trainable_variants()
    assert variants.data is not None
    counts = {variant.key: variant.count for variant in variants.data}
    assert counts == {"legacy": 3, "either": 3, "live_view": 3}


def test_missing_database(tmp_path):
    service = LabelService(AdapterSettings.from_env(tmp_path / "missing"))
    result = service.distribution()
    assert result.data is None
    assert result.status.state is SourceState.MISSING
    assert service.raw_value_preview() == []


def test_rules_use_whole_words_and_skip_icing(tmp_path):
    from adapters.labels import _Rules

    path = tmp_path / "labeling.yaml"
    path.write_text(
        "version: t\nlight: [LGT]\nsevere: [SEV]\n"
        "whole_words: {light: [LT]}\n"
        "icing_words: [RIME]\nturbulence_words: [CHOP]\n",
        encoding="utf-8",
    )
    rules = _Rules(path)
    assert rules.map("LT")[0] == "Light"
    assert rules.map("ALT")[0] == "None"  # "LT" inside a word is not a match
    assert rules.map("LT RIME") == ("Unlabelled", "icing only")
    assert rules.map("LGT CHOP LGT RIME")[0] == "Light"
