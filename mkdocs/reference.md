<div class="lupaxa-page-card" markdown>

# Reference

## Commands

| Command  | Function                                                          |
| :------- | :---------------------------------------------------------------- |
| `login`  | Authenticate with a registry                                      |
| `logout` | Remove an authenticated session                                   |
| `status` | Show the account and the organisations it can access              |
| `list`   | List Trusted Publishers                                           |
| `show`   | Show one publisher, or every publisher when `--all` is set        |
| `create` | Create a publisher for an existing or pending project             |
| `delete` | Delete selected publishers                                        |
| `update` | Change a publisher, or replace it when the registry cannot edit   |
| `audit`  | Compare local projects with registered publishers                 |
| `sync`   | Apply a desired configuration                                     |
| `export` | Write publishers as JSON, YAML, or CSV                            |
| `import` | Read an export file                                               |
| `config` | Show the effective configuration and where it came from           |
| `doctor` | Check the browser, the session, Git, and the local project        |

## Options

Registry: `--pypi`, `--testpypi`, `--both`, `--registry`.

Selection: `--organisation`, `--organization`, `--personal`, `--project`, `--owner`, `--repository`, `--workflow`, `--environment`, `--publisher-id`, `--pending`, `--active`, `--all`, `--provider`, `--sort`.

Discovery: `--recursive`, `--include`, `--exclude`, `--directory`.

Safety: `--dry-run`, `--yes`, `--force`, `--replace`, `--prune`, `--non-interactive`, `--interactive`, `--headless`.

Output: `--format`, `--output`, `--verbose`, `--quiet`, `--debug`, `--no-colour`, `--no-color`.

A flag is accepted only on the commands that use it. `login --dry-run` is rejected.

## Configuration Precedence

Command-line options override the project file `.pypi-publisher-manager.toml`, which overrides `[tool.pypi-publisher-manager]` in `pyproject.toml`,
which overrides `~/.config/pypi-publisher-manager/config.toml`, which overrides the built-in defaults.

Each registry has its own URL, optional workflow filename, optional environment, GitHub owner, and organisation.
There is no built-in workflow filename.
An explicit `--personal` overrides an organisation default. Personal projects do not need an organisation setting.

User configuration is `~/.config/pypi-publisher-manager/config.toml`.
Project configuration is `.pypi-publisher-manager.toml` or `[tool.pypi-publisher-manager]` in `pyproject.toml`.

```toml
default_registries = ["pypi", "testpypi"]
output_format = "table"
browser = "visible"
confirm = true

[registries.pypi]
organisation = "lupaxa"
environment = "pypi"

[registries.testpypi]
environment = "testpypi"
```

A registry accepts 3 pending Trusted Publishers.
Creating another is refused until one of them is used for a publish or deleted.
An active publisher on a project that already exists does not use that allowance.
Replacing a pending publisher while the allowance is full deletes the original first, and that step requires `--force`.

`browser` is `visible` or `headless`. `output_format` is `table`, `json`, `yaml`, or `csv`. Registry URLs must start with `https://`.

## Exit Codes

| Code | Meaning                                                                    |
| :--- | :------------------------------------------------------------------------- |
| 0    | The command completed and found nothing that needs attention               |
| 1    | An operation failed, or the registry interface was not recognised          |
| 2    | The command line or the configuration is invalid                           |
| 3    | Authentication is missing or expired                                       |
| 4    | The account may not perform the operation                                  |
| 5    | Audit or a dry-run synchronisation found differences                       |
| 6    | Some independent operations succeeded and others failed                    |
| 7    | The confirmation was declined or was required in non-interactive mode      |
| 8    | The registry or the provider does not support the operation                |

## Status Values

Active, Pending, Missing, Matching, Conflict, Duplicate, Created, Updated, Deleted, Skipped, Failed, Unverified, Inaccessible, Unsupported.

A field the registry page does not provide is left empty and listed as unavailable. It is not guessed.

</div>
