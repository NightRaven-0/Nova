param(
    [Parameter(Mandatory=$true)]
    [ValidateSet('white', 'aorus', 'lights off')][string]$Mode,
    [string]$GccDirectory = 'C:\Program Files\GIGABYTE\Control Center',
    [string]$ResultPath = '',
    [switch]$BridgeRun
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$script:stage = 'verify saved presets'
$script:controls = @()
$script:backgroundError = $null
$script:windowInfo = $null
$script:gccWindows = @()
$script:gccProcesses = @()
$script:controlSnapshot = @()
$script:rgbNavigation = @()
$script:profileDiagnostics = @()
$window = $null
$originalHandle = [IntPtr]::Zero
$wasVisible = $false
$wasMinimized = $false
$presented = $false
$launched = $false
$uiHandle = [IntPtr]::Zero
$success = $false
$windowMinimized = $false
$message = ''
$bridgeMutex = $null
$bridgeLockHeld = $false

function Read-Controls($root) {
    $script:controls = @($root.FindAll([System.Windows.Automation.TreeScope]::Descendants,
                                      [System.Windows.Automation.Condition]::TrueCondition))
    $script:controlSnapshot = @($script:controls | Select-Object -First 180 | ForEach-Object {
        try { @{name=$_.Current.Name; id=$_.Current.AutomationId; class=$_.Current.ClassName;
            type=$_.Current.ControlType.ProgrammaticName; enabled=$_.Current.IsEnabled; offscreen=$_.Current.IsOffscreen} } catch {}
    })
    return $script:controls
}

function Profile-Name($item) {
    $name = $item.Current.Name
    # GCC's item Name is often its .NET data type, while the actual saved
    # profile label is in the child TextBlock.
    if (-not $name -or $name -match '\.ICFileInfoIndex$') {
        $texts = $item.FindAll([System.Windows.Automation.TreeScope]::Descendants,
            [System.Windows.Automation.PropertyCondition]::new(
                [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
                [System.Windows.Automation.ControlType]::Text))
        # Rows also contain an "R" rename glyph. Match the actual label
        # independently instead of joining it into a false name like "aorus r".
        $labels = @($texts | ForEach-Object { $_.Current.Name.Trim().ToLowerInvariant() } |
            Where-Object { $_ -in @('white','aorus','off') } | Select-Object -Unique)
        if ($labels.Count -eq 1) { return $labels[0] }
        $name = ($texts | ForEach-Object { $_.Current.Name }) -join ' '
    }
    return (($name -replace '^\s*(?:(?:Profile|Preset)\s*)?\d+\s*[:.\-]?\s*', '').Trim().ToLowerInvariant())
}

function Find-GccWindow {
    $processes = @(Get-Process -Name GCC -ErrorAction SilentlyContinue)
    $script:gccProcesses = @($processes | ForEach-Object { @{id=$_.Id; session=$_.SessionId; title=$_.MainWindowTitle} })
    $processIds = @($processes | ForEach-Object { $_.Id })
    if (-not $processIds.Count) { return $null }
    $windows = @([NovaGccNative]::Windows() | Where-Object { $_.ProcessId -in $processIds })
    $script:gccWindows = @($windows | ForEach-Object { @{title=$_.Title; area=$_.Area; process_id=$_.ProcessId;
        visible=[NovaGccNative]::IsWindowVisible($_.Handle)} })
    $candidates = @($windows | Where-Object {
        $_.ProcessId -in $processIds -and $_.Title -match 'GIGABYTE|Control\s*Center|GCC' -and
        ($_.Area -gt 10000 -or [NovaGccNative]::IsIconic($_.Handle))
    } | Sort-Object @{Expression={ [NovaGccNative]::IsWindowVisible($_.Handle) }; Descending=$true}, @{Expression='Area'; Descending=$true})
    if (-not $candidates.Count) { return $null }
    return [System.Windows.Automation.AutomationElement]::FromHandle($candidates[0].Handle)
}

function Find-RgbProfile($root) {
    $controls = @(Read-Controls $root)
    $rgb = @($controls | Where-Object {
        $_.Current.IsEnabled -and
        ($_.Current.Name -match '^RGB\s*Fusion$' -or $_.Current.AutomationId -match '^btn_?RGB(Fusion)?$')
    } | Sort-Object @{Expression={ $_.Current.AutomationId -eq '16' }; Descending=$true})
    # GCC exposes RGB Fusion in both navigation and device tiles. Both refer
    # to RGB; prefer its observed navigation ID instead of requiring one match.
    if ($rgb.Count -ge 1) {
        $script:rgbNavigation += @{id=$rgb[0].Current.AutomationId; presented=$presented; action='found RGB button'}
        $pattern = $null
        if ($rgb[0].TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pattern)) {
            $pattern.Invoke()
            $script:rgbNavigation += @{action='invoked RGB button'}
            Start-Sleep -Milliseconds 250
        } elseif ($rgb[0].TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$pattern)) {
            $pattern.Select()
            Start-Sleep -Milliseconds 250
        }
        $controls = @(Read-Controls $root)
    }
    $script:stage = 'find RGB profile selector'
    $combos = @($controls | Where-Object {
        if ($_.Current.ControlType -ne [System.Windows.Automation.ControlType]::ComboBox -or
            -not $_.Current.IsEnabled) { return $false }
        $parent = [System.Windows.Automation.TreeWalker]::ControlViewWalker.GetParent($_)
        $_.Current.AutomationId -match 'profile|profcombo' -or $_.Current.Name -match '^profile' -or
            ($null -ne $parent -and ($parent.Current.ClassName -match '(?:uc)?Prof(?:ile)?ComboBox' -or
                                     $parent.Current.AutomationId -match 'prof(?:ile)?combo'))
    })
    $verified = @()
    foreach ($combo in $combos) {
        $profileDiagnostic = @{id=$combo.Current.AutomationId; parent=([System.Windows.Automation.TreeWalker]::ControlViewWalker.GetParent($combo)).Current.ClassName;
            item_names=@(); count=0; expanded=$false}
        $script:profileDiagnostics += $profileDiagnostic
        $expand = $null
        try {
            if ($combo.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$expand)) {
                $expand.Expand()
                $profileDiagnostic.expanded=$true
                Start-Sleep -Milliseconds 150
            }
            $items = @($combo.FindAll([System.Windows.Automation.TreeScope]::Descendants,
                [System.Windows.Automation.PropertyCondition]::new(
                    [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
                    [System.Windows.Automation.ControlType]::ListItem)))
            $known = @($items | Where-Object { (Profile-Name $_) -in @('white','aorus','off') })
            $profileDiagnostic.count=$items.Count
            $profileDiagnostic.item_names=@($items | ForEach-Object { Profile-Name $_ })
            $distinct = @($known | ForEach-Object { Profile-Name $_ } | Select-Object -Unique)
            if ($distinct.Count -lt 2) { continue }
            $target = @($known | Where-Object { (Profile-Name $_) -eq $script:label })
            if ($target.Count -eq 1) {
                $verified += [pscustomobject]@{Combo=$combo; Item=$target[0]}
            }
        } finally {
            if ($null -ne $expand) { try { $expand.Collapse() } catch {} }
        }
    }
    if ($verified.Count -ne 1) {
        throw 'GCC did not expose one RGB profile selector with the saved white/aorus/off presets.'
    }
    return $verified[0]
}

