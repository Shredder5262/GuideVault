[CmdletBinding()]
param(
    [string[]]$Suite,

    [ValidateSet("All", "dotnet", "node", "python")]
    [string]$Runtime = "All",

    [ValidateSet("Release", "Debug")]
    [string]$Configuration = "Release",

    [switch]$List,

    [switch]$ValidateOnly,

    [switch]$SkipBuild,

    [switch]$FailFast,

    [string]$ReportDirectory
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (Get-Variable PSNativeCommandUseErrorActionPreference -ErrorAction SilentlyContinue) {
    $PSNativeCommandUseErrorActionPreference = $false
}

$RepositoryRoot = Split-Path -Parent $PSScriptRoot
$ManifestPath = Join-Path $RepositoryRoot "tests/regression-manifest.json"

$Results = [System.Collections.Generic.List[object]]::new()
$ValidationErrors = [System.Collections.Generic.List[string]]::new()
$RunTimer = [System.Diagnostics.Stopwatch]::StartNew()

$ExitStatus = 0
$SelectedSuites = @()
$RegisteredSuites = @()
$DiscoveredFiles = @()
$InfrastructureError = $null
$DiscoveryPassed = $false

function Write-TestHeading {
    param([string]$Text)

    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host " $Text" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan
}

function Resolve-TestExecutable {
    param(
        [Parameter(Mandatory)]
        [string[]]$Candidates
    )

    foreach ($Candidate in $Candidates) {
        $Command = Get-Command $Candidate `
            -CommandType Application `
            -ErrorAction SilentlyContinue |
            Select-Object -First 1

        if ($null -ne $Command) {
            return $Command.Source
        }
    }

    throw "Required executable unavailable: $($Candidates -join ', ')"
}

function Get-RepositoryRelativePath {
    param([string]$FullPath)

    return $FullPath.Substring(
        $RepositoryRoot.Length
    ).TrimStart(
        [char[]]@('\', '/')
    ).Replace('\', '/')
}

function Invoke-GuideVaultProcess {
    param(
        [Parameter(Mandatory)]
        [string]$Name,

        [Parameter(Mandatory)]
        [string]$Executable,

        [string[]]$Arguments = @(),

        [Parameter(Mandatory)]
        [string]$LogPath
    )

    $Timer = [System.Diagnostics.Stopwatch]::StartNew()
    $Code = -1
    $PreviousPreference = $ErrorActionPreference

    try {
        $ErrorActionPreference = "Continue"

        & $Executable @Arguments 2>&1 |
            Tee-Object -FilePath $LogPath |
            Out-Host

        $Code = $LASTEXITCODE
    }
    catch {
        $_.Exception.Message |
            Out-File -FilePath $LogPath -Append -Encoding utf8

        Write-Host $_.Exception.Message -ForegroundColor Red
        $Code = -1
    }
    finally {
        $ErrorActionPreference = $PreviousPreference
        $Timer.Stop()
    }

    return [PSCustomObject]@{
        Name = $Name
        ExitCode = $Code
        Seconds = [math]::Round($Timer.Elapsed.TotalSeconds, 3)
    }
}

function Invoke-GuideVaultBuild {
    param(
        [string]$Name,
        [string]$Project,
        [string]$DotNet
    )

    Write-TestHeading "Building $Name"

    $BuildResult = Invoke-GuideVaultProcess `
        -Name $Name `
        -Executable $DotNet `
        -Arguments @(
            "build"
            $Project
            "--configuration"
            $Configuration
            "--nologo"
        ) `
        -LogPath (Join-Path $ReportDirectory "$Name.log")

    if ($BuildResult.ExitCode -ne 0) {
        throw "$Name build failed with exit code $($BuildResult.ExitCode)."
    }
}

Push-Location $RepositoryRoot

try {
    Write-TestHeading "GuideVault Regression Validation"

    if ([string]::IsNullOrWhiteSpace($ReportDirectory)) {
        $ReportDirectory = Join-Path `
            $RepositoryRoot `
            ("artifacts/test-results/" + (Get-Date -Format "yyyyMMdd-HHmmss-fff"))
    }

    $ReportDirectory = [System.IO.Path]::GetFullPath($ReportDirectory)

    New-Item `
        -ItemType Directory `
        -Path $ReportDirectory `
        -Force | Out-Null

    Write-Host "Repository     $RepositoryRoot"
    Write-Host "Configuration  $Configuration"
    Write-Host "Runtime        $Runtime"
    Write-Host "Reports        $ReportDirectory"

    if (!(Test-Path $ManifestPath -PathType Leaf)) {
        throw "Regression manifest is missing."
    }

    $Manifest = Get-Content $ManifestPath -Raw |
        ConvertFrom-Json

    if ($Manifest.schemaVersion -ne 1) {
        throw "Unsupported regression manifest schema version."
    }

    $RegisteredSuites = @($Manifest.suites)

    if ($RegisteredSuites.Count -eq 0) {
        throw "The regression manifest does not contain any suites."
    }

    $TestRoot = Join-Path $RepositoryRoot $Manifest.testRoot

    if (!(Test-Path $TestRoot -PathType Container)) {
        throw "Test root is missing: $TestRoot"
    }

    Write-TestHeading "Mandatory Test Discovery"

    $RequiredFiles = @($Manifest.requiredFiles) +
        @($Manifest.applicationProject)

    foreach ($File in $RequiredFiles) {
        if (!(Test-Path (Join-Path $RepositoryRoot $File) -PathType Leaf)) {
            $ValidationErrors.Add("Required file missing: $File")
        }
    }

    $DuplicateNames = @(
        $RegisteredSuites |
            Group-Object name |
            Where-Object Count -gt 1
    )

    foreach ($Duplicate in $DuplicateNames) {
        $ValidationErrors.Add("Duplicate suite name: $($Duplicate.Name)")
    }

    $DuplicatePaths = @(
        $RegisteredSuites |
            Group-Object path |
            Where-Object Count -gt 1
    )

    foreach ($Duplicate in $DuplicatePaths) {
        $ValidationErrors.Add("Duplicate suite path: $($Duplicate.Name)")
    }

    foreach ($Test in $RegisteredSuites) {
        if ($Test.name -notmatch '^[a-zA-Z0-9_-]+$') {
            $ValidationErrors.Add("Invalid suite name: $($Test.name)")
        }

        if ($Test.runtime -notin @("dotnet", "node", "python")) {
            $ValidationErrors.Add("Unsupported runtime: $($Test.runtime)")
        }

        if (
            [System.IO.Path]::IsPathRooted($Test.path) -or
            $Test.path -match '(^|[\\/])\.\.([\\/]|$)' -or
            !$Test.path.StartsWith("tests/")
        ) {
            $ValidationErrors.Add("Invalid suite path: $($Test.path)")
            continue
        }

        $FullPath = Join-Path $RepositoryRoot $Test.path

        if (!(Test-Path $FullPath -PathType Leaf)) {
            $ValidationErrors.Add("Mandatory suite missing: $($Test.path)")
        }

        switch ($Test.runtime) {
            "dotnet" {
                if ($Test.path -notmatch '\.csproj$') {
                    $ValidationErrors.Add("Invalid .NET project: $($Test.path)")
                }
            }

            "node" {
                if ($Test.path -notmatch '\.(cjs|mjs|js)$') {
                    $ValidationErrors.Add("Invalid Node.js test: $($Test.path)")
                }
            }

            "python" {
                if ($Test.path -notmatch '\.py$') {
                    $ValidationErrors.Add("Invalid Python test: $($Test.path)")
                }
            }
        }
    }

    $DiscoveredFiles = @(
        Get-ChildItem `
            -Path (Join-Path $RepositoryRoot "tests") `
            -Recurse `
            -File |
        Where-Object {
            $_.FullName -notmatch '[\\/](bin|obj|node_modules|__pycache__|\.venv)[\\/]' -and
            (
                $_.Name -match '\.csproj$' -or
                $_.Name -match '(_smoke|_test|\.test|\.spec)\.(cjs|mjs|js|py)$' -or
                $_.Name -match '^test_.*\.py$'
            )
        } |
        ForEach-Object {
            Get-RepositoryRelativePath $_.FullName
        } |
        Sort-Object -Unique
    )

    $RegisteredPaths = @(
        $RegisteredSuites |
            ForEach-Object { $_.path.Replace('\', '/') }
    )

    foreach ($File in $DiscoveredFiles) {
        if ($File -cnotin $RegisteredPaths) {
            $ValidationErrors.Add("Unregistered regression suite: $File")
        }
    }

    foreach ($File in $RegisteredPaths) {
        if ($File -cnotin $DiscoveredFiles) {
            $ValidationErrors.Add("Registered suite was not discovered: $File")
        }
    }

    Write-Host "Registered suites  $($RegisteredSuites.Count)"
    Write-Host "Discovered suites  $($DiscoveredFiles.Count)"

    if ($ValidationErrors.Count -gt 0) {
        foreach ($Problem in $ValidationErrors) {
            Write-Host "ERROR  $Problem" -ForegroundColor Red
        }

        throw "Mandatory test discovery failed."
    }

    $DiscoveryPassed = $true

    Write-Host "Mandatory test discovery passed." -ForegroundColor Green

    $SelectedSuites = @($RegisteredSuites)

    if ($Runtime -ne "All") {
        $SelectedSuites = @(
            $SelectedSuites |
                Where-Object runtime -eq $Runtime
        )
    }

    if ($Suite) {
        $RequestedSuites = @(
            $Suite |
                ForEach-Object { $_ -split "," } |
                ForEach-Object { $_.Trim() } |
                Where-Object { $_ } |
                Sort-Object -Unique
        )

        foreach ($Requested in $RequestedSuites) {
            if ($Requested -notin @($SelectedSuites.name)) {
                throw "Unknown suite or incompatible runtime selection: $Requested"
            }
        }

        $SelectedSuites = @(
            $SelectedSuites |
                Where-Object { $_.name -in $RequestedSuites }
        )
    }

    if ($SelectedSuites.Count -eq 0) {
        throw "No regression suites selected."
    }

    $SelectedSuites |
        Select-Object name,runtime,description |
        Format-Table -AutoSize |
        Out-Host

    if (!$List) {
        Write-TestHeading "Dependency Validation"

        $DotNet = $null
        $Node = $null
        $Python = $null
        $PythonPrefix = @()

        $NeedsDotNet = (
            "dotnet" -in @($SelectedSuites.runtime) -or
            "python" -in @($SelectedSuites.runtime)
        )

        if ($NeedsDotNet) {
            $DotNet = Resolve-TestExecutable @("dotnet")

            $DotNetVersion = & $DotNet --version

            if ($LASTEXITCODE -ne 0) {
                throw "Unable to determine .NET SDK version."
            }

            $Runtimes = @(& $DotNet --list-runtimes)

            if ($LASTEXITCODE -ne 0) {
                throw "Unable to enumerate .NET runtimes."
            }

            if (!($Runtimes -match '^Microsoft\.NETCore\.App 8\.')) {
                throw "The .NET 8 runtime is required."
            }

            if (!($Runtimes -match '^Microsoft\.AspNetCore\.App 8\.')) {
                throw "The ASP.NET Core 8 runtime is required."
            }

            Write-Host ".NET SDK      $DotNetVersion" -ForegroundColor Green
        }

        if ("node" -in @($SelectedSuites.runtime)) {
            $Node = Resolve-TestExecutable @("node")
            $NodeVersion = & $Node --version

            if ($LASTEXITCODE -ne 0 -or $NodeVersion -notmatch '^v(\d+)\.') {
                throw "Unable to determine Node.js version."
            }

            if ([int]$Matches[1] -lt 18) {
                throw "Node.js 18 or newer is required."
            }

            Write-Host "Node.js       $NodeVersion" -ForegroundColor Green
        }

        if ("python" -in @($SelectedSuites.runtime)) {
            if ($env:OS -eq "Windows_NT" -and
                (Get-Command py -CommandType Application -ErrorAction SilentlyContinue)) {

                $Python = Resolve-TestExecutable @("py")
                $PythonPrefix = @("-3")
            }
            else {
                $Python = Resolve-TestExecutable @("python3", "python")
            }

            $PythonVersion = & $Python @PythonPrefix -c "import sys; print(sys.version.split()[0]); sys.exit(0 if sys.version_info >= (3, 8) else 1)"

            if ($LASTEXITCODE -ne 0) {
                throw "Python 3.8 or newer is required."
            }

            Write-Host "Python        $PythonVersion" -ForegroundColor Green
        }

        if (!$ValidateOnly) {
            if (!$SkipBuild) {
                if ($NeedsDotNet) {
                    Invoke-GuideVaultBuild `
                        -Name "Application-Build" `
                        -Project $Manifest.applicationProject `
                        -DotNet $DotNet
                }

                foreach ($Test in $SelectedSuites) {
                    if ($Test.runtime -eq "dotnet") {
                        Invoke-GuideVaultBuild `
                            -Name "$($Test.name)-Build" `
                            -Project $Test.path `
                            -DotNet $DotNet
                    }
                }
            }
            else {
                Write-Host "Build skipped by explicit request." -ForegroundColor Yellow
            }

            Write-TestHeading "Regression Test Execution"

            foreach ($Test in $SelectedSuites) {
                Write-Host ""
                Write-Host "RUN   $($Test.name)" -ForegroundColor Cyan

                $Executable = $null
                $TestArguments = @()

                switch ($Test.runtime) {
                    "dotnet" {
                        $Executable = $DotNet

                        $TestArguments = @(
                            "run"
                            "--project"
                            $Test.path
                            "--configuration"
                            $Configuration
                            "--no-build"
                        )
                    }

                    "node" {
                        $Executable = $Node
                        $TestArguments = @($Test.path)
                    }

                    "python" {
                        $Executable = $Python

                        $TestArguments = $PythonPrefix + @(
                            $Test.path
                            "--configuration"
                            $Configuration
                            "--dotnet"
                            $DotNet
                        )
                    }
                }

                $LogPath = Join-Path $ReportDirectory "$($Test.name).log"

                $Execution = Invoke-GuideVaultProcess `
                    -Name $Test.name `
                    -Executable $Executable `
                    -Arguments $TestArguments `
                    -LogPath $LogPath

                $Status = if ($Execution.ExitCode -eq 0) {
                    "PASS"
                }
                else {
                    "FAIL"
                }

                $Results.Add(
                    [PSCustomObject]@{
                        Suite = $Test.name
                        Runtime = $Test.runtime
                        Status = $Status
                        ExitCode = $Execution.ExitCode
                        Seconds = $Execution.Seconds
                        Log = "$($Test.name).log"
                    }
                )

                if ($Status -eq "PASS") {
                    Write-Host "PASS  $($Test.name)  $($Execution.Seconds)s" -ForegroundColor Green
                }
                else {
                    Write-Host "FAIL  $($Test.name)  $($Execution.Seconds)s" -ForegroundColor Red
                    $ExitStatus = 1

                    if ($FailFast) {
                        Write-Host "Stopping after first failure." -ForegroundColor Yellow
                        break
                    }
                }
            }

            if ($Results.Count -ne $SelectedSuites.Count) {
                $ExitStatus = 1
            }
        }
    }
}
catch {
    $InfrastructureError = $_.Exception.Message
    Write-Host ""
    Write-Host "ERROR  $InfrastructureError" -ForegroundColor Red
    $ExitStatus = 2
}
finally {
    $RunTimer.Stop()

    $Passed = @($Results | Where-Object Status -eq "PASS").Count
    $Failed = @($Results | Where-Object Status -eq "FAIL").Count

    $Mode = if ($List) {
        "List"
    }
    elseif ($ValidateOnly) {
        "ValidateOnly"
    }
    else {
        "Execute"
    }

    $Summary = [PSCustomObject]@{
        SchemaVersion = 1
        TimestampUtc = [DateTime]::UtcNow.ToString("o")
        Configuration = $Configuration
        Mode = $Mode
        DiscoveryPassed = $DiscoveryPassed
        Registered = $RegisteredSuites.Count
        Discovered = $DiscoveredFiles.Count
        Selected = $SelectedSuites.Count
        Executed = $Results.Count
        Passed = $Passed
        Failed = $Failed
        NotExecuted = [math]::Max(0, $SelectedSuites.Count - $Results.Count)
        DurationSeconds = [math]::Round($RunTimer.Elapsed.TotalSeconds, 3)
        InfrastructureError = $InfrastructureError
        ValidationErrors = @($ValidationErrors.ToArray())
        ExitCode = $ExitStatus
        Results = @($Results.ToArray())
    }

    Write-TestHeading "Regression Summary"

    if ($Results.Count -gt 0) {
        $Results |
            Select-Object Suite,Runtime,Status,ExitCode,Seconds |
            Format-Table -AutoSize |
            Out-Host
    }

    Write-Host "Registered    $($Summary.Registered)"
    Write-Host "Discovered    $($Summary.Discovered)"
    Write-Host "Selected      $($Summary.Selected)"
    Write-Host "Executed      $($Summary.Executed)"
    Write-Host "Passed        $Passed" -ForegroundColor Green
    Write-Host "Failed        $Failed"
    Write-Host "Duration      $($Summary.DurationSeconds) seconds"

    if ($ReportDirectory -and (Test-Path $ReportDirectory -PathType Container)) {
        try {
            $Json = $Summary | ConvertTo-Json -Depth 10

            [System.IO.File]::WriteAllText(
                (Join-Path $ReportDirectory "summary.json"),
                $Json,
                [System.Text.UTF8Encoding]::new($false)
            )

            if ($Results.Count -gt 0) {
                $Results |
                    Export-Csv `
                        -Path (Join-Path $ReportDirectory "results.csv") `
                        -NoTypeInformation `
                        -Encoding UTF8
            }

            Write-Host "Reports       $ReportDirectory"
        }
        catch {
            Write-Host "Unable to write regression reports: $($_.Exception.Message)" -ForegroundColor Red
            $ExitStatus = 2
        }
    }

    if ($ExitStatus -eq 0) {
        if ($Mode -eq "Execute") {
            Write-Host "`nREGRESSION TESTS PASSED" -ForegroundColor Green
        }
        else {
            Write-Host "`n$Mode COMPLETED SUCCESSFULLY" -ForegroundColor Green
        }
    }
    else {
        Write-Host "`nREGRESSION VALIDATION FAILED" -ForegroundColor Red
    }

    Pop-Location
}

exit $ExitStatus
