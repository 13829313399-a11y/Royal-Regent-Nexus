function Get-EpWorkingPath {
    param([string]$Directory, [string]$RelativePath)
    $segments = $RelativePath.Replace('\', '/').Split('/')
    if ($segments.Count -ne 1 -and ($segments.Count -ne 4 -or
        $segments[0] -notmatch '^[0-9]{4}年$' -or $segments[1] -notmatch '^(0[1-9]|1[0-2])月$' -or
        $segments[2] -notin @('EP', 'FEP', 'PP', '盐雾','水溶模胶纸老化跌落','部门申请表'))) { throw 'Invalid workbook index entry' }
    $leaf = $segments[-1]
    if ($leaf.IndexOfAny([IO.Path]::GetInvalidFileNameChars()) -ge 0 -or [IO.Path]::GetExtension($leaf) -ne '.xlsx') {
        throw 'Invalid workbook index entry'
    }
    $path = $Directory
    foreach ($segment in $segments) {
        $path = Join-Path $path $segment
        if (([IO.Directory]::Exists($path) -or [IO.File]::Exists($path)) -and
            ([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint)) { throw 'Invalid workbook link' }
    }
    return $path
}

function Get-EpWorkbookPeriod {
    param([datetime]$UtcTime = [datetime]::UtcNow)
    return [TimeZoneInfo]::ConvertTimeFromUtc($UtcTime, [TimeZoneInfo]::FindSystemTimeZoneById('China Standard Time')).ToString('yyyy-MM', [Globalization.CultureInfo]::InvariantCulture)
}

function Find-EpWorkbookId {
    param([string]$Directory, [string]$Path)
    if (-not $Path.StartsWith($Directory + '\', [StringComparison]::OrdinalIgnoreCase)) { return }
    $relative = $Path.Substring($Directory.Length + 1).Replace('\', '/')
    $index = Join-Path $Directory '.ep-index'
    foreach ($entry in (Get-ChildItem -LiteralPath $index -Filter '*.txt' -File -ErrorAction SilentlyContinue)) {
        if ([IO.File]::ReadAllText($entry.FullName).Replace('\', '/') -eq $relative) { return $entry.BaseName }
    }
    if ($relative -match '^EP全面测试报告-([^/]+)\.xlsx$') { return $Matches[1] }
}

function Resolve-EpWorkbookFile {
    param(
        [string]$Directory, [string]$ReportId, [string]$DefaultName,
        [string]$DocumentName, [byte[]]$Data, [switch]$Reopen,
        [ValidateSet('EP', 'FEP', 'PP', '盐雾','水溶模胶纸老化跌落','部门申请表')][string]$Stage = 'EP',
        [ValidatePattern('^[0-9]{4}-(0[1-9]|1[0-2])$')][string]$Period = (Get-EpWorkbookPeriod),
        [switch]$RestoreMissing
    )

    $target = Join-Path $Directory $DefaultName
    $index = Join-Path $Directory '.ep-index'
    $entry = Join-Path $index ($ReportId + '.txt')
    $lock = [Threading.Mutex]::new($false, "Local\RR-QA-EP-$ReportId")
    try {
        try { [void]$lock.WaitOne() } catch [Threading.AbandonedMutexException] { }
        $indexed = [IO.File]::Exists($entry)
        if ($indexed) {
            $target = Get-EpWorkingPath $Directory ([IO.File]::ReadAllText($entry))
            if (-not $RestoreMissing -or [IO.File]::Exists($target)) { return $target }
            $DocumentName = [IO.Path]::GetFileNameWithoutExtension($target)
        }
        if ($Reopen -or [IO.File]::Exists($target)) { return $target }
        if (-not $Data -or $Data.Length -eq 0) { throw 'Missing workbook content' }
        if (-not $DocumentName) { $DocumentName = [IO.Path]::GetFileNameWithoutExtension($DefaultName) }
        $prefix = $Period.Substring(0, 4) + '年/' + $Period.Substring(5, 2) + '月/' + $Stage
        $target = Get-EpWorkingPath $Directory ($prefix + '/' + $DocumentName + '.xlsx')
        $folder = [IO.Path]::GetDirectoryName($target)
        [void][IO.Directory]::CreateDirectory($folder)
        $tempFile = Join-Path $folder ([Guid]::NewGuid().ToString() + '.tmp')
        $tempEntry = $null
        try {
            [IO.File]::WriteAllBytes($tempFile, $Data)
            [void][IO.Directory]::CreateDirectory($index)
            # A moved workbook still owns its indexed path and sequence number.
            $reserved = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
            $series = $null
            if ($DocumentName -match '^(.*测试报告X[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}-)([0-9]{2,9})$') {
                $series = $Matches[1]
                $first = [long]$Matches[2]
            }
            if ($Stage -eq '部门申请表' -or $series) {
                foreach ($link in [IO.Directory]::EnumerateFiles($index, '*.txt')) {
                    if ($link -ne $entry) {
                        $relative = [IO.File]::ReadAllText($link).Replace('\', '/')
                        if ($series -and $relative.Contains("/$Stage/")) {
                            [void]$reserved.Add([IO.Path]::GetFileName($relative))
                        } else {
                            [void]$reserved.Add($relative)
                        }
                    }
                }
            }
            $tempEntry = Join-Path $index ([Guid]::NewGuid().ToString() + '.tmp')
            for ($copy = 1; ; $copy++) {
                if ($series) {
                    $leaf = $series + ($first + $copy - 1).ToString('D2', [Globalization.CultureInfo]::InvariantCulture) + '.xlsx'
                    if ($reserved.Contains($leaf)) { continue }
                } else {
                    $leaf = if ($copy -eq 1) { "$DocumentName.xlsx" } else { "$DocumentName ($copy).xlsx" }
                    if ($reserved.Contains("$prefix/$leaf")) { continue }
                }
                $target = Join-Path $folder $leaf
                [IO.File]::WriteAllText($tempEntry, "$prefix/$leaf")
                try { [IO.File]::Move($tempFile, $target) }
                catch [IO.IOException] {
                    if ([IO.File]::Exists($target) -or [IO.Directory]::Exists($target)) { continue }
                    throw
                }
                try {
                    if ($indexed) { [IO.File]::Replace($tempEntry, $entry, [System.Management.Automation.Language.NullString]::Value) }
                    else { [IO.File]::Move($tempEntry, $entry) }
                }
                catch {
                    [IO.File]::Move($target, $tempFile)
                    throw
                }
                return $target
            }
        } finally {
            if ([IO.File]::Exists($tempFile)) { [IO.File]::Delete($tempFile) }
            if ($tempEntry -and [IO.File]::Exists($tempEntry)) { [IO.File]::Delete($tempEntry) }
        }
    } finally {
        $lock.ReleaseMutex()
        $lock.Dispose()
    }
}
