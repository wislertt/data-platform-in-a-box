# Retro fixes

- 1: `CONTRIBUTING.md` says the long run's schedule turns off after 60 days without activity. Held: `gh workflow list --all` shows `long-run` active, or it was turned back on from that sentence.
- 2: `DAY_LIMIT_SECONDS` is 420. Held: no `long-run` run since failed on a day's time limit.
- 3: seven ADRs say what is built. Held: no debrief or retro check finds one of them behind the code.
- 4: `CONTRIBUTING.md` names the e2e tests, the acceptance tests and the long run. Held: no Navigation line about finding them.
- 5: the P0 seeds 12, 15 and 18 say `v0.0.1` is on `main`. Held: no debrief finds a seed that says `main` is empty.
- 6: `--out` refuses a folder. Held: no traceback from a folder given as `--out`.
- 7: `docs/reference/architecture.md` says why the site overrides `css-select` and `css-what`. Held: the overrides are still there, or were dropped because `svgo` asks for `css-select` 7.