function Apply-RgbPreset($root) {
    $profile = $null
    $readyDeadline = [DateTime]::UtcNow.AddSeconds(4)
    do {
        try { $profile = Find-RgbProfile $root } catch { $profileError = $_.Exception.Message }
        if ($null -eq $profile) { Start-Sleep -Milliseconds 250 }
    } until ($null -ne $profile -or [DateTime]::UtcNow -ge $readyDeadline)
    if ($null -eq $profile) { throw $profileError }
    $script:stage = 'select RGB preset'
    $select = $null
    if (-not $profile.Item.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$select)) {
        throw 'The verified RGB preset does not expose SelectionItemPattern.'
    }
    # SelectionItemPattern does not require SetFocus on GCC's non-focusable root.
    $select.Select()
    Start-Sleep -Milliseconds 200
    $panel = [System.Windows.Automation.TreeWalker]::ControlViewWalker.GetParent($profile.Combo)
    for ($level = 0; $level -lt 3 -and $null -ne $panel; $level++) {
        $applyButtons = @($panel.FindAll([System.Windows.Automation.TreeScope]::Descendants,
            [System.Windows.Automation.Condition]::TrueCondition) | Where-Object {
                $_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button -and
                ($_.Current.Name -ieq 'Apply' -or $_.Current.AutomationId -match '^btn_?Apply$')
            })
        if ($applyButtons.Count -eq 1) {
            $invoke = $null
            if ($applyButtons[0].TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$invoke)) {
                $invoke.Invoke()
            }
            break
        }
        $panel = [System.Windows.Automation.TreeWalker]::ControlViewWalker.GetParent($panel)
    }
    $script:stage = 'verify active RGB preset'
    $deadline = [DateTime]::UtcNow.AddSeconds(4)
    do {
        [xml]$index = Get-Content -LiteralPath (Join-Path $GccDirectory 'RGBMotherboard\index.xml') -Raw
        $selected = @($index.ArrayOfICFileInfoIndex.ICFileInfoIndex | Where-Object {
            [int]$_.KeyIndex -eq ($script:number - 1) -and $_.IsSelected -eq 'true'
        })
        if ($selected.Count -eq 1) { return }
        Start-Sleep -Milliseconds 200
    } until ([DateTime]::UtcNow -ge $deadline)
    throw "GCC did not confirm preset $script:number, $script:label, as its active RGB profile."
}

