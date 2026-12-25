# GuideVault Regression Testing

## Overview

GuideVault provides a unified PowerShell regression runner for local
development and continuous integration.

The regression manifest defines the required test inventory.

The runner validates registration and discovery before executing tests.

## Requirements

- PowerShell 5.1 on Windows or PowerShell 7.
- A .NET SDK capable of building the application.
- .NET 8 and ASP.NET Core 8 runtimes.
- Node.js 18 or newer.
- Python 3.8 or newer.

Use actively maintained runtime versions wherever available.

## Full Regression Execution

    .\scripts\Invoke-GuideVaultTests.ps1

## List Registered Suites

    .\scripts\Invoke-GuideVaultTests.ps1 -List

## Validate Discovery and Dependencies

    .\scripts\Invoke-GuideVaultTests.ps1 -ValidateOnly

## Run an Individual Suite

    .\scripts\Invoke-GuideVaultTests.ps1 -Suite metadata-canonical

## Run Multiple Suites

    .\scripts\Invoke-GuideVaultTests.ps1 -Suite identity,reader-performance

## Run a Specific Runtime

### .NET

    .\scripts\Invoke-GuideVaultTests.ps1 -Runtime dotnet

### JavaScript

    .\scripts\Invoke-GuideVaultTests.ps1 -Runtime node

### Python

    .\scripts\Invoke-GuideVaultTests.ps1 -Runtime python

## Additional Options

| Parameter | Purpose |
|---|---|
| -List | Validate registration and display available suites |
| -ValidateOnly | Validate registration and required dependencies |
| -SkipBuild | Use existing build outputs |
| -FailFast | Stop following the first failed regression suite |
| -Configuration | Select Release or Debug |
| -ReportDirectory | Override the generated report directory |

Release is the default configuration.

Use -SkipBuild only when the selected configuration has already been
built from the source revision being tested.

## Mandatory Test Registration

The following file defines the required regression inventory.

    tests/regression-manifest.json

Each suite requires a unique name, runtime, repository-relative path
and description.

### Example Registration

    {
      "name": "example",
      "runtime": "node",
      "path": "tests/GuideVault.IdentitySmoke/example_smoke.cjs",
      "description": "Example regression coverage"
    }

## Discovery Conventions

The runner recursively inspects the tests directory.

Automatically discovered files include:

- .csproj projects
- *_smoke.cjs
- *_smoke.js
- *_smoke.mjs
- *_smoke.py
- *_test.cjs and corresponding supported extensions
- *.test.js and corresponding supported extensions
- *.spec.js and corresponding supported extensions
- test_*.py

Generated build directories, virtual environments, Python caches
and Node.js dependency directories are excluded.

New executable regression suites must be registered in the manifest.

Supporting files and fixtures may be registered under requiredFiles.

A missing registered suite or an unregistered discovered suite causes
validation to fail.

## Runtime Execution Contracts

The current .NET smoke project is an executable regression application
invoked through dotnet run.

JavaScript suites are executed directly through Node.js.

The current Python HTTP integration suite accepts --configuration
and --dotnet arguments and executes against disposable local data.

New testing frameworks or suites with different invocation requirements
must extend the runner before registration.

## Reports

Reports are generated beneath:

    artifacts/test-results/

The default execution directory is timestamped.

Generated files include:

- summary.json
- results.csv when suites execute
- Individual regression suite logs
- Applicable build logs

Generated reports must remain outside source control.

Review logs for sensitive information before sharing or publishing them.

## Exit Codes

| Code | Meaning |
|---|---|
| 0 | Requested operation completed successfully |
| 1 | Regression suite failure or incomplete execution |
| 2 | Discovery, dependency, build or infrastructure failure |

## Regression Requirements

New application functionality should include applicable regression tests.

Bug fixes should include reproducible regression coverage where practical.

Tests should use synthetic or disposable data.

Tests must not require access to production GuideVault libraries,
production credentials or existing user databases.

A full release validation must execute the complete required inventory
without runtime filters, suite filters or skipped builds.

## Related Work

GitHub issue #28 tracks continuous integration, regression coverage,
upgrade compatibility and release validation.

GitHub issue #29 tracks security auditing and dependency scanning.


## Continuous Integration

GuideVault uses a dedicated GitHub Actions validation workflow.

    .github/workflows/ci.yml

### Automatic Execution

The workflow runs when:

- A pull request targets main.
- Changes are pushed to main.
- An authorized user manually dispatches the workflow.

Superseded workflow executions are cancelled within the same
event and branch or pull request.

### Repository Validation

The repository validation job executes:

- Repository privacy policy validation.
- Credential scanning.

Validation uses read-only repository permissions.

### Regression Validation

The regression job provisions:

- Ubuntu.
- PowerShell 7.
- .NET 8.
- Node.js 22.
- Python 3.12.

The workflow validates regression discovery, restores dependencies,
builds the application and executes all registered regression suites.

The workflow fails if any mandatory suite is missing, unregistered,
unsuccessful or unexpectedly skipped.

The initial regression inventory contains 13 suites.

Changing the minimum baseline requires an intentional workflow review.

### Test Reports

Each completed regression execution generates a GitHub Actions summary.

Downloadable artifacts include available structured reports:

- Discovery summary.
- Regression summary.
- Regression results CSV.

Artifacts are retained for 14 days.

Raw application logs are excluded from downloadable artifacts.

### Manual Execution

Once the workflow is present on the default branch:

    gh workflow run ci.yml --ref main

### Publication Boundaries

The CI workflow does not publish Docker images.

Docker image publication remains managed separately by:

    .github/workflows/docker-publish.yml

Publication enforcement is tracked under issue #28.

Successful CI execution alone does not publish or deploy GuideVault.
