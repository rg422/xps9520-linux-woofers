# Collect the Realtek driver files on Windows (XPS 15 9520)

Goal: get the Windows audio driver binaries that set up the woofer amplifiers
(TI TAS2770, controlled by the Realtek driver), so they can be analysed on Linux.
Everything here only **reads and copies** files. Nothing on Windows is changed.

## Run in PowerShell (normal user is fine; admin not needed)

```powershell
$out = "$env:USERPROFILE\Desktop\xps9520-windriver"
New-Item -ItemType Directory -Force $out | Out-Null
$repo = "C:\Windows\System32\DriverStore\FileRepository"

# 1. The Realtek driver package in use (RTKVHD64.sys + its .inf/.cat and data files)
Get-ChildItem $repo -Directory -Filter "hdxdellsstcsmb2018.inf_amd64_*" |
  ForEach-Object { Copy-Item $_.FullName "$out\$($_.Name)" -Recurse -Force }

# 2. Dell extension packages (may carry amp tuning / config files)
Get-ChildItem $repo -Directory -Filter "hdx_dellcsmbext*.inf_amd64_*" |
  ForEach-Object { Copy-Item $_.FullName "$out\$($_.Name)" -Recurse -Force }

# 3. Any other driver-store file that looks amp related
Get-ChildItem $repo -Recurse -File -Include *2770*,*tas2*,*smartamp*,*tisa*,*SmartAmp* -ErrorAction SilentlyContinue |
  ForEach-Object { $d = Join-Path $out ("extra\" + $_.Directory.Name); New-Item -ItemType Directory -Force $d | Out-Null; Copy-Item $_.FullName $d -Force }

# 4. Which package/version is actually loaded for the speakers
Get-CimInstance Win32_PnPSignedDriver | Where-Object { $_.DeviceName -match 'Realtek|Smart Sound' } |
  Select-Object DeviceName, DriverVersion, InfName, DriverDate | Format-Table -AutoSize |
  Out-String -Width 200 | Set-Content "$out\loaded_drivers.txt"

# 5. Full Realtek driver registry key (ExtAmp settings etc.) as text
reg export "HKLM\SYSTEM\CurrentControlSet\Control\Class\{4d36e96c-e325-11ce-bfc1-08002be10318}" "$out\media_class.reg" /y | Out-Null

Compress-Archive -Path "$out\*" -DestinationPath "$env:USERPROFILE\Desktop\xps9520-windriver.zip" -Force
Get-Item "$env:USERPROFILE\Desktop\xps9520-windriver.zip" | Select-Object FullName, Length
```

Then copy `xps9520-windriver.zip` from the Desktop to a USB stick or Google Drive,
boot back into Ubuntu, and put it in `~/Downloads`.
