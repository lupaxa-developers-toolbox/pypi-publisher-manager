<p align="center">
  <a href="https://github.com/lupaxa-developers-toolbox">
    <img src="https://raw.githubusercontent.com/the-lupaxa-project/brand-assets/master/logos/organisations/developers-toolbox/readme-logo.png" alt="Developers Toolbox" />
  </a>
</p>

<h1 align="center">Pypi Publisher Manager</h1>

Manage Trusted Publishers on PyPI and TestPyPI from the command line.
The tool discovers, inspects, creates, deletes, replaces, audits, exports, imports, and synchronises publishers for personal projects and organisation projects.
Each registry keeps its own login and its own defaults.

PyPI has no supported management API for Trusted Publishers yet, so registry changes go through a Playwright session.
The tool submits a form only after it has recognised the publishing page.
It does not store passwords, recovery codes, or session tokens, and it does not publish a release.

## Quick Start

Install the tool and the browser used to talk to the registries:

```bash
pip install 'lupaxa-pypi-publisher-manager[browser]'
playwright install chromium
```

Sign in once with a visible browser. Complete the password prompt, two-factor authentication, and any security challenge there.
The tool does not ask for those secrets.

```bash
pypi-publisher-manager login --pypi
pypi-publisher-manager status --pypi
```

From a project checkout, create the publisher and list it.
The package name comes from `pyproject.toml` and the GitHub repository comes from `git remote`.
The workflow filename and GitHub environment come from the publishing workflow in the checkout.
There is no built-in workflow name. Pass `--workflow` when the checkout does not contain one.
Pass `--environment` to set one, or `--no-environment` when the workflow must not be restricted to an environment.

```bash
pypi-publisher-manager create --pypi --yes
pypi-publisher-manager list --pypi
```

> **Note:** A visible login is required the first time. Later commands can use the saved browser profile, including a headless session, until that session expires.

## Configuration

User settings are stored in `~/.config/pypi-publisher-manager/config.toml`.
A project can add `.pypi-publisher-manager.toml`, or a `[tool.pypi-publisher-manager]` table in `pyproject.toml`.
Command-line options override `.pypi-publisher-manager.toml`, which overrides the tool table in `pyproject.toml`, which overrides the user file.
Nothing is written until you create the file yourself. `pypi-publisher-manager config` shows the settings that are in effect.

Browser sessions are separate from that file. Each registry keeps its own profile under `~/.local/share/pypi-publisher-manager/profiles/`.

## Basic Examples

Create the same project on PyPI and TestPyPI.
Name the workflow yourself, or let the tool read it from the checkout. Include the environment when the workflow declares one.

```bash
pypi-publisher-manager login --testpypi
pypi-publisher-manager create --both --workflow release.yml --environment pypi --yes
pypi-publisher-manager list --both --project demo
```

Create a pending publisher for an organisation.
`--personal` selects your own account instead. A refused organisation operation does not fall back to the personal account.
A registry accepts 3 pending publishers. Another cannot be created until one of those is used or deleted.

```bash
pypi-publisher-manager create --pypi --organisation lupaxa --project demo --owner lupaxa-developers-toolbox --repository demo --workflow release.yml --environment pypi --pending --yes
```

Check a checkout against the registries, then preview a sync without submitting anything:

```bash
pypi-publisher-manager audit --both
pypi-publisher-manager sync --both --dry-run
```

Save the current publishers and inspect one of them:

```bash
pypi-publisher-manager export --both --format yaml --output publishers.yaml
pypi-publisher-manager show --pypi --project demo
```

Documentation: [https://pypi-publisher-manager.thelupaxaproject.org/](https://pypi-publisher-manager.thelupaxaproject.org/)

<a href="https://github.com/the-lupaxa-project">
  <img src="https://raw.githubusercontent.com/the-lupaxa-project/brand-assets/master/logos/components/footer-for-child-orgs.svg" alt="The Lupaxa Project Footer" width="100%" />
</a>
