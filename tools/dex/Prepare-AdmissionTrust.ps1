#Requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string[]]$ProducerPrincipal,
    [Parameter(Mandatory)][string]$ProducerPublicKey,
    [Parameter(Mandatory)][string]$ReviewerPrincipal,
    [Parameter(Mandatory)][string]$ReviewerPublicKey,
    [Parameter(Mandatory)][string]$AdmitterPrincipal,
    [Parameter(Mandatory)][string]$AdmitterPublicKey,
    [Parameter(Mandatory)][string]$RegistryId,
    [Parameter(Mandatory)][string]$RegistryPath,
    [Parameter(Mandatory)][string]$OutputDirectory
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Get-CanonicalNewPath([string]$Path) {
    if (![IO.Path]::IsPathFullyQualified($Path)) { throw 'Use an absolute path.' }
    $target = [IO.Path]::GetFullPath($Path)
    $parent = Get-Item -LiteralPath ([IO.Path]::GetDirectoryName($target))
    if (!$parent.PSIsContainer) { throw 'The parent path must be an existing directory.' }
    for ($node = $parent; $node; $node = $node.Parent) {
        if ($node.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Use a canonical directory outside redirects.' }
    }
    $checkout = (Get-Item -LiteralPath (Join-Path $PSScriptRoot '../..')).FullName
    $comparison = [StringComparison]::OrdinalIgnoreCase
    if ($target.Equals($checkout,$comparison) -or $target.StartsWith($checkout + [IO.Path]::DirectorySeparatorChar,$comparison)) {
        throw 'Keep operator authority files outside the checkout.'
    }
    if (Test-Path -LiteralPath $target) { throw "Choose a fresh output path: $target" }
    return $target
}

function Read-PublicSigningKey([string]$Path) {
    $item = Get-Item -LiteralPath $Path
    if ($item.PSIsContainer -or $item.Extension -cne '.pub' -or $item.Length -gt 4096 -or
        ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Supply a direct OpenSSH Ed25519 public key in a .pub file.'
    }
    $content = [IO.File]::ReadAllText($item.FullName).Trim()
    if ($content -cnotmatch '^ssh-ed25519[ \t]+(?<key>[A-Za-z0-9+/]+={0,2})(?:[ \t]+[^\r\n]+)?$') {
        throw 'Expected one direct OpenSSH Ed25519 public key.'
    }
    $wire = [Convert]::FromBase64String($Matches.key)
    $encoded = [Convert]::ToHexString($wire)
    if ($wire.Length -ne 51 -or !$encoded.StartsWith('0000000B7373682D6564323535313900000020',[StringComparison]::Ordinal)) {
        throw 'Invalid OpenSSH Ed25519 public key encoding.'
    }
    $fingerprint = [Convert]::ToBase64String([Security.Cryptography.SHA256]::HashData($wire)).TrimEnd('=')
    return @{
        path = $item.FullName
        key = 'ssh-ed25519 ' + [Convert]::ToBase64String($wire)
        fingerprint = 'SHA256:' + $fingerprint
    }
}

$principalPattern = '^[A-Za-z0-9][A-Za-z0-9_.-]{0,159}$'
$principals = @($ProducerPrincipal) + @($ReviewerPrincipal,$AdmitterPrincipal)
if ($RegistryId -cnotmatch $principalPattern -or
    @($principals | Where-Object { $_ -cnotmatch $principalPattern }).Count -gt 0 -or
    @($principals | Sort-Object -Unique).Count -ne $principals.Count) {
    throw 'Registry ID and each distinct principal must match the native DEX identifier format.'
}
$registry = Get-CanonicalNewPath $RegistryPath
$output = Get-CanonicalNewPath $OutputDirectory
if ($registry -ieq $output) { throw 'The future registry and prepared bundle need distinct paths.' }
$roles = [ordered]@{
    producer = @{ principals=$ProducerPrincipal; namespace='eveos-dex-packet-v1'; input=$ProducerPublicKey }
    reviewer = @{ principals=@($ReviewerPrincipal); namespace='eveos-dex-review-v1'; input=$ReviewerPublicKey }
    admitter = @{ principals=@($AdmitterPrincipal); namespace='eveos-dex-admission-v1'; input=$AdmitterPublicKey }
}
$summary = [ordered]@{}
$allowedLines = foreach ($role in $roles.Keys) {
    $definition = $roles[$role]
    $key = Read-PublicSigningKey $definition.input
    $summary[$role] = @{
        principals=$definition.principals; namespace=$definition.namespace;
        publicKeyPath=$key.path; fingerprint=$key.fingerprint
    }
    foreach ($principal in $definition.principals) {
        '{0} namespaces="{1}" {2}' -f $principal,$definition.namespace,$key.key
    }
}
if (@($summary.Values | ForEach-Object fingerprint | Sort-Object -Unique).Count -ne 3) {
    throw 'Use a separately controlled Ed25519 key for each signing role.'
}

$stage = Join-Path ([IO.Path]::GetDirectoryName($output)) ('.dex-authority-' + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($stage) | Out-Null
try {
    $allowed = Join-Path $stage 'allowed_signers'
    $anchor = Join-Path $stage 'registry-anchor.json'
    $receipt = Join-Path $stage 'operator-review.json'
    [IO.File]::WriteAllText($allowed,(($allowedLines -join "`n") + "`n"))
    $allowedPin = (Get-FileHash -LiteralPath $allowed -Algorithm SHA256).Hash.ToLowerInvariant()
    $anchorBody = [ordered]@{
        schema='eveos.dex.registry-anchor.v1'; registryId=$RegistryId;
        registryPath=$registry; allowedSignersSha256=$allowedPin
    }
    [IO.File]::WriteAllText($anchor,(($anchorBody | ConvertTo-Json -Compress) + "`n"))
    $report = [ordered]@{
        status='PREPARED_FOR_OPERATOR_REVIEW'; registryPath=$registry; roles=$summary
        allowedSignersSha256=$allowedPin
        registryAnchorSha256=(Get-FileHash -LiteralPath $anchor -Algorithm SHA256).Hash.ToLowerInvariant()
        expectedRegistryHead='EMPTY'
    }
    [IO.File]::WriteAllText($receipt,(($report | ConvertTo-Json -Depth 6) + "`n"))
    [IO.Directory]::Move($stage,$output)
    $report | ConvertTo-Json -Depth 6
} finally {
    if (Test-Path -LiteralPath $stage -PathType Container) {
        foreach ($name in @('allowed_signers','registry-anchor.json','operator-review.json')) {
            $path = Join-Path $stage $name
            if (Test-Path -LiteralPath $path -PathType Leaf) { Remove-Item -LiteralPath $path }
        }
        Remove-Item -LiteralPath $stage
    }
}
