$ErrorActionPreference = 'Stop'
$project = $PSScriptRoot
$venvPython = Join-Path $project '.venv/Scripts/python.exe'
$bundledPython = $null
$pdfInfo = (Get-Command pdfinfo.exe -ErrorAction SilentlyContinue).Source
if ($pdfInfo -like '*\OpenAI.CodexPrimaryRuntime.*\dependencies\*') {
    $dependencyRoot = $pdfInfo -replace '(?i)\\dependencies\\.*$', '\dependencies'
    $candidate = Join-Path $dependencyRoot 'python/python.exe'
    if (Test-Path -LiteralPath $candidate) { $bundledPython = $candidate }
}

if (Test-Path -LiteralPath $venvPython) {
    & $venvPython (Join-Path $project 'app.py')
} elseif ($bundledPython -and (Test-Path -LiteralPath (Join-Path $project '.deps/pymupdf'))) {
    & $bundledPython (Join-Path $project 'app.py')
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    & python (Join-Path $project 'app.py')
} else {
    throw 'Set up Python using the instructions in README.md.'
}
exit $LASTEXITCODE
