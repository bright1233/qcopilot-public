param(
    [string]$ManifestRoot = (Join-Path $PSScriptRoot "..\deploy\k8s")
)

$ErrorActionPreference = "Stop"
if (-not (Get-Command kubectl -ErrorAction SilentlyContinue)) {
    throw "kubectl is required for Kubernetes validation."
}
if (-not (Test-Path -LiteralPath $ManifestRoot -PathType Container)) {
    throw "Kubernetes manifest directory not found: $ManifestRoot"
}

$context = ""
try {
    $context = (& kubectl config current-context 2>$null | Out-String).Trim()
} catch {
    # kubectl emits a non-zero exit when kubeconfig has no current context;
    # that is an expected NOT_DEPLOYED state for local validation.
    $context = ""
}
if (-not $context) {
    # Keep local validation useful without turning a client render into a
    # deployment claim.  The release gate remains blocked until the server
    # side dry-run can reach the target context.
    & kubectl kustomize $ManifestRoot *> $null
    if ($LASTEXITCODE -ne 0) {
        throw "Kubernetes manifests failed client-side kustomize rendering."
    }
    Write-Output "K8s Runtime = NOT_DEPLOYED (kubectl has no current-context; client-render=PASS)"
    exit 2
}

& kubectl get nodes --no-headers
if ($LASTEXITCODE -ne 0) {
    throw "Kubernetes context '$context' is not reachable or has no node access."
}
& kubectl apply --dry-run=server -k $ManifestRoot
if ($LASTEXITCODE -ne 0) {
    throw "Kubernetes server-side dry-run failed for context '$context'."
}
Write-Output "K8s Runtime = VALIDATED (context=$context)"
