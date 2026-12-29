$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$desktop = [Environment]::GetFolderPath("Desktop")
$launcher = Join-Path $root "forest_atlas\launcher.py"
$icon = Join-Path $root "assets\forest_atlas.ico"
if (-not (Test-Path -LiteralPath $launcher)) { throw "找不到启动器：$launcher" }

function Find-PythonW {
    $candidates = @()
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) {
        $exe = & $py.Source -3 -c "import sys; print(sys.executable)" 2>$null
        if ($exe) { $candidates += (Join-Path (Split-Path -Parent $exe) "pythonw.exe") }
    }
    foreach ($version in "Python313", "Python312") {
        $candidates += (Join-Path $env:LocalAppData "Programs\Python\$version\pythonw.exe")
    }
    $pythonw = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if ($pythonw) { $candidates += $pythonw.Source }
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate)) { return $candidate }
    }
    return $null
}

$pythonw = Find-PythonW
if (-not $pythonw) { throw "找不到 Python 3.12+（pythonw.exe）。请先安装 Python 3.12 或更高版本。" }

$shell = New-Object -ComObject WScript.Shell
$targets = @((Join-Path $desktop "Forest Atlas.lnk"), (Join-Path ([Environment]::GetFolderPath("Programs")) "Forest Atlas.lnk"))
foreach ($path in $targets) {
    $shortcut = $shell.CreateShortcut($path)
    $shortcut.TargetPath = $pythonw
    $shortcut.Arguments = '"' + $launcher + '" --quiet'
    $shortcut.WorkingDirectory = $root
    if (Test-Path -LiteralPath $icon) { $shortcut.IconLocation = "$icon,0" }
    $shortcut.WindowStyle = 7
    $shortcut.Description = "Forest Atlas 代码知识森林：导入 Python 项目，生成学习路线、业务知识与风险地图"
    $shortcut.Save()
}
Write-Output "已创建桌面快捷方式与开始菜单项 -> $pythonw"
