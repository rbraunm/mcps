"""Reads the certificate authority's database and CRL files on its host, over WinRM, in one PowerShell run."""
import json

authorityColumns = (
  ("requestID", "RequestID"),
  ("requester", "Request.RequesterName"),
  ("disposition", "Request.Disposition"),
  ("submittedWhen", "Request.SubmittedWhen"),
  ("commonName", "CommonName"),
  ("template", "CertificateTemplate"),
  ("rawCertificate", "RawCertificate"),
)

# The view returns the cells of a row in the order the columns were requested. The CA's configuration string is the
# local one (CC_LOCALCONFIG), so the script needs no name for the authority.
collectScript = r"""
$ErrorActionPreference = 'Stop'
$keys = @(__KEYS__)
$columns = @(__COLUMNS__)
$config = (New-Object -ComObject CertificateAuthority.Config).GetConfig(3)
$view = New-Object -ComObject CertificateAuthority.View
$view.OpenConnection($config)
$view.SetResultColumnCount($columns.Count)
foreach ($column in $columns) { $view.SetResultColumn($view.GetColumnIndex($false, $column)) }
$rows = $view.OpenView()
$records = New-Object System.Collections.ArrayList
while ($rows.Next() -ne -1) {
  $record = [ordered]@{}
  $cells = $rows.EnumCertViewColumn()
  $position = 0
  while ($cells.Next() -ne -1) {
    $value = $cells.GetValue(1)
    if ($value -is [datetime]) { $value = $value.ToUniversalTime().ToString('o') }
    $record[$keys[$position]] = $value
    $position++
  }
  [void]$records.Add($record)
}
$crls = New-Object System.Collections.ArrayList
$publishFolder = Join-Path $env:windir 'System32\CertSrv\CertEnroll'
foreach ($file in Get-ChildItem -LiteralPath $publishFolder -Filter '*.crl') {
  [void]$crls.Add([ordered]@{ name = $file.Name; data = [Convert]::ToBase64String([System.IO.File]::ReadAllBytes($file.FullName)) })
}
[ordered]@{ config = $config; records = $records.ToArray(); crls = $crls.ToArray() } | ConvertTo-Json -Depth 5 -Compress
"""


def script():
  keys = ", ".join(f"'{key}'" for key, _ in authorityColumns)
  columns = ", ".join(f"'{column}'" for _, column in authorityColumns)
  return collectScript.replace("__KEYS__", keys).replace("__COLUMNS__", columns)


def parseSnapshot(text):
  """The collection script's output as a dict with config, records, and crls; anything else is an error."""
  snapshot = json.loads(text)
  if not isinstance(snapshot, dict) or set(snapshot) != {"config", "records", "crls"}:
    raise ValueError("the certificate authority reply is not config, records, and crls")
  for record in snapshot["records"]:
    missing = [key for key, _ in authorityColumns if key not in record]
    if missing:
      raise ValueError(f"a certificate authority record lacks {', '.join(missing)}")
  return snapshot


def readSnapshot(connection):
  return parseSnapshot(connection.runScript(script()))
