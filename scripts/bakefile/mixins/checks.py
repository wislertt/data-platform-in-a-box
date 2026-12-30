from functools import partial
from pathlib import Path

from bakelib import (
    CiStep,
    LintStep,
    LintSteps,
    PythonSpace,
    TestStep,
    TestSteps,
    TestTier,
)


class ChecksMixin(PythonSpace):
    def _get_test_folders(self) -> dict[TestTier, str]:
        # the default would put tests/e2e in the unit tier; _get_test_steps adds the root's own step
        return {}

    def _get_test_steps(self, **options: object) -> TestSteps:
        durations = options.get("durations")
        unit = TestStep(
            partial(
                self._test,
                tests_paths=["tests/"],
                coverage_report=False,
                # the e2e and acceptance tests need Docker and run in their own CI jobs
                extra_args="--ignore=tests/e2e --ignore=tests/acceptance",
                durations=durations if isinstance(durations, int) else None,
            ),
            at="test",
            tier="unit",
            fold=False,
            help="Run the tests in tests/, without tests/e2e and tests/acceptance",
        )
        return super()._get_test_steps(**options).add({"pytest-unit": unit})

    def _get_mise_tools(self) -> set[str]:
        return super()._get_mise_tools() | {"lychee", "aws-cli"}

    def _get_required_cli_tools(self) -> dict[str, set[Path] | None]:
        return {**super()._get_required_cli_tools(), "lychee": None}

    def _get_lint_steps(self, **options: object) -> LintSteps:
        links = LintStep(
            lambda: self.ctx.run(
                "lychee --offline --include-fragments --no-progress ."
            ),
            tier="fast",
            at="check",
            parallel=True,
        )
        return super()._get_lint_steps(**options).add({"links": links})

    def _get_ci_steps(self) -> dict[str, CiStep]:
        steps = super()._get_ci_steps()
        del steps["upload-coverage-reports-to-codecov"]
        del steps["sonarqube-scan"]
        return steps
