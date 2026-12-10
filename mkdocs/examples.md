<div class="lupaxa-page-card" markdown>

# Examples

## PyPI and TestPyPI from One Checkout

```bash
pypi-publisher-manager login --both
pypi-publisher-manager create --both --environment pypi --yes
pypi-publisher-manager list --both --project demo
```

PyPI and TestPyPI do not share a workflow filename. Pass `--workflow`, or let the tool read the publishing workflow from the checkout.
The environment recorded in that workflow is sent with the publisher.

## An Organisation Publisher

```bash
pypi-publisher-manager create --pypi --organisation lupaxa --project demo --owner lupaxa-developers-toolbox --repository demo --workflow release.yml --environment pypi --pending --yes
```

`--personal` on the same command would ignore the organisation default. A permission failure does not fall back to the personal account.

## Audit and a Careful Sync

```bash
pypi-publisher-manager audit --both --directory ~/src --recursive --exclude '*/scratch/*'
pypi-publisher-manager sync --both --dry-run
pypi-publisher-manager sync --both --replace --yes
```

Add `--prune` only when unexpected GitHub Actions publishers should be removed. Publishers for any other provider stay where they are.

## Export and Import

```bash
pypi-publisher-manager export --both --format yaml --output publishers.yaml
pypi-publisher-manager import publishers.yaml --dry-run
pypi-publisher-manager import publishers.yaml --replace --yes
```

The file starts with `format_version`. It contains the fields required to recreate a publisher and nothing from the browser session.

## Troubleshooting

`doctor` reports whether Playwright is installed, whether the profile directory is private, whether the session is still valid, and whether the current directory has a package name and a publishing workflow.

```bash
pypi-publisher-manager doctor --both
```

If a publishing page has changed and the expected form cannot be identified, the command stops before it submits anything. Run `doctor`, then sign in again with a visible browser if the session has expired.

</div>
