$ErrorActionPreference = "Stop"
$InstallDir = Join-Path $env:USERPROFILE ".zonata-coworker"
$VenvDir = Join-Path $InstallDir "venv"
$Workspace = Join-Path $env:USERPROFILE "zonata-workspace"
New-Item -ItemType Directory -Force -Path $InstallDir, $Workspace | Out-Null
python -m venv $VenvDir
& "$VenvDir\Scripts\pip.exe" install -r (Join-Path $PSScriptRoot "requirements.txt")
Copy-Item (Join-Path $PSScriptRoot "agent.py") (Join-Path $InstallDir "agent.py") -Force
Write-Host "Installed to $InstallDir (no admin rights required)."
Write-Host "Pair: $VenvDir\Scripts\python.exe $InstallDir\agent.py pair --server <URL> --code <CODE> --workspace $Workspace"
