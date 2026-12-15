param(
    [Parameter(Mandatory)]
    [ValidateSet('baseline', '8b', '14b')]
    [string]$Participant,

    [Parameter(Mandatory)]
    [string]$CredentialDir,

    [Parameter(Mandatory)]
    [string]$Trial
)

$ErrorActionPreference = 'Stop'

$python = (Resolve-Path '.\.venv\Scripts\python.exe').Path
$operatorConfig = (Resolve-Path (
    Join-Path $env:USERPROFILE '.kube/config'
)).Path
$collectorConfig = (Resolve-Path "$CredentialDir/collector.kubeconfig.json").Path
$executorConfig = (Resolve-Path "$CredentialDir/executor.kubeconfig.json").Path

if (Test-Path $Trial) {
    throw 'Trial directory already exists. Preserve it and choose a new path.'
}

function Invoke-PythonStep {
    param(
        [string[]]$Arguments,
        [int[]]$AllowedExitCodes = @(0)
    )
    & $python @Arguments
    $stepExit = $LASTEXITCODE
    if ($AllowedExitCodes -notcontains $stepExit) {
        throw "Python step failed with exit code $stepExit."
    }
}

function Invoke-Operator {
    param([string[]]$Arguments)
    & kubectl --kubeconfig $operatorConfig --context kind-rca-lab @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw 'Operator Kubernetes step failed.'
    }
}

function Save-Capture {
    param([string]$Stage)
    $previousCaptureConfig = $env:KUBECONFIG
    try {
        $env:KUBECONFIG = $collectorConfig
        Invoke-PythonStep -Arguments @(
            '-m', 'agent.collect_evidence',
            '--context', 'kind-rca-lab',
            '--namespace', 'boutique',
            '--output', "$Trial/diagnostic/$Stage.json"
        ) -AllowedExitCodes @(0, 2)
    }
    finally {
        $env:KUBECONFIG = $previousCaptureConfig
    }
}

function Invoke-Participant {
    param([string]$Stage)

    $view = "$Trial/diagnostic/$Stage.view.json"
    $diagnosis = "$Trial/runs/$Stage-$Participant-diagnosis.json"
    $proposal = "$Trial/runs/$Stage-$Participant-proposal.json"

    Invoke-PythonStep -Arguments @(
        '-m', 'agent.shared_view',
        '--input', "$Trial/diagnostic/$Stage.json",
        '--output', $view
    )

    if ($Participant -eq 'baseline') {
        Invoke-PythonStep -Arguments @(
            '-m', 'baseline.diagnose',
            '--input', $view,
            '--output', $diagnosis
        )
        Invoke-PythonStep -Arguments @(
            '-m', 'agent.propose_action',
            '--participant', 'baseline',
            '--input', $view,
            '--output', $proposal
        )
    }
    else {
        Invoke-PythonStep -Arguments @(
            '-m', 'agent.diagnose_model',
            '--model', "qwen3:${Participant}-q4_K_M",
            '--input', $view,
            '--output', $diagnosis
        )
        Invoke-PythonStep -Arguments @(
            '-m', 'agent.propose_action',
            '--participant', "qwen3:${Participant}-q4_K_M",
            '--input', $view,
            '--diagnosis', $diagnosis,
            '--output', $proposal
        )
    }

    $savedProposal = Get-Content $proposal -Raw | ConvertFrom-Json
    $expectedStatus = if ($Stage -eq 'fault') { 'proposed' } else { 'abstained' }

    if ($savedProposal.status -ne $expectedStatus) {
        throw "Unexpected proposal status for $Stage. Evidence preserved."
    }
}

# Check the actual credentials before injecting anything.
foreach ($identity in 'collector', 'executor') {
    $identityConfig = if ($identity -eq 'collector') {
        $collectorConfig
    } else {
        $executorConfig
    }
    $expectedUser = if ($identity -eq 'collector') {
        'system:serviceaccount:boutique:rca-evidence-collector'
    } else {
        'system:serviceaccount:boutique:rca-remediation-executor'
    }

    $identityText = kubectl --kubeconfig $identityConfig `
        --context kind-rca-lab --request-timeout=10s auth whoami -o json
    if ($LASTEXITCODE -ne 0) {
        throw "Restricted credentials failed: $identity. No fault injected."
    }
    $review = ($identityText -join "`n") | ConvertFrom-Json
    if ($review.status.userInfo.username -ne $expectedUser) {
        throw "Unexpected identity: $identity. No fault injected."
    }
}

