"""One rules source (spec 6): SKILL.md's markers -> <skill>/rules.json, plus the drift test.

SKILL.md stays authoritative. Hidden markers `<!-- rules:NAME -->` ... `<!-- /rules -->` wrap the
passages the runner needs word for word. `rules --skill DIR` writes DIR/rules.json from them;
nobody hand-edits it. `rules --check` regenerates in memory and fails on any difference, in the
skill's own rules.json or in a deployed copy's.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .contracts import FIXED_PASSES, RULES_FORMAT, EnvironmentMissing, Rules, UsageError

OPEN = re.compile(r'<!--\s*rules:([A-Za-z0-9_-]+)\s*-->')
CLOSE = re.compile(r'<!--\s*/rules\s*-->')
# Every marked passage spec section 6 names: rule 2's three definitions, its widening sentence and
# coverage-line paragraph, rules 4-10, and step 5's fit filter. Each must be present and non-empty.
REQUIRED = FIXED_PASSES + ('WIDENING', 'COVERAGE', 'RULE4', 'RULE5', 'RULE6', 'RULE7', 'RULE8', 'RULE9',
                           'RULE10', 'FIT')


class MarkerError(Exception):
    def __init__(self, section: str, message: str):
        super().__init__(message)
        self.section = section


REINSTALL = 'reinstall the plugin, or pass `--skill`'
SKILL_LAYOUTS = (('plugin', ('skills', 'deep-insight')), ('checkout', ('deep-insight',)))
SKILL_SCRIPTS = ('check_batch.py', 'check_quotes.py')
NOT_PLUGIN = 'not installed as plugin'


def _root() -> Path:
    """<root>: the folder two above this package (the plugin folder, or a source checkout)."""
    return Path(__file__).resolve().parents[2]


def _default() -> Optional[tuple]:
    for layout, parts in SKILL_LAYOUTS:
        candidate = _root().joinpath(*parts)
        if (candidate / 'SKILL.md').is_file():
            return candidate, layout
    return None


def default_skill_dir() -> Path:
    """The skill copy installed with the runner (spec 1.2): <root>/skills/deep-insight (layout
    `plugin`), else <root>/deep-insight (layout `checkout`). Neither: exit 4."""
    found = _default()
    if found is None:
        raise EnvironmentMissing(f'skill folder not found; {REINSTALL}')
    return found[0]


def skill_layout(arg: Optional[str]) -> str:
    """The layout for the Run record and run.json (CONTRACT item 19): `--skill` when the flag was
    given, else `plugin` or `checkout` for the default found. Call after resolve_skill(arg)."""
    if arg:
        return '--skill'
    found = _default()
    if found is None:
        raise EnvironmentMissing(f'skill folder not found; {REINSTALL}')
    return found[1]


def command(provider: str) -> str:
    if provider != 'codex':
        return 'deep-insight'
    import shlex
    launcher = _root() / 'bin' / 'deep-insight'
    name = shlex.quote(str(launcher)) if launcher.is_file() else 'deep-insight'
    return name + ' --engine codex'


def plugin_version() -> str:
    """plugin.json's version when this runner runs from a plugin tree (<root>/.claude-plugin/plugin.json
    exists), else 'not installed as plugin' (CONTRACT item 21)."""
    manifest = _root() / '.claude-plugin' / 'plugin.json'
    if not manifest.is_file():
        manifest = _root() / 'plugin.json'
    try:
        version = json.loads(manifest.read_text(encoding='utf-8')).get('version')
    except (OSError, ValueError, AttributeError):
        return NOT_PLUGIN
    return str(version) if version else NOT_PLUGIN


def resolve_skill(arg: Optional[str]) -> Path:
    skill = Path(arg).expanduser() if arg else default_skill_dir()
    skill = skill.resolve()
    if not (skill / 'SKILL.md').is_file():
        raise EnvironmentMissing(f'--skill: no SKILL.md in {skill}; {REINSTALL}')
    return skill


def parse_sections(text: str) -> Dict[str, str]:
    """name -> marked text (stripped). Raises MarkerError naming the section on any bad marker."""
    sections: Dict[str, str] = {}
    pos = 0
    while True:
        m = OPEN.search(text, pos)
        if not m:
            stray = CLOSE.search(text, pos)
            if stray:
                raise MarkerError('(none)', f'a closing <!-- /rules --> marker at offset {stray.start()} has no opening marker')
            return sections
        name = m.group(1)
        stray = CLOSE.search(text, pos, m.start())
        if stray:
            raise MarkerError(name, f'a closing <!-- /rules --> marker before rules:{name} has no opening marker')
        close = CLOSE.search(text, m.end())
        nxt = OPEN.search(text, m.end())
        if close is None or (nxt is not None and nxt.start() < close.start()):
            raise MarkerError(name, f'section {name}: the marker <!-- rules:{name} --> is never closed')
        if name in sections:
            raise MarkerError(name, f'section {name} is marked twice')
        sections[name] = text[m.end():close.start()].strip()
        pos = close.end()


def widening_phrases(sections: Dict[str, str]) -> List[str]:
    """The double-quoted phrases inside the WIDENING section (rule 2's refusal list). A phrase may
    wrap across a line break in SKILL.md; its whitespace (and any wrap indent) is normalised to
    single spaces so a reflow never drops a refusal (spec 1.3 refusal 2)."""
    found = (re.sub(r'\s+', ' ', m).strip() for m in re.findall(r'"([^"]+)"', sections.get('WIDENING', '')))
    return [p for p in found if p]


def generate(skill_dir: Path) -> Dict[str, object]:
    """rules.json's content, from SKILL.md alone. Raises MarkerError."""
    text = (Path(skill_dir) / 'SKILL.md').read_text(encoding='utf-8')
    sections = parse_sections(text)
    for name in REQUIRED:
        if name not in sections:
            raise MarkerError(name, f'section {name}: no <!-- rules:{name} --> marker in SKILL.md')
        if not sections[name].strip():
            raise MarkerError(name, f'section {name}: the marked text in SKILL.md is empty')
    phrases = widening_phrases(sections)
    if not phrases:
        raise MarkerError('WIDENING', 'section WIDENING holds no double-quoted widening phrases')
    return {'format': RULES_FORMAT,
            'note': 'Generated from SKILL.md rule markers by `deep-insight rules`. Do not edit by hand.',
            'sections': sections, 'widening_phrases': phrases}


def dumps(data: Dict[str, object]) -> str:
    return json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True) + '\n'