try {
    if ($BridgeRun) {
        $script:stage = 'serialize RGB requests'
        $bridgeMutex = [Threading.Mutex]::new($false,'Global\NovaRgbBridge')
        try { $bridgeLockHeld = $bridgeMutex.WaitOne(15000) }
        catch [Threading.AbandonedMutexException] { $bridgeLockHeld = $true }
        if (-not $bridgeLockHeld) { throw 'Another RGB request is still running. Try again shortly.' }
    }
    $map = @{'white'=@(1,'white'); 'aorus'=@(2,'aorus'); 'lights off'=@(5,'off')}
    $script:number, $script:label = $map[$Mode]
    [xml]$index = Get-Content -LiteralPath (Join-Path $GccDirectory 'RGBMotherboard\index.xml') -Raw
    $expected = @($index.ArrayOfICFileInfoIndex.ICFileInfoIndex | Where-Object {
        [int]$_.KeyIndex -eq ($script:number - 1) -and $_.Description -ieq $script:label
    })
    if ($expected.Count -ne 1) { throw 'The saved GCC preset names/numbers no longer match.' }
    Add-Type -AssemblyName UIAutomationClient
    Add-Type -AssemblyName UIAutomationTypes
    Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
public static class NovaGccNative {
 static System.Threading.Timer deadline;
 static NovaGccNative() {
  // UI Automation providers can block indefinitely. An elevated helper must
  // expire itself so it cannot apply a stale voice command minutes later.
  deadline = new System.Threading.Timer(_ => Environment.Exit(124), null, 60000, System.Threading.Timeout.Infinite);
 }
 public class Entry { public IntPtr Handle; public uint ProcessId; public string Title; public long Area; }
 public delegate bool EnumCallback(IntPtr hwnd, IntPtr extra);
 [StructLayout(LayoutKind.Sequential)] public struct Rect { public int Left,Top,Right,Bottom; }
 [DllImport("user32.dll")] static extern bool EnumWindows(EnumCallback callback, IntPtr extra);
 [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
 [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr hwnd, StringBuilder text, int count);
 [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr hwnd, out Rect rect);
 [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hwnd);
 [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hwnd);
 [DllImport("user32.dll")] public static extern bool ShowWindowAsync(IntPtr hwnd, int command);
 [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hwnd, uint message, IntPtr wparam, IntPtr lparam);
 [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hwnd);
 [DllImport("kernel32.dll")] static extern IntPtr OpenProcess(uint access, bool inherit, uint processId);
 [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
 [DllImport("advapi32.dll")] static extern bool OpenProcessToken(IntPtr process, uint access, out IntPtr token);
 [DllImport("advapi32.dll")] static extern bool GetTokenInformation(IntPtr token, int kind, out int value, int size, out int returned);
 public static int Elevation(uint processId) {
  IntPtr process = OpenProcess(0x1000, false, processId), token = IntPtr.Zero;
  try {
   if (process == IntPtr.Zero || !OpenProcessToken(process, 8, out token)) return -1;
   int value, returned;
   return GetTokenInformation(token, 20, out value, 4, out returned) ? value : -1;
  } finally { if (token != IntPtr.Zero) CloseHandle(token); if (process != IntPtr.Zero) CloseHandle(process); }
 }
 public static Entry[] Windows() {
  var result = new List<Entry>();
  EnumWindows((hwnd, extra) => {
   uint pid; Rect rect; var text = new StringBuilder(512);
   GetWindowThreadProcessId(hwnd, out pid); GetWindowText(hwnd, text, text.Capacity); GetWindowRect(hwnd, out rect);
   result.Add(new Entry { Handle=hwnd, ProcessId=pid, Title=text.ToString(), Area=Math.Max(0L,(long)(rect.Right-rect.Left)*(rect.Bottom-rect.Top)) });
   return true;
  }, IntPtr.Zero);
  return result.ToArray();
 }
}
'@
    $originalHandle = [NovaGccNative]::GetForegroundWindow()
    $script:stage = 'find existing GCC window'
    $window = Find-GccWindow
    if ($null -ne $window) {
        $gccElevation = [NovaGccNative]::Elevation([uint32]$window.Current.ProcessId)
        $novaElevation = [NovaGccNative]::Elevation([uint32]$PID)
        $script:windowInfo = @{name=$window.Current.Name; class=$window.Current.ClassName; hwnd=$window.Current.NativeWindowHandle;
            process_id=$window.Current.ProcessId; gcc_elevated=$gccElevation; adapter_elevated=$novaElevation}
        if ($gccElevation -eq 1 -and $novaElevation -eq 0) {
            $script:stage = 'check GCC privileges'
            throw 'GCC is running as administrator, but Nova is not. Start Nova as administrator to control its RGB presets.'
        }
        $hwnd = [IntPtr]$window.Current.NativeWindowHandle
        $uiHandle = $hwnd
        $wasVisible = [NovaGccNative]::IsWindowVisible($hwnd)
        $wasMinimized = [NovaGccNative]::IsIconic($hwnd)
    }
    if (-not $success) {
        $script:stage = 'temporarily show GCC'
        # GCC hides WPF content when returning to its tray. ShowWindow alone
        # changes the HWND without realizing that content or its profile rows.
        # Its own launcher restores the actual application view.
        if (-not $success) {
            $launcher = Join-Path $GccDirectory 'LaunchGCC.exe'
            if (-not (Test-Path -LiteralPath $launcher)) { throw 'The GCC launcher was not found.' }
            Start-Process -FilePath $launcher -WorkingDirectory $GccDirectory -WindowStyle Hidden | Out-Null
            $launched = $true
            $deadline = [DateTime]::UtcNow.AddSeconds(12)
            do {
                Start-Sleep -Milliseconds 300
                $window = Find-GccWindow
            } until (($null -ne $window -and -not $window.Current.IsOffscreen) -or [DateTime]::UtcNow -ge $deadline)
        }
        if ($null -eq $window) { throw 'GCC has no controllable window. Open it once and dismiss any launch prompts.' }
        $uiHandle = [IntPtr]$window.Current.NativeWindowHandle
        $presented = $true
        $hwnd = [IntPtr]$window.Current.NativeWindowHandle
        [NovaGccNative]::ShowWindowAsync($hwnd, 9) | Out-Null
        [NovaGccNative]::SetForegroundWindow($hwnd) | Out-Null
        Start-Sleep -Milliseconds 400
        $window = Find-GccWindow
        Apply-RgbPreset $window
        $success = $true
    }
    $message = "Selected GCC lighting preset $script:number, $script:label."
} catch {
    $message = $_.Exception.Message
} finally {
    if (($presented -or $launched) -and $uiHandle -ne [IntPtr]::Zero) {
        $hwnd = $uiHandle
        if ($success) {
            [NovaGccNative]::ShowWindowAsync($hwnd, 6) | Out-Null
            $minimizeDeadline = [DateTime]::UtcNow.AddSeconds(2)
            do {
                $windowMinimized = [NovaGccNative]::IsIconic($hwnd) -or -not [NovaGccNative]::IsWindowVisible($hwnd)
                if (-not $windowMinimized) { Start-Sleep -Milliseconds 100 }
            } until ($windowMinimized -or [DateTime]::UtcNow -ge $minimizeDeadline)
            if ($windowMinimized) { $message += ' GCC minimized.' }
            else { $message += " GCC didn't confirm minimizing its window." }
        } elseif ($wasMinimized) {
            [NovaGccNative]::ShowWindowAsync($hwnd, 6) | Out-Null
        } elseif (-not $wasVisible) {
            # Normal window close, returning GCC to its usual tray behavior.
            [NovaGccNative]::PostMessage($hwnd, 0x10, [IntPtr]::Zero, [IntPtr]::Zero) | Out-Null
        }
        if ($originalHandle -ne [IntPtr]::Zero -and $originalHandle -ne $hwnd) {
            [NovaGccNative]::SetForegroundWindow($originalHandle) | Out-Null
        }
    }
}
$diagnostics = $script:controlSnapshot
if ($bridgeLockHeld) { $bridgeMutex.ReleaseMutex() }
if ($null -ne $bridgeMutex) { $bridgeMutex.Dispose() }
$resultJson = @{ok=$success; message=$message; mode=$Mode; run_id=[Guid]::NewGuid().ToString('N'); stage=$script:stage; background_error=$script:backgroundError;
  temporary_ui=$presented; window_minimized=$windowMinimized; window=$script:windowInfo; controls=$diagnostics; gcc_windows=$script:gccWindows;
  gcc_processes=$script:gccProcesses; rgb_navigation=$script:rgbNavigation; profiles=$script:profileDiagnostics;
  adapter_session=(Get-Process -Id $PID).SessionId} | ConvertTo-Json -Depth 5 -Compress
if ($ResultPath) { [IO.File]::WriteAllText($ResultPath, $resultJson, [Text.Encoding]::UTF8) }
$resultJson
if (-not $success) { exit 1 }
