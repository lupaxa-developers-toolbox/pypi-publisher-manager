<div class="lupaxa-page-card" markdown>

# Getting Started

`pypi-publisher-manager` creates, inspects, audits, and synchronises Trusted Publishers for GitHub Actions.
PyPI does not yet offer a supported management API for these records, so the tool uses a persistent Playwright browser session and stops if the publishing page is not the one it recognises.

## Requirements

- Python 3.11 or newer
- Git, when you want the tool to read the current repository
- Playwright and Chromium, for commands that talk to a registry

## Install

```bash
pip install lupaxa-pypi-publisher-manager
pip install 'lupaxa-pypi-publisher-manager[browser]'
playwright install chromium
```

## Authenticate

Login opens a visible browser. Complete the password prompt, two-factor authentication, and any security challenge there. The tool does not ask for those secrets and does not store them.

```bash
pypi-publisher-manager login --pypi
pypi-publisher-manager login --testpypi
pypi-publisher-manager status --both
```

Each registry has its own browser profile under `~/.local/share/pypi-publisher-manager/profiles/`. The directory is created with mode `0700`. `logout` deletes that profile.

Settings that are not passed on the command line are read from `~/.config/pypi-publisher-manager/config.toml`. A project can also use `.pypi-publisher-manager.toml`. `config` prints the values in effect.

Headless commands work only after a visible login has already saved a session. An expired session is reported and must be renewed with a visible login.

</div>
