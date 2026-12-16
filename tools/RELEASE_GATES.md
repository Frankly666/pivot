# Maintainer: gates for a stable Pivot Web release

The original GitHub repository is the only distribution origin. Users follow the
README's **single AI installation flow**. It retrieves the stable release itself;
this file is not a new installation option. No one should manually fetch a tarball
or accept a public key supplied alongside an untrusted feed.

1. **Read-only build/review.** From the exact approved protected `release/…` commit,
   record commit/tree, toolchain and dependency hashes. Build twice using the
   original lock plus reviewed supplements. Use the [unsigned
   preparation](UNSIGNED_RELEASE.md) tool and independently acceptance-test its
   artifact. This work has no production keys or GitHub write scopes. Review actual
   distribution rights and the production foundation, not a fixture and not merely
   the presence of a license file. Validate a clean deployment and explicitly
   report any not-yet-proven update cases. Use `--release-metadata` for an
   explicitly proposed first release. Two valid signatures on the default
   review-only notes and compatibility placeholder are still insufficient.
2. **Independent authority.** A trusted maintainer provisions separately the
   runtime foundation and pinned production release verification key. The app
   receives only that public key and the trusted foundation only by an independent
   delivery path. The pinned review key is distinct from the release signing key
   and is only used on the maintainer preflight side. Signing and review keys are
   held by separate authorities, never provided to build/test jobs, committed,
   posted to chat, or read by this program. A review identifies the exact release
   source ref and content, and is a separate decision from the signature securing
   the update feed. Without both trusted authorities, stop.
3. **Offline preflight.** After the authorized signer fills the four draft fields
   and signs the exact feed, the independent authorized reviewer binds that feed
   to the exact draft, build and assessment. Verify it with the command below.
   It performs no network requests, signing, remote checks, installation, tags
   or publishing. Results say only `offline_checks_passed`; two temporary test
   keys do not qualify for a live release. This preflight authorizes no
   successor release. If a stable channel already exists, it stops even with
   both signatures; a real update must bind the trusted prior artifacts and
   its same-URL acceptance without reusing this first-install decision.
4. **Separate protected publish (not implemented by this command).** Confirm the
   original repository, exact protected source ref/commit (including tag
   resolution), unchanged approved prior channel head, enabled immutable
   releases and matching approved authority via trusted live reads. With narrowly
   scoped publishing permission, create a draft release, attach reviewed assets
   and verify their exact SHA/length, then publish. Re-fetch the exact immutable
   release and independently verify the live download. Only then advance
   `release-channel:stable/feed.json` by compare-and-swap on its approved previous
   head. For genesis, atomically require that the ref does not yet exist. If the
   head, protection, provenance or asset has changed, stop. Never force-push over
   an unexpected channel change or republish/reuse a version. Normal consumers
   still use the original download/verification flow. There is no public release
   until those actions and checks really succeed.

## Offline inputs

Three disjoint private directories hold the separately provisioned trust, the
unsigned candidate, and signed review files. `--checkout` refers to a verified
local clone with the approved Git object already present; the tool does not fetch
or trust the working copy. Files are owner-only, regular and not symlinks.

- Trust JSON: `v=1`, `kind="pivot-stable-maintainer-trust-v1"`, `repository`,
  integer `repository_id`, protected source `source_ref` under
  `refs/heads/release/`, `foundation_sha256`, and independently provisioned
  `release_public_key_hex` and `review_public_key_hex` (raw Ed25519). Set `prior`
  to `null` only for independently verified first publication at sequence 1;
  otherwise record the verified `channel_head`, `version`, `sequence` and
  `build_id`. Do not provision trust from the candidate, its URL or a supplied
  wrong-channel sample.
- Candidate: original `manifest.UNSIGNED.json`, `evidence.json` and the exact
  named archive created by the reviewed preparation step.
- Signed review: actual `feed.json`, independently reviewed
  `acceptance-record.json` and detached `approval.json` plus the raw 64-byte
  `approval.sig`. Use canonical ASCII JSON (sorted keys, compact separators)
  for JSON files. The independent signature covers literal bytes
  `Pivot public stable approval v1` followed by one NUL byte and the exact
  canonical approval JSON. Its required fields are `v`,
  `decision="approved-for-public-stable"`, `repository`, `repository_id`,
  `source_ref`, `source_commit`, `source_tree`, `expected_channel_head`,
  and SHA-256 fields `acceptance_sha256`, `draft_sha256`, `evidence_sha256`
  and `feed_sha256`. The recorded assessment covers provenance, distribution
  rights, independent verification and known limitations. Its integrity is
  checked here, not the truth of its assertions. The acceptance record is a
  canonical object with `v: 1`, `kind: "pivot-first-stable-acceptance-v1"`,
  `assessment_sha256` referencing the independent assessment, and `checks`
  mapping `rights` to `approved` and `rebuild`, `foundation` and
  `initial_install` to `verified`. Use failed/blocked results to withhold
  approval, not to substitute an empty verification record. The verifier
  checks the signed record itself, not the full assessment referenced within it.

```bash
python -I -B -c 'import runpy,sys; sys.path.insert(0, sys.argv.pop(1)); runpy.run_module("tools.check_release_approval", run_name="__main__")' \
  "$TRUSTED_CHECKOUT" --checkout "$PUBLIC_GIT_CHECKOUT" --trust "$PRIVATE_TRUST_FILE" \
  --candidate "$UNSIGNED_CANDIDATE" --signed "$SIGNED_REVIEW"
```

If later automated, use the same repository and protected refs, a read-only
builder and a distinct restricted publishing job. GitHub's environment/review
controls can enforce separation without a separate distribution service. Deny
self-review, never give long-lived write access to a build runner, and do not
run untrusted build code in a job with access to the signing authority. This
document does not change repository settings or create/dispatch a workflow.
Tests use only throwaway in-memory keys and fixtures:
`python -B -m unittest discover -s tests -p test_check_release_approval.py`.
