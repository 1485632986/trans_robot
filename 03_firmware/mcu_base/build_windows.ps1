Param(
    [string] $SdkRoot = 'D:\esp\trans-s3',
    [string] $PythonDir = (Join-Path $env:APPDATA 'uv\python\cpython-3.12.14-windows-x86_64-none'),
    [string] $BuildDir = (Join-Path $PSScriptRoot 'build')
)
$ErrorActionPreference = 'Stop'
# Use a child shell to keep the caller's Python and ESP-IDF environment intact.
$idfRoot = Join-Path $SdkRoot 'esp-idf-v5.5.7'
foreach ($file in @((Join-Path $PythonDir 'python.exe'), (Join-Path $idfRoot 'export.ps1'))) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
        throw "Missing tool: $file"
    }
}
$destination = [IO.Path]::GetFullPath($BuildDir)
$script = {
    param($sdk, $pythonRoot, $source, $build)
    $ErrorActionPreference = 'Stop'
    $env:IDF_PATH = Join-Path $sdk 'esp-idf-v5.5.7'
    $env:IDF_TOOLS_PATH = Join-Path $sdk 'tools'
    $env:PYTHONUTF8 = '1'
    $env:PYTHONNOUSERSITE = '1'
    $env:IDF_COMPONENT_MANAGER = '0'
    $env:PATH = $pythonRoot + ';' + $env:PATH
    # Windows ZIP extraction does not preserve POSIX execute bits.
    $env:GIT_CONFIG_COUNT = '1'
    $env:GIT_CONFIG_KEY_0 = 'core.filemode'
    $env:GIT_CONFIG_VALUE_0 = 'false'
    . "$env:IDF_PATH/export.ps1"
    if (-not $env:IDF_PYTHON_ENV_PATH) { throw 'ESP-IDF environment failed' }
    Set-Location -LiteralPath $source
    python "$env:IDF_PATH/tools/idf.py" -B $build -DIDF_TARGET=esp32s3 "-DSDKCONFIG=$build/sdkconfig" build
    exit $LASTEXITCODE
}
pwsh.exe -NoProfile -Command $script -Args $SdkRoot,$PythonDir,$PSScriptRoot,$destination
if ($LASTEXITCODE -ne 0) { throw "ESP-IDF build failed: $LASTEXITCODE" }
