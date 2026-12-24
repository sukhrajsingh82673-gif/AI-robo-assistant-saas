$InstallDir = Join-Path $env:USERPROFILE ".zonata-coworker"
if (Test-Path $InstallDir) { Remove-Item -Recurse -Force $InstallDir }
Write-Host "Removed $InstallDir (workspace left untouched)."
