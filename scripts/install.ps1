# Installs Ternakdata to try it, with Docker only:
#
#   irm https://moez-rd.github.io/ternakdata/install.ps1 | iex
#
# Asks a few questions (every one has a default), downloads the compose files into a folder,
# creates .env with random secrets and starts the stack. Run it again to upgrade, keeping the
# data, or to reinstall, wiping it. An upgrade first makes a backup, when backups are on. Not for
# production. scripts/install.sh does the same on Linux and macOS. Runs on Windows PowerShell 5.1
# and PowerShell 7.
#
#   $env:TERNAKDATA_YES = '1'        take every default, ask nothing (as without a console)
#   $env:TERNAKDATA_SOURCE = 'dir'   copy the files from a clone of the repository instead (tests).
#                                    Images with another tag than latest are then pulled only
#                                    when not here
#
# Run through `iex`, this script shares the caller's session: it never calls `exit` then, which
# would close the window, and keeps its variables inside the script block below.

# Invoke-Compose and Read-Compose take what docker takes, so their arguments have no names.
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingPositionalParameters', '')]
param()

# $end: what is said however the block in it ends, after an error or Ctrl+C too.
& { $end = @{ Site = 'https://moez-rd.github.io/ternakdata'; Dir = ''; Tagged = ''; NewPassword = ''; BackedUp = $false; BackupTime = ''; Starting = $false; Finished = $false }
try { & {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'  # Invoke-WebRequest is slow with a progress bar
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

    $site = $end.Site
    $files = "$site/install"
    $images = 'ghcr.io/moez-rd/ternakdata'
    $composeMin = [version]'2.23.1'

    $interactive = $env:TERNAKDATA_YES -ne '1' -and [Environment]::UserInteractive -and -not [Console]::IsInputRedirected

    function Read-Answer([string]$Question, [string]$Default) {
        if (-not $interactive) { return $Default }
        $prompt = if ($Default) { "$Question [$Default]" } else { $Question }
        $reply = Read-Host $prompt
        if ($reply) { return $reply } else { return $Default }
    }

    function Read-Secret([string]$Question) {
        if (-not $interactive) { return '' }
        $secure = Read-Host $Question -AsSecureString
        $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer) }
        finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
    }

    # Runs a native command with its output hidden; $true when it exits with 0.
    function Test-Native([scriptblock]$Command) {
        $saved = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try { & $Command *> $null; $LASTEXITCODE -eq 0 } finally { $ErrorActionPreference = $saved }
    }

    function Test-PortTaken([int]$Port) {
        $client = New-Object System.Net.Sockets.TcpClient
        try {
            $connect = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
            $connect.AsyncWaitHandle.WaitOne(1000) -and $client.Connected
        } catch { $false } finally { $client.Close() }
    }

    # Asks for a port only when the default is taken.
    function Get-FreePort([string]$Question, [int]$Default) {
        $port = $Default
        while (Test-PortTaken $port) {
            if (-not $interactive) { throw "Port $port is taken. Free it, or run this in a console to choose another." }
            $port = [int](Read-Answer "Port $port is taken. $Question" ($port + 1))
        }
        $port
    }

    # --- Prerequisites ----------------------------------------------------------------------

    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw 'Docker is not installed. Install Docker Desktop: https://docs.docker.com/desktop/setup/install/windows-install/'
    }
    if (-not (Test-Native { docker info })) {
        throw 'Docker is installed but not running. Start Docker Desktop and run this again.'
    }
    $saved = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $composeText = (& docker compose version --short 2>$null | Out-String).Trim()
    $ErrorActionPreference = $saved
    if ($composeText -notmatch '(\d+)\.(\d+)\.(\d+)') {
        throw 'Docker Compose v2 is missing: https://docs.docker.com/compose/install/'
    }
    if ([version]"$($Matches[1]).$($Matches[2]).$($Matches[3])" -lt $composeMin) {
        throw "Docker Compose $composeText is too old: $composeMin or later is needed. Update Docker Desktop."
    }

    if ($env:TERNAKDATA_SOURCE) { $source = (Resolve-Path -LiteralPath $env:TERNAKDATA_SOURCE).Path }

    # --- The install folder -----------------------------------------------------------------

    Write-Output 'Ternakdata installer (for trying it, not for production)'
    $dir = Read-Answer 'Install folder' '.\ternakdata'
    $dir = (New-Item -ItemType Directory -Force -Path $dir).FullName
    $end.Dir = $dir
    $envFile = Join-Path $dir '.env'

    # The value of KEY in .env, as compose reads it: without quotes or a comment.
    function Get-EnvValue([string]$Key) {
        if (-not (Test-Path -LiteralPath $envFile)) { return '' }
        $value = ''
        foreach ($line in [IO.File]::ReadAllLines($envFile)) {
            if ($line -cmatch "^\s*(?:export\s+)?$Key\s*=\s*(.*?)\s*$") { $value = $Matches[1] }
        }
        if ($value -match '^([''"])(.*?)\1') { return $Matches[2] }
        ($value -replace '(^|\s)#.*$', '').TrimEnd()
    }

    # Replaces or adds KEY in .env, single-quoted so Compose takes it as is.
    function Set-EnvValue([string]$Key, [string]$Value) {
        if ($Value.Contains("'")) { throw "$Key may not contain a single quote." }
        $lines = New-Object System.Collections.Generic.List[string]
        $done = $false
        foreach ($line in [IO.File]::ReadAllLines($envFile)) {
            if ($line.StartsWith("$Key=")) { $lines.Add("$Key='$Value'"); $done = $true } else { $lines.Add($line) }
        }
        if (-not $done) { $lines.Add("$Key='$Value'") }
        [IO.File]::WriteAllText($envFile, (($lines -join "`n") + "`n"), (New-Object Text.UTF8Encoding $false))
    }

    # docker compose in the install folder, its output shown; $true when it succeeds. Compose
    # reports progress on stderr, which Windows PowerShell would otherwise take as errors.
    function Invoke-Compose {
        $saved = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        Push-Location $dir
        try {
            # An empty line on stderr would otherwise read as the name of the error's type.
            $null | & docker compose @args 2>&1 |
                ForEach-Object { "$_" -replace '^System\.Management\.Automation\.RemoteException$' } | Out-Host
            $LASTEXITCODE -eq 0
        }
        finally { Pop-Location; $ErrorActionPreference = $saved }
    }

    # docker compose in the install folder, what it says given back. $LASTEXITCODE says how it went.
    function Read-Compose {
        $ErrorActionPreference = 'Continue'
        Push-Location $dir
        try { $null | & docker compose @args 2>$null } finally { Pop-Location }
    }

    $mode = 'new'
    if ((Test-Path -LiteralPath $envFile) -and (Test-Path -LiteralPath (Join-Path $dir 'compose.yaml'))) {
        Write-Output "Ternakdata is already installed in $dir."
        $answer = Read-Answer 'Upgrade, keeping the data (u), or reinstall, wiping it (r)?' 'u'
        if ($answer -like 'r*') {
            Write-Output 'Removing the containers and their data...'
            $null = Invoke-Compose down -v --remove-orphans
            foreach ($name in '.env', 'example-shop.yaml', 'example-keycloak.yaml') {
                Remove-Item -LiteralPath (Join-Path $dir $name) -ErrorAction SilentlyContinue
            }
        } else {
            $mode = 'upgrade'
        }
    }

    # --- Choices: asked for a new install, read from .env for an upgrade --------------------

    if ($mode -eq 'upgrade') {
        $listed = ',' + (Get-EnvValue 'COMPOSE_FILE') + ','
        $shop = $listed.Contains(',example-shop.yaml,')
        $login = if ($listed.Contains(',example-keycloak.yaml,')) { 'keycloak' } else { 'kept' }
    } else {
        $shop = (Read-Answer 'Include the example shop database, to try ingestion? (y/n)' 'y') -like 'y*'
        Write-Output 'Login: 1) none, everyone is an admin  2) example Keycloak  3) your own OpenID Connect IdP'
        $login = switch (Read-Answer 'Login' '1') { '2' { 'keycloak' } '3' { 'oidc' } default { 'none' } }

        $port = Get-FreePort 'Control plane port' 8000
        if ($login -eq 'keycloak') { $keycloakPort = Get-FreePort 'Keycloak port' 8180 }

        if ($login -eq 'oidc') {
            if (-not $interactive) { throw 'Your own IdP needs answers: run this in a console.' }
            while ($true) {
                $issuer = (Read-Answer 'Issuer URL (e.g. https://idp.example.com/realms/main)' '').TrimEnd('/')
                $found = $false
                if ($issuer) {
                    try { $found = [bool](Invoke-RestMethod -Uri "$issuer/.well-known/openid-configuration" -TimeoutSec 10).issuer } catch { $found = $false }
                }
                if ($found) { break }
                Write-Output "No OpenID Connect discovery at $issuer/.well-known/openid-configuration. Check the URL."
            }
            $clientId = Read-Answer 'Client ID' 'ternakdata'
            $clientSecret = Read-Secret 'Client secret'
            $admins = Read-Answer 'Platform admin emails, comma-separated (verified by the IdP)' ''
        }
    }

    # --- Before an upgrade: a backup --------------------------------------------------------

    # Whether .env names a backup destination, as the backup service decides it.
    function Test-Destination {
        [bool]('FOLDER', 'S3_ENDPOINT', 'S3_BUCKET', 'S3_FOLDER', 'S3_ACCESS_KEY', 'S3_SECRET_KEY' |
                Where-Object { Get-EnvValue "BACKUP_$_" })
    }

    # With the version that runs, so before anything is downloaded: the installed compose.yaml,
    # and the images that are here. A version from before the backup service cannot make one.
    if ($mode -eq 'upgrade') {
        $without = 'To upgrade without a backup, first remove the backup destination from .env.'
        $services = @()
        if (Test-Destination) {
            $services = @(Read-Compose config --services)
            if ($LASTEXITCODE -ne 0) {
                throw "Docker Compose cannot read the installed version, so there is no backup and nothing was upgraded. See why: cd `"$dir`"; docker compose config --quiet"
            }
        }
        if ($services -contains 'backup') {
            $container = "$(Read-Compose ps --all --quiet backup | Select-Object -First 1)"
            $tag = $env:TERNAKDATA_IMAGE_TAG
            try {
                if ($container) {
                    # The container's image, whatever its tag names by now.
                    $installed = "$(& docker inspect --format '{{.Image}}' $container)"
                    if (-not (Test-Native { docker tag $installed "$images/backup:installed" })) {
                        throw "The installed version's backup image cannot be found, so there is no backup and nothing was upgraded. $without"
                    }
                    $end.Tagged = "$images/backup:installed"
                    $env:TERNAKDATA_IMAGE_TAG = 'installed'
                } else {
                    # Without it, compose would download another version.
                    $image = "$(Read-Compose config --images backup | Where-Object { $_ -like '*/backup:*' })"
                    if (-not (Test-Native { docker image inspect $image })) {
                        throw "The installed version's backup image $image is not on this server, so there is no backup and nothing was upgraded. $without"
                    }
                }
                Write-Output 'Making a backup before the upgrade, with the installed version...'
                if (-not (Invoke-Compose run --rm -T backup now)) {
                    throw "The backup failed, as said above, so nothing was upgraded. Fix that and run this again. $without"
                }
                $end.BackedUp = $true
                # The newest first, after the line of titles: its time.
                $rows = @(Read-Compose run --rm -T backup list)
                if ($rows.Count -gt 1 -and $rows[1].Length -ge 23) { $end.BackupTime = $rows[1].Substring(0, 23) }
            } finally {
                # Set to $null, PowerShell 7.5 and later leave an empty variable, which compose
                # takes before .env.
                if ($null -eq $tag) { [Environment]::SetEnvironmentVariable('TERNAKDATA_IMAGE_TAG', [NullString]::Value) }
                else { $env:TERNAKDATA_IMAGE_TAG = $tag }
            }
        } else {
            Write-Output 'Warning: backups are off, so there is no backup before this upgrade: what it breaks is lost.'
            Write-Output "To turn them on: $site/backup"
        }
    }

    # --- Files ------------------------------------------------------------------------------

    # A file of the install set, from the docs site or a clone.
    function Save-File([string]$Name, [string]$Target) {
        if ($source) {
            $from = @{
                'compose.yaml'          = 'compose.yaml'
                'example-shop.yaml'     = 'examples/source-postgres/compose.yaml'
                'example-keycloak.yaml' = 'examples/idp-keycloak/compose.yaml'
                'env.example'           = '.env.example'
                'setup-env.ps1'         = 'scripts/setup-env.ps1'
            }[$Name]
            Copy-Item -LiteralPath (Join-Path $source $from) -Destination $Target -Force
        } else {
            try { Invoke-WebRequest -UseBasicParsing -Uri "$files/$Name" -OutFile $Target }
            catch { throw "Cannot download $files/${Name}: $($_.Exception.Message)" }
        }
    }

    Write-Output 'Downloading the compose files...'
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("ternakdata-" + [guid]::NewGuid())
    $null = New-Item -ItemType Directory -Path $tmp
    try {
        Save-File 'compose.yaml' (Join-Path $dir 'compose.yaml')
        $composeFile = 'compose.yaml'
        if ($shop) {
            Save-File 'example-shop.yaml' (Join-Path $dir 'example-shop.yaml')
            $composeFile += ',example-shop.yaml'
        }
        if ($login -eq 'keycloak') {
            Save-File 'example-keycloak.yaml' (Join-Path $dir 'example-keycloak.yaml')
            $composeFile += ',example-keycloak.yaml'
        }

        # .env: setup-env completes it from .env.example, never touching a secret already there.
        Save-File 'env.example' (Join-Path $dir '.env.example')
        Save-File 'setup-env.ps1' (Join-Path $tmp 'setup-env.ps1')
        $powershell = (Get-Process -Id $PID).Path
        $hadPassword = Get-EnvValue 'BACKUP_RECOVERY_PASSWORD'
        $null = & $powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $tmp 'setup-env.ps1') $dir
        if ($LASTEXITCODE -ne 0) { throw 'Creating .env failed.' }
        if ($mode -eq 'new' -or -not $hadPassword) { $end.NewPassword = Get-EnvValue 'BACKUP_RECOVERY_PASSWORD' }
    } finally {
        Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath (Join-Path $dir '.env.example') -ErrorAction SilentlyContinue
    }

    Set-EnvValue 'COMPOSE_PATH_SEPARATOR' ','
    Set-EnvValue 'COMPOSE_FILE' $composeFile
    if ($mode -eq 'new') {
        Set-EnvValue 'CONTROL_PLANE_PORT' "$port"
        if ($login -eq 'keycloak') { Set-EnvValue 'KEYCLOAK_PORT' "$keycloakPort" }
        if ($login -eq 'oidc') {
            Set-EnvValue 'OIDC_ISSUER' $issuer
            Set-EnvValue 'OIDC_CLIENT_ID' $clientId
            Set-EnvValue 'OIDC_CLIENT_SECRET' $clientSecret
            Set-EnvValue 'PLATFORM_ADMINS' $admins
        }
    }
    $port = Get-EnvValue 'CONTROL_PLANE_PORT'
    if (-not $port) { $port = '8000' }

    # --- Start ------------------------------------------------------------------------------

    Write-Output 'Pulling the images (the first time takes a few minutes)...'
    $policy = @(if ($env:TERNAKDATA_SOURCE) { '--policy', 'missing' })
    $started = Invoke-Compose pull @policy
    if ($started) {
        Write-Output 'Starting Ternakdata...'
        $end.Starting = $true
        $started = Invoke-Compose up -d --wait
    }
    if (-not $started) {
        $message = "Ternakdata did not start. See what failed: cd `"$dir`"; docker compose logs"
        # With a backup, what is said at the end is the way back.
        if ($mode -eq 'upgrade' -and -not $end.BackedUp) {
            $message += "`nAn upgrade can meet data from an older version: run this installer again and choose reinstall (r), which wipes the data."
        }
        throw $message
    }
    $end.Finished = $true

    Write-Output ''
    Write-Output "Ternakdata is running: http://127.0.0.1:$port/console/"
    Write-Output ''
    Write-Output "  Folder     $dir"
    Write-Output "  Start      cd `"$dir`"; docker compose up -d"
    Write-Output "  Stop       cd `"$dir`"; docker compose stop"
    Write-Output "  Logs       cd `"$dir`"; docker compose logs -f"
    Write-Output "  Uninstall  cd `"$dir`"; docker compose down -v, then delete the folder"
    Write-Output '  Upgrade    run the installer again'
    Write-Output ''
    Write-Output "Next: $site/quickstart"

    if ($login -eq 'keycloak') {
        $kc = Get-EnvValue 'KEYCLOAK_PORT'
        if (-not $kc) { $kc = '8180' }
        Write-Output ''
        Write-Output 'Example Keycloak: log in as alice/alice (platform admin) or bob/bob.'
        Write-Output "Keycloak admin console: http://127.0.0.1:$kc (admin/admin)."
        Write-Output 'Every example credential is public: do not put real data behind it.'
    }
    if ($mode -eq 'new' -and $login -eq 'oidc') {
        Write-Output ''
        Write-Output "Register these at your IdP for client ${clientId}:"
        Write-Output "  Redirect URI      http://127.0.0.1:$port/auth/callback"
        Write-Output "  Post-logout URI   http://127.0.0.1:$port/console/login"
    }
} } catch {
    Write-Host "Error: $($_.Exception.Message)" -ForegroundColor Red
} finally {
    $site = $end.Site
    $dir = $end.Dir
    if ($end.Tagged) { & docker image rm $end.Tagged *> $null }
    # The way back from an upgrade that failed: a restore, which takes a server without the
    # platform.
    if ($end.BackedUp -and -not $end.Finished) {
        Write-Host ''
        if (-not $end.Starting) {
            Write-Host 'Nothing new was started, so the data is as it was: fix the cause and run this installer again.'
        }
        Write-Host "To go back to how it was, restore the backup made before this upgrade$(if ($end.BackupTime) { ", of $($end.BackupTime)" }):"
        Write-Host '  1. The restore asks where the backups are and for the recovery password. Both are in'
        Write-Host "     $(Join-Path $dir '.env'): keep that file, and save the password outside this server."
        Write-Host '  2. Remove what is here, with its data:'
        Write-Host "       cd `"$dir`"; docker compose down -v --remove-orphans"
        Write-Host '  3. Restore into a new folder:'
        Write-Host "       cd ..; irm $site/restore.ps1 | iex"
        if ($end.Starting) {
            Write-Host 'Do not run this installer again first: another backup of the same day replaces this one.'
        }
        Write-Host "Step by step: $site/backup#after-a-failed-upgrade"
    }
    # After a failure too: the next run finds it in .env, and would not show it.
    if ($end.NewPassword) {
        Write-Host ''
        Write-Host 'Recovery password, which opens every backup. Save it outside this server now:'
        Write-Host ''
        Write-Host "  $($end.NewPassword)"
        Write-Host ''
        Write-Host "Without it no backup can be restored. A copy is in $(Join-Path $dir '.env')."
    }
}
# Run as a file, it says so to what ran it. Through `iex` there is no file, and no `exit`,
# which would close the window.
if (-not $end.Finished -and $PSCommandPath) { exit 1 } }
