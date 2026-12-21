"""Shared shapes for the Deep Insight runner (SPEC-DI-08 r5).

Every seam between the three build slices is defined here, so slices A, B and C can build at
once against one frozen file:

1. A -> B: `Plan` (from `planfile.load`) and `Inventory` (from `inventory.build`).
2. A -> B, C: `Reply` (from `model_gateway.call_model`) and `Engine` (from `preflight.run`).
3. B -> C: the run package, `GridCell`, `EdgeRecord`, `ReceiptRow`, `Summary`, written as
   grid.json, receipts.json and summary.json.
4. The model output contracts (ENG section 4) as JSON schemas, passed to `claude --json-schema`.

Standard library only; Python 3.9+.
"""
from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__ as RUNNER_VERSION  # noqa: E402  (the one version lives in __init__.py)
PLAN_FORMAT = 'deep-insight-plan/v1'
RULES_FORMAT = 'deep-insight-rules/v1'

# ---------------------------------------------------------------- exit codes (spec 1.5)

EXIT_OK = 0
EXIT_INFRA = 1        # the run started but couldn't write a report or persist its records
EXIT_USAGE = 2        # bad usage
EXIT_REFUSED = 3      # plan (or rerun) refused
EXIT_ENVIRONMENT = 4  # environment missing: CLI, sign-in, pdftotext for the checker...


class RunnerError(Exception):
    """An error that ends a command with a known exit code and a plain message."""
    code = EXIT_INFRA

    def __init__(self, message: str, lines: Optional[List[str]] = None):
        super().__init__(message)
        self.lines = list(lines or [])   # extra lines printed after the message, one per line

    def text(self) -> str:
        return '\n'.join([str(self)] + self.lines)


class UsageError(RunnerError):
    code = EXIT_USAGE


class PlanRefused(RunnerError):
    """Refusals 1-9 (spec 1.3). `lines` holds one message per refusal found."""
    code = EXIT_REFUSED


class EnvironmentMissing(RunnerError):
    code = EXIT_ENVIRONMENT


class InfraFailure(RunnerError):
    code = EXIT_INFRA


# ---------------------------------------------------------------- passes, steps, models

FIXED_PASSES = ('SURPRISES', 'DISCONFIRMING', 'LIMITS')
RESERVED_PASS = 'BASELINE'   # the final synthesis's column of baseline-only cells (SPEC-DI-10a §3); never a pass
EDGE_PASSES = ('SURPRISES', 'DISCONFIRMING')
CELL_STATES = ('QUOTES', 'NONE FOUND', 'PARTIAL', 'NOT READ')

STEPS = ('preflight', 'plan', 'baseline', 'extract', 'reread', 'fit', 'miss', 'missjudge', 'edge',
         'synthesis', 'comparison', 'scope')

# The plan's `models:` keys, and which key each step uses (CONTRACT.md item 14).
MODEL_KEYS = ('plan', 'baseline', 'extract', 'judge', 'synthesis')
MODEL_KEY_FOR_STEP = {
    'plan': 'plan', 'baseline': 'baseline', 'extract': 'extract', 'miss': 'extract',
    'reread': 'judge', 'fit': 'judge', 'missjudge': 'judge', 'edge': 'judge',
    'synthesis': 'synthesis', 'comparison': 'synthesis',
    'scope': 'judge',   # SPEC-DI-10d §4a.3: the scope check runs on the frozen judge model
}
DEFAULT_MODELS = {'plan': 'opus', 'baseline': 'opus', 'extract': 'sonnet', 'judge': 'sonnet',
                  'synthesis': 'opus'}
CODEX_MODEL = 'gpt-6.2-sol'
MODEL_ALIASES = ('opus', 'sonnet', 'haiku')
DEFAULT_CAP = 6
DEFAULT_SEED = 42

SYNTHESIS_SECTIONS = ('opening summary', 'patterns', 'edges', 'contradictions', 'silences', 'limits')
HYPOTHESIS_ID = 'H1'   # a single-claim hypothesis is one part, H1
HYPOTHESIS_PART_RE = r'^H1[a-z]?$'   # SPEC-DI-10d §3.1: a compound hypothesis splits into H1a, H1b, ...
HYPOTHESIS_STATUSES = ('supported', 'partly supported', 'contradicted', 'not tested')


