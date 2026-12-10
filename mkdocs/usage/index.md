<div class="lupaxa-page-card" markdown>

# Usage

The default output is a terminal table. `--format json`, `--format yaml`, and `--format csv` write machine-readable records to standard output. Diagnostics and confirmation prompts go to standard error, so a redirected JSON document stays valid.

## Everyday Commands

```bash
pypi-publisher-manager list --both
pypi-publisher-manager show --pypi --project demo
pypi-publisher-manager create --pypi --pending --yes
pypi-publisher-manager audit --both --recursive
pypi-publisher-manager sync --both --dry-run
```

`create` reads the package name from `pyproject.toml`, the GitHub repository from `git remote`, and the workflow file from `.github/workflows`.
Pass `--project`, `--owner`, `--repository`, `--workflow`, and `--environment` when the checkout does not contain them.

## Registries

| Registry | Website                 |
| :------- | :---------------------- |
| PyPI     | `https://pypi.org`      |
| TestPyPI | `https://test.pypi.org` |

There is no default workflow filename. `--workflow` sets it, otherwise the tool reads the publishing workflow in the checkout.
The GitHub environment is included when that workflow declares one, either as `environment: name` or as `environment.name`.
`--environment` overrides it. `--no-environment` leaves the publisher unrestricted.
An expression such as `${{ vars.ENVIRONMENT }}` is not guessed; pass one of those two options.

`--pypi`, `--testpypi`, `--both`, and repeatable `--registry` choose the target. When none of those is given, the configured default registries are used. A registry default never leaks onto the other registry.

## Ownership

GitHub repository ownership and PyPI project ownership are separate.
`--personal` forces a personal publisher even when an organisation default is configured.
`--organisation` (or `--organization`) selects an organisation.
If an organisation operation is refused, the tool stops.
It does not create a personal publisher instead, and it never transfers a project.

</div>
