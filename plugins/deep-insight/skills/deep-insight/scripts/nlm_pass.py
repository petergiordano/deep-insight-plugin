#!/usr/bin/env python3
"""Ask NotebookLM one question and save cited quotes as a batch attempt."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys


QUOTED = re.compile(r'"([^"\n]*(?:\n[^"\n]*)*)"|“([^”]*)”')
MARKER = r'\[\s*\d+(?:\s*-\s*\d+)?(?:\s*,\s*\d+(?:\s*-\s*\d+)?)*\s*\]'
CITED = re.compile(r'[\s*_]*((?:' + MARKER + r'[\s*_]*)+)')


# --- Step 1: find quotes and their saved locations -----------------------------

def location(quote, text):
    """Find the first quote start after collapsing whitespace, keeping its line."""
    words = list(re.finditer(r'\S+', text))
    start = ' '.join(word.group() for word in words).find(' '.join(quote.split()))
    if start >= 0:
        offset = 0
        for word in words:
            if start < offset + len(word.group()):
                original = word.start() + start - offset
                return 'line {}'.format(text.count('\n', 0, original) + 1)
            offset += len(word.group()) + 1
    return 'not located in saved copy'


def citation_numbers(markers):
    """Expand individual, comma-separated and ranged citation numbers."""
    for marker in re.findall(MARKER, markers):
        for part in marker[1:-1].split(','):
            bounds = [int(number.strip()) for number in part.split('-')]
            yield from range(bounds[0], bounds[-1] + 1)


def collect_rows(answer, sources):
    """Return one row per source and counts of uncited and outside citations."""
    if not isinstance(answer, dict) or not isinstance(answer.get('answer'), str):
        raise ValueError('NotebookLM JSON needs an answer string')
    citations = answer.get('citations', {})
    if not isinstance(citations, dict):
        raise ValueError('NotebookLM citations must map numbers to source ids')
    citations = {str(number): source_id for number, source_id in citations.items()}
    by_source = {source['source_id']: source for source in sources}
    quotes = {source['document']: {} for source in sources}
    copies = {}
    uncited = outside = 0
    for match in QUOTED.finditer(answer['answer']):
        quote = (match.group(1) if match.group(1) is not None else match.group(2)).strip()
        if len(quote) < 8:
            continue
        markers = CITED.match(answer['answer'], match.end())
        if markers is None:
            uncited += 1
            continue
        for number in dict.fromkeys(citation_numbers(markers.group(1))):
            source_id = citations.get(str(number))
            if source_id not in by_source:
                outside += 1
                continue
            source = by_source[source_id]
            document = source['document']
            if quote in quotes[document]:
                continue
            if source_id not in copies:
                try:
                    # An empty copy means the raw-text save failed; the quote is then
                    # checked by model re-read, and its location stays unknown here.
                    copies[source_id] = (Path(source['copy']).read_text(encoding='utf-8')
                                         if source.get('copy') else '')
                except (OSError, UnicodeError):
                    copies[source_id] = ''
            quotes[document][quote] = dict(quote=quote, location=location(quote, copies[source_id]))
    rows = []
    for source in sources:
        found = list(quotes[source['document']].values())
        rows.append(dict(document=source['document'], state='QUOTES' if found else 'NONE FOUND',
                         quotes=found, note='notebooklm' if found else 'notebooklm: no quote cited'))
    return rows, uncited, outside


# --- Step 2: query or read a saved answer, then write the attempt ---------------

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', required=True)
    parser.add_argument('--notebook', required=True)
    parser.add_argument('--sources', type=Path, required=True)
    parser.add_argument('--pass', dest='pass_name', required=True)
    parser.add_argument('--batch', type=int, required=True)
    parser.add_argument('--prompt-file', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--answer-json', type=Path)
    parser.add_argument('--write-docs', type=Path)
    parser.add_argument('--timeout', type=int, default=180)
    args = parser.parse_args(argv)

    try:
        sources = json.loads(args.sources.read_text(encoding='utf-8'))
        if not isinstance(sources, list) or any(
                not isinstance(source, dict)
                or not isinstance(source.get('document'), str) or not source['document'].strip()
                or not isinstance(source.get('source_id', ''), str)
                or not isinstance(source.get('copy', ''), str)
                or type(source.get('batch')) is not int for source in sources):
            raise ValueError('sources must list document, source_id, copy and integer batch')
        batch = [source for source in sources if source['batch'] == args.batch]
        if not batch:
            raise ValueError('no sources assigned to this batch')
        if len({source['document'] for source in batch}) != len(batch):
            raise ValueError('batch documents must be unique')
        # The document list goes out first, so check_batch.py can still mark NOT READ
        # rows when every query attempt fails.
        if args.write_docs:
            args.write_docs.parent.mkdir(parents=True, exist_ok=True)
            args.write_docs.write_text(''.join(source['document'] + '\n' for source in batch),
                                      encoding='utf-8')
        # A source that never loaded (no source_id, or status "failed") is NOT READ.
        ready = [source for source in batch
                 if source.get('source_id', '').strip() and source.get('status', 'ready') != 'failed']
        if len({source['source_id'] for source in ready}) != len(ready):
            raise ValueError('batch source ids must be unique')
        if not ready:
            raw = json.dumps({'answer': '', 'citations': {}})
        elif args.answer_json:
            raw = args.answer_json.read_text(encoding='utf-8')
        else:
            prompt = args.prompt_file.read_text(encoding='utf-8')
            result = subprocess.run(
                ['nlm', 'notebook', 'query', args.notebook, prompt,
                 '--source-ids', ','.join(source['source_id'] for source in ready),
                 '--new-conversation', '--json', '--profile', args.profile,
                 '--timeout', str(args.timeout)],
                capture_output=True, text=True, timeout=args.timeout)
            raw = result.stdout
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.with_suffix('.answer.json').write_text(raw, encoding='utf-8')
            if result.returncode:
                raise ValueError('NotebookLM query failed (exit {}): {}'.format(
                    result.returncode, result.stderr.strip()))
        rows, uncited, outside = collect_rows(json.loads(raw), ready)
        by_document = {row['document']: row for row in rows}
        rows = [by_document.get(source['document']) or dict(
                    document=source['document'], state='NOT READ', quotes=[],
                    note='notebooklm: source did not load') for source in batch]
        attempt = {'pass': args.pass_name, 'batch': args.batch, 'rows': rows}
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(attempt, ensure_ascii=False, indent=2) + '\n',
                            encoding='utf-8')
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print('nlm_pass: ' + ' '.join(str(error).splitlines()), file=sys.stderr)
        return 1

    counts = '; '.join('{}: {}'.format(row['document'], len(row['quotes'])) for row in rows)
    print('{}; ignored uncited: {}; ignored out-of-batch: {}'.format(counts, uncited, outside))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
