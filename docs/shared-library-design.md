# Shared library on the server: design

15 December 2026. A proposal: steps 1 and 2 of section 11 are built, which change nothing a person sees: the computers have permanent ids, and the server can keep a library that no computer uses yet. It extends the processing server (docs/server-design.md) and reverses two of its rules, so the questions in section 12 need answers before it is switched on for a client.

## 1. Summary

Today each computer keeps its own meetings, people and voiceprints, and no other computer can see them. With a shared library, the organisation's server keeps them all, and every computer that is connected to it shows the same meetings and recognises the same voices.

- A meeting recorded on one computer appears in the meetings list of the others, with its transcript, summary and recording.
- A voice named on one computer is recognised in meetings recorded on any other.
- A correction made on one computer shows on the others.
- Deleting a meeting, or forgetting a person's voice, removes it from the server and from every computer.

Recording still happens on the computer, and never waits for the server. A computer that cannot reach the server keeps working with what it has, and catches up when the server answers again.

The shared library is optional and off to begin with, like the processing server itself. It needs the server; it does not need meetings to be processed there.

## 2. What changes

| | Today | With the shared library |
|---|---|---|
| Recording | On the computer | No change |
| Where a meeting is kept | On the computer that recorded it | On the server, and on each computer that has opened it |
| People and voiceprints | Each computer has its own | One set on the server; each computer keeps a copy |
| Who can see a meeting | The computer that recorded it | Every computer in the same library (section 3) |
| The server after a job | Deletes the recording and transcript | Keeps them, in the library |
| Master copy | The laptop | **The server.** It must be backed up (section 9). |
| Settings, AI keys, Microsoft 365 sign-ins, chosen microphone | On the computer | No change: never sent |

Two rules in docs/server-design.md change: "the server keeps a copy only while it works on it" (section 5 there) and "voiceprints are not pooled". The README's promise for server mode, "nothing leaves your organisation's network", still holds.

## 3. Who sees what

The server holds one or more **libraries**. Each computer's key belongs to one library, chosen when the administrator adds the computer:

    python -m server add-device "Reception laptop" --library Office

Computers in the same library share everything in it: meetings, people and voiceprints. Computers in different libraries share nothing.

- **One library for everyone** is the default, and the simplest: every computer sees every meeting.
- **A library for each team, or for each person with two computers**, keeps meetings apart. The cost is that a voice named in one library is not known in another.

**Decided 15 December 2026: one library for everyone to begin with.** This may change, so each key still carries a library's name, and more libraries can be added later without changing the app.

There are no user accounts: a key stands for a computer, as it does today. Sharing one meeting with chosen people is not in this design.

## 4. What is kept on the server

For each meeting: `meeting.json`, the two sound tracks, `transcript.json`, `transcript.raw.json`, `embeddings.npz` and `summary.json`. Exports are not kept, because every computer makes them from the transcript. The `live/` folder is not kept: it is working data from the recording.

For each person: name, email, and their voiceprints, each with its eight-second clip so the People page can play it on any computer.

Not kept: settings, AI keys and AI usage, Microsoft 365 sign-ins, and which person is each computer's owner.

The vocabulary (words to correct) is not shared in the first version; it can be added the same way later.

## 5. How the computers and the server stay in step

### 5.1 The same identity everywhere

Each computer numbers its people 1, 2, 3 on its own, and transcripts store those numbers. Person 5 on one laptop is not person 5 on another. So every person, voiceprint and meeting gets a **permanent id**, a random code made once (such as `p_3f9a…`), that is the same on every computer and on the server.

- The computer keeps its own numbers for its own use, and stores the permanent id beside each (database layout 4).
- A transcript sent to the server carries the permanent ids. A computer that receives one fills in its own numbers.
- A meeting's folder name (its start time) is not its identity: two computers can start a meeting in the same second.

As built (`app/store/ids.py`, `app/store/db.py`): the ids are `p_`, `v_` or `m_` and 32 hex digits, in a `uid` column of each table. Upgrading gives every existing row one, and a row saved without one is given one by the database itself. A new meeting's id is also written in its `meeting.json`, so a folder that comes back to the list (restored from the Recycle Bin, or after `app.db` is lost) is the same meeting; a copy of a folder is given a new id. A meeting recorded before this has its id in the database only, until it is first shared. Nothing reads the ids yet.

