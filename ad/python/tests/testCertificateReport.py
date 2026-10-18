import base64
import datetime
import unittest

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID, ObjectIdentifier

from adClient import certificateReport, certificateSource

now = datetime.datetime(2026, 10, 17, 12, 0, tzinfo=datetime.timezone.utc)
upnObjectID = ObjectIdentifier("1.3.6.1.4.1.311.20.2.3")
signingKey = ec.generate_private_key(ec.SECP256R1())


def days(count):
  return now + datetime.timedelta(days=count)


def pem(data):
  return base64.encodebytes(data).decode().replace("\n", "\r\n")


def makeCertificate(commonName, notAfter, dnsNames=(), upn=None, notBefore=None):
  name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, commonName)] if commonName else [])
  names = [x509.DNSName(dnsName) for dnsName in dnsNames]
  if upn:
    names.append(x509.OtherName(upnObjectID, bytes([0x0C, len(upn)]) + upn.encode()))
  builder = (x509.CertificateBuilder().subject_name(name).issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test CA")]))
    .public_key(signingKey.public_key()).serial_number(x509.random_serial_number())
    .not_valid_before(notBefore or days(-400)).not_valid_after(notAfter))
  if names:
    builder = builder.add_extension(x509.SubjectAlternativeName(names), critical=False)
  return builder.sign(signingKey, hashes.SHA256()).public_bytes(serialization.Encoding.DER)


def record(requestID, certificate, disposition=20, requester="STRATA\\HOST$", template="Web Server", commonName=None):
  return {"requestID": requestID, "requester": requester, "disposition": disposition, "submittedWhen": "2026-10-01T00:00:00.0000000Z",
    "commonName": commonName, "template": template, "rawCertificate": pem(certificate) if certificate else None}


def makeCRL(nextUpdate, isDelta=False):
  builder = (x509.CertificateRevocationListBuilder().issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test CA")]))
    .last_update(days(-1)).next_update(nextUpdate))
  if isDelta:
    builder = builder.add_extension(x509.DeltaCRLIndicator(1), critical=True)
  return builder.sign(signingKey, hashes.SHA256()).public_bytes(serialization.Encoding.DER)


def snapshot(records=(), crls=()):
  return {"config": "ca.example\\Test-CA", "records": list(records),
    "crls": [{"name": name, "data": pem(data)} for name, data in crls]}


class TestClassification(unittest.TestCase):
  def testExpiredExpiringAndOkAtTheBoundaries(self):
    report = certificateReport.assess(snapshot([
      record(1, makeCertificate("gone.example", days(-1), ["gone.example"])),
      record(2, makeCertificate("soon.example", days(30), ["soon.example"])),
      record(3, makeCertificate("edge.example", days(31), ["edge.example"])),
      record(4, makeCertificate("later.example", days(32), ["later.example"])),
    ]), now)
    statuses = {certificate["identity"]: certificate["status"] for certificate in report["certificates"]}
    self.assertEqual(statuses, {"gone.example": "expired", "soon.example": "expiring", "edge.example": "expiring",
      "later.example": "ok"})
    self.assertEqual(report["counts"], {"expired": 1, "expiring": 2, "ok": 1, "superseded": 0, "revoked": 0, "pending": 0})

  def testTheWorstCertificateComesFirstAndDaysRemainingCounts(self):
    report = certificateReport.assess(snapshot([
      record(1, makeCertificate("later.example", days(400))),
      record(2, makeCertificate("gone.example", days(-5))),
      record(3, makeCertificate("soon.example", days(10))),
    ]), now)
    self.assertEqual([certificate["identity"] for certificate in report["certificates"]],
      ["gone.example", "soon.example", "later.example"])
    soon = report["certificates"][1]
    self.assertEqual(soon["daysRemaining"], 10)
    self.assertEqual(soon["notAfter"], "2026-10-27T12:00:00Z")

  def testTheExpiringWindowIsAParameter(self):
    certificates = snapshot([record(1, makeCertificate("a.example", days(45)))])
    self.assertEqual(certificateReport.assess(certificates, now, 31)["certificates"][0]["status"], "ok")
    self.assertEqual(certificateReport.assess(certificates, now, 60)["certificates"][0]["status"], "expiring")


