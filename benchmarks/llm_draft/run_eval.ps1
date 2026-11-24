# One-command evaluation on Windows. Run from the repository root:
#   powershell -ExecutionPolicy Bypass -File benchmarks\llm_draft\run_eval.ps1
# Optional: -Model qwen2.5:1.5b-instruct (weaker PC), -Cases 3 (quick smoke run)
param([string]$Model = "qwen2.5:7b-instruct", [int]$Cases = 30)
$ErrorActionPreference = "Stop"

if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Write-Host "Ollama is not installed. Install it from https://ollama.com/download and run this script again."
    exit 1
}
if (-not (Test-Path .venv)) { python -m venv .venv }
& .\.venv\Scripts\Activate.ps1
pip install -q -e backend
ollama pull $Model
$stamp = Get-Date -Format "yyyyMMdd-HHmm"
$safe = $Model -replace "[^a-zA-Z0-9.]", "_"
$out = "benchmarks/llm_draft/results/$safe-$Cases-$stamp.json"
python benchmarks/llm_draft/run_eval.py --model $Model --cases $Cases --out $out
Write-Host "Done. Send this file back: $out"
