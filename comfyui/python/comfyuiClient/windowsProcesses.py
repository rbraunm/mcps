import ctypes
import json
import os
import re
import winreg
from ctypes import wintypes

processQueryLimitedInformation = 0x1000
processSetQuota = 0x0100
processTerminate = 0x0001
processIDCapacity = 4096
imagePathCapacity = 32768
jobObjectExtendedLimitInformation = 9
jobObjectLimitKillOnJobClose = 0x2000
comfyuiImageSuffix = os.path.normcase(r"\python_embeded\python.exe")
processorKey = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
displayAdapterClassKey = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
displayAdapterSubkeyPattern = re.compile(r"\d{4}")
displayAdapterValues = ("DriverDesc", "DriverVersion", "HardwareInformation.qwMemorySize")


class IOCounters(ctypes.Structure):
  _fields_ = [(name, ctypes.c_ulonglong) for name in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class BasicLimitInformation(ctypes.Structure):
  _fields_ = [
    ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
    ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
    ("LimitFlags", wintypes.DWORD),
    ("MinimumWorkingSetSize", ctypes.c_size_t),
    ("MaximumWorkingSetSize", ctypes.c_size_t),
    ("ActiveProcessLimit", wintypes.DWORD),
    ("Affinity", ctypes.c_size_t),
    ("PriorityClass", wintypes.DWORD),
    ("SchedulingClass", wintypes.DWORD),
  ]


class ExtendedLimitInformation(ctypes.Structure):
  _fields_ = [
    ("BasicLimitInformation", BasicLimitInformation),
    ("IoInfo", IOCounters),
    ("ProcessMemoryLimit", ctypes.c_size_t),
    ("JobMemoryLimit", ctypes.c_size_t),
    ("PeakProcessMemoryUsed", ctypes.c_size_t),
    ("PeakJobMemoryUsed", ctypes.c_size_t),
  ]


kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
  ctypes.POINTER(wintypes.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.K32EnumProcesses.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
kernel32.K32EnumProcesses.restype = wintypes.BOOL
kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
kernel32.CreateJobObjectW.restype = wintypes.HANDLE
kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
kernel32.SetInformationJobObject.restype = wintypes.BOOL
kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
kernel32.AssignProcessToJobObject.restype = wintypes.BOOL


def listProcesses():
  """(process ID, image path) of every process this account may query."""
  processIDs = (wintypes.DWORD * processIDCapacity)()
  bytesReturned = wintypes.DWORD()
  if not kernel32.K32EnumProcesses(processIDs, ctypes.sizeof(processIDs), ctypes.byref(bytesReturned)):
    raise ctypes.WinError(ctypes.get_last_error())
  processCount = bytesReturned.value // ctypes.sizeof(wintypes.DWORD)
  if processCount == processIDCapacity:
    raise RuntimeError(f"more than {processIDCapacity} processes are running; raise processIDCapacity")
  processes = []
  for processID in processIDs[:processCount]:
    processHandle = kernel32.OpenProcess(processQueryLimitedInformation, False, processID)
    # System and protected processes refuse the handle; none of them can be a ComfyUI.
    if not processHandle:
      continue
    try:
      imagePath = ctypes.create_unicode_buffer(imagePathCapacity)
      pathLength = wintypes.DWORD(imagePathCapacity)
      if kernel32.QueryFullProcessImageNameW(processHandle, 0, imagePath, ctypes.byref(pathLength)):
        processes.append((processID, imagePath.value))
    finally:
      kernel32.CloseHandle(processHandle)
  return processes


def findComfyUIProcesses():
  """Every process running a ComfyUI portable's embedded interpreter, from any install."""
  return sorted((processID, imagePath) for processID, imagePath in listProcesses()
    if os.path.normcase(imagePath).endswith(comfyuiImageSuffix))


class KillOnCloseJob:
  """A Job Object whose processes die when its last handle closes, so a child cannot outlive this server."""

  def __init__(self):
    self.handle = kernel32.CreateJobObjectW(None, None)
    if not self.handle:
      raise ctypes.WinError(ctypes.get_last_error())
    information = ExtendedLimitInformation()
    information.BasicLimitInformation.LimitFlags = jobObjectLimitKillOnJobClose
    if not kernel32.SetInformationJobObject(self.handle, jobObjectExtendedLimitInformation, ctypes.byref(information),
        ctypes.sizeof(information)):
      error = ctypes.WinError(ctypes.get_last_error())
      self.close()
      raise error

  def assign(self, processID):
    processHandle = kernel32.OpenProcess(processSetQuota | processTerminate, False, processID)
    if not processHandle:
      raise ctypes.WinError(ctypes.get_last_error())
    try:
      if not kernel32.AssignProcessToJobObject(self.handle, processHandle):
        raise ctypes.WinError(ctypes.get_last_error())
    finally:
      kernel32.CloseHandle(processHandle)

  def close(self):
    if self.handle:
      kernel32.CloseHandle(self.handle)
      self.handle = None


def readValues(key):
  entries = [winreg.EnumValue(key, index) for index in range(winreg.QueryInfoKey(key)[1])]
  return {name: data for name, data, _ in entries}


def displayAdapters():
  adapters = []
  with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, displayAdapterClassKey) as classKey:
    for index in range(winreg.QueryInfoKey(classKey)[0]):
      subkeyName = winreg.EnumKey(classKey, index)
      if not displayAdapterSubkeyPattern.fullmatch(subkeyName):
        continue
      with winreg.OpenKey(classKey, subkeyName) as adapterKey:
        values = readValues(adapterKey)
      adapters.append({name: values[name] for name in displayAdapterValues if name in values})
  return sorted(adapters, key=lambda adapter: json.dumps(adapter, sort_keys=True))


def hardwareFingerprint():
  # The registry, not WMI (which times out under load) or environment variables (which the MCP client trims).
  with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, processorKey) as key:
    processor = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
  return {"logicalProcessors": os.cpu_count(), "processor": processor, "displayAdapters": displayAdapters()}
