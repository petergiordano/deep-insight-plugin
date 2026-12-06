#!/usr/bin/env python3
"""Check that each quote in a multi-pass analysis really is in its source.

A multi-pass analysis pulls word-for-word quotes out of documents. This script
takes the list of those quotes and, for each one, opens the source and looks for
the exact words. It prints a Receipts table: one row per quote, with a link a
person can click to land on the passage, how the quote was checked, and the
result. A summary line with the counts comes last.

The checks run in this order. First the exact words, character for character.
If that fails, the same words again, allowing only curly versus straight quote
marks, the kind of dash, and the amount of spacing to differ. Nothing else: no
fuzzy matching, no "close enough", no paraphrase. If both fail, the quote is
UNVERIFIED.

What this script never does: it never signs in, never sends anything but a
plain request to read a public page, never changes a file, and never stops the
analysis. A source it cannot read is reported as NOT CHECKED, with the reason,
and the model re-reads it instead. It only checks and reports.

Run it as:  python3 check_quotes.py quotes.json   (or a Markdown table, quotes.md)
"""
import argparse
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unicodedata
from urllib import parse, request

PDFTOTEXT_TIMEOUTS = (120, 30, 30)   # seconds: the first try as before (a slow, good PDF still reads), then at
                                     # most 2 retries, and only after a stall or a crash, never after an
                                     # ordinary error exit. The pdftotext Git for Windows ships (ucrt64 Poppler)
                                     # stalls or crashes on about 1 read in 5 of any PDF, then reads it at once
                                     # (Windows runs 46493896385, 46498375821; PR #71 review R6, R6b).
WINDOWS_CRASHES = {0xC0000005: '0xC0000005', 0xC0000374: '0xC0000374'}   # access violation, heap corruption


def pdftotext_crash(returncode):
    """'signal N' or the Windows crash code when pdftotext crashed, else None (an ordinary error exit)."""
    if returncode in (None, 0):
        return None
    code = returncode & 0xFFFFFFFF
    if code in WINDOWS_CRASHES:
        return WINDOWS_CRASHES[code]
    if returncode < 0:
        return f'signal {-returncode}'
    return None

# Web pages are split into sections (paragraphs, list items, headings...).
# This invisible character marks where one section ends and the next begins.
SECTION_BREAK = '\u2029'

# Sites that need a sign-in. The script never fetches them; the model re-reads.
SIGN_IN_SITES = ('docs.google.com', 'notion.so', 'notion.site', 'sharepoint.com', 'coda.io')


# --- Step 1: read the list of quotes -------------------------------------------

def read_quotes(path):
    """Read the quote list, either JSON or a Markdown table, and check every row
    has the five fields we need before we open any source."""
    path = Path(path)
    text = path.read_text(encoding='utf-8')
    if path.suffix.lower() == '.json':
        rows = json.loads(text)
    else:
        rows = read_markdown_table(text)
    if not isinstance(rows, list):
        raise ValueError('expected a list of quote objects')
    for row in rows:
        fields_ok = isinstance(row, dict)
        for field in ('id', 'pass', 'document', 'quote', 'location'):
            if fields_ok and not isinstance(row.get(field), str):
                fields_ok = False
        if not fields_ok:
            raise ValueError('expected string id, pass, document, quote and location')
        if not row['quote'].strip() or not isinstance(row.get('copy', ''), str):
            raise ValueError('quote must contain words; copy must be a path string')
    return rows


def read_markdown_table(text):
    """Turn a Markdown table into rows. A | inside a cell is written \\| and is
    kept as part of the cell. The --- line under the header is skipped."""
    header = None
    rows = []
    for line in text.splitlines():
        if '|' not in line:
            continue
        line = line.strip().removeprefix('|')
        if line.endswith('|') and not line.endswith('\\|'):
            line = line[:-1]
        cells = []
        for cell in re.split(r'(?<!\\)\|', line):
            cells.append(cell.strip().replace('\\|', '|'))
        if header is None:
            header = cells
            continue
        if all(re.fullmatch(r':?-+:?', cell) for cell in cells):
            continue
        if len(cells) != len(header):
            raise ValueError('table rows must have the same columns as the header')
        rows.append(dict(zip(header, cells)))
    if header is None:
        raise ValueError('expected a Markdown quote table')
    return rows


# --- Step 2: read a source -------------------------------------------------------

def where(document):
    """Say whether a document is a web address or a file on this computer."""
    parsed = parse.urlsplit(document)
    if parsed.scheme == 'file':
        path = Path(parse.unquote(parsed.path))
    else:
        path = Path(document)
    return dict(web=parsed.scheme in ('http', 'https'), path=path, parsed=parsed)