def write(skill_dir: Path) -> Path:
    data = generate(skill_dir)
    out = Path(skill_dir) / 'rules.json'
    out.write_bytes((dumps(data)).encode('utf-8'))
    return out


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def compare(fresh: Dict[str, object], path: Path, label: str) -> List[str]:
    """Problems between a fresh generation and one rules.json file, naming sections and the file."""
    if not path.is_file():
        return [f'{path}: missing; run `deep-insight rules --skill {path.parent}`']
    raw = path.read_text(encoding='utf-8', errors='replace')
    if raw == dumps(fresh):
        return []
    try:
        have = json.loads(raw)
    except ValueError:
        return [f'{path}: not valid JSON ({label})']
    problems = []
    fs, hs = fresh.get('sections', {}), have.get('sections', {}) if isinstance(have, dict) else {}
    for name in sorted(set(fs) | set(hs)):
        if fs.get(name) != hs.get(name):
            problems.append(f'section {name} differs between SKILL.md and {path} ({label})')
    if isinstance(have, dict) and fresh.get('widening_phrases') != have.get('widening_phrases'):
        problems.append(f'the widening phrases differ between SKILL.md and {path} ({label})')
    if not problems:
        problems.append(f'{path} differs from a fresh generation ({label}); it was edited by hand')
    return problems


def missing_scripts(skill_dir: Path) -> List[str]:
    """The checkers the runner starts (spec 1.0): each must be in <skill>/scripts/."""
    return [f'{Path(skill_dir) / "scripts" / name} is missing' for name in SKILL_SCRIPTS
            if not (Path(skill_dir) / 'scripts' / name).is_file()]


def check(skill_dir: Path, deployed: Sequence[Path] = ()) -> List[str]:
    """The skill check: the two checker scripts are there and rules.json matches SKILL.md (no
    drift, in the skill and each deployed copy). Returns a list of problems; empty means it passes."""
    missing = missing_scripts(skill_dir)
    if missing:
        return missing
    try:
        fresh = generate(skill_dir)
    except MarkerError as error:
        return [str(error)]
    problems = compare(fresh, Path(skill_dir) / 'rules.json', 'rules.json')
    for d in deployed:
        d = Path(d)
        target = d / 'rules.json' if d.is_dir() or not d.suffix else d
        problems += compare(fresh, target, f'deployed copy {d}')
    return problems


def load(skill_dir: Path) -> Rules:
    """rules.json as the runner uses it. Refuses (exit 4) when it is missing or has drifted."""
    skill_dir = Path(skill_dir)
    path = skill_dir / 'rules.json'
    problems = check(skill_dir)
    if problems:
        raise EnvironmentMissing(f'the skill check failed in {skill_dir}; {REINSTALL}', problems)
    data = json.loads(path.read_text(encoding='utf-8'))
    return Rules(path=path, digest=_sha(path), skill_dir=skill_dir, skill_md_sha256=_sha(skill_dir / 'SKILL.md'),
                 sections=dict(data['sections']), widening_phrases=list(data['widening_phrases']))


def digest(skill_dir: Path) -> str:
    return _sha(Path(skill_dir) / 'rules.json')


def main(args) -> int:
    skill = resolve_skill(args.skill)
    if args.check:
        problems = check(skill, [Path(d).expanduser().resolve() for d in args.deployed])
        if problems:
            print(f'deep-insight rules: the skill check failed in {skill}; {REINSTALL}', file=sys.stderr)
            for p in problems:
                print(f'- {p}', file=sys.stderr)
            return 4
        print(f'rules.json matches SKILL.md in {skill}' + ''.join(f' and {d}' for d in args.deployed))
        return 0
    if args.deployed:
        raise UsageError('--deployed only works with --check')
    try:
        out = write(skill)
    except MarkerError as error:
        print(f'deep-insight rules: {error}', file=sys.stderr)
        return 1
    print(f'wrote {out}')
    return 0
