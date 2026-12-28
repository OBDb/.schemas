"""Tests for the trouble code schema, checks and formatting."""

import json
from pathlib import Path

import pytest
from jsonschema import ValidationError, validate

from python.dtcs import find_problems, format_document, match_the_same_car, other_files, schema_problems

ROOT = Path(__file__).parent.parent
ENTRY = {'code': 'P0420', 'title': 'Catalyst working below its limit, bank 1', 'status': 'confirmed'}
GROUP = {'id': 'catalyst', 'title': 'Catalytic converter', 'explanation': {'text': 'Cleans the exhaust.'}}


def schema(name):
    return json.loads((ROOT / name).read_text())


@pytest.mark.parametrize('extra', [
    {},
    {'group': 'catalyst'},
    {'confirmedBy': 'primary'},
    {'path': 'Emissions'},
    {'appliesTo': {'years': {'from': 2007, 'to': 2012}, 'models': ['370Z']}},
    {'appliesTo': {'modules': ['engine'], 'failures': ['1A']}},
])
def test_accepts_optional_fields(extra):
    validate({'codes': [{**ENTRY, **extra}]}, schema('dtcs.json'))


@pytest.mark.parametrize('extra', [
    {'titel': 'Misspelled'},
    {'appliesTo': {'model': ['370Z']}},
    {'appliesTo': {}},
    {'years': {'from': 2007}},
    {'path': 'Exhaust.Catalyst'},
    {'appliesTo': {'path': 'Emissions'}},
    {'code': 'P042'},
    {'code': 'P4420'},
    {'status': 'verified'},
    {'confirmedBy': 'A named manual'},
])
def test_rejects_mistakes(extra):
    with pytest.raises(ValidationError):
        validate({'codes': [{**ENTRY, **extra}]}, schema('dtcs.json'))


@pytest.mark.parametrize('field', ['code', 'title', 'status'])
def test_requires_code_title_and_status(field):
    entry = {key: value for key, value in ENTRY.items() if key != field}
    with pytest.raises(ValidationError):
        validate({'codes': [entry]}, schema('dtcs.json'))


def test_one_file_holds_groups_codes_and_the_lead_make():
    document = {'leadMake': {'repo': 'Chevrolet'}, 'groups': [GROUP], 'codes': [ENTRY]}
    assert schema_problems(document) == []
    assert schema_problems({'codes': []}) == []


@pytest.mark.parametrize('change', [
    {'groups': [{**GROUP, 'explanation': 'Bare text'}]},
    {'groups': [{**GROUP, 'path': 'Exhaust'}]},
    {'leadMake': 'Chevrolet'},
    {'lead': {'repo': 'Chevrolet'}},
    {'version': 1},
])
def test_rejects_mistakes_outside_the_codes(change):
    assert len(schema_problems({'codes': [ENTRY], **change})) == 1


def test_requires_codes():
    assert len(schema_problems({'groups': [GROUP]})) == 1


def test_module_types_match_the_signal_schema():
    assert schema('dtcs.json')['definitions']['ecuTypeEnum'] == schema('signals.json')['definitions']['ecuTypeEnum']


def test_paths_match_the_signal_schema():
    own, signal = (schema(name)['definitions']['pathPattern'] for name in ('dtcs.json', 'signals.json'))
    assert own['pattern'] == signal['pattern']


def test_accepts_a_path_on_a_group():
    assert schema_problems({'groups': [{**GROUP, 'path': 'Emissions'}], 'codes': []}) == []


def test_format_puts_one_sorted_entry_on_each_line():
    limited = {**ENTRY, 'appliesTo': {'models': ['370Z']}}
    other = {**ENTRY, 'code': 'P0401'}
    lines = format_document({'codes': [limited, ENTRY, other]}).splitlines()
    assert [json.loads(line.strip().rstrip(',')) for line in lines[2:-2]] == [other, ENTRY, limited]


def test_format_keeps_fields_it_does_not_know():
    entry = {**ENTRY, 'causes': [{'text': 'Made up'}], 'appliesTo': {'engine': ['Made up']}}
    document = {'madeUp': 1, 'groups': [{**GROUP, 'madeUp': {'text': 'Made up'}}], 'codes': [entry]}
    assert json.loads(format_document(document)) == document


def test_finds_repeated_groups_missing_groups_and_tied_codes():
    document = {'groups': [GROUP, GROUP], 'codes': [ENTRY, ENTRY, {**ENTRY, 'code': 'P1000', 'group': 'missing'}]}
    assert find_problems(document) == [
        'group catalyst is listed more than once',
        'P1000 names group missing, which "groups" lacks',
        f'P0420: "{ENTRY["title"]}" and "{ENTRY["title"]}" can both match the same car equally well',
    ]


def test_finds_a_second_file(tmp_path):
    (tmp_path / 'v1').mkdir()
    (tmp_path / 'v1' / 'default.json').write_text('{}')
    assert other_files(tmp_path) == []
    (tmp_path / 'groups.json').write_text('{}')
    assert other_files(tmp_path) == ['groups.json: only v1/default.json belongs here']


@pytest.mark.parametrize('first, second, overlaps', [
    ({'years': {'from': 2007, 'to': 2012}}, {'years': {'from': 2010, 'to': 2014}}, True),
    ({'years': {'from': 2007, 'to': 2012}}, {'years': {'from': 2013}}, False),
    ({'years': {'to': 2012}}, {'years': {'years': [2012]}}, True),
    ({'models': ['370Z', 'Juke']}, {'models': ['Juke']}, True),
    ({'models': ['370Z']}, {'models': ['Juke']}, False),
    ({'models': ['370Z']}, {'modules': ['engine']}, True),
    ({'models': ['370Z'], 'failures': ['1A']}, {'models': ['370Z'], 'failures': ['1B']}, False),
    ({'models': ['370Z'], 'years': {'from': 2010}}, {'models': ['370Z'], 'modules': ['engine']}, True),
    ({'models': ['370Z'], 'years': {'from': 2010}}, {'models': ['370Z']}, False),
    ({}, {'models': ['370Z']}, False),
    ({}, {}, True),
])
def test_entries_that_match_the_same_car_equally_well(first, second, overlaps):
    entries = [{**ENTRY, **({'appliesTo': limits} if limits else {})} for limits in (first, second)]
    assert match_the_same_car(*entries) == overlaps
    assert match_the_same_car(*reversed(entries)) == overlaps


def test_different_codes_never_match_the_same_car():
    assert not match_the_same_car(ENTRY, {**ENTRY, 'code': 'P0430'})
