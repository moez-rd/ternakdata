# Restores Ternakdata from a backup in a folder or in S3 storage, on a server without Ternakdata.
# Needs Docker only:
#
#   irm https://moez-rd.github.io/ternakdata/restore.ps1 | iex
#
# Asks where the backups are, the recovery password and which backup, puts everything back,
# starts it without the orchestrator, so that no job runs until you say so, and names what is
# broken. Turn the old server off first. Step by step:
# https://moez-rd.github.io/ternakdata/backup#restore
#
# scripts/restore.sh does the same on Linux and macOS. Runs on Windows PowerShell 5.1 and
# PowerShell 7.
#
# Without a console, or to be asked less, give the answers beforehand, as $env:NAME = 'value':
#
#   BACKUP_FOLDER=dir              the folder of the backups
#   BACKUP_RECOVERY_PASSWORD=...
#   TERNAKDATA_FOLDER=dir          the install folder: a new or an empty one (.\ternakdata)
#   TERNAKDATA_BACKUP=time         which backup, by its time in the list (the newest)
#   TERNAKDATA_REVOKE_TOKENS=1     revoke every service account token (they keep working)
#   TERNAKDATA_YES=1               ask nothing: what is not given is as in brackets above
#
# For backups in S3 storage, instead of BACKUP_FOLDER, under their names in .env:
#
#   BACKUP_S3_ENDPOINT=url         the address of the storage, without the bucket
#   BACKUP_S3_BUCKET=name
#   BACKUP_S3_FOLDER=folder        the folder in the bucket (none)
#   BACKUP_S3_ACCESS_KEY=...
#   BACKUP_S3_SECRET_KEY=...
#
# And when this server differs from the old one:
#
#   CONTROL_PLANE_PORT=8001        any port or bind address of .env, under its name there
#   COMPOSE_PROJECT_NAME=name      another compose project
#   TERNAKDATA_IMAGE_TAG=tag       the tag of images that were built on this server
#
# Run through `iex`, this script shares the caller's session: it never calls `exit` then, which
# would close the window, keeps its variables inside the script block below, and leaves the
# session's environment and folder as it found them.

# Invoke-Docker takes what docker takes, so its arguments have no names.
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingPositionalParameters', '')]
param()

