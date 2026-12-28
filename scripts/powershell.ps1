# Formats or checks PowerShell files with PSScriptAnalyzer:
# powershell.ps1 format|check|lint FILE...
# NACRE_PSSCRIPTANALYZER names the module, from checks/source-tools.nix.
param(
    [Parameter(Mandatory = $true)][ValidateSet('format', 'check', 'lint')][string]$Mode,
    [Parameter(Mandatory = $true, ValueFromRemainingArguments = $true)][string[]]$Files
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'
Import-Module $env:NACRE_PSSCRIPTANALYZER
$settings = Join-Path $PSScriptRoot 'PSScriptAnalyzerSettings.psd1'
$excluded = (Import-PowerShellDataFile $settings).ExcludeRules
$rules = (Get-ScriptAnalyzerRule).RuleName | Where-Object { $_ -notin $excluded }
$failed = $false

foreach ($file in $Files) {
    if ($Mode -eq 'lint') {
        # Invoke-ScriptAnalyzer runs its rules in parallel, and they can deadlock
        # in the runspace that they share. One rule in each call cannot.
        foreach ($rule in $rules) {
            foreach ($finding in @(Invoke-ScriptAnalyzer -Path $file -Settings $settings -IncludeRule $rule)) {
                "${file}:$($finding.Line): $($finding.RuleName): $($finding.Message)"
                $failed = $true
            }
        }

        continue
    }

    $path = (Resolve-Path -LiteralPath $file).ProviderPath
    $text = [System.IO.File]::ReadAllText($path)
    $formatted = Invoke-Formatter -ScriptDefinition $text -Settings $settings
    if ($formatted -ceq $text) { continue }

    if ($Mode -eq 'format') { [System.IO.File]::WriteAllText($path, $formatted) }
    else {
        "${file}: not formatted"
        $failed = $true
    }
}

exit [int]$failed