def needs_sign_in(url):
    """True for a site on the sign-in list above."""
    host = (parse.urlsplit(url).hostname or '').lower()
    for site in SIGN_IN_SITES:
        if host == site or host.endswith('.' + site):
            return True
    return False


def looks_like_login(url):
    """True when a page sent us on to something that looks like a login page."""
    lowered = url.lower()
    return needs_sign_in(url) or 'login' in lowered or 'signin' in lowered or 'accounts.' in lowered


class PageText(HTMLParser):
    """Keep a web page's visible words, drop scripts and styles, and mark where
    each section ends, because a browser link can only highlight inside one."""
    sections = set('p div li h1 h2 h3 h4 h5 h6 tr td th br section article blockquote '
                   'pre header footer ul ol table dt dd figcaption'.split())
    # A browser never searches these for highlighted text, so neither do we.
    hidden = ('script', 'style', 'noscript', 'head', 'template', 'textarea', 'title')
    never_closed = set('area base br col embed hr img input link meta param source track wbr'.split())

    def __init__(self):
        super().__init__()
        self.parts = []
        self.inside_hidden = []

    def handle_starttag(self, tag, attrs):
        # Skip what a reader never sees: scripts, styles, and anything marked hidden.
        # Tags like <br> never close, so they can't open a hidden stretch.
        if tag in self.never_closed:
            if not self.inside_hidden and tag in self.sections:
                self.parts.append(SECTION_BREAK)
            return
        settings = dict(attrs)
        style = re.sub(r'\s', '', settings.get('style') or '').lower()
        marked_hidden = ('hidden' in settings or settings.get('aria-hidden') == 'true'
                         or 'display:none' in style or 'visibility:hidden' in style)
        # A hidden <p> or <li> closes quietly when a new section starts after it.
        if len(self.inside_hidden) == 1 and self.inside_hidden[0] in ('p', 'li') and tag in self.sections:
            if tag == self.inside_hidden[0] or self.inside_hidden[0] == 'p':
                self.inside_hidden.pop()
        # Inside a hidden stretch, track every tag so we know where it ends.
        if self.inside_hidden or tag in self.hidden or marked_hidden:
            self.inside_hidden.append(tag)
        elif tag in self.sections:
            self.parts.append(SECTION_BREAK)

    def handle_endtag(self, tag):
        if tag in self.inside_hidden:
            # Close back to the matching tag, even if some inner tags were left open.
            while self.inside_hidden.pop() != tag:
                pass
        elif not self.inside_hidden and tag in self.sections:
            self.parts.append(SECTION_BREAK)

    def handle_data(self, data):
        if not self.inside_hidden:
            self.parts.append(data)

    def text(self):
        # Join the words back up, one SECTION_BREAK between sections, none empty.
        sections = []
        for section in ''.join(self.parts).split(SECTION_BREAK):
            if section.strip():
                sections.append(section.strip())
        return SECTION_BREAK.join(sections)


