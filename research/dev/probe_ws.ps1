$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = "python"
$psi.Arguments = "-c ""import time; time.sleep(6)"""
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $true
$psi.UseShellExecute = $false
$p = [System.Diagnostics.Process]::Start($psi)
$t = $p.StandardOutput.AsyncReadAllText()
for ($i = 0; $i -lt 6; $i++) {
    Start-Sleep -Milliseconds 500
    try {
        $ws = [double]($p.WorkingSet64 / 1MB)
        Write-Output ("sample ok ws=" + $ws.ToString("N1"))
    } catch {
        Write-Output ("EXC: " + $_.Exception.GetType().FullName + ": " + $_.Exception.Message)
    }
}
$p.WaitForExit() | Out-Null
Write-Output ("done exit=" + $p.ExitCode)
