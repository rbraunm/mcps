"""Reads generic credentials from Windows Credential Manager."""
import ctypes
import ctypes.wintypes as wintypes

genericCredentialType = 1
errorNotFound = 1168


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


def readGenericCredential(targetName):
  """Returns (userName, password) for the generic credential named targetName."""
  advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
  pointer = ctypes.POINTER(credentialRecord)()
  if not advapi32.CredReadW(targetName, genericCredentialType, 0, ctypes.byref(pointer)):
    errorCode = ctypes.get_last_error()
    if errorCode == errorNotFound:
      raise CredentialError(f"no generic credential named {targetName} in Windows Credential Manager")
    raise OSError(errorCode, f"CredReadW failed for {targetName}")
  try:
    record = pointer.contents
    if not record.UserName:
      raise CredentialError(f"the credential {targetName} has no user name")
    password = ctypes.string_at(record.CredentialBlob, record.CredentialBlobSize).decode("utf-16-le")
    return record.UserName, password
  finally:
    advapi32.CredFree(pointer)