class TestIdentity(unittest.TestCase):
  def testSubjectNameThenDNSNameThenAccountNameThenRequester(self):
    report = certificateReport.assess(snapshot([
      record(1, makeCertificate("named", days(100), ["named.example"])),
      record(2, makeCertificate(None, days(101), ["host.example", "alias.example"])),
      record(3, makeCertificate(None, days(102), upn="robot@strata.example")),
      record(4, makeCertificate(None, days(103)), requester="STRATA\\ANON$"),
    ]), now)
    identities = {certificate["requestID"]: certificate["identity"] for certificate in report["certificates"]}
    self.assertEqual(identities, {1: "named", 2: "host.example", 3: "robot@strata.example", 4: "STRATA\\ANON$"})
    self.assertEqual(report["certificates"][1]["dnsNames"], ["host.example", "alias.example"])
    self.assertEqual(report["certificates"][2]["accountNames"], ["robot@strata.example"])


class TestSuperseded(unittest.TestCase):
  def testAnOlderCertificateForTheSameIdentityAndTemplateNeedsNoRotation(self):
    report = certificateReport.assess(snapshot([
      record(21, makeCertificate("feldspar.example", days(51), ["feldspar.example"])),
      record(24, makeCertificate("feldspar.example", days(730), ["feldspar.example"])),
    ]), now)
    self.assertEqual([certificate["requestID"] for certificate in report["certificates"]], [24])
    self.assertEqual([certificate["requestID"] for certificate in report["superseded"]], [21])
    self.assertEqual(report["problems"], [])
    self.assertEqual(report["status"], "ok")

  def testADifferentTemplateIsADifferentCertificate(self):
    report = certificateReport.assess(snapshot([
      record(1, makeCertificate("a.example", days(10)), template="Web Server"),
      record(2, makeCertificate("a.example", days(700)), template="Client"),
    ]), now)
    self.assertEqual(sorted(certificate["requestID"] for certificate in report["certificates"]), [1, 2])
    self.assertEqual(report["counts"]["expiring"], 1)

  def testTheNewerOneIsCurrentEvenWhenItIsListedFirst(self):
    report = certificateReport.assess(snapshot([
      record(9, makeCertificate("a.example", days(700))),
      record(2, makeCertificate("a.example", days(-30))),
    ]), now)
    self.assertEqual([certificate["requestID"] for certificate in report["certificates"]], [9])
    self.assertEqual(report["status"], "ok")


class TestOtherRequests(unittest.TestCase):
  def testRevokedCertificatesAreListedApartAndNotWatched(self):
    report = certificateReport.assess(snapshot([
      record(1, makeCertificate("old.example", days(-10)), disposition=21),
      record(2, makeCertificate("fine.example", days(300))),
    ]), now)
    self.assertEqual([certificate["requestID"] for certificate in report["revoked"]], [1])
    self.assertEqual(report["counts"]["expired"], 0)
    self.assertEqual(report["status"], "ok")

  def testAPendingRequestIsAWarningAndNeedsNoCertificate(self):
    report = certificateReport.assess(snapshot([
      record(24, None, disposition=9, requester="STRATA\\AGATE$", commonName="feldspar.example"),
    ]), now)
    self.assertEqual(report["pending"][0]["requestID"], 24)
    self.assertEqual(report["pending"][0]["commonName"], "feldspar.example")
    self.assertEqual(report["status"], "warning")
    self.assertEqual(report["problems"], ["request 24 from STRATA\\AGATE$ waits for approval"])

  def testFailedAndDeniedRequestsAreIgnored(self):
    report = certificateReport.assess(snapshot([record(1, None, disposition=30), record(2, None, disposition=31)]), now)
    self.assertEqual(report["status"], "ok")
    self.assertEqual(report["counts"]["pending"], 0)

  def testTheCAExchangeCertificateIsNotWatched(self):
    report = certificateReport.assess(snapshot([
      record(6, makeCertificate("Test-CA-Xchg", days(-600), notBefore=days(-700)), template="CAExchange", requester="STRATA\CA$"),
    ]), now)
    self.assertEqual(report["certificates"], [])
    self.assertEqual(report["status"], "ok")

  def testAnUnknownDispositionIsAnError(self):
    with self.assertRaises(ValueError):
      certificateReport.assess(snapshot([record(1, None, disposition=99)]), now)

  def testAnIssuedRequestWithoutACertificateIsAnError(self):
    with self.assertRaises(ValueError):
      certificateReport.assess(snapshot([record(1, None, disposition=20)]), now)


