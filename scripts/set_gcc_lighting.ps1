param(
    [Parameter(Mandatory=$true)]
    [ValidateSet('white', 'aorus', 'lights off')][string]$Mode,
    [string]$GccDirectory = 'C:\Program Files\GIGABYTE\Control Center'
)
# This adapter is limited to existing RGB presets. No profile file is modified.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

function Result([bool]$ok, [string]$message) {
    @{ok=$ok; message=$message} | ConvertTo-Json -Compress
}

try {
    $map = @{'white'=@(1,'white'); 'aorus'=@(2,'aorus'); 'lights off'=@(5,'off')}
    $number, $label = $map[$Mode]
    [xml]$profiles = Get-Content -LiteralPath (Join-Path $GccDirectory 'RGBMotherboard\index.xml') -Raw
    $expected = @($profiles.ArrayOfICFileInfoIndex.ICFileInfoIndex | Where-Object {
        [int]$_.KeyIndex -eq ($number - 1) -and $_.Description -ieq $label
    })
    if ($expected.Count -ne 1) { throw 'The saved GCC preset number/name no longer matches the configured lighting command.' }
    Add-Type -AssemblyName UIAutomationClient
    Add-Type -AssemblyName UIAutomationTypes
    $scope = [System.Windows.Automation.TreeScope]::Descendants
    $all = [System.Windows.Automation.Condition]::TrueCondition

    function GccWindow {
        $windows = @([System.Windows.Automation.AutomationElement]::RootElement.FindAll(
            [System.Windows.Automation.TreeScope]::Children, $all) | Where-Object {
                $processId = $_.Current.ProcessId
                try {
                    $process = Get-Process -Id $processId -ErrorAction Stop
                    $process.ProcessName -eq 'GCC' -and $_.Current.Name -match 'GIGABYTE|Control Center|GCC'
                } catch { $false }
            })
        if ($windows.Count -eq 1) { return $windows[0] }
        return $null
    }

    $window = GccWindow
    if ($null -eq $window) {
        $launcher = Join-Path $GccDirectory 'LaunchGCC.exe'
        if (-not (Test-Path -LiteralPath $launcher)) { throw 'The GCC launcher was not found.' }
        Start-Process -FilePath $launcher -WorkingDirectory $GccDirectory -WindowStyle Hidden | Out-Null
        $deadline = [DateTime]::UtcNow.AddSeconds(15)
        do {
            Start-Sleep -Milliseconds 300
            $window = GccWindow
        } until ($null -ne $window -or [DateTime]::UtcNow -gt $deadline)
    }
    if ($null -eq $window) { throw 'Open GCC first and dismiss any launch prompts, then try again.' }
    $pattern = $null
    if ($window.TryGetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern, [ref]$pattern)) {
        $pattern.SetWindowVisualState([System.Windows.Automation.WindowVisualState]::Normal)
    }
    $window.SetFocus()

    # Navigate only through an identified RGB Fusion control; never guess coordinates.
    $controls = $window.FindAll($scope, $all)
    $rgb = @($controls | Where-Object { $_.Current.Name -match '^RGB\s*Fusion$' -and -not $_.Current.IsOffscreen })
    if ($rgb.Count -eq 1) {
        $invoke = $null
        if ($rgb[0].TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$invoke)) {
            $invoke.Invoke()
            Start-Sleep -Milliseconds 500
        } else {
            $selection = $null
            if ($rgb[0].TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$selection)) {
                $selection.Select()
                Start-Sleep -Milliseconds 500
            }
        }
    }
    $controls = $window.FindAll($scope, $all)
    $rgbPanels = @($controls | Where-Object {
        -not $_.Current.IsOffscreen -and
        ($_.Current.AutomationId -match 'RGB_Motherboard|RGBMotherboard|RGB_Sync_UI' -or
         $_.Current.ClassName -match 'ucRGB_Motherboard|RGB_Sync_UI')
    })
    if ($rgbPanels.Count -ne 1) { throw 'GCC did not expose one identifiable RGB Fusion panel. Open RGB Fusion; no other settings will be touched.' }
    $profile = @($rgbPanels[0].FindAll($scope, $all) | Where-Object {
        $_.Current.ControlType -eq [System.Windows.Automation.ControlType]::ComboBox -and
        -not $_.Current.IsOffscreen -and
        ($_.Current.AutomationId -match 'profile' -or $_.Current.Name -match '^profile' -or
         [System.Windows.Automation.TreeWalker]::ControlViewWalker.GetParent($_).Current.ClassName -match 'ucProfileComboBox')
    })
    if ($profile.Count -ne 1) { throw 'Open GCC RGB Fusion so its single profile selector is visible; no preset was changed.' }
    $expand = $null
    if ($profile[0].TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$expand)) {
        $expand.Expand()
        Start-Sleep -Milliseconds 200
    }
    $escapedLabel = [regex]::Escape($label)
    $labelPattern = '^(?:(?:Profile\s*)?' + $number + '\s*[:.\-]?\s*)?' + $escapedLabel + '$'
    $candidates = @($profile[0].FindAll($scope, $all) | Where-Object {
        $_.Current.ControlType -eq [System.Windows.Automation.ControlType]::ListItem -and
        $_.Current.Name -imatch $labelPattern
    })
    if ($candidates.Count -ne 1) { throw "GCC did not expose exactly one '$label' preset in its profile selector; nothing else was selected." }
    $select = $null
    if (-not $candidates[0].TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$select)) {
        throw 'GCC does not expose a selectable RGB preset to Windows accessibility.'
    }
    $select.Select()
    if ($null -ne $expand) { $expand.Collapse() }
    Start-Sleep -Milliseconds 300
    # Only invoke an Apply control within the RGB selector's parent panel.
    $panel = [System.Windows.Automation.TreeWalker]::ControlViewWalker.GetParent($profile[0])
    $applyButtons = @($panel.FindAll($scope, $all) | Where-Object {
        $_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button -and
        $_.Current.Name -ieq 'Apply' -and -not $_.Current.IsOffscreen
    })
    if ($applyButtons.Count -eq 1) {
        $apply = $null
        if ($applyButtons[0].TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$apply)) {
            $apply.Invoke()
        }
    }
    $verified = $false
    $deadline = [DateTime]::UtcNow.AddSeconds(5)
    do {
        [xml]$profiles = Get-Content -LiteralPath (Join-Path $GccDirectory 'RGBMotherboard\index.xml') -Raw
        $verified = @($profiles.ArrayOfICFileInfoIndex.ICFileInfoIndex | Where-Object {
            [int]$_.KeyIndex -eq ($number - 1) -and $_.IsSelected -eq 'true'
        }).Count -eq 1
        if (-not $verified) { Start-Sleep -Milliseconds 200 }
    } until ($verified -or [DateTime]::UtcNow -gt $deadline)
    if (-not $verified) { throw "GCC selection was requested, but its saved active profile did not confirm '$label'." }
    Result $true "Selected GCC lighting preset $number, $label."
} catch {
    Result $false $_.Exception.Message
    exit 1
}
