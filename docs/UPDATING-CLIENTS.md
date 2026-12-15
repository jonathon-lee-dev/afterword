# Updating Afterword on a client computer

Last updated 15 December 2026. Afterword 0.2.39 was the newest version then.

Every client on Afterword 0.2.37 or earlier needs one update by hand, to the newest version. After that, each update is a 2 MB file the client installs from Settings with **Install update from file…**.

Open Afterword's **Settings**, page **General**, section **Updates**, to see which applies:

| What the Updates section shows | Version | What to do |
| --- | --- | --- |
| A **Check for updates** button | 0.2.37 or earlier | The first update, by hand (below) |
| An **Install update from file…** button | 0.2.38 or later | Later updates (below) |

**Check for updates** no longer finds anything, because the code is now private. On those copies it says "No version of Afterword has been published yet." That is expected.

## Before you start

Have the right file, sign in as the person who uses Afterword, and make sure Afterword is closed.

- **The files.** They are in the `dist` folder of the Afterword folder on your computer, and on the private Releases page. Each zip has a `.sha256` file beside it; always send the two together.

  | File | Size | Use it for |
  | --- | --- | --- |
  | `Afterword-<version>.zip`, the newest | 32 MB | The first update by hand, and any first install |
  | `Afterword-<version>-update.zip` | about 2.4 MB | Later updates of a copy that is already installed |

- **Sign in as the person who uses Afterword.** Each person has their own copy in their own Windows account. Signed in as yourself or as an admin, you would update a different copy, or none.
- **Afterword must be closed.** Right-click its icon by the clock and choose **Quit Afterword**. Closing the window is not enough. If a meeting is being recorded or processed, wait for it to finish.
- **Nothing is lost.** Recordings, transcripts, saved voices and settings are kept in `%LOCALAPPDATA%\Afterword`, apart from the app, and updating never touches them.

## Getting the files onto the client

Put the zip and its `.sha256` file in the client's `Downloads` folder, side by side. Any of these works:

| Way | How | Best for |
| --- | --- | --- |
| Remote Desktop, copy and paste | Copy both files on your computer, then paste them into the client's `Downloads` folder in the Remote Desktop window. | Either zip, while you are connected |
| Remote Desktop, shared drive | Before connecting: **Show Options**, **Local Resources**, **More…**, tick **Drives**. The client then sees your drive as `\\tsclient\C`. | When copy and paste of files is turned off |
| OneDrive or SharePoint link | **Share**, **Specific people**, enter the person's email, and set the link to expire after a week. | Either zip, when you are not connected |
| Teams chat | Drag both files into a chat with the person. | Either zip |
| Email | Attach both files. | The update zip only: the full zip is too big for most email |

## First update (once per client)

Run the silent install from the newest full zip, `Afterword-<version>.zip`, pointed at the client's Afterword folder. It takes about a minute, and up to a few minutes if libraries need downloading.

1. **Find the client's Afterword folder.** Right-click the **Afterword** shortcut on the desktop or in the Start menu, choose **Properties**, and read the **Start in** box. Copy that folder path.
   - Installed by the silent install or IT, it is `C:\Users\<name>\AppData\Local\Programs\Afterword`.
   - Set up by hand, it is wherever the zip was unzipped, often `Documents\Afterword`.
2. **Unzip the new version.** In `Downloads`, right-click `Afterword-<version>.zip`, choose **Extract All…** and click **Extract**. Inside the folder it makes, open `Afterword-<version>`, then `scripts`.
3. **Quit Afterword:** right-click its icon by the clock, **Quit Afterword**.
4. **Run the silent install.**
   - If the folder from step 1 is `AppData\Local\Programs\Afterword`: double-click `silent_install.cmd`.
   - Any other folder: click in the address bar of the `scripts` window, type `cmd`, press Enter, and run this with the folder from step 1:

     ```
     silent_install.cmd -Destination "C:\Users\<name>\Documents\Afterword"
     ```

   A black window may flash up and close. It closes when the install is finished.
5. **Check it worked.** Start Afterword. In **Settings**, **General**, **Updates**, it should say "This is Afterword *version*." with the new version number and an **Install update from file…** button.
6. **Tidy up.** Delete the zip and the unzipped folder from `Downloads`.

The install writes a log at `%LOCALAPPDATA%\Afterword\install.log`. Its last line reads "Afterword *version* is installed." when all went well.

## Later updates (0.2.38 and later)

From 0.2.38 on, the client or you install each new version from Afterword's Settings, in about two minutes. You or the person can click through these steps.

1. **Put the update zip in `Downloads`:** `Afterword-<version>-update.zip` and its `.sha256` file, side by side. Do not unzip it.
2. **Open Settings.** In Afterword, open **Settings**, page **General**, and click **Install update from file…**.
3. **Choose the zip.** Afterword checks it and says "Afterword *version* is ready to install."
4. **Click Restart to update.** Afterword closes, and a small **Updating Afterword** window shows its progress. Leave it to finish.
5. **Afterword opens again** by itself and says "Afterword is updated to *version*."
6. **Tidy up.** Delete the zip and its `.sha256` file from `Downloads`.

If anything fails during the update, Afterword puts the previous version back and opens it, so the client can keep working.

## If something goes wrong

Afterword says what went wrong in plain words. Find the message below.

| Message or problem | What to do |
| --- | --- |
| "No version of Afterword has been published yet" (after **Check for updates**) | Expected on 0.2.37 and earlier. Do the first update by hand. |
| "This file is not an Afterword update" | Choose the `.zip` file itself, not a folder unzipped from it. If it still appears, send the zip again. |
| "…does not match its checksum file…" | The zip was damaged or changed on the way. Send it again. |
| "…the version already installed" or "…older than this one…" | Nothing to do, or send the newer zip. |
| "…needs a different speaker-separation model…" or "This update-only file needs …" | Send the full `Afterword-<version>.zip` instead of the update zip. |
| "This is a developer's copy…" or "…was not set up by scripts\install…" | Update with the silent install, as in the first update. |
| **Restart to update** says a meeting is being recorded or processed | Wait until it finishes, then click **Restart to update** again. |
| The update failed and the old version came back | The client keeps working on the old version. Get the log named in the message, `%LOCALAPPDATA%\Afterword\update\update.log`, and check it, then try again. |
| The silent install changed nothing | Afterword was still open. Quit it from its icon by the clock, then run the silent install again. |
| The silent install stopped part-way | Run it again: it carries on from where it stopped. The reason is in `%LOCALAPPDATA%\Afterword\install.log`. |
