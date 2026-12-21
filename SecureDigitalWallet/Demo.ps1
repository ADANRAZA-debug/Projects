param(
    [ValidateSet("Wallet","Scores","Live","Photos","Check")]
    [string]$Mode = "Wallet",
    [string]$Owner = $env:SDW_KAGGLE_OWNER
)
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$venv = ".venv-win"
if (!(Test-Path "$venv/Scripts/python.exe")) {
    $venv = ".wallet-work/independent-release-audit/fresh-venv"
}
if (!(Test-Path "$venv/Scripts/python.exe")) { throw "Follow Windows setup in README.md first." }
$python = (Resolve-Path "$venv/Scripts/python.exe").Path
$env:Path = "$PWD/$venv/Library/bin;$PWD/$venv/Scripts;$env:Path"
$env:I_MPI_FABRICS = "shm"
$env:PYTHONPATH = "$PWD"
if (Test-Path ".wallet-work/kaggle-client/bin/kaggle.exe") {
    $env:PYTHONPATH += ";$PWD/.wallet-work/kaggle-client"
    $env:SDW_KAGGLE_CLI = (Resolve-Path ".wallet-work/kaggle-client/bin/kaggle.exe").Path
}
function Invoke-WalletPython {
    & $python @args
    if ($LASTEXITCODE -ne 0) { throw "Wallet command failed. Check the message above." }
}
if ($Mode -eq "Scores") {
    Write-Host "Saved T4 data only. Columns in order: default, view agreement, paired crops."
    Invoke-WalletPython -m benchmarks.compare_paired
    return
}
$sample = ".wallet-work/balance/fresh-input"
if ($Mode -in @("Photos","Live","Check")) {
    Invoke-WalletPython -m benchmarks.restore_paired $sample
    if ($Mode -eq "Photos") { return }
    if ($Mode -eq "Check") {
        Invoke-WalletPython -m benchmarks.kaggle_wallet_holdout $sample --preflight --detector gend_paired
        return
    }
}
if (!$Owner) { $Owner = Read-Host "Kaggle username (Enter for local wallet only)" }
if ($Owner) { $env:SDW_KAGGLE_OWNER = $Owner.Trim() }
$env:SDW_KAGGLE_ACCELERATOR = "NvidiaTeslaT4"
if ($Mode -eq "Live") {
    if (!$Owner) { throw "Kaggle username required" }
    if ((Read-Host "Send 12 public research candidates to a private Kaggle T4 batch using your quota? Type YES") -cne "YES") { return }
    $output = "artifacts/paired-rerun-$([guid]::NewGuid()).json"
    Invoke-WalletPython -m benchmarks.kaggle_wallet_holdout $sample --detector gend_paired --output $output
    Write-Host "Saved $output. Columns in order: default, view agreement, paired crops."
    Invoke-WalletPython -m benchmarks.compare_paired --live-result $output
    return
}
if (!(Test-Path "frontend/dist/index.html")) { throw "Build the frontend first. See README.md." }
Write-Host "Open http://127.0.0.1:8000 after startup. Press Ctrl+C to stop."
Invoke-WalletPython -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
