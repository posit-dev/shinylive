---
name: release-shinylive-assets
description: |
  Release the shinylive assets bundle (this repo, posit-dev/shinylive) interactively, phase by
  phase: pick the version, prepare the release PR, deploy to GitHub Pages and shinylive.io,
  publish the GitHub release that uploads shinylive-X.Y.Z.tar.gz, then point py-shinylive,
  r-shinylive, and python_releases at it. Use when asked to "release shinylive", "cut a
  shinylive release", "make a release", or "ship the assets".
---

# Release the shinylive assets

The release is a GitHub release whose `shinylive-X.Y.Z.tar.gz` is used by `shinylive export`
(the Python and R `shinylive` packages) and the Quarto extension. Read `memory-bank/ciAndRelease.md`
("Release") and `memory-bank/pythonPackageVersions.md` first.

When this release is part of a py-shiny release, py-shiny's `py-shiny-release` skill
(`packages/py-shiny/.agents/skills/py-shiny-release/`) runs the whole train; this skill is its
"Update Shinylive" phase and the two phases after it. Where they disagree about this repo,
this skill is current: the htmltools, shinywidgets, and faicons submodules are gone (they are
PyPI pins), and `make update_packages_lock` works again.

## How to run it

- Present one phase at a time with its checklist. After each phase, **stop and wait** for the
  user to confirm, or to say "skip".
- Keep a todo list with one item per phase, plus one per `TODO: release` marker (below).
- Use `gh` for GitHub work. Never move to the next phase while the current one is failing,
  unless the user says to skip it.
- Pushing a tag, publishing a release, and pushing to `deploy` are public and hard to undo.
  Each one has a **GATE**: show what will happen and wait for an explicit "yes".
- Before marking a phase done, stop every server it started (see "Clean up").

### The gate

At each GATE, show:

- the version, the RC branch, and the PR link;
- CI status, counted as shown in "Reading CI status" (link the run);
- the bundled shiny version and the package bumps (old → new);
- local test results (which suites, how many passed, skipped, failed);
- every `TODO: release` marker and what was done about it.

Then ask: "Ready to **<action>** for shinylive vX.Y.Z? Reply 'yes' to go ahead." Do nothing
until the user says yes. If they raise a concern, fix it and show the gate again.

### `TODO: release` markers

A change that can only be finished at release time is marked in the code with
`TODO: release - <what to do, before or after publish, and the PR it waits on>`. Scan for them
when the release starts and again at each gate:

```bash
git grep -n "TODO: release" -- ':!packages'
```

Add each to the todo list at the right phase. The release is not done while any marker is
left, unless the user explicitly defers it.

## Phase 0: Pick the version

Look up the last release and what changed since:

```bash
gh release list --repo posit-dev/shinylive --limit 3
git fetch origin --tags
git log --oneline "$(gh release view --repo posit-dev/shinylive --json tagName -q .tagName)"..origin/main
```

**The version number decides who gets the release without a package release.** The `main`
branches of py-shinylive (`shinylive/_version/__init__.py`) and r-shinylive (`R/version.R`) set
`SHINYLIVE_ASSETS_VERSION_DEFAULT` to a series such as `"0.10.*"`, and a package released from
them picks up every later patch release in that series. Older releases pin one exact version
(`SHINYLIVE_ASSETS_VERSION`): py-shinylive 0.8.13 pins `0.10.16`, and r-shinylive 0.5.0 pins
`0.10.12`. Check both `main` and the latest release of each:

```bash
gh api repos/posit-dev/py-shinylive/contents/shinylive/_version/__init__.py --jq .content | base64 -d | grep ASSETS
gh api repos/posit-dev/r-shinylive/contents/R/version.R --jq .content | base64 -d | grep ASSETS
curl -s https://pypi.org/pypi/shinylive/json | jq -r .info.version
curl -s https://crandb.r-pkg.org/shinylive | jq -r .Version
```