class TestOverallStatus(unittest.TestCase):
  def testAnExpiredCurrentCertificateIsCritical(self):
    report = certificateReport.assess(snapshot([record(1, makeCertificate("a.example", days(-1)))]), now)
    self.assertEqual(report["status"], "critical")
    self.assertEqual(report["problems"], ["a.example expired on 2026-10-16T12:00:00Z (request 1)"])

  def testAnExpiringCertificateIsAWarning(self):
    report = certificateReport.assess(snapshot([record(1, makeCertificate("a.example", days(5)))]), now)
    self.assertEqual(report["status"], "warning")
    self.assertEqual(report["problems"], ["a.example expires on 2026-10-22T12:00:00Z, in 5 days (request 1)"])

  def testAnAuthorityCertificateIsWatchedToo(self):
    report = certificateReport.assess(snapshot([record(1, makeCertificate("Test-CA", days(10)), disposition=15)]), now)
    self.assertEqual(report["status"], "warning")
    self.assertEqual(report["authorityCertificates"][0]["identity"], "Test-CA")
    self.assertEqual(report["problems"], ["the authority certificate Test-CA is expiring"])
    self.assertEqual(report["counts"]["expiring"], 0)


class TestCRLs(unittest.TestCase):
  def testALapsedCRLIsCriticalAndALiveOneIsOk(self):
    report = certificateReport.assess(snapshot(crls=[("Test-CA.crl", makeCRL(days(7))), ("Old.crl", makeCRL(days(-1)))]), now)
    statuses = {crl["name"]: crl["status"] for crl in report["crls"]}
    self.assertEqual(statuses, {"Test-CA.crl": "ok", "Old.crl": "expired"})
    self.assertEqual(report["status"], "critical")
    self.assertEqual(report["problems"], ["Old.crl lapsed on 2026-10-16T12:00:00Z"])

  def testADeltaCRLIsRecognizedAndHoursRemainingCount(self):
    report = certificateReport.assess(snapshot(crls=[("Test-CA+.crl", makeCRL(now + datetime.timedelta(hours=30), True))]), now)
    crl = report["crls"][0]
    self.assertTrue(crl["isDelta"])
    self.assertEqual(crl["hoursRemaining"], 30)
    self.assertEqual(crl["issuer"], "CN=Test CA")


class TestSource(unittest.TestCase):
  def testTheScriptAsksForEveryColumnInOrder(self):
    script = certificateSource.script()
    for key, column in certificateSource.authorityColumns:
      self.assertIn(f"'{key}'", script)
      self.assertIn(f"'{column}'", script)
    self.assertLess(script.index("'RequestID'"), script.index("'RawCertificate'"))
    self.assertNotIn("__KEYS__", script)
    self.assertNotIn("__COLUMNS__", script)

  def testAReplyThatIsNotASnapshotIsAnError(self):
    with self.assertRaises(ValueError):
      certificateSource.parseSnapshot('{"config": "x", "records": []}')
    with self.assertRaises(ValueError):
      certificateSource.parseSnapshot('{"config": "x", "records": [{"requestID": 1}], "crls": []}')

  def testAGoodReplyParses(self):
    text = '{"config": "ca\\\\Test-CA", "records": [], "crls": []}'
    self.assertEqual(certificateSource.parseSnapshot(text), {"config": "ca\\Test-CA", "records": [], "crls": []})


if __name__ == "__main__":
  unittest.main()
