param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^\d{8}-\d{6}-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$')]
    [string]$ReportId,
    [string]$NameBase64,
    [ValidateSet('EP','FEP','PP','盐雾','水溶模胶纸老化跌落','部门申请表')][string]$Stage = 'EP',
    [switch]$Reopen,
    [switch]$ResolveOnly,
    [switch]$SaveOnly,
    [switch]$PickSource,
    [switch]$ReadOnlyPreview,
    [switch]$ReportDirectory,
    [ValidatePattern('^[a-f0-9]{64}$')][string]$ExpectedDigest
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
if ([Diagnostics.Process]::GetCurrentProcess().SessionId -eq 0) {
    @{ status = 'desktop-unavailable' } | ConvertTo-Json -Compress
    exit 0
}
$directory = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'EP测试报告'
if ($ReportDirectory) {
    @{ status = 'directory'; path = $directory } | ConvertTo-Json -Compress
    exit 0
}
. (Join-Path $PSScriptRoot 'qa-ep-file.ps1')
if ($PickSource) {
    Add-Type -AssemblyName System.Windows.Forms
    $picker = New-Object Windows.Forms.OpenFileDialog
    $owner = New-Object Windows.Forms.Form
    try {
        $picker.Filter = 'WPS / Excel (*.xlsx)|*.xlsx'
        $picker.InitialDirectory = $directory
        $picker.Title = '选择已经保存的全面测试表格'
        $owner.TopMost = $true
        if ($picker.ShowDialog($owner) -ne 'OK') {
            @{ status = 'cancelled' } | ConvertTo-Json -Compress
        } else {
            $path = $picker.FileName
            $existing = Find-EpWorkbookId $directory $path
            @{ status = 'selected'; path = $path; id = $existing } | ConvertTo-Json -Compress
        }
    } finally { $picker.Dispose(); $owner.Dispose() }
    exit 0
}
$data = if (-not $Reopen) { ,([Convert]::FromBase64String([Console]::In.ReadToEnd())) }
$documentName = if ($NameBase64) { [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($NameBase64)) }
$target = Resolve-EpWorkbookFile -Directory $directory -ReportId $ReportId -DefaultName ("EP全面测试报告-" + $ReportId + ".xlsx") -DocumentName $documentName -Data $data -Reopen:$Reopen -Stage $Stage
if (-not [IO.File]::Exists($target)) {
    @{ status = 'missing'; path = $target; directory = $directory } | ConvertTo-Json -Compress
    exit 0
}
if ($ResolveOnly -or $SaveOnly) {
    @{ status = 'saved'; path = $target; directory = $directory } | ConvertTo-Json -Compress
    exit 0
}

if ($ReadOnlyPreview) {
    $previewDir = Join-Path ([IO.Path]::GetTempPath()) ('RR-QA-Preview\' + [guid]::NewGuid().ToString())
    [void][IO.Directory]::CreateDirectory($previewDir)
    $preview = Join-Path $previewDir ('只读预览-' + [guid]::NewGuid().ToString('N').Substring(0, 8) + '-' + [IO.Path]::GetFileName($target))
    [IO.File]::Copy($target, $preview)
    if ($ExpectedDigest -and (Get-FileHash -LiteralPath $preview -Algorithm SHA256).Hash -ne $ExpectedDigest) {
        [IO.File]::Delete($preview)
        [IO.Directory]::Delete($previewDir)
        @{ status = 'changed' } | ConvertTo-Json -Compress
        exit 0
    }
    [IO.File]::SetAttributes($preview, [IO.FileAttributes]::ReadOnly)
    $target = $preview
}

function Get-WpsSpreadsheetExe {
    $running = Get-Process -Name et -ErrorAction SilentlyContinue |
        Where-Object { $_.SessionId -eq [Diagnostics.Process]::GetCurrentProcess().SessionId -and $_.Path } |
        Select-Object -First 1 -ExpandProperty Path
    if ($running) { return $running }
    # Some WPS versions register wps.exe for sheets and keep et.exe next to it.
    $sheetCommand = Get-Item -LiteralPath 'Registry::HKEY_CLASSES_ROOT\KET.Sheet.12\shell\open\command' -ErrorAction SilentlyContinue
    if ($sheetCommand -and $sheetCommand.GetValue('') -match '^"([^"]+\.exe)"') {
        $et = Join-Path ([IO.Path]::GetDirectoryName($Matches[1])) 'et.exe'
        if ([IO.File]::Exists($et)) { return $et }
    }
}

function Show-WpsWorkbookWindow($frame) {
    if (-not $frame) { return }
    try {
        Add-Type -Namespace QaEp -Name Window -MemberDefinition @'
[DllImport("user32.dll")] public static extern bool ShowWindowAsync(IntPtr window, int command);
[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr window);
'@
        [void][QaEp.Window]::ShowWindowAsync($frame.MainWindowHandle, 3)
        [void](New-Object -ComObject WScript.Shell).AppActivate($frame.MainWindowTitle)
        [void][QaEp.Window]::SetForegroundWindow($frame.MainWindowHandle)
    } catch { }
}

# Use the desktop file-open path even when WPS's automation object is busy or stale.
try {
    $et = Get-WpsSpreadsheetExe
    if ($et) {
        Start-Process -FilePath $et -ArgumentList ('"' + $target + '"') -WindowStyle Maximized
        $leaf = [IO.Path]::GetFileName($target)
        $status = 'launched'
        for ($attempt = 0; $attempt -lt 20; $attempt++) {
            $frame = Get-Process -Name wps,et -ErrorAction SilentlyContinue |
                Where-Object { $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle.StartsWith($leaf, [StringComparison]::OrdinalIgnoreCase) } |
                Select-Object -First 1
            if ($frame) {
                $status = if ($frame.MainWindowTitle -match '只读|read.only') { 'readonly' } else { 'opened' }
                Show-WpsWorkbookWindow $frame
                break
            }
            Start-Sleep -Milliseconds 250
        }
        @{ status = $status; path = $target } | ConvertTo-Json -Compress
        exit 0
    }
} catch { }

try {
    try { $wps = [Runtime.InteropServices.Marshal]::GetActiveObject('KET.Application') }
    catch { $wps = New-Object -ComObject 'KET.Application' }
    $book = $null
    foreach ($item in $wps.Workbooks) {
        if ($item.FullName -eq $target) { $book = $item; break }
    }
    if ($null -eq $book) { $book = $wps.Workbooks.Open($target, 0, $false) }
    $wps.Visible = $true
    $book.Activate()
    try {
        $wps.WindowState = -4137
        $book.Windows.Item(1).WindowState = -4137
    } catch { }
    try {
        $shell = New-Object -ComObject WScript.Shell
        [void]$shell.AppActivate($book.Name)
        # WPS tabbed editions use a separate top-level frame from the ET COM window.
        $frame = Get-Process -Name wps,et -ErrorAction SilentlyContinue |
            Where-Object { $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle.StartsWith($book.Name) } |
            Select-Object -First 1
        Show-WpsWorkbookWindow $frame
    } catch { }
    $status = if ($book.ReadOnly) { 'readonly' } else { 'opened' }
} catch {
    $status = 'saved'
}
@{ status = $status; path = $target } | ConvertTo-Json -Compress
