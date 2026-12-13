# Security exceptions

The dependency scan (`.github/workflows/security.yml`) blocks on any high or critical advisory.
An advisory is excepted only when no compatible fix exists, and each exception names the exact
advisory IDs, the reason, an owner, a review date and the condition for removing it. The scan
fails on its own once a review date passes, so an exception cannot outlive its review.

## Active exceptions

### tar 7 advisories fixed only in tar 8

| | |
| --- | --- |
| Advisories | 21 GitHub advisories against `tar`, listed in `pnpm-workspace.yaml` under `auditConfig.ignoreGhsas` |
| Accepted on | 2026-12-13 |
| Owner | Manuel |
| Review by | 2027-03-15 (the dependency scan fails after this date until the exception is renewed or removed) |
| Exit condition | `@angular/cli`'s `pacote` accepts tar 8. Then remove the IDs and raise the `tar` override to `^8` |

Why it is accepted:

- `tar` reaches the repo only through Angular CLI tooling: `pacote` (used by `ng add` and
  `ng update`) and `node-gyp`. It is a development dependency and never ships in the app;
  `pnpm audit --prod --audit-level high` reports no known vulnerabilities.
- Every one of these advisories is fixed only in tar 8. Overriding tar to 8 breaks pacote's
  extraction (`this.dest.on is not a function`), and even the latest pacote (22.x) still requires
  tar 7, so there is no compatible fix.
- `tar` unpacks only packages a developer fetches from the npm registry, which pnpm checks against
  the lockfile's integrity hashes. CI installs with `--frozen-lockfile`.
- The override in `pnpm-workspace.yaml` keeps tar on the newest 7.x (`^7.5.24`), which carries the
  one fix available in that line.

At review: check `pnpm view pacote dependencies.tar` and the latest `@angular/cli` 21.x and 22.x.
If pacote accepts tar 8, remove the exception. If not, re-check exposure and set a new review date.

## Watch list (no exception needed)

### meteorjson in place of orjson

orjson has unfixed advisories (PYSEC-2026-4403, -4405 and -4406, disclosed 2026-12-10). The
LangChain packages this repo uses now depend on `meteorjson`, Trail of Bits' patched fork, so
orjson is no longer installed. Trail of Bits supports the fork until **2027-05-31**. Before then,
move to whatever LangChain adopts next, or to a fixed orjson release if one ships.