def call_id(step: str, pass_name: str = '-', batch: str = '-', attempt: Any = '-') -> str:
    """DEEP_INSIGHT_CALL_ID, spec section 3: `<step>:<pass>:<batch>:<attempt>`.

    batch is `b<N>` or `b<N>.p<k>` (a part of a split document); attempt is `a<k>` for workers
    or a bare number elsewhere, as the spec's examples write it. `-` where a part doesn't apply.
    """
    if step not in STEPS:
        raise ValueError(f'unknown step {step!r}')
    return f'{step}:{pass_name or "-"}:{batch or "-"}:{attempt if attempt not in (None, "") else "-"}'


# ---------------------------------------------------------------- generic (de)serialising

def to_dict(obj: Any) -> Any:
    """Dataclass -> plain JSON-ready data (Paths become strings)."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_dict(getattr(obj, f.name)) for f in dataclasses.fields(obj)
                if not f.metadata.get('transient')}
    if isinstance(obj, dict):
        return {str(k): to_dict(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_dict(v) for v in obj]
    if isinstance(obj, Path):
        return str(obj)
    return obj


def from_dict(cls, data: Dict[str, Any]):
    """Plain data -> dataclass, ignoring unknown keys (flat dataclasses only)."""
    names = {f.name for f in dataclasses.fields(cls)}
    return cls(**{k: v for k, v in data.items() if k in names})


def write_json(path: Path, data: Any) -> None:
    """Write JSON atomically (temp file + rename), so a reader never sees half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_bytes((json.dumps(to_dict(data), indent=1, ensure_ascii=False) + '\n').encode('utf-8'))
    tmp.replace(path)


# ---------------------------------------------------------------- seam 2: the engine

@dataclass
class Engine:
    """What the pre-flight established. Only `model_gateway` and `preflight` read `env`."""
    claude: str                       # CLI path, legacy field name for positional callers
    env: Dict[str, str]               # the child environment allowlist (spec 5.2), no call id
    mode: str                         # 'subscription' or 'api_key'
    payer: str                        # for the Run record: 'subscription' / 'API key from the environment'
    version: str                      # e.g. '2.1.329'
    auth_method: str = ''             # from `claude auth status`
    key_source: str = 'none'          # apiKeySource from the pre-flight call's init message
    notices: List[str] = field(default_factory=list)   # already printed; repeat in report/run.json
    provider: str = 'claude'

    def account_record(self):
        if self.provider == 'codex':
            return {'account': 'ChatGPT sign-in', 'billing_verified': False}
        return {'account': self.payer}


@dataclass
class Reply:
    """One `claude -p` call's outcome. `ok` means `structured` is a parsed JSON object.

    failure_kind, when not ok: 'transport' (no reply / non-zero exit with no envelope),
    'rate_limit', 'not_logged_in', 'too_large', 'error' (other is_error reply),
    'max_tokens' (output-limit stop), 'no_structured', 'bad_json' (unparseable).
    """
    ok: bool
    structured: Optional[Dict[str, Any]]
    stop_reason: Optional[str]
    usage: Dict[str, Any]
    seconds: float
    failure_kind: Optional[str] = None
    call_id: str = ''
    model: str = ''
    start: float = 0.0                # epoch seconds
    end: float = 0.0
    exit: Optional[int] = None        # the CLI's exit code (None when it never ran)
    detail: str = ''                  # short reason for a failure, never a credential

    def dispatch_record(self, **extra) -> Dict[str, Any]:
        """One dispatch.jsonl line (spec 1.4); B adds role/pass/batch/attempt via `extra`."""
        rec = {'id': self.call_id, 'model': self.model, 'start': self.start, 'end': self.end,
               'seconds': round(self.seconds, 3), 'stop_reason': self.stop_reason, 'exit': self.exit,
               'ok': self.ok, 'failure_kind': self.failure_kind, 'usage': self.usage}
        rec.update(extra)
        return rec


# ---------------------------------------------------------------- seam 1: rules, plan, inventory

