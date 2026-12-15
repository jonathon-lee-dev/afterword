# Installing Afterword on many computers

This is for IT staff putting Afterword on their organisation's computers with a tool such as Microsoft Intune, Group Policy or PDQ Deploy. To install it on one computer by hand, see [INSTALL.md](INSTALL.md).

Afterword records meetings on each person's computer, so every computer that records needs it, even when meetings are processed on a [processing server](../server/README.md).

## How it installs

`scripts\silent_install.cmd`, in the release zip, installs Afterword for the person signed in, without asking anything:

- **It runs as that person, not as an administrator.** It installs into their own folders, so it needs no admin rights.
- **Afterword goes into `%LOCALAPPDATA%\Programs\Afterword`.** Python and the tool that installs it ([uv](https://docs.astral.sh/uv/)) go into the person's profile, as the manual setup puts them. Shortcuts go on their desktop and in their Start menu, and one in their Startup folder, so Afterword starts in the notification area at their next login without being opened first. Each person can switch that off in Afterword's Settings; a later install or update does not switch it back on.
- **It appears in the person's installed apps list** (Settings, Apps) as Afterword, with its version, and can be removed from there.
- **Each person keeps their recordings, transcripts and settings** in `%LOCALAPPDATA%\Afterword`. Nothing goes to a shared folder.
- **Updates.** Each person can update their own copy from the new version's zip, with **Install update from file…** in Afterword's Settings, then **Restart to update**. Each version comes as a full zip (about 32 MB) and an update-only zip (about 2 MB) that leaves out the speaker-separation model. The update-only zip works only over an installed copy. The silent install takes either, but a first install needs the full zip. IT doesn't have to push each new version. If you do push a newer version, the script updates the copy that's there. It never replaces a newer copy with an older one.

## What each computer needs

- **64-bit Windows 10 or 11.**
- **About 7 GB free** in the person's profile.
- **Internet during setup.** Each person's setup downloads about 4.5 GB once, from:
  - `astral.sh` and `github.com`: uv and Python
  - `pypi.org` and `files.pythonhosted.org`: the libraries
  - `huggingface.co` and its download servers: the speech models

  After setup, Afterword goes online only for optional features the person switches on. It never looks for new versions online.
- **Microphone access for desktop apps.** It must be allowed in Windows Settings, under Privacy & security, Microphone. Afterword records the microphone and the computer's own sound.

On a computer that several people sign in to, each person gets their own copy, about 7 GB each.

## Prepare the package

1. Get `Afterword-<version>.zip` and its `.sha256` file from whoever supports Afterword. Check the zip with `Get-FileHash Afterword-<version>.zip` in PowerShell: it must match the `.sha256` file.
2. Unzip it. The `Afterword-<version>` folder it makes is the package. Run `scripts\silent_install.cmd` from inside it.

## Commands

| Task | Command |
|---|---|
| Install, update an older copy, or repair | `scripts\silent_install.cmd` |
| Remove | `scripts\silent_install.cmd -Uninstall` |

Options:

- `-Destination <folder>` installs somewhere else in the person's profile.
- `-Log <file>` writes the log somewhere else.
- `-NoShortcuts` makes no desktop or Start menu shortcut, and does not switch on starting at login. Afterword then switches it on the first time the person opens it.

Exit codes:

| Code | Meaning |
|---|---|
| 0 | Done. Also returned when a newer version is already installed. |
| 1618 | Afterword is open on this computer, so nothing was changed. Try again later. Intune retries this code by default. Only an update or a removal stops for this; a first install doesn't. |
| 1 | Failed. The log says why. Running it again carries on from where it stopped. |

The log is `%LOCALAPPDATA%\Afterword\install.log`, in the person's profile. Setup takes 10 to 30 minutes, depending on the connection.

Removing Afterword keeps the person's recordings, transcripts and settings in `%LOCALAPPDATA%\Afterword`. Delete that folder to remove them too. uv, Python and uv's download cache stay in the profile as well, in `%USERPROFILE%\.local\bin`, `%APPDATA%\uv` and `%LOCALAPPDATA%\uv`, because other programs may use them.

## Microsoft Intune

Add Afterword as a **Windows app (Win32)**:

1. Make the `.intunewin` file with Microsoft's [Win32 Content Prep Tool](https://learn.microsoft.com/intune/intune-service/apps/apps-win32-prepare):

   ```
   IntuneWinAppUtil.exe -c <the unzipped Afterword-<version> folder> -s scripts\silent_install.cmd -o <output folder>
   ```

2. Fill in the program settings:

   | Setting | Value |
   |---|---|
   | Install command | `scripts\silent_install.cmd` |
   | Uninstall command | `scripts\silent_install.cmd -Uninstall` |
   | Install behaviour | **User** |
   | Installation time required | 120 minutes, to leave room for slow connections |
   | Device restart behaviour | No specific action |
   | Return codes | 0 Success, 1618 Retry (both already listed) |

3. Set the requirements: 64-bit, Windows 10 or later.
4. Set the detection rule to **Registry**:

   | Field | Value |
   |---|---|
   | Key path | `HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Uninstall\Afterword` |
   | Value name | `DisplayVersion` |
   | Detection method | String comparison, Equals, the version you are deploying (for example `0.2.33`) |
   | Associated with a 32-bit app on 64-bit clients | No |

   The value is written only when setup finishes, so a half-finished setup isn't counted as installed. Afterword's own updates change it too. If people will update themselves with Install update from file, use **Version comparison, Greater than or equal to** instead of Equals. Otherwise Intune would see an updated copy as missing and reinstall the older version over it. The script refuses to do that, but it still uses a run.
5. Assign it to users or user groups.

To push a newer version, add it as a new app that **supersedes** the old one, with **Uninstall previous version** set to No. The script updates the copy that's there and keeps everything else.

## Group Policy or a logon script

Put the unzipped folder on a share the users can read, and run the script at logon only when the version isn't already there, so logons stay quick:

```
@echo off
reg query "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Afterword" /v DisplayVersion 2>nul | findstr /r /c:"REG_SZ  *0\.2\.33$" >nul
if errorlevel 1 start "" /min "\\server\share\Afterword-0.2.33\scripts\silent_install.cmd"
```

The check matches the whole version, so 0.2.33 does not also match 0.2.330. Put a `\` before each dot of your version, as above. `start` lets the logon carry on while setup runs in the background.

## Things to know

- **The program files aren't code-signed yet.** Some antivirus or application-control tools, such as Windows Defender Application Control or AppLocker, may need Afterword's folder or its Python allowed.
- **No admin rights, by design.** The person can change the files in their own Afterword folder, the same as any program installed per user. That's what lets them update it themselves.
