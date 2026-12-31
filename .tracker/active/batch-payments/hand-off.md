# Hand-off: batch payments

The batch payments milestone is built. This page lists every step that only you, the owner, can take from here. Take them in order. Written on 2026-12-31. The plan behind it is the [spec](spec.md).

Nothing here has been done for you. The commands were checked with `--help`, a dry run or by reading the code. Where something could not be checked, the page says "not verified".

Run every command from the root of your clone, after this once in each new terminal:

```sh
cd ~/vault/repos/wislertt/data-platform-in-a-box
git fetch origin
R=wislertt/data-platform-in-a-box
```

## Your choices at a glance

| Choice                                                         | Recommendation                                        | Step                                       |
| -------------------------------------------------------------- | ----------------------------------------------------- | ------------------------------------------ |
| Change the ADRs and `CONTRIBUTING.md` as written here?         | yes                                                   | [2](#2-change-the-adrs-and-contributingmd) |
| Release `v0.1.0` now, though the P0 plan says no milestone yet | yes                                                   | [4](#4-merge-to-main-and-release-v010)     |
| Let the Settings app change the repo's settings?               | yes, after you know if it is installed                | [4](#4-merge-to-main-and-release-v010)     |
| Keep `p`'s data on a public release?                           | yes, it is generated data; look at one snapshot first | [5](#5-start-the-daily-schedule-for-p)     |
| Which leftover work comes next?                                | the daily schedule                                    | [6](#6-pick-the-leftover-work)             |
| Copy the Docker images to GHCR?                                | only when Docker Hub limits or outages hurt           | [7](#7-public-images-on-ghcr)              |
| Parked questions                                               | one line each                                         | [8](#8-answer-the-parked-questions)        |

## 1. Read the result

**What it does:** shows you the payments page, once from CI and once from this computer.

**Why it waits:** only you can say that the result is what you wanted.

### On this computer

**Needs first:** Docker running, and the checkout of the milestone. Until step 3 is done that is the branch `autopilot`: `git switch autopilot`. After it, `git switch develop`, then `git pull`.

```sh
mkdir -p .scratch
export COMPOSE_PROJECT_NAME=dpbox-read
bake setup-dev -f
bake up
bake e2e --logical-date 2026-01-01
bake e2e --logical-date 2026-01-02
bake query trino --sql "select * from pay.mart.payment_daily" --out .scratch/daily.json
bake query postgres --sql "select count(*) from payment" --out .scratch/source.json
open data-platform/consumer/site/build/dpbox-read/index.html
```

It reads the exchange rates from the ECB's website.

**Check:** the page says "Last logical date: 2026-01-02" and "Payments: 2000". The count in `.scratch/source.json` is also 2000.

**Undo:** this deletes the data of this run only, since it has a project name of its own.

```sh
bake down --volumes
unset COMPOSE_PROJECT_NAME
```

### The page of `d`

The [page of `d`](https://wislertt.github.io/data-platform-in-a-box/d/) still showed the old Hello page on 2026-12-31. A pull request with the label `deploy-d` replaces it. Step 3 opens that pull request, so read the page there.

## 2. Change the ADRs and `CONTRIBUTING.md`

**What it does:** makes the decisions say what is built today.

**Why it waits:** only you change an ADR or `CONTRIBUTING.md`.

**Needs first:** nothing. Do it before step 3, so the new text goes along.

**Do:** tell the agent "apply step 2 of the hand-off as written", or name the parts you want. The agent is a new Claude Code chat opened in this repo; point it at this page. By hand: run `git switch autopilot` and `git pull`, replace each "Now" text with its "New" text, then:

```sh
bake lint
git add docs/adr CONTRIBUTING.md bake.lock
git commit -m "docs: bring the ADRs and CONTRIBUTING.md up to batch payments"
git push origin autopilot
```

**Check:** `bake lint` passes. It also rewrites the hash of `CONTRIBUTING.md` in `bake.lock`, so commit both. If `bake lint` changes a file, run it again.

**Undo:** `git revert <commit>`, then push.

Recommendation for every part: yes.

### ADR 0001

In [ADR 0001](../../../docs/adr/0001-iceberg-polaris-trino-warehouse.md).

Now:

> Not built yet: P0 PR 05 brings up Polaris and its setup step, PR 06 credential vending, PRs 07 and 08 the first Spark write and Trino read. DuckDB arrives with the site in PR 09.

New:

```md
Not built yet: Flink, Feast and in-browser SQL. DuckDB reads the site's export at build time and runs the dbt project's fast tests.
```

### ADR 0002

In [ADR 0002](../../../docs/adr/0002-airflow-for-platform-flyte-for-ml.md). Airflow was not dropped.

Now, in "Decision":

> Airflow 3 orchestrates the platform from `data-platform/undercurrents/orchestration/`, starting in P1; P0 has no orchestrator and `bake` runs the stub jobs.

New:

```md
Airflow 3 orchestrates the platform from `data-platform/undercurrents/orchestration/`. Today it can run the steps of stage `2-batch`, with `bake e2e 2-batch --orchestrator airflow`. The default is still `bake`.
```

Now:

> Not built yet: Airflow arrives in P1, Flyte in P4.

New:

```md
Not built yet: a scheduler for Airflow, and Flyte, which arrives in P4.
```

Keep the sentence after it, about whether Flyte stays.

### ADR 0003

In [ADR 0003](../../../docs/adr/0003-ephemeral-ci-platform-with-p-only-state.md).

Now:

> P0 PR 10 deploys `d`, `n` and `p` from CI, each keeping its final state as a 7-day Actions artifact. Not built yet: PR 11 adds the state store and `p`'s `state` release; until then every deploy starts from the seed, and `d` and `n` do until stage 0 arrives in P1.

New:

```md
CI deploys `d`, `n` and `p`, each keeping its final state as a 7-day Actions artifact. The state store and both backends are built; the `github-release` one has run only against a stand-in for `gh`. Not built yet: a workflow that pulls and pushes `p`'s state. Until then every deploy starts from the seed, and `d` and `n` do until stage 0 arrives in P1.
```

One more sentence there is no longer true, though the spec does not list it. State holds the whole Postgres volume, not a dump.

Now:

> State is the set of volumes a run leaves behind: the object store, Polaris's Postgres, a dump of the OLTP Postgres and the simulator's position.

New:

```md
State is the set of volumes a run leaves behind: the object store, and one Postgres that holds Polaris's catalog, the source database the dates the simulator has done, and whether each of those days is finished.
```

### ADR 0004

In [ADR 0004](../../../docs/adr/0004-staged-runs-with-independent-deterministic-stages.md). The 8 GB budget stays. The 7 GB limit is this milestone's own.

Now:

> Each stage is one Compose profile, one `bake e2e` entry point and one CI job, and peaks at 8 GB or less; a stage over the budget splits.

New:

```md
Each stage is one list of leaf commands, one `bake e2e` entry point and one CI job, and peaks at 8 GB or less; a stage over the budget splits.
```

Now:

> Not built yet: P0 PR 07 adds the first stage entry point and PR 14 measures each stage P0 runs against the budget. Fixtures arrive in P1 and the determinism test in P3.

New:

```md
Built: the entry points of `2-batch` and `5-site`, and `bake measure`, which CI runs on both with a limit of 7 GB. The first determinism test runs since batch payments: `2-batch` twice from the same seed, on two empty platforms, gives the same tables. Not built yet: fixtures, which arrive in P1, and the test that reruns each stage alone on its saved input, which arrives in P3.
```

This differs from the spec's short text, "the determinism test runs since batch payments". The test this ADR describes, each stage alone on its saved input, does not exist yet, and the [roadmap](../../../docs/reference/roadmap.md) keeps it in P3.

### ADR 0006

In [ADR 0006](../../../docs/adr/0006-data-prefixes-on-every-surface.md).

Now:

> Not built yet: P0 PR 04 creates the buckets and PR 05 the six namespaces and their grants. The first table, `raw.hello`, arrives in PR 07; dbt and its contracts in P1.

New:

```md
`bake up` creates the buckets, the six namespaces and their grants. The first table is `raw.oltp_payments`. Every table dbt builds has a contract, except the snapshots `dim.card_history` and `dim.merchant_history`, since dbt gives snapshots no contract.
```

### ADR 0008

In [ADR 0008](../../../docs/adr/0008-astro-duckdb-wasm-observable-plot-site.md).

Now:

> Not built yet: P0 PR 09 builds the stub site.

New:

```md
Built: a static Astro page with the payments table. It reads the export at build time with DuckDB's Node package. Still to come: DuckDB-WASM, in-browser SQL and the charts in Observable Plot.
```

### `CONTRIBUTING.md`

In [`CONTRIBUTING.md`](../../../CONTRIBUTING.md), under "More to read". Bake refuses a change to the line that lists the CI checks, so `long-run` goes here too.

Now:

> - `tests/e2e/`: the e2e test, which `bake test` skips. With Docker running, run it with `uv run pytest tests/e2e`. It runs `bake e2e` for two logical dates and a rerun in a Compose project of its own, and leaves the built page in `data-platform/consumer/site/build/<compose project>/`.

New, in its place:

```md
- `tests/e2e/`: the e2e tests, which `bake test` skips. With Docker running, run them with `uv run pytest tests/e2e`. `test_chain.py` runs `bake e2e` for two logical dates in a Compose project of its own; the other files cover stage `2-batch`, Airflow, `bake measure`, `bake handoff` and `bake state`.
- `tests/acceptance/`: the acceptance tests, which `bake test` skips too. With Docker running, run one file at a time: `uv run pytest tests/acceptance/<file>`. CI runs them inside its `e2e` check.
- `tests/acceptance/long/`: the 30-day test, for CI only. The check `long-run` runs it on a pull request that changes this folder or `.github/workflows/long-run.yml`.
```

The `tests/e2e/` wording is ticket 20's, plus Airflow and `bake measure`, which came after it.

## 3. Merge `autopilot` to `develop`

**What it does:** puts the whole milestone on `develop` as one commit.

**Why it waits:** merging this much is your call. It publishes no release. The label `deploy-d` changes the public page of `d`.

**Needs first:**

- Step 2, or your choice to skip it.
- Every check on the pull request green. That is the last open box of ticket [21](issues/21-acceptance-in-ci.md), the only ticket still open.

**Do:** see if the pull request is there. The agent may have opened it to get its CI run.

```sh
gh pr list --repo "$R" --head autopilot --base develop
```

If the list is empty, open it as a draft:

```sh
gh pr create --draft --repo "$R" --base develop --head autopilot --label deploy-d \
  --title "feat: batch payments from Postgres to the site" \
  --body "Runs the payments chain for one logical date: simulator, Spark, dbt on Trino, and the page."
```

If it is there without the label, add the label. It counts from the next push or the next run of CI. GitHub reruns only a finished run, so the third command waits for it:

```sh
gh pr edit autopilot --repo "$R" --add-label deploy-d
gh run list --repo "$R" --branch autopilot --workflow ci --event pull_request --limit 1
gh run watch <run id> --repo "$R"
gh run rerun <run id> --repo "$R"
```

Wait for CI. The 30-day check `long-run` can take up to 4 hours. This command gives up after 3, so run it again if it exits 4:

```sh
PR=$(gh pr view autopilot --repo "$R" --json url --jq .url)
pr-ci-ready "$PR"
```

Read the page of `d` (step 1). Then merge:

```sh
gh pr ready "$PR"
gh pr merge "$PR" --squash \
  --subject "feat: batch payments from Postgres to the site" \
  --body "$(git log origin/develop..origin/autopilot --format=%b | grep -i '^co-authored-by' | sort -fu)"
```

**Check:**

- The [page of `d`](https://wislertt.github.io/data-platform-in-a-box/d/) has the title "Payments", 1000 payments and yesterday's date in UTC. A deploy starts from empty data, so it shows one day.
- `gh pr view "$PR" --json state --jq .state` prints `MERGED`.
- GitHub deletes `autopilot` after the merge. That is expected.

**Undo:** In a new terminal, first find the pull request again:

```sh
R=wislertt/data-platform-in-a-box
PR=$(gh pr list --repo "$R" --state merged --head autopilot --base develop --limit 1 --json url --jq '.[0].url')
```

Then this opens a pull request that takes it all out again. The title is needed, since CI refuses GitHub's own:

```sh
gh pr revert "$PR" --draft --title "revert: batch payments from Postgres to the site"
```

It does not bring back the old page of `d`; the next deploy replaces it.

The final pull request is [15](https://github.com/wislertt/data-platform-in-a-box/pull/15), and [its checks](https://github.com/wislertt/data-platform-in-a-box/pull/15/checks) are the [done check](spec.md#done-checks) D9: merge only when all of them are green, `long-run` included.

## 4. Merge to `main` and release `v0.1.0`

**What it does:** puts `develop` on `main` as one commit. That push starts [`cd.yml`](../../../.github/workflows/cd.yml), which does all of this without asking you again:

- It cuts the release and its version tags.
- It deploys `d`, `n` and `p`. The [public page](https://wislertt.github.io/data-platform-in-a-box/) changes. The approval that a pull request needs for `p` does not apply here.
- If the GitHub Settings app is installed, the app applies [`.github/settings.yml`](../../../.github/settings.yml).

**Why it waits:** it is public, and a release is hard to take back.

**Needs first:** step 3, and the two decisions below.

### Decide: a release now, or later

The P0 plan says that no `v0.1.0` comes before the P0 milestone is complete ([seed 17](../../backlog/platform-plan/p0/prs/17-p0-milestone.md); a seed is a short plan file for work not started). It waits for seeds 12, 13 and 15. This page's ticket asks for the release now. The two disagree, so you decide.

Recommendation: release now, and tell the agent to correct seed 17. The daily schedule, Renovate and the settings file all work only from `main`, so waiting blocks them.

### Decide: the Settings app

`.github/settings.yml` takes effect only from `main`, and only if the app is installed. Whether it is installed was not verified: it needs your login.

1. Open the repo on GitHub, then Settings, then "GitHub Apps" under "Integrations".
2. Look for an app named "Settings".

If it is there, the merge changes these settings, by the [app's code](https://github.com/repository-settings/app):

- Only squash merges stay. Merge commits and rebase merges are allowed today, and would be turned off.
- The title and message of a squash come from the pull request's title and the commit messages.
- The labels `pre-release`, `released` and `semantic-release` are added. The three `deploy-` labels stay.
- Rulesets and environments do not change, since the file lists none.

If it is not there, nothing changes. To get the same merge rule without the app:

```sh
gh repo edit "$R" --enable-merge-commit=false --enable-rebase-merge=false
```

Recommendation: let it apply. You already merge only by squash. To install it, use <https://github.com/apps/settings> before the merge, for this repo only.

**Check:** the first command should print `false`, `false`, `true`. The second should list six labels if the app ran.

```sh
gh repo view "$R" --json mergeCommitAllowed,rebaseMergeAllowed,squashMergeAllowed \
  --jq '.mergeCommitAllowed, .rebaseMergeAllowed, .squashMergeAllowed'
gh label list --repo "$R"
```

**Undo:** `gh repo edit "$R" --enable-merge-commit --enable-rebase-merge`. While the app is installed, change the file too, or the app sets it back later.

### Merge and release

**The title decides the version.** It must hold `[MINOR]`. A plain `feat:` title gives `v0.0.1`, and so does a title with a `/` in it. This was tested by giving such titles to the release tool with this repo's [`.releaserc.mjs`](../../../.releaserc.mjs).

Note where the public pages are now, for the undo:

```sh
gh api "repos/$R/git/ref/heads/gh-pages" --jq .object.sha
```

Open the pull request. CI also pushes a pre-release tag for it, because its branch is `develop`:

```sh
git fetch origin
gh pr create --draft --repo "$R" --base main --head develop \
  --title "feat: [MINOR] batch payments milestone" \
  --body "The first milestone: the payments chain from the simulator to the public page."
PR=$(gh pr view develop --repo "$R" --json url --jq .url)
pr-ci-ready "$PR"
```

The 30-day check `long-run` runs here again and can take up to 4 hours. If `pr-ci-ready` exits 4, run it again.

When CI is green and no open pull request has a `deploy-` label (its deploy lock would make this release's deploy of that environment fail or wait):

```sh
gh pr ready "$PR"
gh pr merge "$PR" --squash \
  --subject "feat: [MINOR] batch payments milestone" \
  --body "$(git log origin/main..origin/develop --format=%b | grep -i '^co-authored-by' | sort -fu)"
```

GitHub deletes `develop` after this merge. Make it again from `main`, as the branch model asks:

```sh
git fetch origin
git push origin origin/main:refs/heads/develop
```

Your local `develop` still has the old history. With `git status` clean and nothing unpushed on it: `git switch develop`, then `git reset --hard origin/develop`.

**Check:**

```sh
gh run list --repo "$R" --workflow cd --limit 1
gh run watch <run id> --repo "$R" --exit-status
gh release view v0.1.0 --repo "$R"
```

- The [public page](https://wislertt.github.io/data-platform-in-a-box/), [`d`](https://wislertt.github.io/data-platform-in-a-box/d/) and [`n`](https://wislertt.github.io/data-platform-in-a-box/n/) show "Payments" and yesterday's date in UTC.
- If only a deploy failed, rerun it: `gh run rerun <run id> --repo "$R" --failed`. Do this only while that commit is still the newest on `main`.
- If the release has the wrong number, stop and tell the agent. Do not merge again to fix it.

**Undo:** prefer a fix in a new pull request. If it must go: in a new terminal, first find the pull request again:

```sh
R=wislertt/data-platform-in-a-box
PR=$(gh pr list --repo "$R" --state merged --head develop --base main --limit 1 --json url --jq '.[0].url')
```

Then:

1. `gh release delete v0.1.0 --repo "$R" --cleanup-tag` deletes the release and its tag. The tags `v0` and `v0.1` stay; delete each with `git push origin :refs/tags/v0` and `git push origin :refs/tags/v0.1`.
2. `gh pr revert "$PR" --draft --title "revert: batch payments milestone"`, then merge that pull request. It takes `cd.yml` off `main` too, so nothing deploys and the public pages stay as they are.
3. Put the old pages back with the commit you noted: `gh api --method PATCH "repos/$R/git/refs/heads/gh-pages" -f sha=<old commit> -F force=true`. Not verified: GitHub may no longer have that commit.

To release it later, first revert this revert on `main`: merging `develop` again brings nothing back. The pre-release tags from CI also stay.

A real deploy of `d` took about 8 minutes ([CI run](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52882689213)): 4.5 for `2-batch`, 2 for `5-site`, and the rest for the lock and the publishing. Each stage's limit is 30 minutes. GitHub Pages then needs another minute or more to show the page.

## 5. Start the daily schedule for `p`

**What it does:** adds one day to the public page every day. `p` keeps its data between runs as a file on a GitHub release named `state`.

**Why it waits:** the workflow is not built, and its first run writes to a public release. Today every deploy of `p` starts from empty data.

**Needs first:** step 4, since GitHub runs a schedule only from the default branch.

### First, try the release backend on a scratch repo

`STATE_BACKEND=github-release` has only run against a fake `gh`. No real release has ever been written. This try uses a private repo of yours, and local data with a project name of its own. Run it in one terminal, line by line. Docker must be running.

```sh
T=wislertt/bake-state-trial
gh repo create "$T" --private --add-readme
export GITHUB_REPOSITORY="$T" STATE_BACKEND=github-release ENV=d COMPOSE_PROJECT_NAME=dpbox-state-trial
gh api "repos/$T/immutable-releases" --jq .enabled
```

The last line must print `false`. Then a draft release, which `bake` must refuse:

```sh
gh release create state --draft --title state --notes x --repo "$T"
bake state list
gh release delete state --repo "$T" --yes
```

Then a real save and restore. `bake state list` must name one snapshot ending in `try-1.tar.gz`:

```sh
bake up
bake state push --label try-1
gh api "repos/$T/releases/tags/state" --jq '.assets[] | [.name, .label, .state, .size, .digest]'
bake state pull
bake state list
```

Then two locks at the same moment. Exactly one of the two uploads must succeed:

```sh
mkdir -p .scratch
echo x > .scratch/bake-state.lock
gh release upload state ".scratch/bake-state.lock#one" --repo "$T" & gh release upload state ".scratch/bake-state.lock#two" --repo "$T"; wait
```

The next push must be refused, because the lock is held. Its error prints a `gh api --method DELETE` command. Run that command, then delete the snapshots:

```sh
bake state push --label try-2
bake state reset --yes
bake state list
```

**Check:** the last command names no snapshot. If any line did something else, give its output to the agent before going on.

**Undo:** delete the data, the scratch repo and the settings of this terminal. Deleting a repo needs one more right, which `gh auth refresh -h github.com -s delete_repo` asks for.

```sh
bake down --volumes
gh repo delete "$T"
rm .scratch/bake-state.lock
unset GITHUB_REPOSITORY STATE_BACKEND ENV COMPOSE_PROJECT_NAME T
```

### Decide: a public snapshot

This repo is public, so **anyone can download a state snapshot** from its release. A snapshot holds the whole Postgres database and all lakehouse files. From the code, that is generated payments, the ECB's public rates, and logins that work only on a local run and are already in this repo's code. The 7-day artifacts of each deploy hold the same data.

Recommendation: accept it, after a look inside one snapshot. Never put real data or a real password in `p` while its state is on this release.

### Then, have the schedule built

**Do:** tell the agent "start [seed 15](../../backlog/platform-plan/p0/prs/15-daily-schedule.md)". It must have:

- A start by hand, so you can prove it before the clock starts it.
- An Actions `concurrency` group. The lock makes a second job fail, not wait.
- `contents: write` for the job, also to pull.
- Rates that are really there: a run for today, before the ECB publishes, stores a file without that day's rate and never fetches it again ([backlog](../../backlog/land-ecb-before-publication.md)). Fix that first.
- A missed day caught up one day at a time, since the simulator refuses to skip a day, or to go on while the last one is not finished. A day is finished once its tables are built; after a failure, run the same day again.

You merge it, then start it by hand once: `gh workflow run cd --repo "$R" --ref main`. The builder confirms the workflow's name. Today that same command redeploys all three environments from empty data.

**Check:** after runs on two days in a row, the public page shows both days, and `gh release view state --repo "$R"` lists the snapshots. The release never keeps more than 3.

**Undo:**

- One bad day: `GITHUB_REPOSITORY="$R" STATE_BACKEND=github-release ENV=p bake state rollback` names the newest snapshot and exits 1. The same with `--yes` deletes it, so the next run starts from the one before.
- Stop the schedule: `gh workflow disable <workflow> --repo "$R"`. If the schedule is part of `cd`, this also stops releases.
- A killed job leaves the lock `bake-state.lock`. The next command's error prints the command that frees it. Check first that no job still runs.

After 30 days a snapshot is 57 MB, and it grows by about 1.3 MB a day ([30-day run](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52875707166)). GitHub's limit is 2 GiB per file, so at that pace the room lasts for years.

## 6. Pick the leftover work

**What it does:** says what happens to the plans that this milestone did not take in.

**Why it waits:** the order of new work is yours.

**Needs first:** step 4 for 12, 15 and 18, since each works only from `main`.

**Do:** tell the agent which seed to start. Each needs a short round of questions first.

| Seed                                                                           | What it adds                                                                       | Recommendation                           |
| ------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------- | ---------------------------------------- |
| [15 daily schedule](../../backlog/platform-plan/p0/prs/15-daily-schedule.md)   | step 5                                                                             | first                                    |
| [18 GitHub settings](../../backlog/platform-plan/p0/prs/18-github-settings.md) | required checks on `main` and `develop`, environments and the `p` reviewer as code | second                                   |
| [12 image upkeep](../../backlog/platform-plan/p0/prs/12-image-upkeep.md)       | step 7, Renovate's updates, a check for dead projects                              | Renovate now, the image copies later     |
| [13 backup store](../../backlog/platform-plan/p0/prs/13-backup-store.md)       | SeaweedFS as a second object store                                                 | later; nothing waits for it but seed 17  |
| [04 Terraform core](../../backlog/platform-plan/p0/prs/04-terraform-core.md)   | buckets and Postgres roles through Terraform                                       | keep skipped; `bake up` makes them today |
| [17 P0 milestone](../../backlog/platform-plan/p0/prs/17-p0-milestone.md)       | the merge and release of step 4                                                    | rewrite it after step 4                  |

Before seed 18 reaches `main`, its file must list every environment to keep: `d`, `n`, `p`, `p-approval` and `github-pages`. The app deletes the ones a filled list leaves out.

Smaller leftovers are in the platform plan's [notes](../../backlog/platform-plan/notes.md#left-over-from-the-absorbed-p0-seeds). One needs an answer soon: the `e2e` checks run on every pull request and take about 25 minutes. Recommendation: keep them on every pull request, and look again if you run out of Actions minutes.

**Check:** the seed you named has a spec in `.tracker/active/`.

**Undo:** nothing to undo until its own pull request merges.

## 7. Public images on GHCR

**What it does:** copies every Docker image this repo uses to GitHub's own registry, so CI does not depend on Docker Hub.

**Why it waits:** the copies are public packages under your name.

**Recommendation:** not now. CI passes without it. Do it when Docker Hub's limits or an outage breaks a run.

**Needs first:** the copy workflow, which is not built ([seed 12](../../backlog/platform-plan/p0/prs/12-image-upkeep.md)). Tell the agent to start it, and merge it.

**Do:** after its first run, make each package public by hand, once. Open <https://github.com/wislertt?tab=packages>, then the package, "Package settings", "Change visibility", "Public". Not verified: that the workflow cannot do this for you.

**Check:** `docker logout ghcr.io`, then `docker pull ghcr.io/wislertt/<image>` works without a login.

**Undo:** "Delete this package" on the same page. GitHub does not let a public package become private again (from memory, not verified).

## 8. Answer the parked questions

**What it does:** closes the questions the builders left in the tickets.

**Why it waits:** each one accepts a limit or changes behaviour.

**Do:** tell the agent the numbers you do not agree with. Silence keeps things as they are. For 1, say yes if you want the change.

| #   | Question                                                                                                                                                                                                                                                                         | Recommendation                                                                                                                | From                                                              |
| --- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------- |
| 1   | Payments declined as `card_blocked` keep growing: 1.8% of a day's payments on day 30, 8% on day 90 and 26% on day 365 (simulator seed 42, run for this page). Each day the simulator picks one card and flips it between active and blocked, and all cards start active. Cap it? | Yes, cap the number of blocked cards before the schedule starts. It changes the simulated rows, so the test data changes too. | the simulator's code                                              |
| 2   | `--orchestrator airflow` refuses an `ECB_SOURCE` URL with a login or any query, because Airflow stores each step's arguments. `--orchestrator bake` still takes it. Accept or change?                                                                                            | Accept. It fails safely, and the default address works.                                                                       | [23](issues/23-airflow.md)                                        |
| 3   | A table named `raw.ecb` would share the folder `ecb/` with the stored ECB files. Keys given out for that table could delete those files. No such table exists or is planned, and only `sa-spark` could create one. Change the folders?                                           | Keep them, and never name a table `raw.ecb`. A test records the gap.                                                          | [06](issues/06-scoped-credentials.md)                             |
| 4   | A user removed from `platform.yaml` keeps its login and its access, in Polaris and in the object store. `bake up` also turns a disabled object store user back on.                                                                                                               | Accept. No user is removed today. The first ticket that removes one deletes it too.                                           | [05](issues/05-polaris.md), [06](issues/06-scoped-credentials.md) |
| 5   | `bake state rollback` and `bake state reset` do not check which Compose project a snapshot came from.                                                                                                                                                                            | Keep. A rollback must also work on a snapshot that cannot be read.                                                            | [12](issues/12-state-github.md)                                   |
| 6   | Pressing Ctrl-C right after a delete on the release can leave that delete unreported. A closed output stops the remaining deletes.                                                                                                                                               | Accept. `bake state list` shows the truth.                                                                                    | [12](issues/12-state-github.md)                                   |
| 7   | A stored ECB file that fails its checks can be deleted only with the object store's root login.                                                                                                                                                                                  | Accept. The error names the file.                                                                                             | [17](issues/17-land-ecb.md)                                       |
| 8   | A date with no payments may add an empty Iceberg snapshot when it is run again. It never adds a row.                                                                                                                                                                             | Accept. The simulator writes 1000 payments a day.                                                                             | [09](issues/09-land-oltp.md)                                      |
| 9   | Airflow runs on the host, so the memory check does not count it.                                                                                                                                                                                                                 | Accept until Airflow has a scheduler, then measure it.                                                                        | [23](issues/23-airflow.md)                                        |
| 10  | A small stub in `measure.py` names the `orchestrator` option only to satisfy the type checker.                                                                                                                                                                                   | Keep.                                                                                                                         | [23](issues/23-airflow.md)                                        |
| 11  | `long-run` cannot be started by hand before its file is on `main`.                                                                                                                                                                                                               | Nothing to do. The pull request of step 3 starts it.                                                                          | [21](issues/21-acceptance-in-ci.md)                               |
| 12  | A [bakefile bug](https://github.com/wislertt/bakefile/issues/324) makes the first `bake` in a fresh leaf folder fail in one test setup. The tests work around it.                                                                                                                | Fix it in bakefile, not here.                                                                                                 | [08](issues/08-snapshot-proof.md)                                 |

**Check:** each answer is a line under its ticket's Comments.

**Undo:** answer again.

Already settled, with nothing for you to do: the questions of tickets [01](issues/01-acceptance-tests.md), [10](issues/10-measure.md), [18](issues/18-site-from-mart.md) and [22](issues/22-documents.md). The last one is the text for `CONTRIBUTING.md` in step 2.

## What was not proven

- **A real release write.** The `github-release` backend has only met a fake `gh`. Step 5 tries it.
- **A scheduled Airflow run.** Airflow was not dropped: it runs `2-batch` for one date with `airflow dags test`. Nothing schedules it, and its timetable has never fired. A run started by hand without `--logical-date` fails.
- **A real deploy of this chain.** Its times are unknown. The limit of 30 minutes per stage comes from test runs.
- **The effect of `.github/settings.yml`.** It was read from the app's code, not seen.
- **Memory kills.** The 30-day memory proof did not look for containers that ran out of memory.
- **A dropped connection in the simulator.** The fix for a killed simulator that kept its lock was partly reasoned, not measured ([ticket 14](issues/14-simulator-postgres.md)).

Airflow fills the same tables as `bake`: [CI run 52879339261](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52879339261) proves it ([ticket 23](issues/23-airflow.md)).

## Measured limits

Peak memory of all containers together, for one date, on GitHub's arm runner, from [run 52886341603](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52886341603). Details are in [limits.md](research/limits.md) and [memory.md](research/memory.md).

| What                                                                                                              | Measured | Limit |
| ----------------------------------------------------------------------------------------------------------------- | -------: | ----: |
| `2-batch`                                                                                                         |  1.60 GB |  7 GB |
| `5-site`                                                                                                          |  1.52 GB |  7 GB |
| 30 days of history, [separate proof](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52873954175) |  2.23 GB |  7 GB |

`2-batch` took 175 seconds and `5-site` 33.

Job times are from [run 52886341603](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52886341603), where every check passed. The limit is 60 minutes per job.

| Job           | Minutes |
| ------------- | ------: |
| `e2e`         |      22 |
| `four-days`   |      18 |
| `same-seed`   |      13 |
| `memory`      |       5 |
| `chain`       |       3 |
| `repo-checks` | under 1 |

The 30-day test (D7), measured in [run 52875707166](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52875707166):

- The snapshot after day 30 is 57 MB. The limit is 90 MB.
- The first day takes 208 seconds, the others 107 to 116. The limit is 300.
- The last five days take about 1.06 times as long as days 3 to 7. The limit is 1.5 times.
