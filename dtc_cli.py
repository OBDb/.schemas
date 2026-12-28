#!/usr/bin/env python3
"""Check or format a repository's trouble codes, or list the repositories above it."""
import argparse
import json
import sys
from pathlib import Path

from python.dtcs import (
    CODES_FILE, ancestor_problems, ancestors, find_problems, format_document, other_files, schema_problems,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['check', 'format', 'parents'])
    parser.add_argument('folder', type=Path, help="The repository's dtcs folder")
    parser.add_argument('--repo', help='The name of the repository, such as GMC-Sierra-1500')
    parser.add_argument('--repos', type=Path, help='A folder with clones of the repositories above it')
    args = parser.parse_args()
    if (args.repo is None) != (args.repos is None) or (args.action == 'parents' and not args.repo):
        parser.error('--repo and --repos go together, and parents needs both')

    path = args.folder / CODES_FILE
    try:
        content = path.read_text(encoding='utf-8')
        document = json.loads(content)
    except (OSError, json.JSONDecodeError) as error:
        print(f'✗ Unable to read {path}: {error}', file=sys.stderr)
        return 1

    if args.action == 'format':
        path.write_text(format_document(document), encoding='utf-8')
        return 0

    # The other checks read fields the schema requires, so they wait for it to pass.
    problems = schema_problems(document)
    chain = []
    if not problems and args.repo:
        try:
            chain = ancestors(args.repo, document, args.repos)
        except (ValueError, OSError) as error:
            problems.append(str(error))
    if args.action == 'parents':
        print('\n'.join(ancestor.repo for ancestor in chain))
    elif not problems:
        problems = ancestor_problems(chain, args.repos) if chain else []
        problems += find_problems(document, [ancestor.document for ancestor in chain if ancestor.document])
        if content != format_document(document):
            problems.append('needs reformatting')
        problems += other_files(args.folder)
    for problem in problems:
        print(f'✗ {problem}', file=sys.stderr)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
