@{
    ExcludeRules = @(
        # The scripts report to the console and to a log. They are no module, so
        # their functions need no -WhatIf and no singular noun.
        'PSAvoidUsingWriteHost'
        'PSUseShouldProcessForStateChangingFunctions'
        'PSUseSingularNouns'
        'PSShouldProcess'
        # Helpers of a script, such as Assert-Equal, take their arguments by position.
        'PSAvoidUsingPositionalParameters'
        # It does not see a parameter that a function of the script reads.
        'PSReviewUnusedParameter'
    )
    Rules = @{
        # Windows PowerShell 5.1 runs the scripts in the guest.
        PSUseCompatibleSyntax = @{ Enable = $true; TargetVersions = @('5.1') }
        # The default compares with PowerShell 6, which has a Write-Log cmdlet.
        PSAvoidOverwritingBuiltInCmdlets = @{ PowerShellVersion = @('desktop-5.1.14393.206-windows') }
        PSPlaceOpenBrace = @{ Enable = $true; OnSameLine = $true; NewLineAfter = $false; IgnoreOneLineBlock = $true }
        PSPlaceCloseBrace = @{ Enable = $true; NewLineAfter = $false; IgnoreOneLineBlock = $true; NoEmptyLineBefore = $false }
        PSUseConsistentIndentation = @{ Enable = $true; Kind = 'space'; IndentationSize = 4; PipelineIndentation = 'IncreaseIndentationForFirstPipeline' }
        PSUseConsistentWhitespace = @{ Enable = $true }
        PSUseCorrectCasing = @{ Enable = $true }
    }
}
