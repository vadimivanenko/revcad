# Release guide — RevCAD

Artifacts are built into `dist/` by `scripts/make_release.sh [VERSION]` (default `0.1.0`).

## Artifacts

| File | Contents |
|---|---|
| `RevCAD-<ver>-macOS.zip` | `RevCAD.app` (Release build, ad-hoc signed, macOS 15+, arm64) |
| `RevCAD-<ver>-macOS.dmg` | disk image with `RevCAD.app` + `Applications` symlink |
| `revcad-engine-<ver>.tar.gz` | `engine/` — Python engine, tests, `scripts/bootstrap.py`, `pyproject.toml`; extract into `~/revcad` |
| `SHA256SUMS.txt` | SHA-256 checksums of all artifacts |

The app is **ad-hoc signed** (not notarized). On first launch: right-click → Open, or
`xattr -dr com.apple.quarantine /Applications/RevCAD.app`.

## Build locally

```sh
./scripts/make_release.sh            # VERSION=0.1.0
./scripts/make_release.sh 0.2.0
```

Needs: Xcode + `xcodegen` (`brew install xcodegen`), macOS built-ins (`ditto`, `hdiutil`, `shasum`, `rsync`, `tar`).

## Publish a GitHub release

```sh
git tag -a v0.1.0 -m "RevCAD 0.1.0" && git push origin main --tags
gh release create v0.1.0 dist/* --title "RevCAD 0.1.0" --notes-file CHANGELOG.md
```

Without `gh`: create the release in the GitHub UI and attach the files from `dist/` manually.

## Verify before publishing

```sh
cd ~/revcad/engine && ../.venv/bin/python -m pytest -q     # 256 passed
cd ~/revcad/dist && shasum -a 256 -c SHA256SUMS.txt
```
