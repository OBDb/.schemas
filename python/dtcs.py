"""Checks, formats and builds a repository's dtcs folder."""

import json
from itertools import combinations
from pathlib import Path
from typing import Any, Dict, List

from jsonschema import Draft7Validator

try:
    from python.ecu_entries import filter_matches
except ImportError:
    from ecu_entries import filter_matches

BUILT_VERSION = 1
GROUPS_FILE = 'groups.json'
MAKE_FILE = 'make.json'
SCHEMAS_FOLDER = Path(__file__).parent.parent
MODEL_YEARS = range(1900, 2101)
FIELD_ORDER = ['id', 'code', 'title', 'group', 'path', 'status', 'confirmedBy', 'appliesTo', 'explanation']


def _entry_line(entry: Dict[str, Any]) -> str:
    known = [key for key in FIELD_ORDER if key in entry]
    others = [key for key in entry if key not in FIELD_ORDER]
    return json.dumps({key: entry[key] for key in known + others}, ensure_ascii=False)


def _sort_key(entry: Dict[str, Any]) -> tuple:
    # An entry for every car comes before the ones limited to some cars.
    return (
        entry.get('code') or entry.get('id', ''),
        'appliesTo' in entry,
        json.dumps(entry.get('appliesTo', {}), sort_keys=True),
    )


def format_document(document: Dict[str, Any]) -> str:
    """Write codes and groups one entry per line, keeping fields it doesn't know."""
    parts = []
    for key, value in document.items():
        if key in ('codes', 'groups'):
            lines = ',\n'.join(f'    {_entry_line(entry)}' for entry in sorted(value, key=_sort_key))
            parts.append(f'  "{key}": [\n{lines}\n  ]' if lines else f'  "{key}": []')
        else:
            parts.append(f'  {json.dumps(key)}: {json.dumps(value, ensure_ascii=False)}')
    return '{\n' + ',\n'.join(parts) + '\n}\n' if parts else '{}\n'


def source_files(folder: Path) -> List[Path]:
    return sorted(folder.glob('*.json'))


def code_files(folder: Path) -> List[Path]:
    return [path for path in source_files(folder) if path.name not in (GROUPS_FILE, MAKE_FILE)]


def _load(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding='utf-8'))


def _limits_overlap(kind: str, first: Any, second: Any) -> bool:
    if kind == 'years':
        return any(filter_matches(first, year) and filter_matches(second, year) for year in MODEL_YEARS)
    if isinstance(first, list) and isinstance(second, list):
        return any(value in second for value in first)
    return True


def match_the_same_car(first: Dict[str, Any], second: Dict[str, Any]) -> bool:
    """Whether some car fits both entries and neither has more kinds of limit.

    An app uses the entry with the most kinds of limit, so two entries with the
    same number would leave it nothing to choose by.
    """
    first_limits, second_limits = first.get('appliesTo', {}), second.get('appliesTo', {})
    if first['code'] != second['code'] or len(first_limits) != len(second_limits):
        return False
    shared = first_limits.keys() & second_limits.keys()
    return all(_limits_overlap(kind, first_limits[kind], second_limits[kind]) for kind in shared)


def schema_problems(path: Path) -> List[str]:
    """Check one file against the schema for its kind."""
    name = {GROUPS_FILE: 'dtc-groups.json', MAKE_FILE: 'dtc-make.json'}.get(path.name, 'dtcs.json')
    errors = Draft7Validator(_load(SCHEMAS_FOLDER / name)).iter_errors(_load(path))
    return [f'{path.name}: {"/".join(map(str, error.path)) or "file"}: {error.message}' for error in errors]


def find_problems(folder: Path) -> List[str]:
    """Find what the JSON schema can't: misfiled, repeated and ungrouped codes."""
    problems = []
    groups_path = folder / GROUPS_FILE
    group_ids = [group['id'] for group in _load(groups_path)['groups']] if groups_path.exists() else []
    for repeated in sorted({group for group in group_ids if group_ids.count(group) > 1}):
        problems.append(f'{GROUPS_FILE}: group {repeated} is listed more than once')

    entries = []
    for path in code_files(folder):
        for entry in _load(path)['codes']:
            entries.append(entry)
            code = entry['code']
            if code[:2] != path.stem:
                problems.append(f'{path.name}: {code} belongs in {code[:2]}.json')
            if 'group' in entry and entry['group'] not in group_ids:
                problems.append(f'{path.name}: {code} names group {entry["group"]}, which {GROUPS_FILE} lacks')
    for first, second in combinations(entries, 2):
        if match_the_same_car(first, second):
            problems.append(
                f'{first["code"]}: "{first["title"]}" and "{second["title"]}" can both match the same car equally well'
            )
    return problems


def build(folder: Path) -> str:
    """Join a folder's files into the one an app downloads, with every field kept."""
    built: Dict[str, Any] = {'version': BUILT_VERSION}
    if (folder / MAKE_FILE).exists():
        built.update(_load(folder / MAKE_FILE))
    built['codes'] = [entry for path in code_files(folder) for entry in _load(path)['codes']]
    if (folder / GROUPS_FILE).exists():
        built.update(_load(folder / GROUPS_FILE))
    return format_document(built)