- **Patch** (`0.10.16` → `0.10.17`): only for changes that are safe to reach every export and
  Quarto user at once (example fixes, PyPI pin bumps on the same Pyodide).
- **Minor** (`0.10.x` → `0.11.0`): for anything that changes the bundle's shape. That includes a
  new Pyodide or webR, a new Python version, a changed `pyodide-lock.json` format, or changed
  files that `export_template/` or Quarto load. Users get it only once py-shinylive and
  r-shinylive move their default series and release (Phase 5).

Propose the version with the reason, and wait for the user's OK.

Once the version is agreed, if it changes the assets series (a minor release), start Phase 5's
package PRs now; they do not have to wait for the bundle.

## Any time: a new R shiny image

R apps run the shiny in the webR library image of an [r-wasm/shiny](https://github.com/r-wasm/shiny)
release, chosen by `R_SHINY_VERSION` in the `Makefile` (`memory-bank/rEngine.md`). Moving it
depends only on rstudio/shiny tagging a release, not on any Python package or on this release's
other phases, so do it as soon as that tag exists. It must merge before Phase 1's PR only if this
release should carry it.

1. In r-wasm/shiny (needs write access there), merge the new rstudio/shiny tag into the
   `webr-safari` branch through a PR. Keep the `Config/Needs/wasm` list in `DESCRIPTION`, and set
   `Version` to `X.Y.Z.8000`.
2. Move any new hard dependency that has no webR build to `Suggests` in the fork, if shiny only
   uses it in code that can't run in webR (shiny 1.16 did this with `watcher`, used only by
   autoreload). Check the webR repo:
   `curl -s https://repo.r-wasm.org/bin/emscripten/contrib/4.6/PACKAGES`.
3. Publish a release `vX.Y.Z.8000` titled `Shiny X.Y.Z.8000` from `webr-safari`. Its
   `release-file-system-image.yml` workflow builds the image and attaches `library.data.gz` and
   `library.js.metadata`. The build log should say `this is package 'shiny' version 'X.Y.Z.8000'`.
4. Open a PR here that sets `R_SHINY_VERSION = X.Y.Z.8000` (that one line is the whole change).
   On `make serve-r`, open an app in the editor and check the header shows `Shiny X.Y.Z`.

rwasm always builds shiny from `r-wasm/shiny@webr-safari`, whatever branch the release comes from,
so a test release from a fork still builds the old shiny; the image can only be tested after the
merge. The public webR repo (repo.r-wasm.org) also builds shiny from `webr-safari`, so the merge
reaches `webr::install("shiny")` users at its next rebuild.

## Phase 1: Prepare the release PR

Branch `rc-vX.Y.Z` from `origin/main`. Steps 1–5 make the edits and check them in seconds or
minutes; then open the PR as a draft (step 6) so CI runs the full browser suites while you do the
checks that only a person can do (step 7).

1. **Bundled shiny is a release, not a dev build.** `git -C packages/py-shiny describe --tags`
   must print a bare tag (`v1.9.0`), not `v1.9.0-30-g…`. If not, check out the newest py-shiny
   tag, run `make packages`, and drop that minor from `python_releases` if an older shinylive
   release supplies it (`pythonPackageVersions.md`, "Adding a release"). Its `__version__` is
   generated at build time, so read the version from the built wheel's name, not from
   `shiny/_version.py` before the build.
2. **Python packages are current.** `make check-packages` must show no `behind` rows. To move
   every `"latest"` PyPI entry, run `make update_packages_lock`, then compare versions with the
   old lock and make sure only the expected packages moved:

   ```bash
   git show HEAD:shinylive_lock.json > /tmp/lock-before.json
   venv/bin/python -c "
   import json; a=json.load(open('/tmp/lock-before.json')); b=json.load(open('shinylive_lock.json'))
   [print(f'{k:22} {a.get(k,{}).get(\"version\")} -> {b.get(k,{}).get(\"version\")}') for k in sorted(set(a)|set(b)) if a.get(k,{}).get('version')!=b.get(k,{}).get('version')]"
   ```

   To move one exact pin, edit `shinylive_requirements.json` and splice the entry from
   `scripts/pyodide_packages.py`'s `_get_pypi_package_info(name, version)`. Pins that depend
   on a Pyodide build (libsass) are not on PyPI; see `pythonPackageVersions.md`.

