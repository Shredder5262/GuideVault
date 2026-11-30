#Requires -Version 7.0
<#
.SYNOPSIS
    Create a safe, reproducible GuideVault source-review ZIP.
.DESCRIPTION
    Includes current working files (including uncommitted code changes) from the
    GuideVault repository root. Keeps the first-party web assets needed to review
    or build UI changes unless -CodeOnly is selected. Never edits project files.

    EXCLUDES runtime data, authentication/user settings, caches, database files,
    container volumes, local secrets, build output and old package archives.
    This is not a replacement for reviewing your source for hard-coded secrets.
.EXAMPLE
    .\Package-GuideVault-Source.ps1 -ProjectRoot 'C:\Users\Andrew\Documents\VSCode\GuideVault'
.EXAMPLE
    .\Package-GuideVault-Source.ps1 -ProjectRoot 'C:\Users\Andrew\Documents\VSCode\GuideVault' -CodeOnly
#>
[CmdletBinding()]
param(
    [string]$ProjectRoot,
    [string]$OutputDirectory,
    [switch]$CodeOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Resolve-GuideVaultRoot {
    param([string]$ExplicitRoot)
    if (-not [string]::IsNullOrWhiteSpace($ExplicitRoot)) {
        return (Resolve-Path -LiteralPath $ExplicitRoot -ErrorAction Stop).ProviderPath
    }
    $candidate = $PSScriptRoot
    if (Test-Path -LiteralPath (Join-Path $candidate 'GuideVault.sln') -PathType Leaf) {
        return (Resolve-Path -LiteralPath $candidate).ProviderPath
    }
    $candidate = Split-Path -Parent $candidate
    if (Test-Path -LiteralPath (Join-Path $candidate 'GuideVault.sln') -PathType Leaf) {
        return (Resolve-Path -LiteralPath $candidate).ProviderPath
    }
    throw 'GuideVault project root not found. Pass -ProjectRoot with the folder containing GuideVault.sln.'
}

$root = [System.IO.Path]::GetFullPath((Resolve-GuideVaultRoot $ProjectRoot)).TrimEnd('\', '/')
$required = @('GuideVault.sln', 'Dockerfile', 'src/Guidevault.Web/Guidevault.Web.csproj',
              'src/Guidevault.Web/Program.cs', 'src/Guidevault.Web/wwwroot/app.js')
foreach ($relative in $required) {
    if (-not (Test-Path -LiteralPath (Join-Path $root $relative) -PathType Leaf)) {
        throw "This is not the expected GuideVault source root. Missing: $relative"
    }
}

if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    $OutputDirectory = Join-Path (Split-Path -Parent $root) 'GuideVault-Source-Packages'
}
$outputRoot = [System.IO.Path]::GetFullPath($OutputDirectory).TrimEnd('\', '/')
$prefix = $root + [System.IO.Path]::DirectorySeparatorChar
if ($outputRoot.Equals($root, [StringComparison]::OrdinalIgnoreCase) -or
    $outputRoot.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'OutputDirectory must be outside the GuideVault project to avoid packaging generated archives.'
}
[System.IO.Directory]::CreateDirectory($outputRoot) | Out-Null
$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMdd-HHmmss')
$suffix = if ($CodeOnly) { '-CodeOnly' } else { '' }
$zipPath = Join-Path $outputRoot ("GuideVault-Source-Review-$stamp$suffix.zip")
if (Test-Path -LiteralPath $zipPath) { throw "Output already exists: $zipPath" }

# Exclude directories BEFORE descending into them. Never traverse symlinks/junctions.
$skipDirs = @(
    '.git', '.vs', '.vscode', '.idea', '.history', 'bin', 'obj', 'node_modules',
    'data', 'cache', 'caches', 'logs', 'log', 'temp', 'tmp', '.venv', 'venv',
    '_backup', '_backups', 'backup', 'backups', '_repo', '_packaged', '_releases',
    'releases-build', 'publish', 'dist', 'artifacts', 'TestResults',
    'guidevault-data', 'library', 'libraries', 'uploads', 'secrets', 'credentials',
    'PatchBackups', 'SourceBackups', 'ThemeBackups', 'reader-backgrounds'
)
$skipExactFiles = @(
    'docker-compose.yml', 'docker-compose.yaml', 'compose.yml', 'compose.yaml',
    'launchSettings.json', 'manifest.json', 'SOURCE-REVIEW-MANIFEST.json',
    'REVIEW-PACKAGE-README.txt', 'Thumbs.db', 'desktop.ini', '.DS_Store',
    'BUILD_REQUIRED.txt'
)
$skipExtensions = @(
    '.zip', '.7z', '.rar', '.tar', '.tgz', '.gz', '.nupkg', '.dll', '.exe',
    '.pdb', '.db', '.sqlite', '.sqlite3', '.sdf', '.bak', '.tmp', '.temp', '.log',
    '.cache', '.pfx', '.p12', '.p8', '.pem', '.key', '.snk', '.crt', '.cer',
    '.pub', '.user', '.suo', '.userprefs', '.orig', '.rej', '.patch'
)
$mediaExtensions = @('.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.ico',
                     '.avif', '.mp3', '.mp4', '.mov', '.wav', '.ogg', '.pdf')

function Get-ReviewFiles {
    param([string]$Directory)
    foreach ($item in (Get-ChildItem -LiteralPath $Directory -Force -ErrorAction Stop)) {
        if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) { continue }
        if ($item.PSIsContainer) {
            if ($skipDirs -contains $item.Name) { continue }
            Get-ReviewFiles -Directory $item.FullName
            continue
        }
        $name = $item.Name
        $relative = [System.IO.Path]::GetRelativePath($root, $item.FullName).Replace('\', '/')
        $lowerName = $name.ToLowerInvariant()
        $extension = $item.Extension.ToLowerInvariant()
        if ($skipExactFiles -contains $name -and $relative -eq 'manifest.json') { continue }
        if ($skipExactFiles -contains $name -and $relative -notlike 'src/Guidevault.Web/wwwroot/*') { continue }
        if ($skipExtensions -contains $extension) { continue }
        if ($lowerName -like '.env*' -or $lowerName -like 'appsettings*.json' -or
            $lowerName -match '(secret|credential|private.key|password)' -or
            $lowerName -match '^id_(rsa|ed25519|ecdsa)') { continue }
        if ($relative -match '(?i)(^|/)reader/backgrounds/') { continue }
        if ($CodeOnly -and ($mediaExtensions -contains $extension)) { continue }
        # Working source files are included regardless of Git tracking status.
        $item
    }
}

$files = @(Get-ReviewFiles -Directory $root | Sort-Object FullName)
if ($files.Count -lt 5) { throw 'Refusing to create an unexpectedly small/empty source archive.' }
$requiredPaths = @('src/Guidevault.Web/Program.cs', 'src/Guidevault.Web/wwwroot/app.js')
foreach ($requiredPath in $requiredPaths) {
    if (@($files | Where-Object {
        [System.IO.Path]::GetRelativePath($root, $_.FullName).Replace('\', '/') -eq $requiredPath
    }).Count -ne 1) { throw "A required source file was excluded: $requiredPath" }
}

Add-Type -AssemblyName System.IO.Compression
$records = [System.Collections.Generic.List[object]]::new()
$buildError = $null
$fs = [System.IO.File]::Open($zipPath, [System.IO.FileMode]::CreateNew,
                           [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
try {
    $archive = [System.IO.Compression.ZipArchive]::new(
        $fs, [System.IO.Compression.ZipArchiveMode]::Create, $false)
    try {
        foreach ($file in $files) {
            $relative = [System.IO.Path]::GetRelativePath($root, $file.FullName).Replace('\', '/')
            $entry = $archive.CreateEntry('GuideVault/' + $relative,
                [System.IO.Compression.CompressionLevel]::Optimal)
            $inputStream = [System.IO.File]::OpenRead($file.FullName)
            $outputStream = $entry.Open()
            $hasher = [System.Security.Cryptography.IncrementalHash]::CreateHash('SHA256')
            [long]$bytes = 0
            try {
                $buffer = [byte[]]::new(131072)
                while (($read = $inputStream.Read($buffer, 0, $buffer.Length)) -gt 0) {
                    $outputStream.Write($buffer, 0, $read)
                    $hasher.AppendData($buffer, 0, $read)
                    $bytes += $read
                }
                $digest = [BitConverter]::ToString($hasher.GetHashAndReset()).Replace('-', '').ToLowerInvariant()
            }
            finally {
                $hasher.Dispose()
                $outputStream.Dispose()
                $inputStream.Dispose()
            }
            $records.Add([ordered]@{ path = $relative; bytes = $bytes; sha256 = $digest })
        }
        $manifest = [ordered]@{
            format_version = 1
            project = 'GuideVault'
            purpose = 'source review and update preparation'
            generated_utc = (Get-Date).ToUniversalTime().ToString('o')
            mode = if ($CodeOnly) { 'code-only (not a complete runtime asset set)' } else { 'source-and-static-assets' }
            file_count = $records.Count
            files = @($records.ToArray())
        }
        $json = $manifest | ConvertTo-Json -Depth 10
        $manifestEntry = $archive.CreateEntry('GuideVault/SOURCE-REVIEW-MANIFEST.json')
        $writer = [System.IO.StreamWriter]::new($manifestEntry.Open(), [System.Text.UTF8Encoding]::new($false))
        try { $writer.Write($json); $writer.Flush() }
        finally { $writer.Dispose() }
        $noteEntry = $archive.CreateEntry('GuideVault/REVIEW-PACKAGE-README.txt')
        $note = [System.IO.StreamWriter]::new($noteEntry.Open(), [System.Text.UTF8Encoding]::new($false))
        try {
            $note.WriteLine('GuideVault source review archive (not a deployment bundle).')
            $note.WriteLine('Contains working files, including uncommitted modifications.')
            $note.WriteLine('Local data, caches, credentials, binaries and private appsettings are excluded.')
            $note.WriteLine('Manifest lists the relative path, byte size and SHA-256 of every included file.')
            $note.WriteLine('Manually review source for hard-coded secrets before sharing externally.')
            if ($CodeOnly) { $note.WriteLine('CodeOnly enabled: media assets omitted; not suitable as a complete build context.') }
        }
        finally { $note.Dispose() }
    }
    finally { $archive.Dispose() }
}
catch {
    # Save the error until after the archive stream closes. On Windows an open
    # output file cannot be deleted while its FileStream is still alive.
    $buildError = $_
}
finally { $fs.Dispose() }
if ($null -ne $buildError) {
    if (Test-Path -LiteralPath $zipPath) {
        Remove-Item -LiteralPath $zipPath -Force -ErrorAction SilentlyContinue
    }
    throw $buildError
}

$sha = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
Write-Host ''
Write-Host ('Created: ' + $zipPath) -ForegroundColor Green
Write-Host ('Included source files: ' + $records.Count)
Write-Host ('Archive size: {0:N2} MB' -f ((Get-Item -LiteralPath $zipPath).Length / 1MB))
Write-Host ('Archive SHA-256: ' + $sha)
Write-Host 'Excluded: runtime data, credentials, databases, caches, binaries, build output, Git metadata, archives.'
Write-Host 'Check the ZIP manually for sensitive values in source before uploading.' -ForegroundColor Yellow