@dataclass
class Rules:
    """rules.json, loaded. `sections` maps marker NAME -> verbatim marked text (stripped)."""
    path: Path
    digest: str                       # sha256 of rules.json's bytes
    skill_dir: Path
    skill_md_sha256: str
    sections: Dict[str, str]
    widening_phrases: List[str]

    def fixed_text(self, name: str) -> str:
        """Rule 2's text for a fixed pass, as marked in SKILL.md."""
        return self.sections[name]


@dataclass
class GoalPart:
    id: str
    kind: str                         # 'claim' or 'aim'
    text: str


@dataclass
class PassSpec:
    name: str
    fixed: bool
    definition: str = ''              # custom passes only
    counts: str = ''
    does_not_count: str = ''
    serves: List[str] = field(default_factory=list)   # part ids; ['(all)'] serves every part
    also_excludes: List[str] = field(default_factory=list)   # fixed passes only
    examples: List[str] = field(default_factory=list)        # fixed passes only

    def serves_part(self, part_id: str) -> bool:
        return '(all)' in self.serves or part_id in self.serves


@dataclass
class Part:
    """A piece of a document too long for one worker call (spec 2 step 4). Units are lines
    (text, Markdown), pages (PDF) or page sections (HTML), numbered from 1, inclusive."""
    index: int                        # 1-based; the call id writes it `b<N>.p<index>`
    first: int
    last: int
    chars: int


@dataclass
class Document:
    id: str                           # stable short id, e.g. 'D03'
    path: str                         # absolute path of the original
    rel: str                          # path relative to the evidence folder
    type: str                         # 'md', 'txt', 'html', 'pdf', or the suffix for unsupported
    sha256: str                       # of the original bytes; '' when missing
    read: bool                        # False = NOT READ in every pass
    reason: str = ''                  # why NOT READ
    unit: str = 'line'                # 'line', 'page' or 'section' (check_quotes.py's units)
    units: int = 0                    # how many lines/pages/sections
    chars: int = 0                    # characters of extracted text
    text: str = field(default='', repr=False, metadata={'transient': True})

    def unit_texts(self) -> List[str]:
        """The extracted text split into numbered units, exactly as check_quotes.py counts them."""
        from . import inventory   # local import keeps contracts.py free of logic
        return inventory.split_units(self)

    def numbered(self, first: int = 1, last: Optional[int] = None) -> str:
        """Units first..last with their numbers, for a prompt: `12| text`, `[page 3]`, `[section 2]`."""
        from . import inventory
        return inventory.numbered(self, first, last)

    def split(self, max_chars: int) -> List[Part]:
        """Parts of at most max_chars characters, cut at section or page boundaries."""
        from . import inventory
        return inventory.split_parts(self, max_chars)


@dataclass
class Inventory:
    folder: Path
    documents: List[Document]
    digest: str
    expected: Optional[int] = None    # the expected count, when the user gave one
    pdftotext: bool = True            # False: PDFs are NOT READ, naming pdftotext

    def readable(self) -> List[Document]:
        return [d for d in self.documents if d.read]

    def write(self, run_dir: Path) -> None:
        """inventory.json, inventory.md and copies/<rel>.txt in the run folder."""
        from . import inventory
        inventory.write_run_files(self, Path(run_dir))


@dataclass
class Plan:
    path: Path
    sha256: str                       # of the plan file's bytes, as run
    written_at: str                   # ISO 8601 from the plan header, '' if absent
    folder: Path
    expected: Optional[int]
    expected_missing: List[str]       # names listed "NOT READ: expected but not found"
    inventory_digest: str
    rules_digest: str
    goal: Optional[str]               # always the user's own words; None = no goal
    goal_parts: List[GoalPart]
    question: Optional[str]
    question_given: bool              # False = (derived): never reaches the baseline
    hypothesis: str
    hypothesis_given: bool
    baseline: bool
    models: Dict[str, str]            # MODEL_KEYS -> model name
    cap: int
    seed: int
    passes: List[PassSpec]
    unresolved: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)   # e.g. a 4- or 5-pass warning
    hypothesis_parts: List[GoalPart] = field(default_factory=list)   # H1a, H1b...; empty = one part, H1
    inventory: Optional[Inventory] = field(default=None, metadata={'transient': True})
    rules: Optional[Rules] = field(default=None, metadata={'transient': True})

    provider: str = 'claude'

    def hypothesis_ids(self) -> List[str]:
        return [p.id for p in self.hypothesis_parts] or [HYPOTHESIS_ID]

    def model_for(self, step: str) -> str:
        return self.models[MODEL_KEY_FOR_STEP[step]]

    def pass_named(self, name: str) -> PassSpec:
        return next(p for p in self.passes if p.name == name)

    def custom_passes(self) -> List[PassSpec]:
        return [p for p in self.passes if not p.fixed]

    def baseline_inputs(self) -> Dict[str, Optional[str]]:
        """The only two strings the baseline brief may carry (spec 2 step 2)."""
        return {'goal': self.goal, 'question': self.question if self.question_given else None}


