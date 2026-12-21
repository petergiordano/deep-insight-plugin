"""Deep Insight runner (SPEC-DI-08): code owns the loop, the model only extracts and writes."""

# The one version (spec 6A.4) for the runner, the plugin and the claude.ai zip; build_plugin.py
# stamps it into every manifest. Bump it on every release.
__version__ = '0.1.7-beta.1'


def main(argv=None) -> int:
    """The CLI entry point the plugin's runner/bootstrap.py calls."""
    from .cli import main as cli_main
    return cli_main(argv)