def read_source(document):
    """Get a source's text. Anything that goes wrong becomes a reason in the
    report, so one unreadable source never stops the other quotes."""
    source = dict(text='', pdf=False, html=False, web=False, reason='', method='none', fetched='')
    try:
        place = where(document)
    except ValueError as error:
        source['reason'] = f'not a usable address: {error}'
        return source
    source['web'] = place['web']
    if place['web'] and needs_sign_in(document):
        source.update(reason='needs sign-in; re-read by the model', method='model re-read')
        return source
    if not place['web'] and not place['path'].is_absolute():
        source.update(reason='no file or URL to check', method='model re-read')
        return source
    try:
        content_type, charset = '', 'utf-8'
        if place['web']:
            # A plain request to read a public page, nothing more.
            asking = request.Request(document, headers={'User-Agent': 'check_quotes/1.0 (read-only quote check)'})
            with request.urlopen(asking, timeout=20) as response:
                if looks_like_login(response.geturl()):
                    raise OSError('redirected to a sign-in page')
                raw = response.read()
                content_type = response.headers.get_content_type()
                charset = response.headers.get_content_charset() or 'utf-8'
            # Record when we read it and a fingerprint (sha256) of exactly what we read.
            when = datetime.now(timezone.utc).isoformat(timespec='seconds')
            source['fetched'] = f'(fetched {when}, sha256 {hashlib.sha256(raw).hexdigest()[:12]})'
        else:
            raw = place['path'].read_bytes()

        source['pdf'] = place['parsed'].path.lower().endswith('.pdf') or content_type == 'application/pdf'
        if source['pdf']:
            # PDFs need the free pdftotext tool. Without it, the model re-reads.
            if not shutil.which('pdftotext'):
                source.update(reason='pdftotext not installed; re-read by the model', method='model re-read')
                return source
            # pdftotext puts a page-break character between pages; we count them later. A downloaded PDF is
            # piped, never written to disk, as before. A local file is read by path, with UTF-8 and Unix line
            # ends asked for by name: Windows builds of pdftotext can't read a PDF piped to them (W10).
            outcomes = []
            # Every PDF is extracted from the bytes already read (and fingerprinted), so the file can't change in
            # between (review final sweep #8). They are piped to pdftotext, as before, with no disk write; only on
            # Windows, whose pdftotext can't read a piped PDF, does a local one go through a private temp copy
            # (REG-A: a Mac or Linux read never needs writable temp storage).
            tmp = None
            if os.name == 'nt' and not place['web']:
                tmp = tempfile.TemporaryDirectory(prefix='check-quotes-')
                copy = Path(tmp.name) / 'source.pdf'
                copy.write_bytes(raw)
            try:
                for timeout in PDFTOTEXT_TIMEOUTS:
                    try:
                        if tmp is None:
                            text = subprocess.check_output(['pdftotext', '-', '-'], input=raw, stderr=subprocess.PIPE,
                                                           timeout=timeout)
                        else:
                            text = subprocess.check_output(['pdftotext', '-enc', 'UTF-8', '-eol', 'unix', str(copy), '-'],
                                                           stdin=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                                           timeout=timeout)
                        break
                    except subprocess.TimeoutExpired:
                        outcomes.append(f'timed out after {timeout} s')
                    except subprocess.CalledProcessError as error:
                        crash = pdftotext_crash(error.returncode)
                        if crash is None and not outcomes:
                            raise          # an ordinary error exit on the first try: the file can't be read
                        if crash is None:  # an ordinary exit after a stall or crash: stop, and say all of it (R6c)
                            outcomes.append(f'exited with code {error.returncode}')
                            source['reason'] = 'pdftotext failed every try: ' + '; '.join(outcomes)
                            return source
                        outcomes.append(f'crashed ({crash})')
                else:
                    source['reason'] = 'pdftotext failed every try: ' + '; '.join(outcomes)
                    return source
            finally:
                if tmp is not None:
                    tmp.cleanup()
            source['text'] = text.decode('utf-8', 'replace')
            return source

        source['text'] = raw.decode(charset, errors='replace')
        # Treat it as a web page only when it is one; plain text keeps every character.
        if place['web']:
            source['html'] = content_type in ('text/html', 'application/xhtml+xml', '')
        else:
            source['html'] = place['path'].suffix.lower() in ('.html', '.htm')
        if source['html']:
            page = PageText()
            page.feed(source['text'])
            source['text'] = page.text()
    except (OSError, ValueError, LookupError, HTTPException, subprocess.SubprocessError) as error:
        source['reason'] = str(error) or type(error).__name__
    return source


# --- Step 3: look for the quote ----------------------------------------------------

def quote_pattern(quote):
    """Build the 'normalized' search: the same characters in the same order, except
    that any curly or straight quote mark, any dash, and any run of spaces or line
    breaks may stand in for each other. Case and punctuation must still match."""
    pieces = []
    for character in re.findall(r'\s+|\S', quote):
        piece = re.escape(character)
        if character.isspace():
            piece = r'\s+'
        for same_kind in ("‘’'", '“”"', '–—−-'):
            if character in same_kind:
                piece = '[' + same_kind + ']'
        pieces.append(piece)
    return ''.join(pieces)


def find_match(source, quote, claimed):
    """Try the exact words first, then the normalized search. Where the quote
    appears more than once, prefer the line or page the analysis claimed."""
    text = source['text']
    if source['pdf']:
        counter = '\f'           # pages
    elif source['html']:
        counter = SECTION_BREAK  # page sections
    else:
        counter = '\n'           # lines
    for method, pattern in (('exact match', re.escape(quote)), ('normalized match', quote_pattern(quote))):
        first = None
        for found in re.finditer(pattern, text):
            number = text.count(counter, 0, found.start()) + 1
            match = dict(start=found.start(), end=found.end(), number=number)
            if first is None:
                first = match
            if number == claimed:
                return method, match
        if first:
            return method, first
    return 'none', None


# --- Step 4: build the receipt link -------------------------------------------------

