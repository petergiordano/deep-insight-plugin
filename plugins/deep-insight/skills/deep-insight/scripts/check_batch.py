#!/usr/bin/env python3
"""Check batch attempts and save the newest accepted attempt or valid rows."""
import argparse
from collections import Counter
import json
from pathlib import Path


STATES = ('QUOTES', 'NONE FOUND', 'PARTIAL', 'NOT READ')


# --- Step 1: check each row ----------------------------------------------------

def has_words(value):
    """True for a string with something besides spacing."""
    return isinstance(value, str) and bool(value.strip())


def row_problem(row):
    """Return a reason when a row's state, quotes or note is invalid."""
    state = row.get('state')
    if state not in STATES:
        return 'invalid state'
    quotes = row.get('quotes')
    if not isinstance(quotes, list):
        return 'quotes must be a list'
    for quote in quotes:
        if not isinstance(quote, dict) or not all(
                has_words(quote.get(field)) for field in ('quote', 'location')):
            return 'each quote needs non-blank quote and location strings'
    if state == 'QUOTES' and not quotes:
        return 'QUOTES needs at least one quote'
    if state in ('NONE FOUND', 'NOT READ') and quotes:
        return state + ' needs empty quotes'
    if state == 'PARTIAL' and not has_words(row.get('note')):
        return 'PARTIAL needs a non-blank note'
    return None


# --- Step 2: check each attempt ------------------------------------------------

def check_attempt(path, pass_name, batch, documents):
    """Return valid rows and rejection reasons, keeping duplicate rows out."""
    try:
        attempt = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        return {}, ['cannot read JSON: ' + ' '.join(str(error).splitlines())]
    if not isinstance(attempt, dict):
        return {}, ['expected an attempt object']
    reasons = []
    if attempt.get('pass') != pass_name:
        reasons.append('pass does not match')
    if type(attempt.get('batch')) is not int or attempt['batch'] != batch:
        reasons.append('batch does not match')
    if reasons:
        return {}, reasons
    rows = attempt.get('rows')
    if not isinstance(rows, list):
        return {}, ['rows must be a list']

    counts = Counter(row.get('document') for row in rows
                     if isinstance(row, dict)
                     and isinstance(row.get('document'), str))
    assigned = set(documents)
    valid = {}
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            reasons.append('row {} must be an object'.format(number))
            continue
        document = row.get('document')
        if not isinstance(document, str) or document not in assigned:
            reasons.append('row {} has an extra or invalid document'.format(number))
            continue
        if counts[document] != 1:
            reasons.append(document + ': duplicate document')
            continue
        problem = row_problem(row)
        if problem:
            reasons.append(document + ': ' + problem)
        else:
            valid[document] = row
    for document in documents:
        if not counts[document]:
            reasons.append(document + ': missing row')
    return valid, reasons


# --- Step 3: merge attempts and report the counts ------------------------------

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pass', dest='pass_name', required=True)
    parser.add_argument('--batch', type=int, required=True)
    parser.add_argument('--docs', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('attempts', type=Path, nargs='+')
    args = parser.parse_args()

    # Refuse an output path that would overwrite an attempt, including aliases.
    for path in args.attempts:
        if (args.out.resolve() == path.resolve()
                or (args.out.exists() and path.exists() and args.out.samefile(path))):
            parser.error('--out must be separate from every attempt file')
    try:
        documents = [line.strip() for line in
                     args.docs.read_text(encoding='utf-8').splitlines() if line.strip()]
    except (OSError, ValueError) as error:
        parser.error('cannot read docs: ' + str(error))

    newest_rows = {}
    accepted_rows = None
    for path in args.attempts:
        valid, reasons = check_attempt(path, args.pass_name, args.batch, documents)
        newest_rows.update(valid)
        if reasons:
            print('{}: rejected; {}'.format(path.name, '; '.join(reasons[:5])))
        else:
            print('{}: accepted'.format(path.name))
            accepted_rows = valid

    chosen = accepted_rows if accepted_rows is not None else newest_rows
    rows = []
    for document in documents:
        if document in chosen:
            rows.append(chosen[document])
        else:
            rows.append(dict(document=document, state='NOT READ', quotes=[],
                             note='{} attempts had no valid row for this document.'.format(
                                 len(args.attempts))))
    merged = {'pass': args.pass_name, 'batch': args.batch, 'rows': rows}
    try:
        args.out.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + '\n',
                            encoding='utf-8')
    except (OSError, ValueError) as error:
        parser.exit(1, 'cannot write merged file: ' + str(error) + '\n')
    counts = Counter(row['state'] for row in rows)
    print('Merged: ' + ', '.join('{} {}'.format(counts[state], state) for state in STATES))
    return 0 if accepted_rows is not None else 1


if __name__ == '__main__':
    raise SystemExit(main())
