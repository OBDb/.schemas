"""Checks and formats a repository's trouble code file."""

import json
from itertools import combinations
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Sequence

from jsonschema import Draft7Validator

try:
    from python.can.repo_utils import MAKES_WITH_HYPHENS, extract_make_from_repo_name
    from python.ecu_entries import filter_matches
except ImportError:
    from can.repo_utils import MAKES_WITH_HYPHENS, extract_make_from_repo_name
    from ecu_entries import filter_matches

CODES_FOLDER = 'dtcs'
CODES_FILE = Path('v1') / 'default.json'
SCHEMA_FILE = Path(__file__).parent.parent / 'dtcs.json'
ROOT_REPO = 'SAEJ2012'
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


def schema_problems(document: Dict[str, Any]) -> List[str]:
    errors = Draft7Validator(json.loads(SCHEMA_FILE.read_text(encoding='utf-8'))).iter_errors(document)
    return [f'{"/".join(map(str, error.path)) or "file"}: {error.message}' for error in errors]


class Ancestor(NamedTuple):
    repo: str
    # Whether a file names it as its parent, rather than it being the usual one.
    named: bool
    # None when the repository isn't in the folder or has no trouble codes.
    document: Optional[Dict[str, Any]]


def usual_parent(repo: str) -> str:
    """A model's make, or SAEJ2012 for a make."""
    if repo in MAKES_WITH_HYPHENS:
        return ROOT_REPO
    return extract_make_from_repo_name(repo) or ROOT_REPO


def ancestors(repo: str, document: Dict[str, Any], repos: Path) -> List[Ancestor]:
    """Walk from a repository up to SAEJ2012, through the clones in a folder.

    It stops early at a named parent the folder lacks, since that one's own
    parent is unknown. Raises ValueError when the parents form a loop.
    """
    found: List[Ancestor] = []
    current: Optional[Dict[str, Any]] = document
    visited = [repo]
    while visited[-1] != ROOT_REPO:
        named = (current or {}).get('parent', {}).get('repo')
        parent = named or usual_parent(visited[-1])
        if parent in visited:
            raise ValueError(f'the parents form a loop: {" > ".join(visited + [parent])}')
        visited.append(parent)
        path = repos / parent / CODES_FOLDER / CODES_FILE
        current = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None
        found.append(Ancestor(parent, named is not None, current))
        if named and not (repos / parent).is_dir():
            break
    return found


def ancestor_problems(chain: Sequence[Ancestor], repos: Path) -> List[str]:
    """A make or model without a repository is skipped. A named parent and SAEJ2012 have to exist."""
    return [
        f'{ancestor.repo} is a parent, but {repos} has no such repository'
        for ancestor in chain
        if (ancestor.named or ancestor.repo == ROOT_REPO) and not (repos / ancestor.repo).is_dir()
    ]


def find_problems(document: Dict[str, Any], above: Sequence[Dict[str, Any]] = ()) -> List[str]:
    """Find what the JSON schema can't: repeated groups, missing groups and tied codes."""
    problems = []
    known_ids = {group['id'] for file in (document, *above) for group in file.get('groups', [])}
    group_ids = [group['id'] for group in document.get('groups', [])]
    for repeated in sorted({group for group in group_ids if group_ids.count(group) > 1}):
        problems.append(f'group {repeated} is listed more than once')
    for entry in document['codes']:
        if 'group' in entry and entry['group'] not in known_ids:
            problems.append(f'{entry["code"]} names group {entry["group"]}, which neither this file nor one above it has')
    for first, second in combinations(document['codes'], 2):
        if match_the_same_car(first, second):
            problems.append(
                f'{first["code"]}: "{first["title"]}" and "{second["title"]}" can both match the same car equally well'
            )
    return problems


def other_files(folder: Path) -> List[str]:
    """Codes and groups are defined once, so no other file belongs in the folder."""
    others = [path for path in folder.rglob('*.json') if path != folder / CODES_FILE]
    return [f'{path.relative_to(folder)}: only {CODES_FILE} belongs here' for path in sorted(others)]
