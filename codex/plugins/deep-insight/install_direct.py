"""Register the short Codex skill name. Only link to this package."""
import os
from pathlib import Path


def main():
    home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex').expanduser()
    target = Path(__file__).resolve().parent / 'direct'
    if not (target / 'SKILL.md').is_file():
        raise SystemExit('Missing direct/SKILL.md. Extract the complete Codex package.')
    alias = home / 'skills' / 'deep-insight'
    alias.parent.mkdir(parents=True, exist_ok=True)
    try:
        alias.symlink_to(target, target_is_directory=True)
    except FileExistsError:
        if not alias.is_symlink() or alias.resolve() != target:
            raise SystemExit(f'{alias} already exists. Nothing was replaced.')
    print('Open a new Codex chat and type $deep-insight followed by your goal.')


if __name__ == '__main__':
    main()
