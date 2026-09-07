param(
    [Parameter(Mandatory = $true)][string]$Src,
    [string]$OutDir = "webroot\pano",
    [string]$LogFile = "xl_rss_watch.log"
)

$ErrorActionPreference = "Stop"
$logFile = Join-Path (Get-Location) $LogFile
$runLog  = Join-Path (Get-Location) ("xl_run_" + ([int32](Get-Date -UFormat %s)) + ".log")
Set-Content -Path $logFile -Value ("start src={0} runlog={1}" -f $Src, $runLog)

$env:PANOTILER_RSS_LOG = "1"   # engine prints phase/ws checkpoints to stdout -> run log
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = "python"
$psi.Arguments = 'scripts\tile_pano.py "' + $Src + '" --out ' + $OutDir
$psi.RedirectStandardOutput = $false
$psi.StandardOutputFileName = $runLog
$psi.StandardErrorFileName = (Join-Path (Get-Location) ("xl_err_" + [int32](Get-Date -UFormat %s) + ".log"))
$psi.UseShellExecute = $false
$psi.WorkingDirectory = (Get-Location).Path
$p = [System.Diagnostics.Process]::Start($psi)

$max = 0.0; $last = 0.0; $t0 = Get-Date
while (-not $p.HasExited) {
    Start-Sleep -Milliseconds 250
    try { $ws = [double]([int64]$p.WorkingSet64) / 1MB } catch { continue }
    if ($ws -gt $max) { $max = $ws; Add-Content -Path $logFile -Value (("[{0}] new max ws={1:N1} MB" -f ((Get-Date).ToString("HH:mm:ss")), $ws)) }
    $last = $ws
}
$p.WaitForExit() | Out-Null

Add-Content -Path $logFile -Value ("exit={0} maxWS_MB={1:N1} lastWS_MB={2:N1} elapsed_s={3:N0}" -f $p.ExitCode, $max, $last, ((Get-Date) - $t0).TotalSeconds)
Write-Output ("child_exit=" + [string]$p.ExitCode + " maxWS_MB=" + [math]::Round($max, 1))