& {
    $ErrorActionPreference = 'Stop'

    $registry = 'ghcr.io/moez-rd/ternakdata'
    $docs = 'https://moez-rd.github.io/ternakdata/backup#restore'
    $composeMin = [version]'2.23.1'
    $check = 'docker compose exec -T control-plane python -m control_plane.restore_check'
    # What .env is called until all data is back: compose starts nothing from a folder without .env.
    $unfinished = '.env.restoring'

    $interactive = $env:TERNAKDATA_YES -ne '1' -and [Environment]::UserInteractive -and -not [Console]::IsInputRedirected

    # What the clean-up needs to know, however this ends.
    $state = @{ Stage = 'checks'; Done = $false; Container = ''; Made = $false; Inside = $false }

    # --- Questions ------------------------------------------------------------------------------

    function Read-Answer([string]$Question, [string]$Default) {
        if (-not $interactive) { return $Default }
        $prompt = if ($Default) { "$Question [$Default]" } else { $Question }
        $reply = "$(Read-Host $prompt)".Trim()
        if ($reply) { return $reply } else { return $Default }
    }

    function Read-Secret([string]$Question) {
        $secure = Read-Host $Question -AsSecureString
        $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer) }
        finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
    }

    # A setting of the S3 storage: given beforehand under its name in .env, or asked for.
    function Get-Setting([string]$Name, [string]$Question, [switch]$Secret) {
        $value = [Environment]::GetEnvironmentVariable($Name)
        if ($value) { return $value }
        if (-not $interactive) { throw "There is no terminal to ask on: set $Name." }
        $value = if ($Secret) { Read-Secret $Question } else { Read-Answer $Question '' }
        if (-not $value) { throw "Without $Name no backup in S3 storage can be read." }
        $value
    }

    # Takes a variable out of the environment. Set to $null, PowerShell 7.5 and later leave it
    # there empty, and an empty one comes before .env for compose.
    function Remove-Setting([string]$Name) {
        [Environment]::SetEnvironmentVariable($Name, [NullString]::Value)
    }

    # --- Docker ---------------------------------------------------------------------------------

    # docker, with nothing to read. What it writes to stderr is not an error to PowerShell.
    function Invoke-Docker {
        $ErrorActionPreference = 'Continue'
        $null | & docker @args
    }

    # Ends the restore when the docker command before failed: it has said why.
    function Assert-Docker { if ($LASTEXITCODE -ne 0) { throw 'stopped' } }

    # A step of a restore, in the backup image: in a container that is run, or only created. It
    # reads the backups and changes nothing on this server. The password and the key go to it
    # through the environment, never as an argument.
    function Invoke-Program([string[]]$Step, [switch]$Create) {
        $arguments = @(if ($Create) { 'create' } else { 'run', '--rm' })
        foreach ($name in $given.Keys) {
            [Environment]::SetEnvironmentVariable($name, $given[$name])
            $arguments += '-e', $name
        }
        if (-not $s3) { $arguments += '-v', "${backups}:/destination:ro" }
        $arguments += '--cap-drop', 'ALL', '--cap-add', 'DAC_OVERRIDE', '--security-opt', 'no-new-privileges:true'
        try { Invoke-Docker @arguments $image restore @Step }
        finally { foreach ($name in $given.Keys) { Remove-Setting $name } }
    }

    # Compose while the data is not back, in the install folder.
    function Invoke-Compose { Invoke-Docker compose --env-file $unfinished --profile restore @args }

    # The Ternakdata version an image was built with, or nothing when it is not here.
    function Get-ImageVersion([string]$Name) {
        foreach ($line in (Invoke-Docker image inspect --format '{{range .Config.Env}}{{println .}}{{end}}' $Name 2>$null)) {
            if ($line -match '^TERNAKDATA_VERSION=(.*)') { return $Matches[1] }
        }
    }

    # Whether an image is here. One of Ternakdata must be of the backup's version.
    function Test-Ready([string]$Name) {
        if ($Name.StartsWith("$registry/")) { return (Get-ImageVersion $Name) -eq $version }
        Invoke-Docker image inspect $Name *> $null
        $LASTEXITCODE -eq 0
    }

    # Whether a container can listen there: nothing when it can, else why not.
    function Test-Listen([string]$Address, [string]$Port) {
        if ($ports -contains $Port) { return 'it was given twice' }
        $said = @(Invoke-Docker run --rm -p "${Address}:${Port}:1" --entrypoint true $image 2>&1 | ForEach-Object { "$_" })
        if ($LASTEXITCODE -eq 0) { return $null }
        # The end of Docker's long message, such as "port is already allocated".
        ($said -match 'Error response from daemon: ' -replace '^.*: ') -join ' '
    }

    # --- However this ends ------------------------------------------------------------------------

    function Show-CleanUp {
        Write-Host "  cd `"$dir`"; docker compose --env-file $unfinished --profile restore down -v"
        Write-Host "  cd ..; Remove-Item -Recurse -Force `"$dir`""
    }

    # Removes what this run made. There was no volume or container of this project before, and the
    # folder was empty or not there. $true when all of it is gone.
    function Remove-Restored {
        try {
            $left = @(Invoke-Docker ps -aq --filter "label=com.docker.compose.project=$project")
            if ($LASTEXITCODE -ne 0) { return $false }
            if ($left) {
                Invoke-Docker rm -f @left *> $null
                if ($LASTEXITCODE -ne 0) { return $false }
            }
            if (Test-Path -LiteralPath ([IO.Path]::Combine($dir, $unfinished))) {
                Invoke-Compose down -v --remove-orphans *> $null
                if ($LASTEXITCODE -ne 0) { return $false }
            }
            Get-ChildItem -LiteralPath $dir -Force | Remove-Item -Recurse -Force
            # Windows does not remove the folder that one is in.
            Pop-Location
            $state.Inside = $false
            if ($state.Made) { Remove-Item -LiteralPath $dir -Force }
            $true
        } catch { $false }
    }

    $environment = [Environment]::GetEnvironmentVariables()
    $encoding = [Console]::OutputEncoding
    try {
        # Those of this shell are of another project.
        foreach ($name in 'COMPOSE_FILE', 'COMPOSE_PATH_SEPARATOR', 'COMPOSE_ENV_FILES', 'COMPOSE_PROFILES') {
            Remove-Setting $name
        }
        # What docker says, such as the names of broken tables, is UTF-8.
        try { [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false } catch { $null = $_ }

        if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
            throw 'Docker is not installed. Install Docker Desktop or Docker Engine: https://docs.docker.com/get-docker/'
        }
        Invoke-Docker info *> $null
        if ($LASTEXITCODE -ne 0) {
            throw 'Docker is installed but not running (or you may not use it). Start Docker and run this again.'
        }
        $installed = "$(Invoke-Docker compose version --short 2>$null)".Trim()
        if ($LASTEXITCODE -ne 0 -or $installed -notmatch '(\d+)\.(\d+)\.(\d+)') {
            throw 'Docker Compose v2 is missing: https://docs.docker.com/compose/install/'
        }
        if ([version]"$($Matches[1]).$($Matches[2]).$($Matches[3])" -lt $composeMin) {
            throw "Docker Compose $installed is too old: $composeMin or later is needed. Update Docker: https://docs.docker.com/compose/install/"
        }

        Write-Host 'Restores Ternakdata from a backup. Turn the old server off first: it would go on running the same jobs.'

        # --- The folders and the password ---

        $dir = $env:TERNAKDATA_FOLDER
        if (-not $dir) { $dir = Read-Answer 'Install folder' '.\ternakdata' }
        $dir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($dir)
        if (Test-Path -LiteralPath ([IO.Path]::Combine($dir, $unfinished))) {
            Write-Host "A restore into $dir stopped halfway. Remove what it left, then run this again:"
            Show-CleanUp
            throw 'stopped'
        }
        if ((Test-Path -LiteralPath $dir) -and
            (-not (Test-Path -LiteralPath $dir -PathType Container) -or @(Get-ChildItem -LiteralPath $dir -Force).Count)) {
            throw "$dir is not empty. Restore into a new folder."
        }

        $backups = $env:BACKUP_FOLDER
        $s3 = [bool](-join ('ENDPOINT', 'BUCKET', 'FOLDER', 'ACCESS_KEY', 'SECRET_KEY' |
                    ForEach-Object { [Environment]::GetEnvironmentVariable("BACKUP_S3_$_") }))
        if ($backups -and $s3) {
            throw 'BACKUP_FOLDER and BACKUP_S3_ variables are both set. Backups are in one place: unset the others.'
        }
        if (-not $backups -and -not $s3) {
            if (-not $interactive) {
                throw 'There is no terminal to ask on: set BACKUP_FOLDER to the folder of the backups, or the BACKUP_S3_ variables for S3 storage.'
            }
            Write-Host 'The backups are in: 1) a folder  2) S3 storage'
            do { $where = Read-Answer 'Where' '1' } until ($where -eq '1' -or $where -eq '2')
            $s3 = $where -eq '2'
        }

        # $given: what the program in the backup image gets in its environment. $place: where the
        # backups are, for the report.
        if (-not $s3) {
            if (-not $backups) { $backups = Read-Answer 'Folder of the backups' '' }
            $full = if ($backups) { $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($backups) }
            if (-not $full -or -not (Test-Path -LiteralPath $full -PathType Container)) {
                throw "There is no folder $backups. If it is on another disk, attach it."
            }
            # As Docker and .env take it on Windows too: D:/backups.
            $backups = $full.Replace('\', '/')
            $given = [ordered]@{ BACKUP_FOLDER = $backups }
            $place = $backups
        } else {
            $endpoint = Get-Setting BACKUP_S3_ENDPOINT 'Address of the S3 storage, such as https://s3.eu-central-1.amazonaws.com'
            $bucket = Get-Setting BACKUP_S3_BUCKET 'Bucket'
            $folder = $env:BACKUP_S3_FOLDER
            if (-not $folder) { $folder = Read-Answer 'Folder in the bucket (empty for none)' '' }
            $given = [ordered]@{
                BACKUP_S3_ENDPOINT    = $endpoint
                BACKUP_S3_BUCKET      = $bucket
                BACKUP_S3_FOLDER      = $folder
                AWS_ACCESS_KEY_ID     = Get-Setting BACKUP_S3_ACCESS_KEY 'Access key (not shown)' -Secret
                AWS_SECRET_ACCESS_KEY = Get-Setting BACKUP_S3_SECRET_KEY 'Secret key (not shown)' -Secret
            }
            $place = @($endpoint.TrimEnd('/'), $bucket, "$folder".Trim('/')) -ne '' -join '/'
        }

        $image = "$registry/backup:$(if ($env:TERNAKDATA_IMAGE_TAG) { $env:TERNAKDATA_IMAGE_TAG } else { 'latest' })"
        # A local one was built here.
        if ((Get-ImageVersion $image) -notlike 'local*') {
            Write-Host 'Downloading the program that reads backups...'
            $problem = Invoke-Docker pull --quiet $image 2>&1 | ForEach-Object { "$_" }
            if ($LASTEXITCODE -ne 0 -and -not (Get-ImageVersion $image)) { throw "Cannot download ${image}: $problem" }
        }

        while ($true) {
            $password = $env:BACKUP_RECOVERY_PASSWORD
            if (-not $password) {
                if (-not $interactive) { throw 'There is no terminal to ask on: set BACKUP_RECOVERY_PASSWORD.' }
                $password = Read-Secret 'Recovery password (not shown)'
                if (-not $password) { throw 'Without the recovery password no backup can be read.' }
            }
            $given['RESTIC_PASSWORD'] = $password
            $list = @(Invoke-Program list)
            if ($LASTEXITCODE -eq 0) { break }
            # 3: another password, which the program has said.
            if ($LASTEXITCODE -ne 3 -or $env:BACKUP_RECOVERY_PASSWORD) {
                if ($s3 -and $LASTEXITCODE -ne 3) {
                    Write-Host 'In a restore, those settings are the answers above, or the variables of these names.'
                }
                throw 'stopped'
            }
        }

        # --- The backup ---

        $choice = if ($env:TERNAKDATA_BACKUP) { $env:TERNAKDATA_BACKUP } else { 'newest' }
        if (-not $env:TERNAKDATA_BACKUP -and $interactive) {
            Write-Host ''
            Write-Host "     $($list[0])"
            for ($number = 1; $number -lt $list.Count; $number++) { Write-Host ('{0,3}  {1}' -f $number, $list[$number]) }
            Write-Host ''
            $choice = $answer = Read-Answer 'Which backup' '1'
            if ($answer -match '^\d+$') {
                if ([double]$answer -lt 1 -or [double]$answer -ge $list.Count) { throw "There is no backup $answer in the list." }
                # By its time: a backup made meanwhile moves the numbers.
                $choice = $list[[int]$answer].Substring(0, 23)
            }
        }
        $facts = @(Invoke-Program look, $choice)
        Assert-Docker
        function Get-Fact([string]$What) {
            foreach ($line in $facts) { if ($line.StartsWith("$What ")) { $line.Substring($What.Length + 1) } }
        }
        $id = Get-Fact id
        $time = Get-Fact time
        $version = Get-Fact version
        $tag = Get-Fact tag
        $project = if ($env:COMPOSE_PROJECT_NAME) { $env:COMPOSE_PROJECT_NAME } else { Get-Fact project }
        # Images built here may have another tag than on the old server.
        if ($version -like 'local*' -and $env:TERNAKDATA_IMAGE_TAG) { $tag = $env:TERNAKDATA_IMAGE_TAG }
        Write-Host "Backup of $time, Ternakdata $version"

        $revoke = $env:TERNAKDATA_REVOKE_TOKENS
        if (-not $revoke -and (Read-Answer 'Revoke every service account token (tdk_...)? What uses them then needs new ones (y/n)' 'n') -like 'y*') {
            $revoke = '1'
        }
        $revoke = $revoke -eq '1'

        # --- This server ---

        $held = @(Invoke-Docker volume ls --quiet --filter "label=com.docker.compose.project=$project"; Assert-Docker
            Invoke-Docker volume ls --quiet --filter "name=^${project}_"; Assert-Docker
            Invoke-Docker ps --all --filter "label=com.docker.compose.project=$project" --format '{{.Names}}'; Assert-Docker)
        # Environments hold packages, no data. `docker compose down -v` leaves them, as the
        # orchestrator made them. It uses them again, or removes them.
        $environments = @(Invoke-Docker volume ls --quiet --filter label=ternakdata.environment; Assert-Docker)
        $held = @($held | Where-Object { $_ -notin $environments })
        if ($held) {
            throw "This server already has volumes or containers of the compose project $project, so a restore could overwrite data: $(($held | Sort-Object -Unique) -join ' ')"
        }

        # What .env gets instead of what the old server had.
        $changes = @("TERNAKDATA_IMAGE_TAG=$tag")
        if ($env:COMPOSE_PROJECT_NAME) { $changes += "COMPOSE_PROJECT_NAME=$project" }
        Remove-Setting 'TERNAKDATA_IMAGE_TAG'
        Remove-Setting 'COMPOSE_PROJECT_NAME'

        Write-Host 'Checking the ports...'
        $ports = @()
        $console = ''
        foreach ($line in @(Get-Fact address)) {
            $oldPort, $oldAddress, $portName, $addressName = $line -split ' '
            $port = $oldPort
            $address = $oldAddress
            if ($portName -ne '-') {
                $answer = [Environment]::GetEnvironmentVariable($portName)
                if ($answer) { $port = $answer }
                Remove-Setting $portName
            }
            if ($addressName -ne '-') {
                $answer = [Environment]::GetEnvironmentVariable($addressName)
                if ($answer) { $address = $answer }
                Remove-Setting $addressName
            }
            while ($true) {
                $problem = Test-Listen $address $port
                if ($null -eq $problem) { break }
                $name = if ($problem -like '*assign requested address*') { $addressName } else { $portName }
                $problem = "Nothing can listen on $address, port ${port}: $problem"
                if ($name -eq '-') { throw "$problem. Free the port." }
                if (-not $interactive) { throw "$problem. Set another $name." }
                Write-Host $problem
                if ($name -eq $addressName) {
                    $address = Read-Answer "Another address ($name)" '127.0.0.1'
                } else {
                    $port = Read-Answer "Another port ($name)" ([int]$port + 1)
                }
            }
            $ports += $port
            if ($port -ne $oldPort) { $changes += "$portName=$port" }
            if ($address -ne $oldAddress) { $changes += "$addressName=$address" }
            if ($portName -eq 'CONTROL_PLANE_PORT') {
                $console = if ($address -eq '0.0.0.0') { "127.0.0.1:$port" } else { "${address}:$port" }
            }
        }

        # --- From here on something is written ---

        if (-not (Test-Path -LiteralPath $dir)) {
            # As restore.sh: the folder that holds it must be there.
            $parent = Split-Path -Parent $dir
            if ($parent -and -not (Test-Path -LiteralPath $parent)) { throw "There is no folder $parent." }
            $null = New-Item -ItemType Directory -Path $dir
            $state.Made = $true
        }
        Push-Location -LiteralPath $dir
        $state.Inside = $true
        $state.Stage = 'restoring'
        $state.Container = "$(Invoke-Program -Create (@('install', $id) + $changes))".Trim()
        Assert-Docker
        Invoke-Docker start --attach $state.Container | Out-Host
        Assert-Docker
        Invoke-Docker cp "$($state.Container):/restored/." $dir | Out-Null
        Assert-Docker
        Invoke-Docker rm $state.Container | Out-Null
        Assert-Docker
        $state.Container = ''
        # What this shell has set, such as the answers above, comes before .env for compose.
        foreach ($line in [IO.File]::ReadAllLines([IO.Path]::Combine($dir, $unfinished))) {
            if ($line -match '^([A-Za-z_]\w*)=') { Remove-Setting $Matches[1] }
        }

        Write-Host "Looking for the images of version $version, and downloading what is not here (this can take a few minutes)..."
        # Not with compose's pull: it replaces images that were built here and are tagged latest.
        $names = @(Invoke-Compose config --images)
        Assert-Docker
        foreach ($name in ($names | Sort-Object -Unique)) {
            if (Test-Ready $name) { continue }
            # No registry has a local version of Ternakdata.
            if (-not ($name.StartsWith("$registry/") -and $version -like 'local*')) {
                Invoke-Docker pull $name | Out-Host
                if ($LASTEXITCODE -eq 0 -and (Test-Ready $name)) { continue }
            }
            Get-Fact build | ForEach-Object { Write-Host $_ }
            $found = Get-ImageVersion $name
            throw "This server has no image $name of version $version$(if ($found) { ", but one of $found" })."
        }
        if ($version -like 'local*') { Write-Host "The images that were built on this server as $version are used." }

        Invoke-Compose run --rm -T restore restore data $id | Out-Host
        Assert-Docker
        Write-Host 'Ending what the old server had going...'
        $option = @(if ($revoke) { '--revoke-tokens' })
        Invoke-Compose run --rm -T control-plane-migrate python -m control_plane.restore @option | Out-Host
        Assert-Docker

        Move-Item -LiteralPath ([IO.Path]::Combine($dir, $unfinished)) -Destination ([IO.Path]::Combine($dir, '.env'))
        $state.Stage = 'starting'
        Write-Host 'Starting Ternakdata without the orchestrator...'
        # Compose 2.23 cannot do this with --scale orchestrator=0.
        $services = @(Invoke-Docker compose config --services) -ne 'orchestrator'
        Assert-Docker
        Invoke-Docker compose up -d @services | Out-Host
        Assert-Docker
        # Not every service: one that ends when its work is done, as an example has, fails a --wait.
        Invoke-Docker compose up -d --wait control-plane lakekeeper spark-connect | Out-Host
        Assert-Docker

        $state.Stage = 'checking'
        Write-Host 'Looking for broken tables, views and volumes...'
        # What is broken, a line each. Whatever comes of it, all that the backup held is back.
        $broken = @(Invoke-Docker compose exec -T control-plane python -m control_plane.restore_check) -ne ''
        $checked = $LASTEXITCODE -eq 0

        # --- The report ---

        $tokens = if ($revoke) {
            'All service account tokens are revoked: make new ones for what used them.'
        } else {
            'Service account tokens (tdk_...) keep working, those revoked since the backup too.'
        }
        Write-Host @"

Ternakdata is back as it was at ${time}: http://$console/console/

  Folder   $dir
  Version  $version (TERNAKDATA_IMAGE_TAG=$tag in .env)

No job runs yet: the orchestrator is off, also after a restart of this server. Before you start
it:

  1. Make sure that the old server is off. It would run the same jobs.
  2. Look at the platform. What was changed after the backup is gone, and access that was taken
     away since then is back: take it away again (people, members, groups and grants).
  3. Start the orchestrator:
       cd "$dir"; docker compose up -d
     Schedules go on with their next time. What they missed is not made up for.

People and AI agents must log in again.
$tokens
New backups go to $place too, each day by the schedule in .env. To make one now:
  cd "$dir"; docker compose run --rm backup now

What a backup does not hold, and more: $docs
"@
        if (-not $checked) {
            Write-Host ''
            Write-Host 'Whether tables are broken is not known: the check failed, as said above. Run it again:'
            Write-Host "  cd `"$dir`"; $check"
        } elseif ($broken) {
            Write-Host ''
            Write-Host "These are broken. What to do: $($docs -replace '#.*')#broken-tables"
            $broken | ForEach-Object { Write-Host "  $_" }
        } else {
            Write-Host ''
            Write-Host 'Every table and view has its files, and every volume can be listed.'
        }
        $state.Done = $true
    } catch {
        if ($_.Exception.Message -ne 'stopped') { Write-Host "Error: $($_.Exception.Message)" -ForegroundColor Red }
    } finally {
        # Ctrl+C stops the script, and comes here too. Whatever comes now, it is cleaned up: until
        # that is done, Ctrl+C is a key like any other.
        $asKey = $false
        try { $asKey = [Console]::TreatControlCAsInput; [Console]::TreatControlCAsInput = $true } catch { $null = $_ }
        if ($state.Container) { Invoke-Docker rm -f $state.Container *> $null }
        if (-not $state.Done) {
            switch ($state.Stage) {
                'checks' { Write-Host 'Nothing was changed.' }
                'restoring' {
                    Write-Host ''
                    Write-Host 'The restore did not finish. Removing what it put back...'
                    if (Remove-Restored) {
                        Write-Host 'This server is as it was before. Run the restore again when the cause is gone.'
                    } else {
                        Write-Host 'Something is left. Remove it before you run the restore again:'
                        Show-CleanUp
                    }
                }
                'starting' {
                    Write-Host ''
                    Write-Host 'All data is back, but Ternakdata did not start. See what failed:'
                    Write-Host "  cd `"$dir`"; docker compose logs"
                    Write-Host "Then start it without the orchestrator, and go on as in ${docs}:"
                    Write-Host "  docker compose up -d $services"
                    Write-Host 'And look for broken tables:'
                    Write-Host "  $check"
                }
                'checking' {
                    Write-Host ''
                    Write-Host "All data is back, and Ternakdata runs without the orchestrator: http://$console/console/"
                    Write-Host 'Only the look for broken tables was stopped. Start it again:'
                    Write-Host "  cd `"$dir`"; $check"
                    Write-Host "Then go on as in $docs"
                }
            }
        }
        if ($state.Inside) { Pop-Location }
        foreach ($name in @([Environment]::GetEnvironmentVariables().Keys)) {
            if (-not $environment.Contains($name)) { Remove-Setting $name }
        }
        # Only what changed: setting a variable that was empty would remove it.
        foreach ($name in $environment.Keys) {
            if ([Environment]::GetEnvironmentVariable($name) -cne $environment[$name]) {
                [Environment]::SetEnvironmentVariable($name, $environment[$name])
            }
        }
        try { [Console]::OutputEncoding = $encoding } catch { $null = $_ }
        try { [Console]::TreatControlCAsInput = $asKey } catch { $null = $_ }
    }

    # Run as a file, it says so to what ran it. Through `iex` there is no file, and no `exit`,
    # which would close the window.
    if (-not $state.Done -and $PSCommandPath) { exit 1 }
}
