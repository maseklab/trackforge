"""Windows: a process together with everything it starts, as one Job object. The tools end with it, also when the server is killed, and
all of them can be paused at once. Only ctypes, nothing to install."""
import ctypes
import os
import subprocess

if os.name == "nt":
    from ctypes import wintypes as w
    k32, ntdll = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("ntdll")
    k32.CreateJobObjectW.restype = w.HANDLE
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    k32.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    k32.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k32.QueryInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.c_void_p]
    k32.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
    k32.CloseHandle.argtypes = [w.HANDLE]
    k32.OpenProcess.restype = w.HANDLE
    k32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    ntdll.NtSuspendProcess.argtypes = ntdll.NtResumeProcess.argtypes = [w.HANDLE]

CREATE_SUSPENDED = 0x4
KILL_ON_JOB_CLOSE = 0x2000
SUSPEND_RESUME = 0x0800


class _Limits(ctypes.Structure):          # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    _fields_ = [("times", ctypes.c_int64 * 2), ("flags", ctypes.c_uint32), ("ws", ctypes.c_size_t * 2), ("active", ctypes.c_uint32), ("affinity", ctypes.c_size_t),
                ("priority", ctypes.c_uint32), ("scheduling", ctypes.c_uint32), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]


class _Pids(ctypes.Structure):            # JOBOBJECT_BASIC_PROCESS_ID_LIST
    _fields_ = [("assigned", ctypes.c_uint32), ("listed", ctypes.c_uint32), ("pids", ctypes.c_size_t * 256)]


def popen(cmd, **kw):
    """subprocess.Popen in a job of its own; returns (process, job). The process begins to run only when it is in the job, so nothing it
    starts can escape."""
    kw["creationflags"] = kw.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW | CREATE_SUSPENDED
    p = subprocess.Popen(cmd, **kw)
    return p, Job(p)


class Job:
    def __init__(self, proc):
        self.h = k32.CreateJobObjectW(None, None)
        lim = _Limits()
        lim.flags = KILL_ON_JOB_CLOSE
        self.ok = bool(self.h and k32.SetInformationJobObject(self.h, 9, ctypes.byref(lim), ctypes.sizeof(lim)) and
                       k32.AssignProcessToJobObject(self.h, int(proc._handle)))
        ntdll.NtResumeProcess(int(proc._handle))

    def pids(self):
        got = _Pids()
        if not self.h or not k32.QueryInformationJobObject(self.h, 3, ctypes.byref(got), ctypes.sizeof(got), None):
            return []
        return [int(x) for x in got.pids[:got.listed]]

    def pause(self, on):
        for pid in self.pids():
            h = k32.OpenProcess(SUSPEND_RESUME, False, pid)
            if h:
                (ntdll.NtSuspendProcess if on else ntdll.NtResumeProcess)(h)
                k32.CloseHandle(h)

    def kill(self):
        if self.h:
            k32.TerminateJobObject(self.h, 1)

    def close(self):
        if self.h:
            k32.CloseHandle(self.h)
            self.h = None
