<div class="lupaxa-page-card" markdown>

# Workflow

Publishing workflows are detected, not edited.
A workflow counts as a Trusted Publishing workflow when it uses `pypa/gh-action-pypi-publish`.
`repository-url` decides whether that workflow targets PyPI or TestPyPI.
`environment:` is recorded when it is a plain name, and `environment.name` is recorded when the environment is a mapping.
An expression is not resolved. Pass `--environment` or `--no-environment` for that workflow.
`id-token: write` is recorded as the OIDC permission.

## Create and Skip

`create` shows the proposed publisher and waits for confirmation unless `--yes` is set.
An identical publisher is skipped, so repeating the command does not add a duplicate.
A registry accepts 3 pending publishers. A fourth is refused until one of those is used or deleted.
Active publishers on projects that already exist do not use that allowance.
A different workflow on the same project is an additional publisher.
The same owner, repository, and workflow with a different environment is a conflict.

`--dry-run` validates and prints the change. It does not submit the form and it does not publish a release.

## Replace

PyPI does not provide an atomic edit of a Trusted Publisher.
`update` creates the replacement, reads it back, and only then deletes the original.
If the registry requires the original to be removed first, the command stops unless `--force` is also passed, because publishing can be interrupted.
The original configuration is kept and restored when that recovery is possible.
The result says that the operation was not atomic.

## Synchronise

`sync` compares a desired set with the publishers it can see.

- Missing publishers are created.
- Matching publishers are skipped.
- Conflicting publishers are replaced only with `--replace`.
- Unexpected publishers are removed only with `--prune`.
- An incomplete discovery never causes a deletion.

`import` reads a JSON or YAML file from `export`. It skips identical records and does not delete publishers that are absent from the file.

</div>