3. **Examples use only APIs the bundled shiny has.** For every entry in the bundled py-shiny
   release's "Deprecations" changelog section, grep `examples/`, `export_template/`, and
   `site_template/`. A `ShinyDeprecationWarning` on load fails the example tests
   (`_SUSPECT_PATTERNS` in `tests/shinylive_app.py`). Ignore hits under `build/`,
   `_shinylive/`, `site/`, `venv/`, and `packages/`.

   Also drop test shims the bundled shiny makes obsolete. `tests/controller_shims.py` wraps
   controllers for markup the installed py-shiny doesn't handle yet (`tests/README.md`), and
   each shim's docstring names the py-shiny PR that replaces it. If the bundled tag contains
   that PR (`git -C packages/py-shiny log --oneline --grep "#NNNN"`), delete the shim and switch
   its callers to the plain `controller.*` class.

4. **Version bump.** Set `"version"` in `package.json`, then `npm install --package-lock-only`.
   The release job fails unless the tag equals `v<package.json version>`.
5. **Build, then check that every bundled package meets what its dependents ask for.** Run
   `make all`. Check the exit code of `make` itself: in `make all 2>&1 | tail`, the status is
   `tail`'s, so a failed build looks fine; send output to a log file instead.

   A dependency that only comes in through another package keeps whatever version the last
   full regen chose, or Pyodide's own. In v0.10.16 narwhals was too old for shiny and every data
   frame example crashed. Run:

   ```bash
   venv/bin/python - <<'EOF'
   import json
   from packaging.specifiers import SpecifierSet
   from packaging.version import Version
   from packaging.utils import canonicalize_name as c
   lock = {c(k): v for k, v in json.load(open("shinylive_lock.json")).items()}
   pyo = {c(k): v for k, v in json.load(open("build/shinylive/pyodide/pyodide-lock.json"))["packages"].items()}
   for name, e in lock.items():
       for d in e.get("depends", []):
           spec = SpecifierSet(",".join(op + v for op, v in d["specs"]))
           n = c(d["name"]); v = (pyo.get(n) or lock.get(n) or {}).get("version")
           if v is None or Version(v) not in spec:
               print("FAIL", name, "needs", n, spec, "have", v)
   EOF
   ```

   Fix a failure by pinning the dependency from PyPI (add it to `shinylive_requirements.json`
   with a `comment` saying why). Known and accepted: `siuba needs pandas <2.1.0`.

6. **Open a draft PR now, before the local tests.** Commit with a `release: vX.Y.Z` title, push,
   and open a draft PR against `main` (`gh pr create --draft`). CI runs the full browser suites,
   split into shards, in about five minutes, which is faster than running them locally. Every
   push restarts CI and cancels the run in progress, so collect fixes and push them together.
   Write the body in the format of the last releases
   (`gh api repos/posit-dev/shinylive/releases --jq '.[:3] | .[] | .body'`), which the release
   notes reuse:

   ```markdown
   ## Shiny version

   - py-shiny → **vA.B.C** (on Pyodide P, Python 3.x)

   ## Package bumps

   - narwhals **2.18.1 → 2.31.0** (new pin; previously Pyodide's own)

   One sentence per bump whose reason isn't obvious.

   ## Example updates

   ## Test updates
   ```