def browser_fold(text):
    """Browsers find link text ignoring capitals and accents. Fold the text the
    same way, and remember where each folded character came from, so a place
    found in the folded text can be traced back to the page."""
    folded, came_from = [], []
    for position, character in enumerate(text):
        for piece in unicodedata.normalize('NFKD', character):
            if unicodedata.combining(piece):
                continue  # an accent mark on its own: browsers ignore it
            folded.append(piece.lower())
            came_from.append(position)
    return ''.join(folded), came_from


def words_pattern(words):
    """Search for these words as a browser does: whole words, any spacing between
    them, but never across a page section."""
    gap = r'[^\S ]+'
    return r'(?<!\w)' + gap.join(re.escape(word) for word in words) + r'(?!\w)'


def text_fragment(page, match):
    """The part of a link, #:~:text=..., that scrolls to and highlights a passage.
    Up to 8 words are spelled out; a longer quote gives its first and last four
    words. A browser highlights the FIRST place on the page that fits, ignoring
    capitals and accents, so we check that this is our passage. If not, we spell
    the whole quote out; if even that lands earlier, we return nothing rather than
    guess. The characters - , & have special meanings here, so they are encoded."""
    words = page[match['start']:match['end']].split()
    choices = [[words]]
    if len(words) > 8:
        choices.insert(0, [words[:4], words[-4:]])
    folded_page, came_from = browser_fold(page)
    for parts in choices:
        folded_parts = [browser_fold(' '.join(part))[0].split() for part in parts]
        if not all(folded_parts):
            return None  # nothing a browser could search for (only accent marks)
        first = re.search(words_pattern(folded_parts[0]), folded_page)
        if first is None:
            continue
        found_end = first.end()
        if len(parts) == 2:
            last = re.compile(words_pattern(folded_parts[1])).search(folded_page, first.end())
            if last is None:
                continue
            found_end = last.end()
        # Trace the browser's pick back to the page and compare with our passage.
        picked_start = came_from[first.start()]
        picked_end = came_from[found_end - 1] + 1
        while picked_end < len(page) and unicodedata.combining(page[picked_end]):
            picked_end += 1  # take any accent marks on the last letter along
        if picked_start == match['start'] and picked_end == match['end']:
            encoded = [parse.quote(' '.join(part), safe='').replace('-', '%2D') for part in parts]
            return '#:~:text=' + ','.join(encoded)
    return None


def passage_link(base, source, match, path=None):
    """Point into what was read, by its own kind: a page number for a PDF, a
    highlighted passage for a web page, a line number for a text file."""
    plain_link = f'[open]({base})'
    if source['pdf']:
        return f"[open]({base}#page={match['number']})"
    if source['html']:
        if SECTION_BREAK in source['text'][match['start']:match['end']]:
            return plain_link + ' (quote spans page sections; link opens the page only)'
        fragment = text_fragment(source['text'], match)
        if fragment is None:
            return plain_link + ' (the same words appear earlier on the page; link opens the page only)'
        return f'[open]({base}{fragment})'
    if path is not None:
        return f"`{path}:{match['number']}` · {plain_link}"
    return plain_link


def receipt(row, source, match, claimed):
    """Build the link a reader clicks. It only ever points at a passage we found,
    in the text we actually read."""
    try:
        place = where(row['document'])
    except ValueError:
        return 'no link available (not a usable address)'
    if place['web']:
        original = row['document'].split('#', 1)[0]
    elif place['path'].is_absolute():
        original = place['path'].as_uri()
    else:
        original = None  # a plain title, such as pasted text

    copy = row.get('copy')
    if copy and match:
        # A saved web page of a public address: the address itself can carry the
        # passage link, because the browser only highlights words that are really there.
        looks_like_page = Path(place['parsed'].path).suffix.lower() in ('', '.html', '.htm', '.php', '.asp', '.aspx', '.jsp')
        if place['web'] and source['html'] and looks_like_page and not needs_sign_in(row['document']):
            return passage_link(original, source, match) + ' (passage found in a saved copy)'
        # Anything else: link into the copy, since that is what was read.
        copy_path = Path(copy)
        link = passage_link(copy_path.as_uri(), source, match, copy_path)
        if original:
            return f'saved copy: {link}; original, not checked: [open]({original})'
        return 'no link available for the original; saved copy: ' + link

    if original is None:
        return 'no link available'
    if place['web'] and needs_sign_in(row['document']):
        return f'[open]({original}) (no passage link for this source; search for the quote)'
    if match:
        return passage_link(original, source, match, None if place['web'] else place['path'])
    # Not found or not checked: the plain document, except that a PDF the model
    # must re-read can open on the page the analysis claimed.
    if source['reason'].startswith('pdftotext not installed') and claimed:
        if copy:
            copy_page = f'[open]({Path(copy).as_uri()}#page={claimed})'
            if original:
                return f'saved copy: {copy_page}; original, not checked: [open]({original})'
            return 'no link available for the original; saved copy: ' + copy_page
        return f'[open]({original}#page={claimed})'
    return f'[open]({original})'


