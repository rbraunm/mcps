"""Reads and writes generic credentials in Windows Credential Manager."""
import ctypes
import ctypes.wintypes as wintypes

genericCredentialType = 1
persistLocalMachine = 2
errorNotFound = 1168
maximumBlobBytes = 2560


class CredentialError(Exception):
  pass


class credentialRecord(ctypes.Structure):
  _fields_ = [
    ("Flags", wintypes.DWORD),
    ("Type", wintypes.DWORD),
    ("TargetName", wintypes.LPWSTR),
    ("Comment", wintypes.LPWSTR),
    ("LastWritten", wintypes.FILETIME),
    ("CredentialBlobSize", wintypes.DWORD),
    ("CredentialBlob", ctypes.POINTER(ctypes.c_byte)),
    ("Persist", wintypes.DWORD),
    ("AttributeCount", wintypes.DWORD),
    ("Attributes", ctypes.c_void_p),
    ("TargetAlias", wintypes.LPWSTR),
    ("UserName", wintypes.LPWSTR),
  ]


def openCredential(targetName):
  """Returns (advapi32, pointer), or (advapi32, None) when no generic credential is named targetName."""
  advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
  pointer = ctypes.POINTER(credentialRecord)()
  if advapi32.CredReadW(targetName, genericCredentialType, 0, ctypes.byref(pointer)):
    return advapi32, pointer
  errorCode = ctypes.get_last_error()
  if errorCode == errorNotFound:
    return advapi32, None
  raise OSError(errorCode, f"CredReadW failed for {targetName}")


def hasGenericCredential(targetName):
  advapi32, pointer = openCredential(targetName)
  if pointer is None:
    return False
  advapi32.CredFree(pointer)
  return True


def readGenericCredential(targetName):
  """Returns (userName, password) for the generic credential named targetName."""
  advapi32, pointer = openCredential(targetName)
  if pointer is None:
    raise CredentialError(f"no generic credential named {targetName} in Windows Credential Manager")
  try:
    record = pointer.contents
    if not record.UserName:
      raise CredentialError(f"the credential {targetName} has no user name")
    password = ctypes.string_at(record.CredentialBlob, record.CredentialBlobSize).decode("utf-16-le")
    return record.UserName, password
  finally:
    advapi32.CredFree(pointer)


def writeGenericCredential(targetName, userName, password, comment):
  """Creates or replaces the generic credential named targetName for this Windows user on this machine."""
  blob = password.encode("utf-16-le")
  if len(blob) > maximumBlobBytes:
    raise CredentialError(f"the secret for {targetName} is {len(blob)} bytes; Credential Manager holds {maximumBlobBytes}")
  buffer = ctypes.create_string_buffer(blob, len(blob))
  record = credentialRecord(Type=genericCredentialType, TargetName=targetName, Comment=comment,
    CredentialBlobSize=len(blob), CredentialBlob=ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)),
    Persist=persistLocalMachine, UserName=userName)
  advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
  if not advapi32.CredWriteW(ctypes.byref(record), 0):
    raise OSError(ctypes.get_last_error(), f"CredWriteW failed for {targetName}")


def deleteGenericCredential(targetName):
  advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
  if not advapi32.CredDeleteW(targetName, genericCredentialType, 0):
    errorCode = ctypes.get_last_error()
    if errorCode == errorNotFound:
      raise CredentialError(f"no generic credential named {targetName} in Windows Credential Manager")
    raise OSError(errorCode, f"CredDeleteW failed for {targetName}")
