#!/usr/bin/env python3
"""Build source and plugin archives from an explicit list of public files."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugins/whatsapp-local'
PUBLIC_FILES = (
    '.gitignore', '.claude-plugin/marketplace.json', '.github/workflows/test.yml',
    'README.md', 'LICENSE', 'CONTRIBUTING.md', 'SECURITY.md',
    'plugins/whatsapp-local/server.py', 'plugins/whatsapp-local/plugin.json',
    'plugins/whatsapp-local/mcp.json', 'tests/test_server.py', 'scripts/package.py',
)


def build():
    output = ROOT / 'dist'
    output.mkdir(exist_ok=True)
    with ZipFile(output / 'whatsapp-local-plugin.zip', 'w', ZIP_DEFLATED) as archive:
        for name in ('server.py', 'plugin.json', 'mcp.json'):
            archive.write(PLUGIN / name, name)
        archive.write(ROOT / 'LICENSE', 'LICENSE')
        archive.write(ROOT / 'README.md', 'README.md')
    with ZipFile(output / 'whatsapp-local-mcp-source.zip', 'w', ZIP_DEFLATED) as archive:
        for name in PUBLIC_FILES:
            archive.write(ROOT / name, 'whatsapp-local-mcp/' + name)
    for path in sorted(output.glob('*.zip')):
        with ZipFile(path) as archive:
            if archive.testzip() is not None:
                raise RuntimeError('Invalid archive: ' + str(path))
        print(path.name)


if __name__ == '__main__':
    build()