# --- Step 5: check every quote and print the table ----------------------------------

def check_quote(row, sources):
    """Check one quote. Each source is read once and kept in `sources`."""
    read_from = row.get('copy') or row['document']
    if row.get('copy') and not Path(row['copy']).is_absolute():
        source = dict(text='', pdf=False, html=False, web=False, fetched='', method='none',
                      reason='the saved copy needs an absolute path')
    else:
        if read_from not in sources:
            sources[read_from] = read_source(read_from)
        source = sources[read_from]

    # The claimed line or page is the first number in the location ("line 5", "p. 3").
    # Web pages have no line numbers, so their locations are never compared.
    claimed = None
    number = re.search(r'\d+', row['location'])
    has_lines_or_pages = source['pdf'] or not (source['html'] or source['web'])
    if number and has_lines_or_pages:
        claimed = int(number.group())

    method, match, result = source['method'], None, 'UNVERIFIED'
    if source['reason']:
        result = f"NOT CHECKED ({source['reason']})"
    else:
        method, match = find_match(source, row['quote'], claimed)
        if match:
            result = 'VERIFIED'
            if claimed is not None and claimed != match['number']:
                unit = 'page' if source['pdf'] else 'line'
                result += f", location corrected ({unit} {match['number']}, claimed {claimed})"
            if row.get('copy'):
                method += ' (saved copy)'
    # Whatever the result, say when and what was read from the web.
    if source['fetched'] and not source['reason']:
        method = f"fetched page text, {method} {source['fetched']}"
    found_at = match['number'] if match else None
    # A link that can't be built is reported, never allowed to stop the run.
    try:
        link = receipt(row, source, match, claimed)
    except (ValueError, IndexError, OSError) as error:
        link = f'no link available (could not build one: {error})'
    return dict(method=method, result=result, link=link, number=found_at)


def print_row(cells):
    """Print one table row, escaping | and line breaks so each quote stays on one row."""
    escaped = []
    for cell in cells:
        escaped.append(cell.replace('|', '\\|').replace('\r', ' ').replace('\n', ' '))
    print('| ' + ' | '.join(escaped) + ' |')


def report(rows):
    """Print the Receipts table, one row per quote in the order given, then the counts."""
    checked_at = datetime.now(timezone.utc).isoformat(timespec='seconds')
    sources = {}
    counts = dict(exact=0, normalized=0, corrected=0, unverified=0, reread=0, other=0)
    print_row(['quote id', 'pass', 'document', 'quote', 'link', 'check method', 'result', 'checked at'])
    print_row(['---'] * 8)
    for row in rows:
        checked = check_quote(row, sources)
        if checked['result'].startswith('VERIFIED'):
            kind = 'normalized' if 'normalized match' in checked['method'] else 'exact'
            if 'location corrected' in checked['result']:
                counts['corrected'] += 1
        elif checked['result'] == 'UNVERIFIED':
            kind = 'unverified'
        elif checked['method'] == 'model re-read':
            kind = 'reread'
        else:
            kind = 'other'
        counts[kind] += 1
        quote = row['quote']
        if len(quote) > 160:
            quote = quote[:159] + '…'
        print_row([row['id'], row['pass'], row['document'], quote,
                   checked['link'], checked['method'], checked['result'], checked_at])
    verified = counts['exact'] + counts['normalized']
    print(f"\nSummary: {len(rows)} quotes. Verified by script: {verified} "
          f"(exact {counts['exact']}, normalized {counts['normalized']}; {counts['corrected']} locations corrected). "
          f"Unverified: {counts['unverified']}. Not checked, needs model re-read: {counts['reread']}. "
          f"Not checked, other: {counts['other']}.")


if __name__ == '__main__':
    # Only bad usage or a broken quote list makes the command fail; failed quotes never do.
    arguments = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    arguments.add_argument('quotes_file')
    try:
        quote_rows = read_quotes(arguments.parse_args().quotes_file)
    except (OSError, ValueError) as error:
        arguments.error(str(error))
    report(quote_rows)
