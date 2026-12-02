param(
    [Parameter(Mandatory=$true)][string]$SourceDirectory,
    [Parameter(Mandatory=$true)][ValidatePattern('^S-1-(\d+-)*\d+$')][string]$UserSid,
    [string]$SetupResult = ''
)
$ErrorActionPreference = 'Stop'
$setup = @{ok=$false; message=''}
$registeredNames = @()
try {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    if (-not ([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'The one-time RGB bridge setup requires administrator approval.'
    }
    # Code and receipts live under Program Files, never under the writable repo.
    $installRoot = Join-Path $env:ProgramFiles 'Nova RGB Bridge'
    $statusRoot = Join-Path $installRoot 'status'
    foreach ($target in @($installRoot,$statusRoot)) {
        if (Test-Path -LiteralPath $target) {
            if ((Get-Item -LiteralPath $target -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw 'The RGB bridge destination must not be a junction or symbolic link.'
            }
        } else { New-Item -ItemType Directory -Path $target | Out-Null }
        $acl = [Security.AccessControl.DirectorySecurity]::new()
        $acl.SetAccessRuleProtection($true,$false)
        $acl.SetOwner([Security.Principal.SecurityIdentifier]::new('S-1-5-32-544'))
        foreach ($entry in @(@('S-1-5-18','FullControl'),@('S-1-5-32-544','FullControl'),@('S-1-5-32-545','ReadAndExecute'))) {
            $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
                [Security.Principal.SecurityIdentifier]::new($entry[0]), $entry[1],
                'ContainerInherit,ObjectInherit','None','Allow'))
        }
        Set-Acl -LiteralPath $target -AclObject $acl
    }
    $adapter = Join-Path $installRoot 'set_gcc_lighting.ps1'
    # Recreate only our fixed files: never write through an existing link.
    foreach ($oldFile in @($adapter,(Join-Path $installRoot 'installation.json'),
                           (Join-Path $statusRoot 'white.json'),(Join-Path $statusRoot 'aorus.json'),(Join-Path $statusRoot 'off.json'))) {
        if (Test-Path -LiteralPath $oldFile) {
            if ((Get-Item -LiteralPath $oldFile -Force).PSIsContainer) { throw 'An RGB bridge file path is a directory.' }
            if (-not [IO.Path]::GetFullPath($oldFile).StartsWith([IO.Path]::GetFullPath($installRoot) + '\',[StringComparison]::OrdinalIgnoreCase)) {
                throw 'The RGB bridge file is outside its installation directory.'
            }
            Remove-Item -LiteralPath $oldFile -Force
        }
    }
    Copy-Item -LiteralPath (Join-Path $SourceDirectory 'set_gcc_lighting.ps1') -Destination $adapter -Force
    # Reapply inherited read-only permissions if an earlier file already existed.
    $fileAcl = [Security.AccessControl.FileSecurity]::new()
    $fileAcl.SetAccessRuleProtection($true,$false)
    $fileAcl.SetOwner([Security.Principal.SecurityIdentifier]::new('S-1-5-32-544'))
    foreach ($entry in @(@('S-1-5-18','FullControl'),@('S-1-5-32-544','FullControl'),@('S-1-5-32-545','ReadAndExecute'))) {
        $fileAcl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
            [Security.Principal.SecurityIdentifier]::new($entry[0]), $entry[1], 'Allow'))
    }
    Set-Acl -LiteralPath $adapter -AclObject $fileAcl
    $powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $principal = New-ScheduledTaskPrincipal -UserId $UserSid -LogonType Interactive -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -MultipleInstances IgnoreNew
    $service = New-Object -ComObject 'Schedule.Service'
    $service.Connect()
    $folder = $service.GetFolder('\')
    $tasks = @{}
    foreach ($preset in @(@('white',1,'white'),@('aorus',2,'aorus'),@('lights off',5,'off'))) {
        $mode,$number,$key = $preset
        $taskName = "Nova RGB $UserSid preset $number"
        $resultPath = Join-Path $statusRoot "$key.json"
        $loader = "& ([scriptblock]::Create([IO.File]::ReadAllText('" + $adapter.Replace("'","''") +
            "'))) -Mode '" + $mode + "' -ResultPath '" + $resultPath.Replace("'","''") + "' -BridgeRun"
        $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($loader))
        $arguments = "-NoProfile -NonInteractive -WindowStyle Hidden -STA -EncodedCommand $encoded"
        $action = New-ScheduledTaskAction -Execute $powershell -Argument $arguments -WorkingDirectory $installRoot
        Register-ScheduledTask -TaskName $taskName -Action $action -Principal $principal -Settings $settings `
            -Description "Nova RGB only: select saved lighting preset $number ($mode), verify it, and minimize GCC." -Force | Out-Null
        $registeredNames += $taskName
        # The unelevated user may read/run each fixed task, but cannot rewrite
        # its action or ACL. Ownership is Administrators, not the caller SID.
        $registered = $folder.GetTask($taskName)
        $registered.SetSecurityDescriptor("O:BAG:BAD:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;GRGX;;;$UserSid)",16)
        $tasks[$mode] = $taskName
    }
    $manifest = @{protocol=1; user_sid=$UserSid; tasks=$tasks;
        adapter_sha256=(Get-FileHash -LiteralPath $adapter -Algorithm SHA256).Hash.ToLowerInvariant()}
    $manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $installRoot 'installation.json') -Encoding UTF8
    $setup = @{ok=$true; message='Installed three fixed RGB preset tasks. Future preset commands need no UAC prompt.'; root=$installRoot; tasks=$tasks}
} catch {
    $setup.message=$_.Exception.Message
    foreach ($registeredName in $registeredNames) {
        Unregister-ScheduledTask -TaskName $registeredName -Confirm:$false -ErrorAction SilentlyContinue
    }
}
$json = $setup | ConvertTo-Json -Depth 4 -Compress
if ($SetupResult) { [IO.File]::WriteAllText($SetupResult,$json,[Text.Encoding]::UTF8) }
$json
if (-not $setup.ok) { exit 1 }
