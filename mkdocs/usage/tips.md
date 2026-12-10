<div class="lupaxa-page-card" markdown>

# Tips

Destructive commands ask for confirmation. `--yes` answers yes.
`--non-interactive` without `--yes` cancels instead of waiting.
`--force` allows a replacement that must delete the original first.
It does not skip the check that the selected publisher and the target registry are unambiguous.

## What the Tool Will Not Do

- Store or log a password, recovery code, cookie, or session token
- Delete a PyPI project, release, GitHub repository, workflow, or environment
- Start a package publication
- Change ownership silently
- Modify a Trusted Publisher whose provider is not GitHub Actions
- Treat a partial publisher listing as a complete one

Other providers are listed and included in an export. Synchronisation leaves them in place.

## Audit in CI

`audit` is read-only.
Exit code `5` means the registered publishers differ from the local projects.
Exit code `0` means they match.
A missing workflow, a missing `id-token: write` permission, and an inaccessible project are reported separately from a publisher that is simply absent.

</div>
