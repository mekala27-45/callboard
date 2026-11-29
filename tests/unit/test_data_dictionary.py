"""The data dictionary covers every table and column, and the file on disk is current."""

from __future__ import annotations

import copy

import pytest

from scripts import data_dictionary as dictionary


def test_the_file_is_the_one_the_models_and_the_sentences_produce() -> None:
    written = dictionary.TARGET.read_text(encoding="utf-8")
    assert written == dictionary.render(), "Run: uv run python scripts/data_dictionary.py"


def test_a_column_without_a_sentence_stops_the_script() -> None:
    described = copy.deepcopy(dictionary.load())
    del described["app"]["accounts"]["handle"]
    with pytest.raises(dictionary.Incomplete, match=r"app\.accounts\.handle has no sentence"):
        dictionary.render(described)


def test_a_sentence_for_a_column_that_is_gone_stops_the_script() -> None:
    described = copy.deepcopy(dictionary.load())
    described["app"]["accounts"]["colour"] = "A column nobody has."
    with pytest.raises(dictionary.Incomplete, match=r"app\.accounts\.colour is no column"):
        dictionary.render(described)


def test_a_table_without_an_entry_stops_the_script() -> None:
    described = copy.deepcopy(dictionary.load())
    del described["upstream"]["faults"]
    with pytest.raises(dictionary.Incomplete, match=r"upstream\.faults has no entry"):
        dictionary.render(described)


def test_every_metric_says_its_unit_its_days_its_basis_and_its_source() -> None:
    metrics = dictionary.load()["metric"]
    assert len({metric["key"] for metric in metrics}) == len(metrics)
    for metric in metrics:
        for part in ("name", "definition", "unit", "days", "basis", "control", "sql"):
            assert metric[part].strip(), (metric["key"], part)
