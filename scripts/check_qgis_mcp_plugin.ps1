param(
    [string]$QgisPython = "D:\qgis\bin\python-qgis.bat",
    [string]$PluginPath = "C:\Users\Admin\AppData\Roaming\QGIS\QGIS3\profiles\default\python\plugins\qgis_mcp_plugin"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $QgisPython -PathType Leaf)) {
    throw "QGIS Python runtime not found: $QgisPython"
}
if (-not (Test-Path -LiteralPath $PluginPath -PathType Container)) {
    throw "QGIS MCP plugin directory not found: $PluginPath"
}

$pluginParent = Split-Path -Parent $PluginPath
$pluginParentLiteral = $pluginParent.Replace('\', '\\').Replace("'", "\\'")
$pythonCode = "import sys; sys.path.insert(0, r'$pluginParentLiteral'); import qgis_mcp_plugin.qgis_mcp_plugin as plugin; assert plugin.example.cau_square(4) == 16; print('QGIS_MCP_PLUGIN_IMPORT=PASS')"
& $QgisPython -c $pythonCode
if ($LASTEXITCODE -ne 0) {
    throw "QGIS MCP plugin import check failed. Inspect the QGIS Python traceback above."
}

