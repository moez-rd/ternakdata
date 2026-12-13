# Creates .env from .env.example. Safe to run again.
#
#   powershell -File scripts/setup-env.ps1 [--check | --force] [folder]
#
#   folder     where .env.example is and .env goes (default: the current folder)
#   --check    change nothing; exit 1 if .env is missing, lacks a key or holds a placeholder
#   --force    recreate .env from .env.example with new secrets
#
# A missing .env is copied from .env.example. Keys missing from .env are added.
# Every value starting with `change-me-` gets a random one. Other values are kept.
# Secrets are never printed. scripts/setup-env.sh does the same on Linux and macOS.
# Runs on Windows PowerShell 5.1 and PowerShell 7.

$ErrorActionPreference = 'Stop'

$mode = 'complete'
$dir = '.'
foreach ($arg in $args) {
    switch -Regex ($arg) {
        '^--check$' {
            if ($mode -ne 'complete') { [Console]::Error.WriteLine('Use --check or --force, not both'); exit 2 }
            $mode = 'check'; break
        }
        '^(-f|--force)$' {
            if ($mode -ne 'complete') { [Console]::Error.WriteLine('Use --check or --force, not both'); exit 2 }
            $mode = 'force'; break
        }
        '^-' { [Console]::Error.WriteLine("Unknown option: $arg"); exit 2 }
        default { $dir = $arg }
    }
}

$example = Join-Path $dir '.env.example'
$envPath = Join-Path $dir '.env'
if (-not (Test-Path -LiteralPath $example -PathType Leaf)) {
    [Console]::Error.WriteLine("$example not found"); exit 1
}
# .NET resolves relative paths from the process's folder, not PowerShell's.
$example = (Resolve-Path -LiteralPath $example).Path
$envFull = Join-Path (Resolve-Path -LiteralPath $dir).Path '.env'

$keyLine = '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*='
$placeholder = '^([A-Za-z_][A-Za-z0-9_]*)=change-me-'

# 32 random bytes as 64 hex characters.
function New-Secret {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    $rng.Dispose()
    -join ($bytes | ForEach-Object { $_.ToString('x2') })
}

function Read-LineList([string]$path) {
    $text = [System.IO.File]::ReadAllText($path)
    $lines = $text -split '\r?\n'
    if ($lines[-1] -eq '') {
        if ($lines.Count -eq 1) { return , @() }
        $lines = $lines[0..($lines.Count - 2)]
    }
    , $lines
}

function Get-KeyList([string[]]$lines) {
    foreach ($line in $lines) { if ($line -match $keyLine) { $Matches[1] } }
}

if ($mode -eq 'check') {
    if (-not (Test-Path -LiteralPath $envFull -PathType Leaf)) { Write-Output "$envPath is missing: run setup-env"; exit 1 }
    $lines = Read-LineList $envFull
    $present = @(Get-KeyList $lines)
    $problems = 0
    foreach ($key in (Get-KeyList (Read-LineList $example))) {
        if ($present -notcontains $key) { Write-Output "  $key is missing"; $problems++ }
    }
    foreach ($line in $lines) {
        if ($line -match $placeholder) { Write-Output "  $($Matches[1]) is still a placeholder"; $problems++ }
    }
    if ($problems -gt 0) { Write-Output "$envPath is incomplete: run setup-env"; exit 1 }
    Write-Output "$envPath is complete"
    exit 0
}

$exists = Test-Path -LiteralPath $envFull -PathType Leaf
if ($mode -eq 'force' -or -not $exists) {
    if ($exists) { Write-Output "$envPath recreated from .env.example" } else { Write-Output "$envPath created from .env.example" }
    $sourceLines = Read-LineList $example
    $fromEnv = $false
} else {
    $sourceLines = Read-LineList $envFull
    $fromEnv = $true
}

# Copy line by line, filling placeholders.
$out = New-Object System.Collections.Generic.List[string]
foreach ($line in $sourceLines) {
    if ($line -match $placeholder) {
        $out.Add("$($Matches[1])=$(New-Secret)")
        Write-Output "  $($Matches[1]) set to a random value"
    } else {
        $out.Add($line)
    }
}

# Keys of .env.example that .env lacks, with the example's value (or a new secret).
if ($fromEnv) {
    $present = @(Get-KeyList $out)
    foreach ($line in (Read-LineList $example)) {
        if ($line -notmatch $keyLine) { continue }
        $key = $Matches[1]
        if ($present -contains $key) { continue }
        if ($line -match $placeholder) { $out.Add("$key=$(New-Secret)") } else { $out.Add($line) }
        Write-Output "  $key added"
    }
}

$utf8 = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllText($envFull, (($out -join "`n") + "`n"), $utf8)
Write-Output "$envPath is complete"

if ($mode -eq 'force') {
    Write-Output 'PostgreSQL keeps its old passwords: run `docker compose down -v` before starting again.'
}
