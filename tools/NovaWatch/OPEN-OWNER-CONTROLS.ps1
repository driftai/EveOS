param(
  [ValidateSet('status','start-mission','approve-start','set','allocate','select-mission','pause','disable','blocked','complete','resolve','enable')]
  [string]$Action='status',
  [string]$Reason='',
  [int]$ThresholdSeconds,
  [int]$DurationMinutes,
  [int]$AttemptLimit,
  [int]$AttemptCeiling,
  [int]$Attempts,
  [string]$Message,
  [string]$Mission,
  [switch]$AcceptSilentWorkRisk,
  [switch]$Dialog,
  [guid]$ExpectedRequestId
)
$ErrorActionPreference='Stop'
function Write-OwnerWindowTrace([string]$Stage) {
  if($Dialog){
    $dataDir=if($env:NOVAWATCH_DATA_DIR){$env:NOVAWATCH_DATA_DIR}else{Join-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) 'data\runtime\novawatch'}
    if(!(Test-Path -LiteralPath $dataDir)){New-Item -ItemType Directory -Force -Path $dataDir|Out-Null}
    [IO.File]::WriteAllText((Join-Path $dataDir 'owner-dialog-last-stage.log'),$Stage)
  }
}
trap {
  if($Dialog){Write-OwnerWindowTrace ('error:'+$_.Exception.GetType().Name+':line='+$_.InvocationInfo.ScriptLineNumber)}
  break
}
Write-OwnerWindowTrace 'started'
if($Dialog -and ($Action -ne 'approve-start' -or $ExpectedRequestId -eq [guid]::Empty)){throw 'A specific mission request is required.'}
function Confirm-NovaWatchMission($Request){
  Add-Type -AssemblyName System.Windows.Forms
  Add-Type -AssemblyName System.Drawing
  $form=New-Object Windows.Forms.Form
  try{
    $form.Text='NovaWatch - Approve Automatic Continuation'
    $form.ClientSize=New-Object Drawing.Size(600,325)
    $form.StartPosition='CenterScreen'
    $form.FormBorderStyle='FixedDialog'
    $form.MaximizeBox=$false
    $form.MinimizeBox=$false
    $form.TopMost=$true
    $form.Add_Shown({Write-OwnerWindowTrace 'shown';$null=$form.Activate()})
    $details=New-Object Windows.Forms.TextBox
    $details.Multiline=$true
    $details.ReadOnly=$true
    $details.ScrollBars='Vertical'
    $details.SetBounds(12,12,576,259)
    $details.Text=("Mission: {0}`r`nLocked target: {6}`r`nObserved quiet: {1} seconds`r`nInitial / maximum attempts: {2} / {3}`r`nAuthorization: {4} minutes`r`n`r`nAutomatic message:`r`n{5}`r`n`r`nObserved quiet does not prove Nova has stopped." -f $Request.mission,$Request.settings.thresholdSeconds,$Request.settings.attemptLimit,$Request.settings.attemptCeiling,$Request.settings.durationMinutes,$Request.settings.message,$Request.target)
    if($Request.extension){
      $e=$Request.extension
      $until=([DateTimeOffset]::FromUnixTimeMilliseconds([long]$e.expires)).ToLocalTime().ToString('f zzz')
      $details.Text=("Extend existing mission: {0}" + [Environment]::NewLine +
        "Locked target: {1}" + [Environment]::NewLine +
        "Add {2} minutes and {3} attempts." + [Environment]::NewLine +
        "New expiration: {4}" + [Environment]::NewLine +
        "New allocation: {5} of {6} authorized; {7} attempts already consumed." + [Environment]::NewLine +
        "Mission history and consumed attempts are preserved.") -f $Request.mission,$Request.target,
        $e.additionalMinutes,$e.additionalAttempts,$until,$e.allocated,$e.ceiling,$e.consumed
    }
    if($Request.recoverySettlement){
      $rs=$Request.recoverySettlement
      if($rs.attempt -lt 1 -or $rs.remaining -lt 0 -or $rs.messageLength -lt 1 -or
        [string]$rs.evidenceDigest -cnotmatch '^[a-f0-9]{64}$' -or
        [string]$rs.holdId -cnotmatch '^[a-f0-9-]{36}$'){throw 'Invalid exact recovery evidence.'}
      $form.Text='NovaWatch - Recover delivered attempt'
      $until=([DateTimeOffset]::FromUnixTimeMilliseconds([long]$rs.expires)).ToLocalTime().ToString('f zzz')
      $details.Text=("Mission: {0}`r`nLocked target: {1}`r`nDelivered attempt: {2}; message length: {3} characters`r`nRemaining attempts: {4}; original expiry: {5}`r`nEvidence SHA-256: {6}`r`n`r`nThis records the original delivery and releases only its matching technical hold. No replay, extension, or automatic rearm." -f
        $Request.mission,$Request.target,$rs.attempt,$rs.messageLength,$rs.remaining,$until,$rs.evidenceDigest)
    }
    if($Request.recoveryResume){
      $form.Text='NovaWatch - Resume recovered mission'
      $until=([DateTimeOffset]::FromUnixTimeMilliseconds([long]$Request.expires)).ToLocalTime().ToString('f zzz')
      $details.Text=("Resume existing mission: {0}`r`nLocked target: {1}`r`nAttempts remaining: {2}`r`nOriginal expiry: {3}`r`n`r`nNo replay or budget extension. Future attempts require a new execution cue and fresh observed quiet. Observed quiet does not prove Nova stopped." -f $Request.mission,$Request.target,$Request.remaining,$until)
    }
    if($Request.resolveHold){
      $form.Text='NovaWatch - Resolve owner hold'
      $h=$Request.resolveHold
      $details.Text=("Mission: {0}`r`nLocked target: {1}`r`nCurrent phase: {2}`r`nOwner hold: {3}`r`nReason: {4}`r`n`r`nRelease only this owner hold. Automatic sending stays off. An unresolved delivery or real provider hold cannot be cleared here." -f $Request.mission,$Request.target,$h.phase,$h.missionHold,$h.reason)
    }
    $approve=New-Object Windows.Forms.Button
    $approve.Text=if($Request.recoverySettlement){'Approve Recovery'}elseif($Request.recoveryResume){'Approve Resume'}elseif($Request.resolveHold){'Resolve Hold'}else{'Approve'}
    $approve.SetBounds(348,282,134,30)
    $approve.Enabled=$false
    $approve.DialogResult='Yes'
    $cancel=New-Object Windows.Forms.Button
    $cancel.Text='Cancel'
    $cancel.SetBounds(492,282,96,30)
    $cancel.DialogResult='Cancel'
    $form.Controls.AddRange(@($details,$approve,$cancel))
    $form.CancelButton=$cancel
    $form.ActiveControl=$cancel
    $timer=New-Object Windows.Forms.Timer
    try{
      $timer.Interval=1000
      $timer.Add_Tick({
        if([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() -ge [long]$Request.until){$form.Close()}
        else{$approve.Enabled=$true}
      })
      $timer.Start()
      return ($form.ShowDialog() -eq [Windows.Forms.DialogResult]::Yes)
    }finally{$timer.Dispose()}
  }finally{$form.Dispose()}
}
$url='http://127.0.0.1:9091'
$view=(Invoke-RestMethod "$url/api/status" -TimeoutSec 3).recurring
if($Action -eq 'status'){return $view}
if($Action -ne 'approve-start' -and !$Reason.Trim()){throw 'Provide -Reason when changing a setting.'}
$f=Join-Path $env:LOCALAPPDATA 'NovaWatch\recurring-owner.dpapi'
if(!(Test-Path -LiteralPath $f -PathType Leaf)){throw 'No local NovaWatch owner credential is configured.'}
$key=ConvertTo-SecureString -String ([IO.File]::ReadAllText($f).Trim())
$ptr=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($key)
try{
  $token=[Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
  if($token -cnotmatch '^[a-f0-9]{64}$'){throw 'Invalid owner credential'}
  $body=@{action=$Action;reason=$Reason;expectedVersion=$view.scopeVersion}
  if($Action -in 'set','start-mission'){
    $patch=@{}
    foreach($k in 'ThresholdSeconds','DurationMinutes','AttemptLimit','AttemptCeiling','Message'){
      if($PSBoundParameters.ContainsKey($k)){$patch[$k.Substring(0,1).ToLower()+$k.Substring(1)]=$PSBoundParameters[$k]}
    }
    if(!$patch.Count){throw 'Provide at least one setting to change.'}
    $body.settings=$patch
  }
  if($Action -eq 'allocate'){$body.attempts=$Attempts}
  if($Action -in 'select-mission','start-mission'){$body.mission=$Mission}
  if($Action -in 'blocked','complete'){$body.action='hold';$body.state=$Action}
  if($Action -in 'enable','start-mission'){$body.confirmSilentWorkRisk=[bool]$AcceptSilentWorkRisk}
  $headers=@{Authorization=('Bearer '+$token);Origin=$url;'Sec-Fetch-Site'='same-origin'}
  if($Action -eq 'approve-start'){
    $p=Invoke-RestMethod "$url/api/recurring/pending" -Headers $headers -TimeoutSec 3
    if($Dialog){
      Write-OwnerWindowTrace 'request-loaded'
      if([guid]$p.id -ne $ExpectedRequestId){Write-OwnerWindowTrace 'request-mismatch';return}
      if(!(Confirm-NovaWatchMission $p)){Write-OwnerWindowTrace 'closed-without-approval';return}
    }else{
    if($p.extension){
      Write-Host ("Extend {0}: +{1} minutes, +{2} attempts; consumed {3}" -f $p.mission,$p.extension.additionalMinutes,$p.extension.additionalAttempts,$p.extension.consumed)
    }else{
    Write-Host ("Mission: {0}; quiet {1}s; initial {2}/{3}; duration {4} minutes; message: {5}" -f $p.mission,$p.settings.thresholdSeconds,$p.settings.attemptLimit,$p.settings.attemptCeiling,$p.settings.durationMinutes,($p.settings.message | ConvertTo-Json -Compress))
    }
    if((Read-Host 'Type START to approve this exact request') -cne 'START'){return}
    }
    $body=@{action=if($p.recoverySettlement){'approve-recovery'}elseif($p.recoveryResume){'approve-recovery-resume'}elseif($p.resolveHold){'approve-resolve'}else{'approve-start'};requestId=$p.id}
  }
  try {
    $result=Invoke-RestMethod "$url/api/recurring/control" -Method Post -TimeoutSec 5 -Headers $headers -ContentType 'application/json' -Body ($body|ConvertTo-Json -Compress)
    Write-OwnerWindowTrace 'approval-applied'
    $result
  } catch {
    if(!$Dialog){throw}
    $message='The owner request could not be confirmed. Check NovaWatch status before retrying.'
    try{ $errorBody=$_.ErrorDetails.Message|ConvertFrom-Json; if($errorBody.error){$message=[string]$errorBody.error} }catch{}
    Write-OwnerWindowTrace 'approval-not-applied'
    [void][Windows.Forms.MessageBox]::Show($message,'NovaWatch owner request','OK','Warning')
  }
}finally{
  [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
  $key.Dispose()
}
