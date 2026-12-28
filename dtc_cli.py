#!/usr/bin/env python3
"""Check, format or build a repository's dtcs folder."""
import argparse
import json
import sys
from pathlib import Path

from python.dtcs import build, find_problems, format_document, schema_problems, source_files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['check', 'format', 'build'])
    parser.add_argument('folder', type=Path)
    parser.add_argument('-o', '--output', type=Path, help='Where build writes its file')
    args = parser.parse_args()

    if not args.folder.is_dir():
        print(f'✗ {args.folder} is not a folder', file=sys.stderr)
        return 1

    if args.action == 'format':
        for path in source_files(args.folder):
            path.write_text(format_document(json.loads(path.read_text(encoding='utf-8'))), encoding='utf-8')
        return 0

    # The other checks read fields the schema requires, so they wait for it to pass.
    problems = [problem for path in source_files(args.folder) for problem in schema_problems(path)]
    if not problems:
        problems = find_problems(args.folder)
    if args.action == 'check':
        for path in source_files(args.folder):
            content = path.read_text(encoding='utf-8')
            if content != format_document(json.loads(content)):
                problems.append(f'{path.name}: needs reformatting')
    for problem in problems:
        print(f'✗ {problem}', file=sys.stderr)
    if problems:
        return 1

    if args.action == 'build':
        output = args.output or args.folder / 'built' / 'v1.json'
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(build(args.folder), encoding='utf-8')
    return 0


if __name__ == '__main__':
    sys.exit(main())