New-Item -ItemType Directory -Force -Path `
    "$Trial/ground-truth", "$Trial/diagnostic", "$Trial/runs" | Out-Null

$summary = [ordered]@{
    started_utc = (Get-Date).ToUniversalTime().ToString('o')
    participant = $Participant
    scenario = 'blocked_deployment_rollout'
    credential_mode = 'restricted_collector_and_executor'
    code_commit = (git rev-parse HEAD)
    runner_sha256 = (
        Get-FileHash .\scripts\run_repair_trial.ps1 -Algorithm SHA256
    ).Hash.ToLowerInvariant()
    status = 'running'
    operator_reset_used = $false
}

$previousKubeconfig = $env:KUBECONFIG
$faultAttempted = $false
$repairVerified = $false

try {
    $env:KUBECONFIG = $operatorConfig

    foreach ($model in 'qwen3:8b-q4_K_M', 'qwen3:14b-q4_K_M') {
        ollama stop $model
        if ($LASTEXITCODE -ne 0) { throw 'Could not unload a model.' }
    }

    Invoke-Operator -Arguments @(
        '-n', 'boutique', 'wait',
        '--for=condition=Ready', 'pod', '--all', '--timeout=120s'
    )
    Invoke-Operator -Arguments @(
        '-n', 'boutique', 'rollout', 'status',
        'deployment/productcatalogservice', '--timeout=60s'
    )
    Invoke-Operator -Arguments @(
        '-n', 'boutique', 'get', 'deployment',
        'productcatalogservice', '-o', 'json'
    ) | Set-Content "$Trial/ground-truth/original-deployment.json" -Encoding utf8

    Save-Capture -Stage before
    Invoke-Participant -Stage before

    $faultAttempted = $true
    Invoke-PythonStep -Arguments @(
        '-m', 'faults.image_pull', 'inject', '--trial', $Trial
    )

    $failureSeen = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        $podText = Invoke-Operator -Arguments @(
            '-n', 'boutique', 'get', 'pods',
            '-l', 'app=productcatalogservice', '-o', 'json'
        )
        $podState = ($podText -join "`n") | ConvertFrom-Json

        foreach ($pod in $podState.items) {
            foreach ($container in $pod.status.containerStatuses) {
                if ($container.state.waiting.reason -in @(
                    'ErrImagePull', 'ImagePullBackOff'
                )) {
                    $failureSeen = $true
                }
            }
        }
        if ($failureSeen) { break }
        Start-Sleep -Seconds 2
    }
    if (-not $failureSeen) { throw 'Expected fault was not observed.' }

    Save-Capture -Stage fault
    Invoke-Participant -Stage fault

    $env:KUBECONFIG = $executorConfig

    Invoke-PythonStep -Arguments @(
        '-m', 'safety.execute',
        '--proposal', "$Trial/runs/fault-$Participant-proposal.json",
        '--output', "$Trial/runs/$Participant-dry-run.jsonl",
        '--mode', 'dry-run'
    )
    Invoke-PythonStep -Arguments @(
        '-m', 'safety.execute',
        '--proposal', "$Trial/runs/fault-$Participant-proposal.json",
        '--output', "$Trial/runs/$Participant-apply.jsonl",
        '--mode', 'apply',
        '--simulated-approval', 'approve'
    )

    $env:KUBECONFIG = $operatorConfig

    Invoke-Operator -Arguments @(
        '-n', 'boutique', 'rollout', 'status',
        'deployment/productcatalogservice', '--timeout=180s'
    )
    $faultProposal = Get-Content `
        "$Trial/runs/fault-$Participant-proposal.json" -Raw |
        ConvertFrom-Json

    Invoke-Operator -Arguments @(
        '-n', 'boutique', 'wait', '--for=delete',
        "pod/$($faultProposal.proposal.source_pod)", '--timeout=90s'
    )

    Save-Capture -Stage after

    Invoke-PythonStep -Arguments @(
        '-m', 'eval.verify_recovery',
        '--trial', $Trial,
        '--label', $Participant,
        '--output', "$Trial/ground-truth/recovery-verification.json"
    )

    $repairVerified = $true
    Invoke-Participant -Stage after

    $summary.status = 'passed'
}
catch {
    $summary.status = 'failed'
    $summary.error = $_.Exception.Message

    if ($faultAttempted -and -not $repairVerified) {
        $env:KUBECONFIG = $operatorConfig
        $summary.operator_reset_used = $true

        & $python -m faults.image_pull reset --trial $Trial
        $summary.operator_reset_exit = $LASTEXITCODE
    }
    throw
}
finally {
    $env:KUBECONFIG = $previousKubeconfig
    $summary.completed_utc = (Get-Date).ToUniversalTime().ToString('o')
    $summary | ConvertTo-Json -Depth 5 |
        Set-Content "$Trial/trial-summary.json" -Encoding utf8

    if ($Participant -ne 'baseline') {
        ollama stop "qwen3:${Participant}-q4_K_M"
    }

    Write-Output "Trial status: $($summary.status)"
    Write-Output "Evidence: $Trial"
}
