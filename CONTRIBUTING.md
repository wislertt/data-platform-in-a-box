<!-- managed by bakefile; run `bake mc view <path>` to see what you may edit -->

# Contributing

## Read first

- Read `CODING_STANDARDS.md` before writing code or reviewing a diff.
- Read `docs/agents/steering.md` before editing a Steering file or reviewing a diff to one.
- Read `docs/agents/pstack/comment-sicko.md` and `docs/agents/pstack/unslop.md` before reviewing a diff.
- Read `GLOSSARY-MAP.md` and the glossaries it lists before naming something new.
- Read `docs/adr/` before changing a decision already made.

## Setup and checks

- Install [mise](https://mise.jdx.dev/installing-mise.html), then the `bake` CLI: `mise trust` and `mise install` when the repo's mise config lists bakefile, else `mise use -g uv 'pipx:bakefile[extras=locked]'`. The alternative is `uv tool install "bakefile[locked]"`. [Set up a fresh clone](https://bakefile.wisl.dev/getting-started/installation#set-up-a-fresh-clone) has the details.
- Set up the repo: `bake setup-dev`, which needs only mise. `-s` also updates the machine's own packages (macOS only for now), and `-f` runs only the project steps, once the tools are installed.
- Quick automated checks (before you commit): `bake lint`.
- Automated checks (before you open a pull request): `bake test`. Leave `bake lint --all-tiers` to the pull request's CI. Run it locally only to reproduce a CI failure or when CI does not run it.
- Update tools and dependencies: `bake update`.
- Every other command: `bake --help`.

## Workflow

- Releases are cut from the `main` branch.
- CI runs these checks on a pull request: `test`, `lint`, `foreach-lint`, `foreach-test`, `e2e`.
- CI gives each pull request a version with zerv.
- On a pull request from a fork, CI skips the generated jobs that deploy or write, such as `tag-pre-release`. A skipped job there is not a failure.
- A push to `main` runs CD: semantic-release cuts the next `vX.Y.Z` tag and a GitHub release when one is due.

## Tickets

Work is tracked as markdown files under `.tracker/`, committed to git. Read `docs/agents/issue-tracker.md` before reading or writing a spec or ticket.

## More to read

- `README.md`: what the platform is.
- `docs/reference/architecture.md`: how the platform is built, and which phase or PR builds each part.
- `docs/adr/`: the decisions that are hard to reverse, with their reasons.
- `GLOSSARY.md`: the domain terms.
- `AGENTS.md` › Rules: the repo's rules, including the leaf tests to run before a pull request.
- `tests/e2e/`: the e2e tests, which `bake test` skips. With Docker running, run them with `uv run pytest tests/e2e`. `test_chain.py` runs `bake e2e` for two logical dates in a Compose project of its own; the other files cover stage `2-batch`, Airflow, `bake measure`, `bake handoff` and `bake state`.
- `tests/acceptance/`: the acceptance tests, which `bake test` skips too. With Docker running, run one file at a time: `uv run pytest tests/acceptance/<file>`. CI runs them inside its `e2e` check.
- `tests/acceptance/long/`: the long run, for CI only. The workflow `long-run` runs it weekly for 10 days, and by hand for up to 30. GitHub turns its schedule off after 60 days with no repository activity; `gh workflow enable long-run.yml` turns it back on.