### 5.2 Sending and receiving

The server numbers every change it accepts: 1, 2, 3 and so on. A computer remembers the last number it has seen and asks "what changed after that?". The answer is the items as they are now, not a history.

- **Sending.** When something changes on a computer (a meeting is processed, a line corrected, a summary made, a voice named, something deleted), it is sent within a few seconds. If the server cannot be reached, the change waits and is sent later.
- **Receiving.** A computer asks when the app starts, and then holds one request open that the server answers as soon as anything changes (the same long poll the progress panel uses). Other computers show a change within seconds.
- **Sound tracks** are large (up to about 400 MB for an hour's meeting; to be measured). The recording computer uploads them once. Another computer downloads them only when someone opens that meeting there, and shows the transcript meanwhile. A meeting whose sound is not on this computer has a mark in the list.

### 5.3 Two computers changing the same thing

Every file and person on the server has a version. A change says which version it was made from.

- **Transcript.** If two people correct the same transcript, the first save wins. The second computer is told the transcript has changed, loads the new one, and that one correction is lost. This is the app's existing "this transcript has changed since it was opened" message (`StaleTranscriptError`). Each correction is saved as it is made, so one correction is the most that can be lost.
- **A person's name or email.** The later change wins.
- **Voiceprints** are only added or deleted, never edited, so they cannot clash. A person keeps at most ten; the oldest go.
- **Processing a meeting again** replaces its transcript for everyone, as it does on one computer today.

### 5.4 Joining a library

A computer that joins may already have its own meetings and people.

- Its meetings are uploaded. The user is asked once, with the count and size, and can choose to keep some private by not joining. (No per-meeting choice in the first version.)
- Its people are matched with the library's: by email first; by name only when their voiceprints also match, or one side has none. Two people with the same name and different voices stay two people, shown on the People page to be merged or renamed by hand. This keeps the rule that the app never guesses between two similar people.
- The computer's owner is stricter: matched by email, or by name only when both sides have voiceprints and they match. A new laptop's owner has no voice yet, and two people of one name on two laptops must never become one person. The owner's email is the work address they signed in to Windows with, where Windows has one (`app/windows_name.py`); nobody signs in to anything for it.
- As built on the server: within a library no two people have the same name or the same email, as on each computer today. A computer that offers a second one is refused and told who has it, and then makes the choice above. A second person of the same name is given a different one, such as "Priya (2)", before being sent.

### 5.5 Deleting and forgetting

- **A meeting deleted on one computer** is deleted on the server, and from every other computer the next time each one connects. On the computer that deleted it, it goes to the Recycle Bin as now; on the others it is removed.
- **A person forgotten on one computer** (People page) is forgotten everywhere: the server deletes their voiceprints and clips, removes their voice from every stored meeting's `embeddings.npz`, and every computer does the same with `app/store/forget.py` when it next connects.
- The server keeps a record that the id was deleted, with no name or voice in it, so a computer that was switched off for a month cannot bring the data back.
- The confirmation text says the deletion is for everyone.

## 6. Without the server

Nothing a person does waits for the server.

| Case | What happens |
|---|---|
| Server not reachable | The app works with its own copies. Changes wait and are sent later. The status line says the library is not connected. |
| A meeting from another computer, sound not downloaded, server not reachable | The transcript opens; playing the sound says it needs the server. |
| Two computers changed the same transcript while one was away | Section 5.3: the one that reaches the server first wins. The other computer keeps its version as a file beside the meeting, so nothing is lost silently. |
| Computer removed on the server (`remove-device`) | Its key stops working. What is already on that computer stays there; disk encryption is what protects a lost laptop. |

## 7. Processing with a shared library

- **Processed on the server:** when the job ends, the server files the recording and transcript in the library instead of deleting them. The laptop does not need to upload the tracks twice.
- **Processed on the laptop:** the laptop uploads the finished meeting.
- **Voiceprints for a job** come from the library, so a voice named on any computer is matched. Until that is built, the laptop sends its own copy with each job, as now, and that copy is already the library's.

As built (step 5; `server/jobs.py`, `Library.file_tracks`, `tests/test_shared_jobs.py`):

- A laptop that shares its meetings says so when it creates a job (`"library": true`), with the meeting's permanent id and start as its list has them. When the job is done, the server moves the two tracks into the library under that meeting (adding the meeting if it is new), and deletes the rest of the job as before. The laptop then shares the transcript and the rest itself, with `person_uid` filled in (section 10.2), and finds the tracks already there by their SHA-256, so it never sends them.
- Only the tracks are filed by the server: the transcript the pipeline writes on the server names people by the job's own numbers, which only the laptop can turn into permanent ids.
- A meeting deleted on another computer while it was processed is not filed. Filing that fails for any other reason is logged, and the laptop sends the tracks itself.
- Voiceprints for a job are still the laptop's own copy, sent with the job. For a laptop that shares people, that copy is the library's (section 10.1), so nothing more was needed.

## 8. The server

### 8.1 New calls

All under `/v1/library`, with the device key, HTTPS only. A key reaches only its own library.

| Call | Does |
|---|---|
| `GET /changes?after=N&wait=S` | Everything changed after change N: people, voiceprints, meetings, files and deletions. Waits up to S seconds if there is nothing yet. |
| `PUT /people/{id}` | Add or change a person. |
| `DELETE /people/{id}` | Forget a person everywhere. |
| `PUT /voiceprints/{id}`, `DELETE /voiceprints/{id}` | Add or delete one voiceprint, with its clip. |
| `GET /voiceprints/{id}/clip` | The clip kept with a voiceprint. The list of changes carries each voiceprint's numbers but not its clip, which is about a hundred times larger. |
| `PUT /meetings/{id}` | Add a meeting, or change its details. |
| `PUT /meetings/{id}/files/{name}?replaces=V` | Upload one file, with its SHA-256 and the version it replaces. Refused (409) if the server has another version. The same bytes sent twice are accepted once. |
| `GET /meetings/{id}/files/{name}` | Download one file. |
| `DELETE /meetings/{id}` | Delete a meeting everywhere. With `forget_voices=1`, the voiceprints learned from it go too. |

`GET /v1/health` gains whether the library is switched on, and how much disk is free.

As built (`server/library.py`, `server/library_api.py`, `tests/test_library.py`):

- The server keeps a library only when `AFTERWORD_SERVER_LIBRARY=on`. Otherwise every call above answers 404 and the server keeps nothing, as before.
- A long list of changes comes 500 at a time; the computer asks again from where the last answer ended.
- Saving to an id that was deleted is refused (410), so a computer that was away cannot put the data back. An id that belongs to another library is refused too, and never shown.
- The files accepted for a meeting are `meeting.json`, `mic.flac`, `system.flac`, `transcript.json`, `transcript.raw.json`, `summary.json` and `embeddings.npz`. A transcript sent to the library carries each named speaker's permanent id as `person_uid`, which is how the server finds a forgotten person's voice in a meeting.

### 8.2 Inside

- One SQLite database for the library's records, written by the server process alone, and one folder per meeting for its files. Both on the data volume.
- Uploads are checked as tracks are today: size limit, SHA-256, FLAC only for sound, and JSON files must parse and stay under a size limit. A file is refused when keeping it would leave the disk with less than 2 GB free (`AFTERWORD_SERVER_MIN_FREE_MB`).
- Server logs hold ids, sizes and times, never names or words, as now.
- Commands: `add-device NAME --library NAME`, and `list-libraries`, which shows what each library holds, its size and its laptops. `remove-device` as now.

### 8.3 Disk and backup

- **Disk.** Sound is nearly all of it. As a first estimate, 30 computers recording five hours a week each is 150 hours a week, or up to about 60 GB a week. This must be measured on real meetings before a disk is chosen.
- **Keeping sound for a set time.** A server setting can delete the sound tracks of meetings older than a number of days and keep their transcripts. Off by default. A meeting without its sound cannot be processed again or played.
- As built (step 6): `AFTERWORD_SERVER_KEEP_SOUND_DAYS` (default 0, for good). The server looks once an hour for tracks of meetings that started longer ago than that (or, without a start, that arrived longer ago), deletes the files and lists each as a new version marked `removed`, with no contents. A computer that has the sound keeps it and does not send it back (the server refuses it, 409 `removed`); one that does not marks the meeting *sound no longer kept* and stops asking for it. `list-libraries` now also shows how much of each library is sound, the free disk, and how long sound is kept. Server library layout 3 records when each file arrived and whether it was removed.
- **Backup.** The server is now the master copy, so the client's IT must back up the data volume. A laptop still holds the meetings it recorded or opened, but not the others.

## 9. Privacy and security

- **Voiceprints are pooled.** plan.md section 10 says sharing voiceprints across a team needs consent and sign-off. This design is that sharing, so the client must agree before it is switched on.
- **More people can read each meeting.** In one library, anyone with a connected computer can open every meeting in it. Section 3 is how that is limited.
- **A key opens a library, not just one laptop's jobs.** A lost laptop's key must be removed on the server promptly. The key is still stored encrypted for the Windows user and tied to the server address.
- **At rest.** The server's data volume must be encrypted, as the design already asks for job folders. It now matters more, because data stays.
- **N1.** For an organisation using the library, recordings, transcripts and voiceprints are kept on its server. README and plan.md wording changes with the build.

## 10. On the computer

- **Settings, Processing server page:** a switch, *Share meetings and voices with the other computers on this server*, shown when the server offers a library. Joining shows what will be uploaded (section 5.4).
- **Meetings list:** meetings from other computers appear with the rest. A mark shows one whose sound is not on this computer. The preview says which computer recorded it.
- **Status:** one line for the library's state: up to date, sending, or not connected.
- **People page:** no new controls. Forgetting says it applies to every computer.
- No question is added on Stop, and nothing is asked before recording.

### 10.1 As built: people and voiceprints (step 3)

`app/library_sync.py`, database layout 5, `tests/test_shared_library.py`.

- **The switch** is on the Processing server page of Settings, off by default, and works whether meetings are processed on the laptop or the server; it needs the server's address and key. Ticking it asks once, with the number of people and voiceprints, and says deleting then applies to every computer. The People page's delete questions say so too while it is on.
- **A thread of its own** keeps the database in step while the app runs, with its own connection to it. Each pass asks for what changed (waiting up to 5 seconds for news when nothing here is waiting to be sent), takes it, then sends what changed here. A server that cannot be reached is tried again after 5, 10, 30, then every 60 seconds; the app goes on with its own copies. The thread checks every 50 passes that the server still keeps a library and has the same voice model.
- **What is in step.** The database keeps, for each person and voiceprint the library has, what the library last agreed (`shared`); a row that no longer matches has changed here and is sent. Deleting a row the library has puts its id in `shared_deletions`, by a trigger, whoever deletes it, and it is deleted there on the next pass.
- **Joining.** People are matched as section 5.4 says. The one here takes the library's id, and the library's name and email; an email only this computer knew is kept and sent. When someone here has the name of a different person of the library's, the one here is renamed "Name (2)"; when that is the owner, the People page and one note by the clock ask them to choose a name of their own. An existing person the library brought becomes the owner on first start only with the owner's email. The same voice already here takes the library's id, so nothing is doubled.
- **Clashes.** A change made here and not yet sent is kept and sent: the later change wins. A name the library refuses (someone else has it) is renamed "Name (2)" here; an email it refuses is taken off the person here. A voice another computer sent first becomes that one voiceprint.
- **Ten voiceprints a person.** Every computer keeps a person's newest ten by when they were made, so they drop the same ones. One dropped only to make room is deleted in the library with `forget=0`: its voice stays in the meeting it came from, which forgetting would take out. The list of changes says which a deleted voiceprint was (`forgotten`).
- **Forgetting.** A person or voiceprint deleted in the library is deleted here, and the voice goes from this computer's meetings' files (`app/store/forget.py`). If the person forgotten elsewhere is this computer's owner, "Your name" stays, as a new person with no voice.
- **Starting again.** Each library has an id of its own, sent with every list of changes, which also says the newest change. A computer that sees another id, or a newest change lower than the one it has seen (the server put back from a backup), joins again from the start, as does one whose server address changes. Nothing here is lost: it is offered to the library again.
- **Clips** come apart from the list, 20 a pass, so joining a large library does not wait for them.
- **Not yet:** a way to make two people one by hand on the People page. Until then, renaming is the only remedy when two people turn out to be the same.

### 10.2 As built: meetings (step 4)

`app/library_meetings.py`, database layout 6, `tests/test_shared_meetings.py`.

- **A second box,** *Share meetings too*, under the first, off by default and usable only while people are shared. It differs from section 10's single switch so that a computer can share voices and keep its meetings to itself. Ticking it asks once, with the number of processed meetings and their size, recordings included, and says deleting a meeting then deletes it on every computer.
- **What goes up:** each processed meeting (status done, with a transcript): its details, transcript, raw transcript, summary and voices, then its two tracks, one track a pass so people and small files are not held up. A file changed here is sent again as the next version; the size and time of each file here are remembered, so a file is read again only when they change. A meeting being recorded or processed waits.
- **What comes down:** each meeting the library holds, without its sound, made whole in `library-incoming/` in the data folder and then moved into the meetings folder under its start time (with `-2` for a second meeting in the same second), so a stop part way never leaves half a meeting in the list. Its sound comes when it is opened here, or when it is to be processed again.
- **The list** marks a meeting from another computer whose sound is not here (*sound on the server*); its tooltip and its preview say which computer recorded it. Playing a line before the sound is here says it is being fetched.
- **Transcripts** carry `person_uid` for each named speaker in the library; each computer fills in its own `person_id` from it, so naming and forgetting work everywhere.
- **Both changed:** the version that reached the library first wins everywhere. A transcript or summary changed here too is kept beside it as `transcript.conflict-<when>.json`. An open transcript that changes underneath reports it is stale, as before.
- **Deleting:** a meeting deleted here is deleted in the library, with its voices only when *forget the voices* was ticked (`forget_voices`); on the other computers its folder is removed for good. What the library says of a meeting deleted here and not yet sent (this computer's own earlier uploads, coming back in the list of changes) does not bring it back.
- What the library lists is noted even while meetings are not shared here, so ticking the box later misses nothing.

## 11. Build order

Each step is its own pull request and leaves the app working.

1. **Permanent ids on the computer.** Database layout 4 and `meeting.json`. No change in behaviour. **Built** (section 5.1).
2. **The library on the server.** Storage, the change list, the calls in section 8.1, libraries on device keys, tests. **Built** (section 8.1).
3. **People and voiceprints in step,** with forgetting everywhere. Small, and the most useful part: every computer recognises everyone. **Built** (section 10.1).
4. **Meetings in step:** transcripts and summaries first, then sound on demand, with deleting everywhere. The list and status changes. **Built** (section 10.2).
5. **Jobs filed in the library** (section 7), and voiceprints for a job taken from it. **Built** (section 7).
6. **Keeping sound for a set time, disk report, README, plan.md and server/README.md.** **Built** (section 8.3).

## 12. Open questions

1. **Who sees what** (section 3): answered, one library for everyone to begin with.
2. Has the client agreed to pooled voiceprints and to recordings staying on the server (section 9)?
3. How long should sound be kept on the server: for ever, or a set time (section 8.3)? Answered 16 Dec 2026: for good by default, with the option of a set number of days (`AFTERWORD_SERVER_KEEP_SOUND_DAYS`).
4. Should a laptop keep the sound of its own meetings after uploading them? Answered 16 Dec 2026: yes, for good by default, with a set number of days as an option in Settings (Recording, `app/keep_recordings.py`). A shared meeting keeps its sound until the library has it; one the library still keeps is fetched again when the meeting is opened.
5. Who backs up the server, and how often?

## 13. Checks before release

- A meeting recorded on computer A opens on computer B with the same transcript, names, summary and sound.
- A voice named on A is recognised in the next meeting recorded on B.
- The same line corrected on A and B at once: one wins, the other is told, neither file is damaged.
- A meeting deleted on A is gone from the server's disk and from B. A person forgotten on A has no voiceprint left on the server, in any stored `embeddings.npz`, or on B.
- A computer switched off through a deletion does not bring the data back when it reconnects.
- A key for one library cannot read, change or list another library.
- Server stopped: recording, review and export all work; changes arrive when it is back.
- Server logs hold no names or words.
