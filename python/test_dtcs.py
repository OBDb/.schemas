"""Tests for the trouble code schemas, checks and built file."""

import json
from pathlib import Path

import pytest
from jsonschema import ValidationError, validate

from python.dtcs import build, find_problems, format_document, match_the_same_car, schema_problems

ROOT = Path(__file__).parent.parent
ENTRY = {'code': 'P0420', 'title': 'Catalyst working below its limit, bank 1', 'status': 'confirmed'}
GROUP = {'id': 'catalyst', 'title': 'Catalytic converter', 'explanation': {'text': 'Cleans the exhaust.'}}


def schema(name):
    return json.loads((ROOT / name).read_text())


def write(folder, name, document):
    (folder / name).write_text(format_document(document))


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


def test_groups_and_make_reject_misspelled_fields():
    validate({'groups': [GROUP]}, schema('dtc-groups.json'))
    validate({'leadMake': {'repo': 'Chevrolet'}}, schema('dtc-make.json'))
    validate({}, schema('dtc-make.json'))
    with pytest.raises(ValidationError):
        validate({'groups': [{**GROUP, 'explanation': 'Bare text'}]}, schema('dtc-groups.json'))
    with pytest.raises(ValidationError):
        validate({'lead': {'repo': 'Chevrolet'}}, schema('dtc-make.json'))


def test_module_types_match_the_signal_schema():
    assert schema('dtcs.json')['definitions']['ecuTypeEnum'] == schema('signals.json')['definitions']['ecuTypeEnum']


@pytest.mark.parametrize('name', ['dtcs.json', 'dtc-groups.json'])
def test_paths_match_the_signal_schema(name):
    own, signal = (schema(file)['definitions']['pathPattern'] for file in (name, 'signals.json'))
    assert own['pattern'] == signal['pattern']


def test_accepts_a_path_on_a_group():
    validate({'groups': [{**GROUP, 'path': 'Emissions'}]}, schema('dtc-groups.json'))


def test_format_puts_one_sorted_entry_on_each_line():
    limited = {**ENTRY, 'appliesTo': {'models': ['370Z']}}
    other = {**ENTRY, 'code': 'P0401'}
    lines = format_document({'codes': [limited, ENTRY, other]}).splitlines()
    assert [json.loads(line.strip().rstrip(',')) for line in lines[2:-2]] == [other, ENTRY, limited]


def test_build_keeps_fields_it_does_not_know(tmp_path):
    entry = {**ENTRY, 'group': 'catalyst', 'causes': [{'text': 'Made up'}], 'appliesTo': {'engine': ['Made up']}}
    group = {**GROUP, 'madeUp': {'text': 'Made up'}}
    write(tmp_path, 'P0.json', {'codes': [entry]})
    write(tmp_path, 'groups.json', {'groups': [group]})
    write(tmp_path, 'make.json', {'leadMake': {'repo': 'Chevrolet'}, 'madeUp': 1})
    assert find_problems(tmp_path) == []
    assert json.loads(build(tmp_path)) == {
        'version': 1, 'leadMake': {'repo': 'Chevrolet'}, 'madeUp': 1, 'codes': [entry], 'groups': [group],
    }


def test_finds_misfiled_repeated_and_ungrouped_codes(tmp_path):
    write(tmp_path, 'P1.json', {'codes': [ENTRY, ENTRY, {**ENTRY, 'code': 'P1000', 'group': 'missing'}]})
    problems = find_problems(tmp_path)
    assert problems == [
        'P1.json: P0420 belongs in P0.json',
        'P1.json: P0420 belongs in P0.json',
        'P1.json: P1000 names group missing, which groups.json lacks',
        f'P0420: "{ENTRY["title"]}" and "{ENTRY["title"]}" can both match the same car equally well',
    ]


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


def test_reports_what_the_schema_rejects(tmp_path):
    write(tmp_path, 'P0.json', {'codes': [{**ENTRY, 'titel': 'Misspelled'}]})
    write(tmp_path, 'groups.json', {'groups': [GROUP]})
    assert len(schema_problems(tmp_path / 'P0.json')) == 1
    assert schema_problems(tmp_path / 'groups.json') == []
