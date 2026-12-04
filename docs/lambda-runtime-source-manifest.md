# Lambda runtime source manifest

From the repository root, use Python 3.12 and Git to report the tracked runtime
sources in `clock-api/v3`:

```sh
python3 scripts/lambda_runtime_source_manifest.py HEAD
```

The argument defaults to `HEAD` and accepts a local tree-ish, including the
tree ID from `git write-tree`. Working-tree edits and untracked files do not
affect the result. The manifest covers all tracked regular files under `app/`,
plus `run.sh` and `requirements.txt`. The launcher, runtime requirements and
`app/main.py` must exist. Unknown paths and nonregular entries are rejected.
Known development inputs are `tests/`, `AGENTS.md`, `.python-version`,
`pyproject.toml`, `requirements-dev.txt`, `export-openapi.py` and `openapi.json`.
Requirements may contain direct numeric `name==version` pins, blank lines and
whole-line comments. Review the source boundary if the app starts loading
other files or the installation needs additional inputs.

Each entry contains its API-relative path, Git mode (`100644` or `100755`) and
the SHA-256 of its Git blob bytes. The fingerprint hashes the compact JSON
containing `schema` and the path-sorted `files` list, with sorted keys and ASCII
escaping. It identifies runtime source, not resolved dependencies, build image,
package bytes or a deployed Lambda version. Terraform packages the entire
`clock-api/v3` directory, so the reporting tool, its tests and this guide live
outside it. The report does not control packaging or deployment.

Run the fixture suite from the repository root:

```sh
python3 -m unittest discover -s scripts -p test_lambda_runtime_source_manifest.py -v
```
