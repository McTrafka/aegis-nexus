# Branch protection for `main`

## Current state

The repository is private on the GitHub Free plan. Branch protection and repository rulesets are not available on that plan (`GET /branches/main/protection` and `GET /rulesets` return HTTP 403 "Upgrade to GitHub Pro or make this repository public"). `main` is therefore **not technically protected**; the rules in `AGENTS.md` are enforced by process only.

## Compensating control (active now)

CI job `Governance · main via merged PR` runs on every push to `main` and fails when:

- the push was a force-push;
- the new head commit is not associated with a pull request merged into `main`.

It detects violations after the fact; it cannot block them.

## Ruleset to apply (after upgrading to GitHub Pro/Team)

`.github/rulesets/main-protection.json` enforces:

- pull request before merge (0 required approvals: single maintainer; raise to 1 when a second reviewer exists);
- all CI jobs green on the latest commit (`Backend · pytest`, `Frontend · test + build`, `Frontend · Playwright smoke`, `Docker · build images`, `Security · secret scan`), branch up to date;
- no force-push (`non_fast_forward`) and no deletion of `main`;
- no bypass actors, including administrators.

Import: *Settings → Rules → Rulesets → New ruleset → Import a ruleset*, or

```sh
gh api -X POST repos/McTrafka/aegis-nexus/rulesets --input .github/rulesets/main-protection.json
```

Do not make the repository public to obtain protection: it contains infrastructure models and release tooling.
