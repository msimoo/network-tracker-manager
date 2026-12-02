#Requires -RunAsAdministrator
$TaskName = "AD-NMS-Controller"
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Write-Host "Removed Windows service task '$TaskName'."
