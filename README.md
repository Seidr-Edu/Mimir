# Mimir

Mimir compares deterministic UML model snapshots and emits similarity reports.

## Local CLI

Commands are run from repo root:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
mimir
```

Run the test suite:

```bash
bash tests/run.sh
```

## Service Mode

`mimir-service.sh` is the container entrypoint. It reads a manifest from
`/run/config/manifest.yaml`, loads the staged UML snapshots under
`/run/inputs/snapshots`, and writes:

- `/run/outputs/run_report.json`
- `/run/outputs/summary.md`
- `/run/artifacts/comparisons/<label>.json`
- `/run/artifacts/comparisons/aggregate.json`
- `/run/artifacts/mimir/logs/service.log`

Required runtime layout:

- read-only: `/run/config`
- read-only: `/run/inputs/snapshots`
- read-write: `/run`

The service report schema is `mimir_service_report.v1`.

### Manifest schema

```yaml
version: 1
run_id: 20260310T120000Z__example
mode: analytics
baseline_label: original
baseline_snapshot_relpath: original/model_snapshot.json
candidates:
  - label: full_reconstruction
    snapshot_relpath: full/model_snapshot.json
  - label: minor_deficiency
    snapshot_relpath: minor/model_snapshot.json
  - label: major_deficiency
    snapshot_relpath: major/model_snapshot.json
```

Validation rules:

- `version` is required and must be `1`.
- `run_id` is required and non-empty.
- `mode` is required and must be `analytics`.
- `baseline_label` is required and non-empty.
- `baseline_snapshot_relpath` is required and must be a safe relative path.
- `candidates` is required and must contain at least one `{label, snapshot_relpath}` entry.

### Docker

Build the standalone image from repo root:

```bash
docker build -t mimir:local .
```

The image installs `Mimir` as a Python package and runs as a dedicated non-root
`mimir` user.

Example service invocation after staging `/run/config/manifest.yaml` and the
snapshot tree under `/run/inputs/snapshots`:

```bash
docker run --rm \
  -v /abs/path/to/mimir-run:/run \
  mimir:local
```

## Release

This repo includes:

- `.github/workflows/release.yml` for semantic-release
- `.github/workflows/publish-ghcr.yml` for publishing `ghcr.io/<owner>/mimir`
- `.releaserc.json` for semantic-release branch/plugin configuration

## Image Publishing

GitHub Actions publishes the service image to `ghcr.io/seidr-edu/mimir` when a
GitHub release is published. Manual publish runs are also supported via the
workflow dispatch entrypoint.
