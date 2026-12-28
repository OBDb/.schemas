#!/usr/bin/env python3
"""Check or format a repository's trouble codes in dtcs/v1/default.json."""
import argparse
import json
import sys
from pathlib import Path

from python.dtcs import CODES_FILE, find_problems, format_document, other_files, schema_problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['check', 'format'])
    parser.add_argument('folder', type=Path, help="The repository's dtcs folder")
    args = parser.parse_args()

    path = args.folder / CODES_FILE
    if not path.is_file():
        print(f'✗ {path} is missing', file=sys.stderr)
        return 1
    content = path.read_text(encoding='utf-8')
    try:
        document = json.loads(content)
    except json.JSONDecodeError as error:
        print(f'✗ {path} is not valid JSON: {error}', file=sys.stderr)
        return 1

    if args.action == 'format':
        path.write_text(format_document(document), encoding='utf-8')
        return 0

    # The other checks read fields the schema requires, so they wait for it to pass.
    problems = schema_problems(document)
    if not problems:
        problems = find_problems(document)
        if content != format_document(document):
            problems.append('needs reformatting')
    problems += other_files(args.folder)
    for problem in problems:
        print(f'✗ {problem}', file=sys.stderr)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
