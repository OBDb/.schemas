"""Checks, formats and builds a repository's dtcs folder."""

import json
from pathlib import Path
from typing import Any, Dict, List

BUILT_VERSION = 1
GROUPS_FILE = 'groups.json'
MAKE_FILE = 'make.json'
FIELD_ORDER = ['id', 'code', 'title', 'group', 'status', 'confirmedBy', 'appliesTo', 'explanation']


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


def find_problems(folder: Path) -> List[str]:
    """Find what the JSON schema can't: misfiled, repeated and ungrouped codes."""
    problems = []
    groups_path = folder / GROUPS_FILE
    group_ids = [group['id'] for group in _load(groups_path)['groups']] if groups_path.exists() else []
    for repeated in sorted({group for group in group_ids if group_ids.count(group) > 1}):
        problems.append(f'{GROUPS_FILE}: group {repeated} is listed more than once')

    seen = set()
    for path in code_files(folder):
        for entry in _load(path)['codes']:
            code = entry['code']
            if code[:2] != path.stem:
                problems.append(f'{path.name}: {code} belongs in {code[:2]}.json')
            limits = json.dumps(entry.get('appliesTo', {}), sort_keys=True)
            if (code, limits) in seen:
                problems.append(f'{path.name}: {code} is listed more than once for the same cars')
            seen.add((code, limits))
            if 'group' in entry and entry['group'] not in group_ids:
                problems.append(f'{path.name}: {code} names group {entry["group"]}, which {GROUPS_FILE} lacks')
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
