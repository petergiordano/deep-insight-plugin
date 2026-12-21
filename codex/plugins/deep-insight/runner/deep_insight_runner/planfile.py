"""The plan file (spec 1.3): Markdown headings, `key: value` lines and `- item` lists.

`render` writes it; `load` parses it for `run` and refuses (exit 3) on any of refusals 1-9, each
named by heading or line, before any analytic call. Fixed passes never hold their definition;
code loads it from rules.json. Running a plan is the approval.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import inventory as inventory_mod
from . import rules as rules_mod
from .contracts import (CODEX_MODEL, DEFAULT_CAP, DEFAULT_MODELS, DEFAULT_SEED, FIXED_PASSES, HYPOTHESIS_PART_RE, RESERVED_PASS,
                        MODEL_ALIASES, MODEL_KEYS,
                        PLAN_FORMAT, EnvironmentMissing, GoalPart, Inventory, PassSpec, Plan, PlanRefused,
                        Rules, RunnerError)

HEADINGS = ('Documents', 'Goal', 'Goal parts', 'Question', 'Hypothesis', 'Settings', 'Passes', 'Unresolved')
EDITABLE = ('Goal', 'Goal parts', 'Question', 'Hypothesis', 'Settings', 'Passes', 'Unresolved')
DOC_KEYS = ('folder', 'expected', 'inventory-digest', 'rules-digest')
SETTING_KEYS = ('engine', 'baseline', 'models', 'cap', 'sample-seed')
CUSTOM_KEYS = ('serves', 'definition', 'counts', 'does not count')
FIXED_KEYS = ('also_excludes', 'examples')
NO_GOAL = 'none, just the question'
EXPLORATORY = 'none, exploratory'
CORPUS = 'this folder defines the corpus'
NAME_RE = re.compile(r'^[A-Z0-9-]+$')
KEY_RE = re.compile(r'^([A-Za-z][A-Za-z0-9_-]*(?: [A-Za-z][A-Za-z0-9_-]*){0,3})\s*:(.*)$')
PART_RE = re.compile(r'^-\s*([A-Za-z0-9_-]+)\s*\((claim|aim)\)\s*:\s*(.+)$')
# A hypothesis part line under `## Hypothesis` (SPEC-DI-10d §3.1, CONTRACT.md item 32): `- H1a: text`.
# SPEC-DI-10a §2 (count context): a goal pass whose definition or counts names a counting word must, in
# `counts:`, also collect the lines that say when, where and who, or say "not applicable: <reason>". A
# heuristic, so a warning in plan.md, never a refusal.
COUNTING_WORD = re.compile(r'\b(counts?|counted|counting|numbers?|how many|figures?|totals?|rates?|amounts?|visits|'
                           r'sessions|tickets)\b', re.I)
CONTEXT_WHEN = re.compile(r'\b(when|which (days?|dates?|weeks?|months?|times?)|dates?|days?|weeks?|months?|'
                          r'periods?|times?|years?)\b', re.I)
CONTEXT_WHERE = re.compile(r'\b(where|which (doors?|places?|sites?|rooms?|locations?)|doors?|places?|sites?|'
                           r'rooms?|locations?|branch(es)?)\b', re.I)
CONTEXT_WHO = re.compile(r'\b(who|whom|which (groups?|people|members?|users?|teams?)|groups?|people|members?|'
                         r'users?|teams?|customers?)\b', re.I)
NOT_APPLICABLE = re.compile(r'\bnot applicable\s*:\s*\S', re.I)


def count_context_warning(p: PassSpec) -> Optional[str]:
    """The A1 warning for one goal pass, or None. Fixed passes are never warned (SPEC-DI-07 locks them)."""
    if p.fixed or not COUNTING_WORD.search(f'{p.definition} {p.counts}'):
        return None
    if NOT_APPLICABLE.search(p.counts):
        return None
    if all(r.search(p.counts) for r in (CONTEXT_WHEN, CONTEXT_WHERE, CONTEXT_WHO)):
        return None
    return (f'warning: pass {p.name} collects counts, but its counts: field does not also collect the lines that '
            f'say when, where and who for them (or say "not applicable: <reason>"). Add them, or run it as it is.')


# The boundary (review final sweep #4): a part line's id has the part-id form, H and a number with an optional
# letter (H1a, H1b; H2 is that form too, and the check below refuses it). Any other "- X: y" line is hypothesis
# prose, as it was before parts existed.
HYP_PART_LINE = re.compile(r'^-\s*(H\d+[A-Za-z]?)\s*:\s*(.+)$')
def is_model(name: str, provider: str = 'claude') -> bool:
    """Accept only models qualified for the selected engine."""
    return name == CODEX_MODEL if provider == 'codex' else name in MODEL_ALIASES


def norm(text: str) -> str:
    """Whitespace runs (spaces, tabs, line breaks) become one space, ends trimmed, case folded."""
    return re.sub(r'\s+', ' ', text).strip().casefold()


def _marked(text: str) -> Tuple[str, Optional[bool]]:
    """Split a trailing ` (given)` / ` (derived)` mark off a value."""
    t = text.strip()
    for mark, given in ((' (given)', True), (' (derived)', False)):
        if t.endswith(mark) or t == mark.strip():
            return t[: -len(mark)].strip() if t.endswith(mark) else '', given
    return t, None


# ---------------------------------------------------------------- render

def render(*, folder: Path, inventory: Inventory, expected_text: str, rules_digest: str,
           goal: Optional[str], goal_parts: List[GoalPart], question: Optional[str], question_given: bool,
           hypothesis: str, hypothesis_given: bool, baseline: bool, passes: List[PassSpec],
           unresolved: List[str], models: Optional[Dict[str, str]] = None, cap: int = DEFAULT_CAP,
           seed: int = DEFAULT_SEED, written_at: Optional[str] = None,
           hypothesis_parts: Optional[List[GoalPart]] = None, provider: str = 'claude') -> str:
    written_at = written_at or datetime.now(timezone.utc).isoformat(timespec='seconds')
    models = models or (dict.fromkeys(MODEL_KEYS, CODEX_MODEL) if provider == 'codex' else DEFAULT_MODELS)
    command = rules_mod.command(provider)
    L = ['# Deep Insight plan',
         f'<!-- {PLAN_FORMAT}, written {written_at}. Edit the parts marked (editable). '
         f'Then: {command} run <this file> -->', '',
         '## Documents',
         f'folder: {folder}',
         f'expected: {expected_text} (editable)',
         f'inventory-digest: {inventory.digest}    <!-- code checks; do not edit -->',
         f'rules-digest: {rules_digest}    <!-- code checks; do not edit -->']
    L += [inventory_mod.describe(d) for d in inventory.documents]
    L += ['', '## Goal (editable)', goal if goal else NO_GOAL, '',
          '## Goal parts (editable)', '<!-- one per line: - ID (claim|aim): text. Empty with no goal. -->']
    L += [f'- {p.id} ({p.kind}): {p.text}' for p in goal_parts]
    L += ['', '## Question (editable)']
    if question:
        L.append(f'{question} ({"given" if question_given else "derived"})')
    L += ['', '## Hypothesis (editable)', f'{hypothesis} ({"given" if hypothesis_given else "derived"})']
    if hypothesis_parts:
        L.append('<!-- one claim per part, each tested on its own: - H1a: text. Edit, merge or drop them. -->')
        L += [f'- {p.id}: {p.text}' for p in hypothesis_parts]
    L += ['', '## Settings (editable)',
          *(['engine: codex'] if provider == 'codex' else []),
          f'baseline: {"on" if baseline else "off"}',
          'models: ' + ', '.join(f'{k}={models[k]}' for k in MODEL_KEYS),
          f'cap: {cap}', f'sample-seed: {seed}', '',
          '## Passes (editable)', '']
    for p in passes:
        if p.fixed:
            L.append(f'### {p.name} (fixed: the definition comes from rules.json and is not in this file)')
            if p.also_excludes:
                L += ['also_excludes:'] + [f'- {x}' for x in p.also_excludes]
            if p.examples:
                L += ['examples:'] + [f'- {x}' for x in p.examples]
        else:
            # An empty `serves` is written blank, never as (all): load refuses it (refusal 4).
            L += [f'### {p.name}', f'serves: {", ".join(p.serves)}',
                  f'definition: {p.definition}', f'counts: {p.counts}', f'does not count: {p.does_not_count}']
            warn = count_context_warning(p)
            if warn:
                L.append(f'<!-- {warn.replace("--", "-")} -->')
        L.append('')
    L += ['## Unresolved', '<!-- goal parts no pass could cover. `run` refuses until this list is empty: '
          'merge two parts or drop one, and give each part a pass. -->']
    L += [f'- {u}' for u in unresolved]
    # Values are written as given (a folder or file name may hold >>>); prose fields are escaped where a prompt
    # is built, never here (review H2).
    return '\n'.join(_one_line(l) for l in L) + '\n'


def _one_line(line: str) -> str:
    """Model-written values never add lines (a heading in a value would become structure)."""
    return re.sub(r'\s*\n\s*', ' ', line)


# ---------------------------------------------------------------- parse

class _Block:
    def __init__(self, title: str, line_no: int):
        self.title = title
        self.line_no = line_no
        self.lines: List[Tuple[int, str]] = []


def _strip_comments(text: str) -> str:
    # Keep line numbers: replace each comment with spaces/newlines of the same shape.
    return re.sub(r'<!--.*?-->', lambda m: re.sub(r'[^\n]', ' ', m.group(0)), text, flags=re.S)


def _fields(block: _Block, problems: List[str], where: str, allowed: Tuple[str, ...]):
    """Parse `key: value` lines and `key:` + `- item` lists. Continuation lines join the previous value."""
    values: Dict[str, object] = {}
    order: List[str] = []
    last: Optional[str] = None
    for no, raw in block.lines:
        if not raw.strip():
            continue
        stripped = raw.strip()
        m = KEY_RE.match(raw) if not raw[:1].isspace() else None
        if m and not stripped.startswith('- '):
            key = m.group(1).strip()
            if key not in allowed:
                problems.append(f'{where}, line {no}: unknown key `{key}`')
                last = None
                continue
            if key in values:
                problems.append(f'{where}, line {no}: `{key}` appears twice')
            val = m.group(2).strip()
            values[key] = [] if (key in FIXED_KEYS and not val) else val
            if key in FIXED_KEYS and val:
                values[key] = [val]
            order.append(key)
            last = key
        elif stripped.startswith('- ') and last is not None and isinstance(values.get(last), list):
            values[last].append(stripped[2:].strip())
        elif last is not None:
            cur = values[last]
            if isinstance(cur, list) and cur:
                cur[-1] = cur[-1] + '\n' + stripped
            elif isinstance(cur, str):
                values[last] = (cur + '\n' + stripped).strip()
            else:
                problems.append(f'{where}, line {no}: a line outside any key: {stripped[:60]!r}')
        else:
            problems.append(f'{where}, line {no}: a line outside any key: {stripped[:60]!r}')
    return values


def parse(text: str, problems: List[str]) -> Dict[str, object]:
    """Structure only. Appends refusal messages to `problems`."""
    body = _strip_comments(text)
    sections: Dict[str, _Block] = {}
    passes: List[_Block] = []
    current: Optional[_Block] = None
    in_passes = False
    for no, line in enumerate(body.splitlines(), 1):
        if line.startswith('# ') and not line.startswith('## '):
            continue
        if line.startswith('## '):
            title = line[3:].split(' (')[0].strip()
            in_passes = title == 'Passes'
            if title not in HEADINGS:
                problems.append(f'line {no}: unknown heading `## {line[3:].strip()}`')
                current = _Block(title, no)   # swallow its body
                continue
            if title in sections:
                problems.append(f'line {no}: heading `## {title}` appears twice')
            current = sections[title] = _Block(title, no)
            continue
        if line.startswith('### '):
            if not in_passes:
                problems.append(f'line {no}: pass heading `{line.strip()}` outside `## Passes`')
                current = _Block('', no)
                continue
            raw = line[4:].strip()
            current = _Block(raw.split(' (')[0].strip(), no)
            current.fixed_marked = ' (fixed' in raw    # type: ignore[attr-defined]
            passes.append(current)
            continue
        if current is not None:
            current.lines.append((no, line))
    for need in ('Documents', 'Settings', 'Passes'):
        if need not in sections:
            problems.append(f'heading `## {need}` is missing')
    return {'sections': sections, 'passes': passes}


def _text(block: Optional[_Block]) -> str:
    if block is None:
        return ''
    return '\n'.join(l.strip() for _, l in block.lines if l.strip()).strip()


def load(path, skill_dir) -> Plan:
    """Parse and check a plan for `run`. Raises PlanRefused (exit 3) listing every refusal found."""
    path = Path(path).resolve()
    try:
        data = path.read_bytes()
    except OSError as error:
        from .contracts import UsageError
        raise UsageError(f'cannot read the plan {path}: {error.strerror}')
    # The original bytes are parsed (review H2): a folder or expected-missing name keeps its own spelling.
    # Prose fields are escaped only where a prompt is built.
    text = data.decode('utf-8', errors='replace')
    problems: List[str] = []
    tree = parse(text, problems)
    S: Dict[str, _Block] = tree['sections']  # type: ignore[assignment]
    m = re.search(r'written (\S+?)[.,]?\s', text)
    written_at = m.group(1) if m else ''

    # Documents
    docs = S.get('Documents')
    doc_vals: Dict[str, str] = {}
    missing_names: List[str] = []
    if docs is not None:
        for no, raw in docs.lines:
            s = raw.strip()
            if not s:
                continue
            if s.startswith('- '):
                fields = [f.strip() for f in s[2:].split(' | ')]
                if len(fields) >= 3 and fields[-1] == f'NOT READ: {inventory_mod.MISSING}':
                    missing_names.append(fields[0])
                continue
            km = KEY_RE.match(s)
            if not km or km.group(1) not in DOC_KEYS:
                problems.append(f'## Documents, line {no}: unknown key `{(km.group(1) if km else s)[:40]}`')
                continue
            doc_vals[km.group(1)] = km.group(2).strip()
    folder = Path(doc_vals.get('folder', '')).expanduser() if doc_vals.get('folder') else None
    if docs is not None and folder is None:
        problems.append('## Documents: `folder:` is missing')
    exp_text = re.sub(r'\s*\(editable\)\s*$', '', doc_vals.get('expected', CORPUS)).strip()
    expected: Optional[int] = None
    if exp_text and exp_text != CORPUS:
        if exp_text.isdigit():
            expected = int(exp_text)
        else:
            problems.append(f'## Documents: `expected: {exp_text}` is not a number or "{CORPUS}"')

    # Goal, parts, question, hypothesis
    goal_text = _text(S.get('Goal'))
    goal = None if goal_text.lower() in ('', 'none', NO_GOAL) else goal_text
    parts: List[GoalPart] = []
    for no, raw in (S['Goal parts'].lines if 'Goal parts' in S else []):
        s = raw.strip()
        if not s:
            continue
        pm = PART_RE.match(s)
        if not pm:
            problems.append(f'## Goal parts, line {no}: write each part as `- ID (claim|aim): text`')
            continue
        if any(p.id == pm.group(1) for p in parts):
            problems.append(f'## Goal parts, line {no}: part {pm.group(1)} appears twice')
        parts.append(GoalPart(pm.group(1), pm.group(2), pm.group(3).strip()))
    question, qmark = _marked(_text(S.get('Question')))
    question = question or None
    hyp_lines: List[str] = []
    hyp_parts: List[GoalPart] = []
    for no, raw in (S['Hypothesis'].lines if 'Hypothesis' in S else []):
        s = raw.strip()
        if not s:
            continue
        # The first line is always the hypothesis itself, whatever it looks like: render writes it there, and a
        # user's hypothesis may start "- X: ..." (review R8c). Only the lines after it can be parts.
        hm = HYP_PART_LINE.match(s) if hyp_lines else None
        if not hm:
            hyp_lines.append(s)
            continue
        pid = hm.group(1)
        if not re.match(HYPOTHESIS_PART_RE, pid):
            problems.append(f'## Hypothesis, line {no}: part id `{pid}` must be H1 or H1 and a letter (H1a, H1b, ...)')
        elif any(p.id == pid for p in hyp_parts):
            problems.append(f'## Hypothesis, line {no}: part {pid} appears twice')
        else:
            hyp_parts.append(GoalPart(pid, 'claim', hm.group(2).strip()))
    hypothesis, hmark = _marked('\n'.join(hyp_lines))
    hypothesis = hypothesis or EXPLORATORY
    if hypothesis == EXPLORATORY and hyp_parts:
        problems.append('## Hypothesis: the hypothesis is none, so it has no parts; delete the part lines')

    # refusal 6
    if goal is None and question is None:
        problems.append('## Goal and ## Question: a plan needs a goal or a question (both are empty)')
    if goal is None and parts:
        problems.append('## Goal parts: the goal is none, so the goal parts must be empty')

    # Settings (refusal 8)
    settings = _fields(S['Settings'], problems, '## Settings', SETTING_KEYS) if 'Settings' in S else {}
    baseline_val = str(settings.get('baseline', 'on')).strip().lower()
    if baseline_val not in ('on', 'off'):
        problems.append(f'## Settings: `baseline: {baseline_val}` must be on or off')
    provider = settings.get('engine', 'claude')
    if provider not in ('claude', 'codex'):
        problems.append('## Settings: engine must be claude or codex')
    allowed = (CODEX_MODEL,) if provider == 'codex' else MODEL_ALIASES
    models = dict.fromkeys(MODEL_KEYS, CODEX_MODEL) if provider == 'codex' else dict(DEFAULT_MODELS)
    for item in [x.strip() for x in str(settings.get('models', '')).split(',') if x.strip()]:
        if '=' not in item:
            problems.append(f'## Settings: models entry `{item}` must be key=model')
            continue
        k, v = (x.strip() for x in item.split('=', 1))
        if k not in MODEL_KEYS:
            problems.append(f'## Settings: unknown models key `{k}` (keys: {", ".join(MODEL_KEYS)})')
        elif not is_model(v, provider):
            problems.append(f'## Settings: unknown model `{v}` for {k} (use {", ".join(allowed)})')
        else:
            models[k] = v
    cap = DEFAULT_CAP
    cap_text = str(settings.get('cap', DEFAULT_CAP)).strip()
    if re.fullmatch(r'-?\d+', cap_text) and int(cap_text) >= 1:
        cap = int(cap_text)
    else:
        problems.append(f'## Settings: `cap: {cap_text}` must be a whole number of 1 or more')
    seed_text = str(settings.get('sample-seed', DEFAULT_SEED)).strip()
    seed = DEFAULT_SEED
    if re.fullmatch(r'-?\d+', seed_text):
        seed = int(seed_text)
    else:
        problems.append(f'## Settings: `sample-seed: {seed_text}` must be a whole number')

    # Passes
    rules_obj: Optional[Rules] = None
    try:
        rules_obj = rules_mod.load(Path(skill_dir))
    except EnvironmentMissing as error:
        problems.append(f'rules: {error.text()}')
    specs: List[PassSpec] = []
    names_seen: Dict[str, int] = {}
    for blk in tree['passes']:  # type: ignore[union-attr]
        name = blk.title
        names_seen[name] = names_seen.get(name, 0) + 1
        where = f'### {name} (line {blk.line_no})'
        if name in FIXED_PASSES:
            vals = _fields(blk, problems, where, FIXED_KEYS + CUSTOM_KEYS + ('includes',))
            for k in vals:
                if k not in FIXED_KEYS:
                    problems.append(f'{where}: a fixed pass takes only also_excludes and examples, not `{k}`; '
                                    f'its definition comes from rules.json')
            if names_seen[name] > 1:
                continue
            if not getattr(blk, 'fixed_marked', False) and any(k in vals for k in CUSTOM_KEYS):
                problems.append(f'{where}: a custom pass can\'t be named {name}; that name is a fixed pass')
            ex = [x for x in vals.get('also_excludes', []) or [] if x.strip()]  # type: ignore[union-attr]
            eg = [x for x in vals.get('examples', []) or [] if x.strip()]       # type: ignore[union-attr]
            if rules_obj is not None:
                for item in eg:
                    for phrase in rules_obj.widening_phrases:
                        if norm(phrase) in norm(item):
                            problems.append(f'{where}: examples item {item!r} widens the pass with "{phrase}" '
                                            '(rule 2: a pass list may narrow or illustrate, never widen)')
            specs.append(PassSpec(name=name, fixed=True, also_excludes=[norm_ws(x) for x in ex],
                                  examples=[norm_ws(x) for x in eg]))
            continue
        vals = _fields(blk, problems, where, CUSTOM_KEYS + FIXED_KEYS)
        if not NAME_RE.match(name):
            problems.append(f'{where}: the pass name `{name}` must use capital letters, digits and hyphens only')
        if name == RESERVED_PASS:
            problems.append(f'{where}: the name {RESERVED_PASS} is reserved for the baseline\'s cells in the final '
                            f'synthesis; rename this pass')
        for k in FIXED_KEYS:
            if k in vals:
                problems.append(f'{where}: `{k}` is only for the fixed passes')
        for k in ('definition', 'counts', 'does not count'):
            v = vals.get(k)
            if not isinstance(v, str) or not v.strip():
                problems.append(f'{where}: `{k}:` is {"missing" if v is None else "blank"} (rule 1: every pass '
                                'says what it looks for, what counts and what doesn\'t)')
        serves_raw = vals.get('serves')
        serves = [s.strip() for s in str(serves_raw).split(',') if s.strip()] if isinstance(serves_raw, str) else []
        if goal is not None and serves_raw is None:
            problems.append(f'{where}: `serves:` is missing; name the goal parts it serves, or (all)')
        elif goal is not None and isinstance(serves_raw, str) and not serves:
            problems.append(f'{where}: `serves:` is blank; name the goal parts it serves, or (all)')
        specs.append(PassSpec(name=name, fixed=False, definition=str(vals.get('definition') or '').strip(),
                              counts=str(vals.get('counts') or '').strip(),
                              does_not_count=str(vals.get('does not count') or '').strip(), serves=serves))

    # refusal 1 and 5: names
    for name, n in names_seen.items():
        if n > 1:
            problems.append(f'### {name}: there are {n} passes named {name}; each name appears once')
    for fixed in FIXED_PASSES:
        if names_seen.get(fixed, 0) == 0:
            problems.append(f'### {fixed}: the fixed pass {fixed} is missing (it may have been deleted or renamed)')
    # refusal 3
    total = len(tree['passes'])  # type: ignore[arg-type]
    warnings: List[str] = []
    if total < 4 or total > 8:
        problems.append(f'## Passes: {total} passes; a plan needs 4 to 8 (the three fixed passes plus 1 to 5 of your own)')
    elif total < 6:
        warnings.append(f'warning: {total} passes; Deep Insight usually proposes 6 to 8. The run goes ahead.')
    # refusal 4
    custom = [p for p in specs if not p.fixed]
    if goal is not None:
        if not parts:
            problems.append('## Goal parts: a goal needs at least one part, each served by a pass of its own')
        part_ids = {p.id for p in parts}
        for p in custom:
            for s in p.serves:
                if s != '(all)' and s not in part_ids:
                    problems.append(f'### {p.name}: `serves: {s}` names no goal part')
        for gp in parts:
            if not any(p.serves_part(gp.id) for p in custom):
                problems.append(f'## Goal parts: part {gp.id} has no custom pass of its own '
                                '(a fixed pass never counts as a part\'s own pass)')
    # refusal 9
    unresolved = [l.strip()[2:].strip() if l.strip().startswith('- ') else l.strip()
                  for _, l in (S['Unresolved'].lines if 'Unresolved' in S else []) if l.strip()]
    if unresolved:
        problems.append('## Unresolved still lists ' + '; '.join(unresolved) +
                        '. Merge two parts or drop one, give each part a pass, then empty the list')

    # refusal 7: digests
    inv: Optional[Inventory] = None
    if folder is not None:
        if not folder.is_dir():
            problems.append(f'## Documents: the evidence folder {folder} no longer exists; run `deep-insight plan` again')
        else:
            try:
                inv = inventory_mod.build(folder, expected=expected, expected_missing=missing_names,
                                          skill_dir=Path(skill_dir))
            except RunnerError as error:
                problems.append(f'## Documents: {error.text()}')
                inv = None
            if inv is not None and inv.digest != doc_vals.get('inventory-digest', '').strip():
                problems.append('## Documents: the evidence folder changed since this plan was written (a file was '
                                'added, removed or edited); run `deep-insight plan` again')
    if rules_obj is not None and rules_obj.digest != doc_vals.get('rules-digest', '').strip():
        problems.append(f'## Documents: the rules in {rules_obj.path} changed since this plan was written '
                        '(rules-digest differs); run `deep-insight plan` again, or run this plan with --skill '
                        'pointing at a copy of the skill it was written with')

    if problems:
        raise PlanRefused(f'the plan {path} was refused; nothing was run:', [f'- {p}' for p in problems])

    return Plan(provider=provider, path=path, sha256=hashlib.sha256(data).hexdigest(), written_at=written_at, folder=folder.resolve(),
                expected=expected, expected_missing=missing_names,
                inventory_digest=doc_vals.get('inventory-digest', '').strip(),
                rules_digest=doc_vals.get('rules-digest', '').strip(), goal=goal, goal_parts=parts,
                question=question, question_given=qmark is not False, hypothesis=hypothesis,
                hypothesis_given=hmark is not False, baseline=baseline_val == 'on', models=models, cap=cap,
                seed=seed, passes=specs, unresolved=[], warnings=warnings, inventory=inv, rules=rules_obj,
                hypothesis_parts=hyp_parts)


def norm_ws(text: str) -> str:
    return re.sub(r'\s+', ' ', text).strip()
