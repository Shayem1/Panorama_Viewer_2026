param([Parameter(Mandatory=$true)][string]$Src,[string]$LogFile="x.log"); Set-Content (Join-Path (Get-Location) "probe_child_ran.txt") -Value ("src=[" + $Src + "] log=[" + $LogFile + "]" )