# ---------------------------------------------------------------- seam 3: the run package (B -> C)

@dataclass
class GridCell:
    pass_name: str                    # JSON key 'pass'
    document: str                     # absolute path of the original
    state: str                        # CELL_STATES
    note: str = ''                    # PARTIAL: parts read; NOT READ: reason; "found by miss check"
    quote_ids: List[str] = field(default_factory=list)
    found_by: str = 'pass'            # 'pass' or 'miss check'
    code_note: str = ''               # the part of `note` code wrote (part counts, failure reasons), never
                                      # the worker's own words: what a prompt may show outside a fence

    def to_json(self) -> Dict[str, Any]:
        d = to_dict(self)
        d['pass'] = d.pop('pass_name')
        return d


@dataclass
class EdgeRecord:
    pass_name: str                    # JSON key 'pass'
    count: int
    documents: List[str]
    flagged: bool
    threshold: float                  # max(2, 0.10 x inventory documents)

    def to_json(self) -> Dict[str, Any]:
        d = to_dict(self)
        d['pass'] = d.pop('pass_name')
        return d


@dataclass
class ReceiptRow:
    """One receipts.json entry: the final ledger after re-reads and fit drops."""
    id: str
    pass_name: str                    # JSON key 'pass'
    document: str
    quote: str
    location: str
    link: str
    method: str                       # 'exact match', 'normalized match', 'model re-read', 'none'
    result: str                       # 'VERIFIED...', 'UNVERIFIED', 'NOT CHECKED...'
    fits: bool = True
    coverage_only: bool = False
    eligible: bool = True             # verified, not dropped, not coverage-only in an edge pass
    dropped: bool = False
    source: str = 'pass'              # 'pass', 'miss check' or 'baseline'
    checked_at: str = ''

    def to_json(self) -> Dict[str, Any]:
        d = to_dict(self)
        d['pass'] = d.pop('pass_name')
        return d


@dataclass
class Summary:
    """summary.json: what C needs for the report's opening counts and Run record."""
    state_counts: Dict[str, Dict[str, int]]     # pass -> state -> cells
    method_counts: Dict[str, int]               # 'script verified', 'model verified', 'UNVERIFIED', 'NOT CHECKED'
    drops: Dict[str, int]                       # pass -> quotes dropped by the fit filter
    miss_lines: Dict[str, Dict[str, Any]]       # pass -> {sampled, confirmed, possible, failed, independent}
    attempt2_batches: List[str]                 # e.g. ['PRICE-b1']
    baseline_status: str                        # 'off', 'ok' or 'failed'
    cap: int
    timings: Dict[str, Any]                     # start, end, seconds, plan_to_run_wait_seconds
    usage: Dict[str, Any]                       # summed CLI usage + cost estimate
    warnings: List[str] = field(default_factory=list)
    edges: List[Dict[str, Any]] = field(default_factory=list)   # EdgeRecord.to_json()


# ---------------------------------------------------------------- seam 4: model output schemas

def _obj(props: Dict[str, Any], required: Optional[List[str]] = None) -> Dict[str, Any]:
    return {'type': 'object', 'properties': props,
            'required': list(required if required is not None else props), 'additionalProperties': False}


_S = {'type': 'string'}
_B = {'type': 'boolean'}
_IDS = {'type': 'array', 'items': _S}
_QUOTE = _obj({'quote': _S, 'location': _S})

