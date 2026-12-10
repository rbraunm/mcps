"""Turns the certificate authority's database and CRLs into a status: which certificates are expired, due for
rotation, or in good standing."""
import base64
import datetime

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.x509.oid import NameOID

defaultExpiringDays = 31
upnObjectID = "1.3.6.1.4.1.311.20.2.3"
deltaCRLIndicatorObjectID = "2.5.29.27"
statusSeverity = {"expired": 0, "expiring": 1, "ok": 2}

# The view's Request.Disposition values (DB_DISP_*). Requests that never produced a certificate, or only the
# authority's own bookkeeping, are not certificates to watch.
dispositionKinds = {
  9: "pending",
  15: "authority",
  16: "authority",
  20: "issued",
  21: "revoked",
}
ignoredDispositions = {8, 12, 17, 30, 31}
# The CA's own short-lived encryption certificate (seven days), reissued only when key archival needs it.
ignoredTemplates = {"CAExchange"}


def timestamp(moment):
  return moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def classify(notAfter, now, expiringDays):
  if notAfter <= now:
    return "expired"
  if notAfter <= now + datetime.timedelta(days=expiringDays):
    return "expiring"
  return "ok"


def subjectName(certificate, attribute):
  values = certificate.subject.get_attributes_for_oid(attribute)
  return values[0].value if values else None


def derUTF8String(value):
  if len(value) < 2 or value[0] != 0x0C:
    raise ValueError("an alternative name that should be a UTF8String is not")
  length, offset = value[1], 2
  if length & 0x80:
    count = length & 0x7F
    length, offset = int.from_bytes(value[2:2 + count], "big"), 2 + count
  return value[offset:offset + length].decode("utf-8")


def alternativeNames(certificate):
  try:
    extension = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
  except x509.ExtensionNotFound:
    return [], []
  dnsNames = extension.get_values_for_type(x509.DNSName)
  userNames = [derUTF8String(name.value) for name in extension if isinstance(name, x509.OtherName)
    and name.type_id.dotted_string == upnObjectID]
  return dnsNames, userNames + extension.get_values_for_type(x509.RFC822Name)


def describeCertificate(record, now, expiringDays):
  if not record["rawCertificate"]:
    raise ValueError(f"request {record['requestID']} has no certificate")
  certificate = x509.load_der_x509_certificate(base64.b64decode(record["rawCertificate"]))
  dnsNames, accountNames = alternativeNames(certificate)
  identity = subjectName(certificate, NameOID.COMMON_NAME) or (dnsNames or accountNames or [None])[0] or record["requester"]
  notAfter = certificate.not_valid_after_utc
  return {
    "requestID": int(record["requestID"]),
    "identity": identity,
    "dnsNames": dnsNames,
    "accountNames": accountNames,
    "template": record["template"],
    "requester": record["requester"],
    "serialNumber": format(certificate.serial_number, "X"),
    "thumbprint": certificate.fingerprint(hashes.SHA1()).hex().upper(),
    "notBefore": timestamp(certificate.not_valid_before_utc),
    "notAfter": timestamp(notAfter),
    "daysRemaining": (notAfter - now).days,
    "status": classify(notAfter, now, expiringDays),
  }


def describeCRL(entry, now):
  crl = x509.load_der_x509_crl(base64.b64decode(entry["data"]))
  nextUpdate = crl.next_update_utc
  isDelta = any(extension.oid.dotted_string == deltaCRLIndicatorObjectID for extension in crl.extensions)
  return {
    "name": entry["name"],
    "isDelta": isDelta,
    "issuer": crl.issuer.rfc4514_string(),
    "thisUpdate": timestamp(crl.last_update_utc),
    "nextUpdate": timestamp(nextUpdate),
    "hoursRemaining": int((nextUpdate - now).total_seconds() // 3600),
    "status": "expired" if nextUpdate <= now else "ok",
  }


def groupKey(certificate):
  return (certificate["identity"].lower(), certificate["template"])


def sortKey(certificate):
  return (statusSeverity[certificate["status"]], certificate["notAfter"], certificate["identity"].lower())


def assess(snapshot, now, expiringDays=defaultExpiringDays):
  """The status of everything in a snapshot at a moment. A certificate is current when no other issued certificate
  for the same identity and template outlives it; the older ones are superseded and do not need rotating."""
  issued, revoked, authorities, pending = [], [], [], []
  for record in snapshot["records"]:
    disposition = int(record["disposition"])
    if disposition in ignoredDispositions:
      continue
    if disposition not in dispositionKinds:
      raise ValueError(f"request {record['requestID']} has the unknown disposition {disposition}")
    if record["template"] in ignoredTemplates:
      continue
    kind = dispositionKinds[disposition]
    if kind == "pending":
      pending.append({"requestID": int(record["requestID"]), "requester": record["requester"],
        "commonName": record["commonName"], "template": record["template"],
        "submittedWhen": record["submittedWhen"]})
      continue
    certificate = describeCertificate(record, now, expiringDays)
    {"issued": issued, "revoked": revoked, "authority": authorities}[kind].append(certificate)

  latest = {}
  for certificate in issued:
    key = groupKey(certificate)
    if key not in latest or certificate["notAfter"] > latest[key]["notAfter"]:
      latest[key] = certificate
  current = sorted((certificate for certificate in issued if latest[groupKey(certificate)] is certificate), key=sortKey)
  superseded = sorted((certificate for certificate in issued if latest[groupKey(certificate)] is not certificate),
    key=lambda certificate: (certificate["identity"].lower(), certificate["notAfter"]))
  crls = [describeCRL(entry, now) for entry in snapshot["crls"]]

  problems = []
  for certificate in current:
    if certificate["status"] == "expired":
      problems.append(f"{certificate['identity']} expired on {certificate['notAfter']} (request {certificate['requestID']})")
    elif certificate["status"] == "expiring":
      problems.append(f"{certificate['identity']} expires on {certificate['notAfter']}, in {certificate['daysRemaining']} "
        f"days (request {certificate['requestID']})")
  for certificate in authorities:
    if certificate["status"] != "ok":
      problems.append(f"the authority certificate {certificate['identity']} is {certificate['status']}")
  for crl in crls:
    if crl["status"] == "expired":
      problems.append(f"{crl['name']} lapsed on {crl['nextUpdate']}")
  for request in pending:
    problems.append(f"request {request['requestID']} from {request['requester']} waits for approval")

  if any(certificate["status"] == "expired" for certificate in current + authorities) or any(
      crl["status"] == "expired" for crl in crls):
    status = "critical"
  elif problems:
    status = "warning"
  else:
    status = "ok"
  return {
    "authority": snapshot["config"],
    "checked": timestamp(now),
    "expiringDays": expiringDays,
    "status": status,
    "counts": {
      "expired": sum(certificate["status"] == "expired" for certificate in current),
      "expiring": sum(certificate["status"] == "expiring" for certificate in current),
      "ok": sum(certificate["status"] == "ok" for certificate in current),
      "superseded": len(superseded),
      "revoked": len(revoked),
      "pending": len(pending),
    },
    "problems": problems,
    "certificates": current,
    "authorityCertificates": sorted(authorities, key=sortKey),
    "crls": crls,
    "pending": pending,
    "superseded": superseded,
    "revoked": revoked,
  }
