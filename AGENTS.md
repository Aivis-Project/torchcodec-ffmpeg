# AGENTS.md

This file tells coding agents, and anyone else who maintains this repository, what torchcodec-ffmpeg must keep and how to update and release it.  
Read it to the end before you merge upstream, change the build or make a release.  
`README.md` is written for the users of the package; keep maintenance procedures here.

## What this repository is

torchcodec-ffmpeg is a wheel on PyPI that bundles FFmpeg 8 and libheif for [TorchCodec](https://github.com/meta-pytorch/torchcodec).  
It is a fork of [pyav-ffmpeg](https://github.com/PyAV-Org/pyav-ffmpeg), whose scripts build FFmpeg and its dependencies.

- `origin`: `Aivis-Project/torchcodec-ffmpeg` (this repository, branch `master`)
- `upstream`: `PyAV-Org/pyav-ffmpeg` (branch `master`)

| Path | Contents | Owner |
|---|---|---|
| `scripts/pkg.py` | Versions, URLs, hashes and configure arguments of the packages | upstream, with marked changes |
| `scripts/build-ffmpeg.py`, `scripts/cibuildpkg.py` | The build | upstream, with marked changes |
| `patches/` | Patches applied to the sources, one file per package | upstream, limited to what FFmpeg 8 needs |
| `scripts/torchcodec_components.py` | What we build differently: skipped packages, filters, libheif, 8-bit x265 | ours |
| `setup.py`, `torchcodec_ffmpeg/`, `tests/` | The wheel, `install()` and the tests | ours |
| `.github/workflows/build-ffmpeg.yml` | Build, test and publish | upstream, with marked changes |

## Policies

### Stay on FFmpeg 8.x

Upstream's `master` moves on to newer FFmpeg major versions. We do not follow it there.  
TorchCodec 0.15 and older load FFmpeg 4 to 8 only, so FFmpeg 8 is the newest version that every supported TorchCodec can load.

- `ffmpeg_package` in `scripts/pkg.py` points to the latest FFmpeg 8.x release. Take new 8.x releases.
- Moving to FFmpeg 9 is the maintainer's decision, not part of an upstream merge.

### Take everything else from upstream

Merge upstream before every release, so that users get its fixes and newer libraries.  
Do not pick only the commits that look useful. If a change must be left out, leave it out in the merge and give the reason in a marked comment.

### Keep the difference from upstream small

- Put our changes in `scripts/torchcodec_components.py` where possible.
- Mark every change inside an upstream file with a `torchcodec-ffmpeg:` comment that says why it differs, and keep the replaced upstream lines commented out next to it. The next merge then shows both sides.
- Do not reformat or refactor upstream files.
- The README of pyav-ffmpeg at the end of `README.md` is kept as upstream has it.

### Use the original project of each library

Each library is built from the source its own project releases.  
Upstream sometimes switches to a fork because it is easier to build. Check for this in every merge: a new `name` or `source_url` in `scripts/pkg.py` deserves a look at who maintains it, why upstream switched, and whether the output and the speed stay the same.  
LAME is the current case: upstream builds the fork bwlame, and we build LAME.

A newer version is not always better for an encoder.  
Before changing the version of an encoder that upstream does not choose for us, encode the same speech and music with both versions, and compare the CPU time and an objective quality metric such as ViSQOL.

### Keep the names and the layout of the libraries

TorchCodec finds the libraries by name (`libavcodec.so.62`), so the wheel is not repaired with `auditwheel`, `delocate` or `delvewheel`.  
Native code is also built against the wheel (`get_include_dir()`, `get_library_dir()`, `get_pkgconfig_dir()`). Do not remove headers or encoders that it can use.

## Merging upstream

Merge with `git merge`, which keeps upstream's commits and authors.  
Do not rebase onto upstream, squash its commits or copy its changes by hand.

1. Start from a clean `master` and see what is new. Read every commit, not only the subjects.

   ```bash
   git fetch --no-tags upstream
   git log --reverse --stat HEAD..upstream/master
   ```

   `--no-tags` avoids adding more of upstream's tags to the ones this repository already has.  
   Upstream may also maintain a branch for FFmpeg 8 (such as `upstream/release/8.1`). Read it as a reference for patches that FFmpeg 8 needs, but merge `upstream/master`.

2. Merge, and let Git write the commit message.

   ```bash
   git merge --no-edit upstream/master
   ```

3. Resolve conflicts by what each file is for.

   | Conflict | Resolution |
   |---|---|
   | `ffmpeg_package` in `scripts/pkg.py` | Keep FFmpeg 8.x, and update the commented-out upstream lines |
   | Other packages in `scripts/pkg.py` | Take upstream's version, unless our lines are marked |
   | `patches/ffmpeg.patch` | Take the hunks that also apply to FFmpeg 8, and leave out those for code that only FFmpeg 9 has |
   | `.github/workflows/build-ffmpeg.yml` | Take upstream's changes to the build steps, and keep our matrix, tests and publishing |
   | The pyav-ffmpeg part of `README.md` | Take upstream's |

   Finish with `git commit --no-edit`. Put changes that go beyond resolving conflicts in separate commits after the merge.

4. Check what Git cannot see:

   - Every patch applies to the source we build. `patch` must not skip a file:

     ```bash
     dir=$(mktemp -d) && tar xf source/ffmpeg-8.*.tar.xz -C "$dir" --strip-components=1
     patch -d "$dir" -p1 --dry-run < patches/ffmpeg.patch
     ```

   - Configure options that upstream added exist in FFmpeg 8 (`./configure --help`).
   - A new package is either reachable from TorchCodec or listed in `SKIPPED_PACKAGES`.
   - `scripts/torchcodec_components.py` overrides methods of upstream's `Builder`. If upstream changed them, update the overrides.
   - A newer version of FFmpeg 8.x or of TorchCodec is available. Update `ffmpeg_package`, or the test matrix in the workflow and the compatibility table in `README.md`.

## Building and testing locally

Building needs Docker on Linux and takes 10 to 20 minutes.  
Download the sources first, because the container copies the repository, including `source/`:

```bash
uv run --no-project --python 3.14 python scripts/grab.py
CIBW_ARCHS=x86_64 CIBW_BUILD="cp313-manylinux_x86_64" \
  CIBW_BEFORE_BUILD="python scripts/build-ffmpeg.py /tmp/vendor" \
  CIBW_REPAIR_WHEEL_COMMAND="" \
  uvx cibuildwheel --platform linux --output-dir dist
```

Then test the wheel:

```bash
uv venv .venv-test
uv pip install --python .venv-test torch torchcodec pytest pkgconf dist/torchcodec_ffmpeg-*.whl
uv run --no-project --python .venv-test pytest -v
```

macOS and Windows are built only in CI. A change to `scripts/` or `patches/` is not verified until CI passes on every platform.  
On macOS, `CFLAGS` is set for every package, and some configure scripts then drop their own optimization flags. Check the compiler flags in the CI log when you add or replace a library.

A test must fail only when the wheel is broken for its users. Fix the build or the wheel, not the test.

## Releasing

### Versions

The version is the version of the bundled FFmpeg.

| Release | `version` in `pyproject.toml` | Tag | On PyPI |
|---|---|---|---|
| A new FFmpeg version | `8.1.4` | `v8.1.4` | `8.1.4` |
| Anything else (another library, a patch, packaging) | `8.1.4-post1` | `v8.1.4-post1` | `8.1.4.post1` |

A tag is `v` followed by `version` as written in `pyproject.toml`. The tags are lightweight.  
Write `-postN` in `pyproject.toml` and in the tag, not `.postN`. PyPI normalizes it by itself.  
Tags without `v`, such as `8.1.3-1` and `9.1-2`, are upstream's. They mark the FFmpeg builds that PyAV downloads, not our releases, and do not start a release here.  
A version on PyPI cannot be replaced. If a release is broken, yank it and release the next `-postN`.

### Steps

Releasing publishes to PyPI, so do it only when the maintainer has asked for it.

1. Merge upstream as described above, and commit the other changes.
2. Set `version` in `pyproject.toml`, and run `uv lock`.
3. Update `README.md` where users are affected: the compatibility table, "What is included" and "Relation to pyav-ffmpeg".
4. Run `uv run task typecheck`, then build and test the Linux wheel locally.
5. Push `master`, and wait until every job of the `build-ffmpeg` workflow passes. The wheels go to TestPyPI.

   ```bash
   git push origin master
   ```

   A push that changes only Markdown files does not start the workflow. Start it with `gh workflow run build-ffmpeg.yml`.

6. Tag the commit that passed, and push that tag by name. Never use `git push --tags`: a local clone may hold upstream's tags.

   ```bash
   git tag v8.1.4-post1
   git push origin v8.1.4-post1
   ```

7. The tag starts the same workflow, which builds and tests again, publishes the wheels to PyPI, and then publishes a GitHub release with generated notes. Do not create the release by hand.
8. Check the result: PyPI lists a wheel for Linux x86_64, Linux aarch64, macOS arm64 and Windows x86_64, `uv pip install torchcodec-ffmpeg==<version>` works in a new environment, and the GitHub release is marked as the latest.

If a job fails after the tag was pushed but before anything reached PyPI, rerun it if the failure is temporary.  
Otherwise ask the maintainer before deleting or moving the tag.

Publishing uses the repository secrets `PYPI_API_TOKEN` and `TEST_PYPI_API_TOKEN`.

## Commits

Write commit messages and comments in English.  
The subject is a short imperative sentence without a prefix or a final period, as in `Use FFmpeg 8.1.4`.  
Add a body only for reasons that the diff does not show.