7. **While CI runs, do the local checks.** Start the first two in the background and do the
   others alongside them; none of them waits on another.

   - The fast checks:
     `make test-unit-coverage test-scripts type-check examples-check-index`.
   - The browser tests for what changed: the examples whose packages moved, then the Python
     intent tests. CI runs everything else.

     ```bash
     make test-deps    # once; installs the shiny being released, for the controllers
     venv/bin/pytest tests -m "examples and py" -k "altair or plotly"   # examples whose packages moved
     make test-examples-intent EXAMPLES_ENGINE=py
     ```

     Run one browser suite at a time: each test boots its own Pyodide, and parallel runs slow
     each other down until tests time out. The browser tests read `_shinylive/`, not `build/`.
     `make all` rebuilds it, but after editing only an example run `make _shinylive` or the
     tests keep using the old copy.

   - **Click through the site.** `make serve` serves the Python site on port 3000 (the R site:
     `make serve-r`). Locally the pages are `/examples/`, `/editor/`, and `/app/`; the
     `/py/...` and `/r/...` paths exist only on the deployed site. Check a few examples, the
     editor, the shiny version picker, and a shinywidgets example.
   - **Try an export with the external packages,** at least for a minor release: point
     py-shinylive at the local bundle and run `shinylive export` on a Python app with a
     dependency that is not in stock Pyodide (such as shinywidgets), then open it. py-shinylive
     reads `shinylive/pyodide/pyodide-lock.json` to choose which wheels to copy, so a Pyodide or
     lock format change can break exports even when the site works. Clone py-shinylive outside
     this repo, so its tools do not pick up this repo's config, and serve the export on a port
     other than 3000.

8. Push any fixes from step 7 in one push, update the PR body to the final set of changes, and
   mark the PR ready (`gh pr ready`).

**GATE** (merge): wait for CI to pass and for the user's yes.

## Phase 2: Merge, tag, and check GitHub Pages

1. Make sure the PR has no commits beyond the release prep (`gh pr view <N> --json commits`).
2. Squash-merge the PR.
3. **GATE** (tag), then tag the squash commit:
   `git checkout main && git pull && git tag vX.Y.Z && git push origin vX.Y.Z`.
4. Wait for the `main` run of `build.yml` (`deploy-gh-pages`) to finish.
5. Confirm the served bundle is the new one. A cached response would pass every check while
   proving nothing, so add a cache-busting query:

   ```bash
   curl -s "https://posit-dev.github.io/shinylive/py/shinylive/pyodide/pyodide-lock.json?v=$(date +%s)" \
     | python3 -c "import json,sys; p={k.lower():v for k,v in json.load(sys.stdin)['packages'].items()}; print(p['shiny']['version'], p['shinywidgets']['version'])"
   ```

   (`shinylive_lock.json` is a build input and is never published; check `pyodide-lock.json`.)

6. In a fresh private window, click through https://posit-dev.github.io/shinylive/py/examples/
   and https://posit-dev.github.io/shinylive/r/examples/ as in Phase 1 step 7.
7. Tell the user which site is live: GitHub Pages has the new release; shinylive.io still
   has the previous one.

## Phase 3: Deploy shinylive.io

1. **GATE** (deploy): report the GitHub Pages results and ask before touching shinylive.io.
2. `git push origin main:deploy` (the `deploy` branch builds and syncs to S3 and CloudFront).
3. Wait for the `deploy` run of `build.yml`, then repeat the Phase 2 checks on
   `https://shinylive.io/py/...` and `https://shinylive.io/r/...`.

## Phase 4: Publish the GitHub release

1. **GATE** (publish): show the release notes.
2. Create the release from the tag with title `shinylive vX.Y.Z` (the format of every earlier
   release) and the notes from the PR. Mark it latest.
3. Wait for the `release` run of `build.yml`, then confirm the asset uploaded. It is several
   hundred MB and appears a while after the release does:

   ```bash
   gh release view vX.Y.Z --repo posit-dev/shinylive --json assets -q '.assets[] | "\(.name) \(.state)"'
   ```

   It must show `shinylive-X.Y.Z.tar.gz uploaded`. Phase 5 depends on this file.

