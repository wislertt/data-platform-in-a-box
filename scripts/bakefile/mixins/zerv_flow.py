from dataclasses import replace

from bakelib import ZervFlowGitHubActionsSpace
from bakelib.spaces.github_actions import (
    ZERV_CHECK_DEPLOY_ENV_LABELS,
    ZervFlowJob,
    ZervFlowJobs,
)

PR_DEPLOY_JOB = """\
needs: [check-deploy-env-labels, logical-date]
if: ${{ fromJson(needs.check-deploy-env-labels.outputs.labels)['deploy-ENV'] != null }}
permissions:
    contents: write # the lock job pushes the lock branch and the publish job pushes gh-pages
uses: $/.github/workflows/deploy-env.yml
with:
    env: ENV
    logical_date: ${{ needs.logical-date.outputs.logical_date }}
    lock_owner: refs/pull/${{ github.event.pull_request.number }}/merge
"""

MAIN_DEPLOY_JOB = """\
needs: logical-date
# workflow_dispatch can name any branch; only main deploys
if: ${{ github.ref == 'refs/heads/main' }}
strategy:
    fail-fast: false
    matrix:
        env: [d, n, p]
permissions:
    contents: write # the lock jobs push and delete the lock branch and the publish job pushes gh-pages
uses: $/.github/workflows/deploy-env.yml
with:
    env: ${{ matrix.env }}
    logical_date: ${{ needs.logical-date.outputs.logical_date }}
    lock_owner: ${{ github.sha }}
    release_lock: true
"""


def call_workflow(name: str) -> ZervFlowJob:
    """A job that calls this repo's workflow of the same name."""
    return ZervFlowJob(name, f"uses: $/.github/workflows/{name}.yml\n")


def deploy_from_pr(env: str, *, require_approval: bool = False) -> ZervFlowJob:
    approval = "    require_approval: true\n" if require_approval else ""
    return ZervFlowJob(f"deploy-{env}", PR_DEPLOY_JOB.replace("ENV", env) + approval)


def check_deploy_env_labels() -> ZervFlowJob:
    text = ZERV_CHECK_DEPLOY_ENV_LABELS.text.replace(
        "permissions:\n", "permissions:\n    contents: read\n", 1
    )
    return replace(ZERV_CHECK_DEPLOY_ENV_LABELS, text=text)


class ZervFlowMixin(ZervFlowGitHubActionsSpace):
    def _get_zerv_flow_jobs(self) -> ZervFlowJobs:
        jobs = super()._get_zerv_flow_jobs()
        leaf_checks = [call_workflow("foreach-lint"), call_workflow("foreach-test")]
        jobs.ci.checks.jobs += [*leaf_checks, call_workflow("e2e")]
        jobs.ci.deploy_with_env.jobs += [
            check_deploy_env_labels(),
            call_workflow("logical-date"),
            deploy_from_pr("d"),
            deploy_from_pr("n"),
            deploy_from_pr("p", require_approval=True),
        ]
        jobs.cd.checks.jobs += [*leaf_checks, call_workflow("e2e")]
        jobs.cd.deploy_with_env.jobs += [
            call_workflow("logical-date"),
            ZervFlowJob("deploy", MAIN_DEPLOY_JOB),
        ]
        return jobs
