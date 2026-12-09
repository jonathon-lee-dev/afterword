# Put an "Afterword" shortcut, with the app's icon, on the desktop and in the Start menu.
#
#     powershell -ExecutionPolicy Bypass -File scripts\make_shortcut.ps1
#
# scripts\install.bat runs this at the end of setup. Run it again if the Afterword
# folder is moved, because a shortcut holds the full path to the folder.
#
# The shortcut starts the app directly, so no black window flashes up first. It also
# carries the app ID the app gives itself (WINDOWS_APP_ID in app\main.py). Windows uses
# that to tie the running window to the shortcut. Without it, "Pin to taskbar" on the
# running app pins bare Python, which opens nothing.

$ErrorActionPreference = "Stop"
$appId = "Afterword.Desktop"
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root ".venv\Scripts\pythonw.exe"
$icon = Join-Path $root "app\assets\afterword.ico"
if (-not (Test-Path $python)) { throw "Afterword is not set up yet. Run scripts\install.bat first." }
# Afterword.exe is the same Python under Afterword's name, so Task Manager shows "Afterword" (scripts\make_exe.py).
$program = Join-Path $root ".venv\Scripts\Afterword.exe"
if (-not (Test-Path $program)) { $program = $python }

# Windows PowerShell can write a shortcut but not its app ID, so that part goes through the Windows shell directly.
$canSetAppId = $true
try {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;

public static class AfterwordShortcut
{
    [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
    private class ShellLink { }

    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")]
    private interface IPropertyStore
    {
        void GetCount(out uint count);
        void GetAt(uint index, out PropertyKey key);
        void GetValue(ref PropertyKey key, out PropVariant value);
        void SetValue(ref PropertyKey key, ref PropVariant value);
        void Commit();
    }

    [StructLayout(LayoutKind.Sequential, Pack = 4)]
    private struct PropertyKey { public Guid Format; public uint Id; }

    [StructLayout(LayoutKind.Explicit, Size = 24)]
    private struct PropVariant { [FieldOffset(0)] public ushort Type; [FieldOffset(8)] public IntPtr Value; }

    public static void SetAppId(string shortcut, string appId)
    {
        object link = new ShellLink();
        ((IPersistFile)link).Load(shortcut, 2);  // open for reading and writing
        var key = new PropertyKey { Format = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), Id = 5 };  // System.AppUserModel.ID
        var value = new PropVariant { Type = 31, Value = Marshal.StringToCoTaskMemUni(appId) };  // 31: a text value
        try
        {
            var store = (IPropertyStore)link;
            store.SetValue(ref key, ref value);
            store.Commit();
        }
        finally
        {
            Marshal.FreeCoTaskMem(value.Value);
        }
        ((IPersistFile)link).Save(shortcut, true);
    }
}
'@
} catch {
    $canSetAppId = $false
    Write-Warning "The shortcut will work, but pinning the running app to the taskbar will not: $($_.Exception.Message)"
}

$shell = New-Object -ComObject WScript.Shell
foreach ($folder in "Desktop", "Programs") {
    $path = Join-Path ([Environment]::GetFolderPath($folder)) "Afterword.lnk"
    $shortcut = $shell.CreateShortcut($path)
    $shortcut.TargetPath = $program
    $shortcut.Arguments = "-X utf8 -m app.main"
    $shortcut.WorkingDirectory = $root
    $shortcut.IconLocation = "$icon,0"
    $shortcut.Description = "Record a meeting and get a transcript of who said what"
    $shortcut.Save()
    if ($canSetAppId) { [AfterwordShortcut]::SetAppId($path, $appId) }
    $path
}