If the release job fails: fix it, delete the release and the tag, and redo Phases 2–4.

## Phase 5: Point the packages at it (new series only)

Only a release that changes the assets series (a minor release) needs this phase. A patch release
in the current series reaches every user of a package released with that series with no package
change; users of an older release that pins one exact version do not get it.

Open both PRs as soon as Phase 0 settles the version; the edits do not depend on the bundle.
Their CI fails until Phase 4 uploads `shinylive-X.Y.Z.tar.gz`, so re-run it after the upload, and
merge or release them only after that.

- **py-shinylive** (`posit-dev/py-shinylive`): set `SHINYLIVE_ASSETS_VERSION_DEFAULT` to
  `"X.Y.*"` and `SHINYLIVE_ASSETS_VERSION_FALLBACK` to `X.Y.Z` in
  `shinylive/_version/__init__.py`. Update `CHANGELOG.md`, open a release PR, and after the
  gate create a GitHub release titled **`shinylive A.B.C`**. The PyPI publish step runs only
  when the title starts with `shinylive`; a wrong title skips it while the workflow still
  shows success. To recover, delete only the release (keep the tag) and create it again with
  the right title. Then poll PyPI itself, not just the workflow:
  `curl -s https://pypi.org/pypi/shinylive/json | jq -r .info.version`.
- **r-shinylive** (`posit-dev/r-shinylive`): first close any open PR that already bumps the
  assets version
  (`gh pr list --repo posit-dev/r-shinylive --state open --search SHINYLIVE_ASSETS_VERSION`).
  Set the same two values in `R/version.R`, add a `NEWS.md` entry (say whether webR moved,
  since a Python-only change does not affect R apps), and bump `DESCRIPTION` to the next dev
  version only if it is not one already (`.9000`). An `air format` bot may push to the PR,
  which leaves its run waiting for approval with zero jobs, so `gh pr checks` looks empty;
  compare `gh run list --json headSha,status,conclusion` with the PR head, and approve the
  waiting run. Merging does not reach users: R users get it at the next CRAN release. Say so.
- If the release went with a py-shiny release, the `py-shiny-release` skill's later phases
  (the py-shiny docs extras and py-shiny-site's exact `shinylive==` pin) follow from here.

## Phase 6: After main moves past the bundled shiny

When a later PR moves `packages/py-shiny` past this release's shiny (to a dev build of the next
minor), add this release to `python_releases` in `shiny_versions.json`, replacing any older
entry for the same minor, so the site keeps offering it (`pythonPackageVersions.md`, "Adding a
release"). Use the Pyodide and Python versions from this release's lock.

## Clean up

Before marking a phase done, stop the servers it started and check that the port closed:

```bash
lsof -nP -iTCP:3000 -sTCP:LISTEN          # make serve / make serve-r
kill <pid>
curl -s -o /dev/null -m 3 -w "%{http_code}\n" http://localhost:3000/ || echo closed
```

The test suites' static servers stop on their own. Keep a server past its phase only if a later
step needs it, and say so. At the end, check out the branch the user was on.

## Reading CI status

Do not pipe the check list through `head`; the failing check is rarely near the top. Count
states, then list only what did not pass:

```bash
gh pr checks <N> --json state --jq '[.[]|.state]|group_by(.)|map({state:.[0],n:length})'
gh pr checks <N> --json name,state,link \
  --jq '.[]|select(.state!="SUCCESS" and .state!="SKIPPED")|"\(.name) \(.state)\n  \(.link)"'
```

`gh pr checks` reports on the PR's current head. `pr-done` waits for every other check, so it
is the one to watch. `mergeStateStatus: BLOCKED` usually means a review is missing, not that CI
failed; check which before saying so. Before digging into a failure, read the comments on the PR
and on recent release PRs; the diagnosis may already be there.
