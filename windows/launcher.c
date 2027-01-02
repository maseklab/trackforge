/* TrackForge.exe – finds Python 3.10 or newer on this computer and starts app\windows\run.pyw with it; when there is none, it lets
   app\windows\Install_Python.bat install one first. After the launcher of the HB Worker (HB Cluster, the same author, MIT).
   Built by scripts/windows_package.py with MinGW-w64. */
#ifndef UNICODE
#define UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <shellapi.h>
#include <shlobj.h>
#include <stdio.h>
#include <wchar.h>

#define N 2048

static int exists(const wchar_t *p) {
    DWORD a = GetFileAttributesW(p);
    return a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY);
}

static int run(wchar_t *cmd, const wchar_t *cwd, DWORD flags, int wait) {
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    DWORD code = 0;
    ZeroMemory(&si, sizeof(si));
    ZeroMemory(&pi, sizeof(pi));
    si.cb = sizeof(si);
    if (!CreateProcessW(NULL, cmd, NULL, NULL, FALSE, flags, NULL, cwd, &si, &pi)) return -1;
    if (wait) {
        WaitForSingleObject(pi.hProcess, INFINITE);
        GetExitCodeProcess(pi.hProcess, &code);
    }
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    return (int)code;
}

/* A real Python with Tk and venv, not the shortcut to the Microsoft Store. out: its pythonw.exe */
static int try_python(const wchar_t *exe, wchar_t *out) {
    wchar_t low[N], cmd[N + 200], *s;
    if (!exe[0] || !exists(exe)) return 0;
    lstrcpynW(low, exe, N);
    _wcslwr(low);
    if (wcsstr(low, L"windowsapps")) return 0;
    _snwprintf(cmd, N + 199, L"\"%s\" -c \"import sys, tkinter, venv, ensurepip; sys.exit(0 if sys.version_info >= (3, 10) else 1)\"", exe);
    cmd[N + 199] = 0;
    if (run(cmd, NULL, CREATE_NO_WINDOW, 1) != 0) return 0;
    lstrcpynW(out, exe, N);
    s = wcsrchr(out, L'\\');
    if (s && (s - out) + 13 < N) {
        wcscpy(s + 1, L"pythonw.exe");
        if (!exists(out)) lstrcpynW(out, exe, N);
    }
    return 1;
}

static int in_registry(HKEY root, wchar_t *out) {
    /* where the installers of python.org write themselves: Software\Python\PythonCore\3.13\InstallPath */
    int v;
    for (v = 19; v >= 10; v--) {
        wchar_t key[200], dir[N], exe[N];
        DWORD size = sizeof(dir) - sizeof(wchar_t);
        _snwprintf(key, 199, L"Software\\Python\\PythonCore\\3.%d\\InstallPath", v);
        key[199] = 0;
        ZeroMemory(dir, sizeof(dir));
        if (RegGetValueW(root, key, NULL, RRF_RT_REG_SZ | 0x00010000 /* RRF_SUBKEY_WOW6464KEY */, NULL, dir, &size) != ERROR_SUCCESS) continue;
        _snwprintf(exe, N - 1, L"%s%spython.exe", dir, dir[0] && dir[wcslen(dir) - 1] == L'\\' ? L"" : L"\\");
        exe[N - 1] = 0;
        if (try_python(exe, out)) return 1;
    }
    return 0;
}

static int find_python(wchar_t *out) {
    static const wchar_t *base[] = {L"LOCALAPPDATA", L"ProgramFiles", L"SystemDrive", NULL};
    static const wchar_t *form[] = {L"%s\\Programs\\Python\\Python3%d\\python.exe", L"%s\\Python3%d\\python.exe", L"%s\\Python3%d\\python.exe"};
    wchar_t exe[N];
    int i, v;
    if (GetEnvironmentVariableW(L"TRACKFORGE_PYTHON", exe, N) > 0 && try_python(exe, out)) return 1;
    if (in_registry(HKEY_CURRENT_USER, out) || in_registry(HKEY_LOCAL_MACHINE, out)) return 1;
    for (i = 0; base[i]; i++) {
        wchar_t dir[N];
        if (GetEnvironmentVariableW(base[i], dir, N) == 0) continue;
        for (v = 19; v >= 10; v--) {
            _snwprintf(exe, N - 1, form[i], dir, v);
            exe[N - 1] = 0;
            if (try_python(exe, out)) return 1;
        }
    }
    return SearchPathW(NULL, L"python.exe", NULL, N, exe, NULL) > 0 && try_python(exe, out);
}

/* The computer was switched off in the middle of an exchange of versions: the program is not in the folder "app", the previous one waits
   in "app.old". While an exchange is going on (the supervisor tries for 20 s), nothing may be moved here. */
static void mend(const wchar_t *root, const wchar_t *run_pyw) {
    wchar_t old[N], dir[N];
    int i;
    _snwprintf(old, N - 1, L"%s\\app.old\\windows\\run.pyw", root);
    old[N - 1] = 0;
    for (i = 0; i < 60 && !exists(run_pyw) && exists(old); i++) Sleep(500);
    if (exists(run_pyw) || !exists(old)) return;
    _snwprintf(old, N - 1, L"%s\\app.old", root);
    old[N - 1] = 0;
    _snwprintf(dir, N - 1, L"%s\\app", root);
    dir[N - 1] = 0;
    MoveFileW(old, dir);
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, LPWSTR args, int show) {
    wchar_t root[N], app[N], py[N] = {0}, cmd[3 * N], *s;
    (void)inst; (void)prev; (void)show;
    if (GetModuleFileNameW(NULL, root, N - 1) == 0) return 1;
    root[N - 1] = 0;
    s = wcsrchr(root, L'\\');
    if (s) *s = 0;
    _snwprintf(app, N - 1, L"%s\\app\\windows\\run.pyw", root);
    app[N - 1] = 0;
    if (!exists(app)) mend(root, app);
    if (!exists(app)) {
        MessageBoxW(NULL, L"The folder \"app\" is missing. Extract the whole ZIP file first, then start TrackForge.exe.\n\n"
                          L"Chyb\u00ed slo\u017eka \u201eapp\u201c. Nejd\u0159\u00edv rozbalte cel\u00fd soubor ZIP a potom spus\u0165te TrackForge.exe.", L"TrackForge", MB_ICONERROR);
        return 1;
    }
    if (!find_python(py)) {
        _snwprintf(cmd, 3 * N - 1, L"cmd.exe /d /c \"\"%s\\app\\windows\\Install_Python.bat\"\"", root);
        cmd[3 * N - 1] = 0;
        run(cmd, root, CREATE_NEW_CONSOLE, 1);
        if (!find_python(py)) return 1;                        /* the window of the installation said why */
    }
    _snwprintf(cmd, 3 * N - 1, L"\"%s\" \"%s\" %s", py, app, args ? args : L"");
    cmd[3 * N - 1] = 0;
    AllowSetForegroundWindow(ASFW_ANY);                        /* so that an open window of TrackForge may come forward */
    /* not in the folder of the program: an update moves it */
    return run(cmd, GetEnvironmentVariableW(L"LOCALAPPDATA", root, N) ? root : NULL, 0, 0) == -1 ? 1 : 0;
}
