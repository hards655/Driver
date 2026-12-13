param([Parameter(Mandatory=$true)][ValidateSet('scan','apply','restore','signature')][string]$Action,[string]$UpdateID,[int]$Revision,[string]$FilePath)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
function Emit($value) { ConvertTo-Json -InputObject $value -Depth 6 -Compress | Write-Output }
try {
 if ($Action -eq 'restore') {
  $before = @(Get-ComputerRestorePoint | Sort-Object SequenceNumber -Descending | Select-Object -First 1)
  $seq = if ($before.Count) { [int]$before[0].SequenceNumber } else { 0 }
  Checkpoint-Computer -Description 'Driver finder by Filonenko - before driver updates' -RestorePointType MODIFY_SETTINGS -WarningAction Stop
  $after = @(Get-ComputerRestorePoint | Sort-Object SequenceNumber -Descending | Select-Object -First 1)
  if (!$after.Count -or [int]$after[0].SequenceNumber -le $seq) { throw 'A new restore point was not confirmed.' }
  Emit @{ok=$true; sequence=$after[0].SequenceNumber}; exit 0
 }
 if ($Action -eq 'signature') {
  $s=Get-AuthenticodeSignature -LiteralPath $FilePath
  Emit @{ok=($s.Status -eq 'Valid'); status=[string]$s.Status; signer=[string]$s.SignerCertificate.Subject}; exit 0
 }
 $session=New-Object -ComObject Microsoft.Update.Session
 $session.ClientApplicationID='Driver finder by Filonenko'
 $searcher=$session.CreateUpdateSearcher()
 if ($Action -eq 'scan') {
  $searcher.Online=$true
  $criteria="(IsInstalled=0 and IsHidden=0 and Type='Driver' and BrowseOnly=0) or (IsInstalled=0 and IsHidden=0 and Type='Driver' and BrowseOnly=1)"
  $result=$searcher.Search($criteria)
  if ([int]$result.ResultCode -ne 2) { throw ('Windows Update search result: '+$result.ResultCode) }
  $rows=@(foreach($u in $result.Updates) {
    [pscustomobject]@{id=$u.Identity.UpdateID;revision=$u.Identity.RevisionNumber;name=$u.Title;hwid=$u.DriverHardwareID;class=$u.DriverClass;provider=$u.DriverProvider;date=([string]$u.DriverVerDate);downloaded=$u.IsDownloaded;interactive=$u.InstallationBehavior.CanRequestUserInput}
  })
  $policy=Get-ItemProperty -LiteralPath 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate' -ErrorAction SilentlyContinue
  $auPolicy=Get-ItemProperty -LiteralPath 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU' -ErrorAction SilentlyContinue
  Emit @{ok=$true;rows=$rows;resultCode=[int]$result.ResultCode;serverSelection=[int]$searcher.ServerSelection;online=[bool]$searcher.Online;excludeDrivers=$policy.ExcludeWUDriversInQualityUpdate;useWSUS=$auPolicy.UseWUServer}; exit 0
 }
 if ($UpdateID -notmatch '^[0-9a-fA-F-]{36}$' -or $Revision -lt 1) {throw 'Invalid update identity'}
 $result=$searcher.Search("IsInstalled=0 and IsHidden=0 and Type='Driver' and UpdateID='$UpdateID' and RevisionNumber=$Revision")
 if ([int]$result.ResultCode -ne 2) {throw 'Update search failed'}
 if ($result.Updates.Count -eq 0) {Emit @{ok=$true;outcome='skip';message='Update no longer offered'};exit 0}
 if ($result.Updates.Count -ne 1) {throw 'Ambiguous update identity'}
 $u=$result.Updates.Item(0)
 if ($u.InstallationBehavior.CanRequestUserInput -or $u.DriverClass -notmatch '^(Net|Bluetooth|Display|MEDIA|AudioEndpoint|HIDClass|Mouse|Keyboard|Image|Camera|Printer|USB|SoftwareComponent|Extension)$' -or $u.Title -match '(?i)firmware|\bBIOS\b|\bRAID\b|\bNVMe\b|storage|SCSI|\bSATA\b') {throw 'Update requires manual review'}
 if (!$u.EulaAccepted) {$u.AcceptEula()}
 $collection=New-Object -ComObject Microsoft.Update.UpdateColl
 [void]$collection.Add($u)
 Emit @{phase='download'}
 $downloader=$session.CreateUpdateDownloader();$downloader.Updates=$collection
 $d=$downloader.Download()
 if ([int]$d.GetUpdateResult(0).ResultCode -ne 2 -or !$u.IsDownloaded) {throw ('Download failed; result '+$d.GetUpdateResult(0).ResultCode+' / '+$d.GetUpdateResult(0).HResult)}
 Emit @{phase='install'}
 $installer=$session.CreateUpdateInstaller();$installer.Updates=$collection;$installer.ForceQuiet=$true;$installer.AllowSourcePrompts=$false
 if ($installer.RebootRequiredBeforeInstallation) {Emit @{ok=$true;outcome='skip';reboot=$true;message='Restart required before installation'};exit 0}
 $r=$installer.Install();$item=$r.GetUpdateResult(0)
 if ([int]$item.ResultCode -ne 2) {Emit @{ok=$false;outcome='error';reboot=[bool]$r.RebootRequired;message=('Install result '+$item.ResultCode+' / '+$item.HResult)};exit 1}
 Emit @{ok=$true;outcome='done';reboot=[bool]$r.RebootRequired;message='Windows Update confirmed installation'}
} catch {Emit @{ok=$false;message=($_.Exception.Message+' (HRESULT 0x'+$_.Exception.HResult.ToString('X8')+')')}; exit 1}
