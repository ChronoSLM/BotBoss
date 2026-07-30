from pathlib import Path
from typing import List

from devboss.models import CheckResult
from devboss.config import ChecksConfig
from devboss.tools.shell import run_command

def run_configured_checks(config: ChecksConfig, cwd: Path, forbidden: List[str] = None) -> List[CheckResult]:
    results = []
    for cmd in config.commands:
        res = run_command(cmd, cwd=cwd, forbidden=forbidden)
        results.append(
            CheckResult(
                command=cmd,
                stdout=res.stdout,
                stderr=res.stderr,
                exit_code=res.exit_code
            )
        )
        if res.exit_code != 0 and not config.continue_on_failure:
            break
    return results
