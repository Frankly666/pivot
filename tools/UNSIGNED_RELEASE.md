# Maintainer: prepare unsigned Web review inputs

This offline command compares two separately built copies of the **same** public Pivot
Web source, adds server sources from Git and writes a local review draft. It is not an
install method, GitHub Actions workflow, stable feed, signing approval, or Release.
Do not expose the output to users or serve it from the stable channel.

1. Verify the intended commit and full tree SHA against the original public GitHub
   repository. Materialize the necessary Git objects first. Check out that exact
   revision in two clean build directories. Use the locked Node/npm toolchain and
   reviewed npm tarball digests, including any digest missing from the tracked
   lockfile. The public lockfile requires `npm ci --legacy-peer-deps --ignore-scripts`
   followed by `npm run build --ignore-scripts`. Do not use earlier output, a
   fixture, different build flags, unreviewed dependency rewrites or an unlocked peer
   dependency. Record the npm/Node versions, original lock hash and output hashes.
2. Review attribution separately. In a private directory provide only
   `Multica/LICENSE`, `Multica/NOTICE`, `npm-licenses.txt` and `scope.txt`, with
   exact upstream revisions and any unresolved rights stated. Including license
   texts does not establish permission to distribute a changed interface. The
   application HTML and visible interface are not changed.
3. Prepare a canonical UTF-8 (ASCII-escaped, sorted keys, no extra whitespace)
   foundation candidate containing `v: 1`, `target: "linux-amd64-cp312"`, `files`
   mapping tracked trusted foundation paths to SHA-256, `wheels` mapping reviewed
   local public wheel file names to SHA-256, and `requirements_sha256` for the
   fully hashed dependency-closure file. The tool checks the listed source files
   against the Git objects. It does not provision a runtime or certify wheel bytes.

```bash
python -I -B -c 'import runpy,sys; sys.path.insert(0, sys.argv.pop(1)); runpy.run_module("tools.prepare_unsigned_release", run_name="__main__")' \
  "$TRUSTED_CHECKOUT" --checkout "$PUBLIC_GIT_CHECKOUT" --commit "$FULL_COMMIT" --tree "$FULL_TREE" \
  --dist "$FIRST_BUILD" --rebuilt "$SECOND_BUILD" --notices "$REVIEWED_NOTICES" \
  --basis "$FOUNDATION_CANDIDATE" --output "$PRIVATE_OUTPUT_PARENT/unsigned-review"
```

Use an existing trusted public Git repository checkout. Use owner-only build, basis,
notice and output roots, including the Vite `assets/` and `notices/Multica/`
subdirectories (build under `umask 077`). Output is a new private
directory containing `<sha256>.tar`, `manifest.UNSIGNED.json` and `evidence.json`.
The archive has deterministic regular USTAR entries, six server Python source
packages, the compared Web build, reviewed notice text, and the three metadata
sidecars. It excludes Worker, migrations, plugins, prompts, user data and runtime
configuration; the OS/DB/Python/Magpie environment is not bundled. It records the
real same-origin module entry and preload/style files. The unchanged HTML also
uses Google Fonts. Comparing files and checking static references does not prove
which tool created the input, review all script behavior, or test a live update.

For an explicitly proposed first release (not an upgrade), pass
`--release-metadata "$REVIEWED_METADATA"` pointing to canonical private JSON with
exactly `v: 1`, `scope: "initial-install-only"`, `title` and `summary`. The title
(up to 160 characters) and summary (up to 2048) must be printable and nonempty.
The signed compatibility declaration will remain initial-install-only and block
upgrades. The proposed `reviewed` marker in the metadata alone is not authority
to publish; the [separate offline approval checks](RELEASE_GATES.md) still require
independent approval. Without this input the default notes and compatibility
are review-only placeholders that cannot pass that check.

Version, sequence and validity dates deliberately remain `null`. The ordinary
staging reader must reject this as formal metadata. Schema and Worker/updater wire
versions refer only to the current published source contract, not an attestation
of compatibility. A later release stage must independently establish provenance,
redistribution/branding rights, the deployed foundation and compatibility, choose
a version and dates, approve/sign with the established release authority, and use
the original repository's immutable Release, then advance its protected stable
feed. This command has no network client, secrets input, or publishing step.

Tests: `python -B -m unittest discover -s tests -p test_prepare_unsigned_release.py`.