SCHEMAS: Dict[str, Dict[str, Any]] = {
    'PlanDraft': _obj({
        'question': _S, 'hypothesis': _S,
        'goal_parts': {'type': 'array', 'items': _obj({'id': _S, 'kind': {'type': 'string', 'enum': ['claim', 'aim']},
                                                        'text': _S})},
        'passes': {'type': 'array', 'items': _obj({'id': _S, 'definition': _S, 'counts': _S, 'excludes': _S,
                                                    'serves': _IDS})},
        'unresolved': _IDS,
        'hypothesis_parts': {'type': 'array', 'items': _obj({'id': _S, 'text': _S})}}),
    'BatchAttempt': _obj({
        'pass': _S, 'batch': {'type': ['integer', 'string']},
        'rows': {'type': 'array', 'items': _obj({
            'document': _S, 'state': {'type': 'string', 'enum': list(CELL_STATES)},
            'quotes': {'type': 'array', 'items': _QUOTE}, 'note': _S})}}),
    'Baseline': _obj({
        'findings': {'type': 'array', 'items': _obj({
            'id': _S, 'text': _S, 'inference': _B,
            'evidence': {'type': 'array', 'items': _obj({'document': _S, 'quote': _S, 'location': _S})}})},
        'coverage': {'type': 'array', 'items': _obj({'document': _S, 'read_scope': _S, 'complete': _B})},
        'limitations': _IDS}),
    'Reread': _obj({'rows': {'type': 'array', 'items': _obj({
        'quote_id': _S, 'result': {'type': 'string', 'enum': ['VERIFIED', 'UNVERIFIED', 'NOT CHECKED']},
        'location_confirmed': _B, 'observed_location': {'type': ['string', 'null']}, 'reason': _S})}}),
    'FitJudgments': _obj({'rows': {'type': 'array', 'items': _obj({
        'quote_id': _S, 'fits': _B, 'coverage_only': _B, 'reason': _S})}}),
    'MissCandidates': _obj({
        'pass': _S,
        'cells': {'type': 'array', 'items': _obj({'document': _S, 'read_scope': _S, 'complete': _B,
                                                   'quotes': {'type': 'array', 'items': _QUOTE}})}}),
    'MissJudgments': _obj({'rows': {'type': 'array', 'items': _obj({
        'quote_id': _S, 'fit': {'type': 'string', 'enum': ['clear', 'borderline', 'reject']},
        'coverage_only': _B, 'reason': _S})}}),
    'EdgeJudgments': _obj({'rows': {'type': 'array', 'items': _obj({
        'quote_id': _S, 'clearly_fits_fixed_definition': _B, 'coverage_only': _B, 'reason': _S})}}),
    'Synthesis': _obj({
        'goal_parts': {'type': 'array', 'items': _obj({
            'part_id': _S, 'supporting': _IDS, 'contradicting': _IDS, 'limits': _IDS, 'assessment': _S,
            'inference': _B}, ['part_id', 'supporting', 'contradicting', 'limits', 'assessment'])},
        'findings': {'type': 'array', 'items': _obj({
            'id': _S, 'section': {'type': 'string', 'enum': list(SYNTHESIS_SECTIONS)}, 'text': _S,
            'inference': _B, 'evidence': _IDS, 'expected_documents': _IDS, 'limits': _IDS})},
        'hypothesis': {'type': 'array', 'items': _obj({
            'part_id': _S, 'status': {'type': 'string', 'enum': list(HYPOTHESIS_STATUSES)},
            'supporting': _IDS, 'contradicting': _IDS, 'limits': _IDS, 'explanation': _S})},
        'not_used': {'type': 'array', 'items': _obj({'quote_id': _S, 'reason': _S})}}),
    'Comparison': _obj({
        'synthesis_only': {'type': 'array', 'items': _obj({'finding_id': _S, 'cells': _IDS, 'explanation': _S})},
        'baseline_only': {'type': 'array', 'items': _obj({'baseline_finding_id': _S, 'cells': _IDS,
                                                           'explanation': _S})},
        'dropped_baseline_claims': {'type': 'array', 'items': _obj({'baseline_finding_id': _S, 'reason': _S})},
        'agree': _B}),
    'ScopeFlags': _obj({'flags': {'type': 'array', 'items': _obj({'id': _S, 'reason': _S})}}),
}
