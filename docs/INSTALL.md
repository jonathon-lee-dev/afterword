# Installing and using Afterword

Afterword records a meeting on your laptop and turns it into a transcript of who said what. Everything stays on the laptop: nothing joins the call and nothing is uploaded, unless you switch on one of two optional features. [Summaries and word corrections by AI](#summaries-and-word-corrections-by-ai-optional) send the transcript's text to the AI service you choose. Your organisation's [processing server](#settings), if it runs one, gets each recording with the attendees' names, the vocabulary list and the saved voiceprints, encrypted on the way, and makes the transcript there.

This guide is for Windows 10 or 11. Mac and Linux versions exist but have not been tested yet; see [Mac](#mac-not-tested-yet) and [Linux](#linux-not-tested-yet) at the end. IT staff installing it on many computers at once: see [IT-INSTALL.md](IT-INSTALL.md).

## What you need

- A Windows laptop with about 7.5 GB of free disk space.
- Internet for the setup only. It downloads about 5 GB once. After that, the app goes online only for the optional features you switch on: Microsoft 365, summaries and word corrections by AI, and your organisation's processing server.
- For Teams calls: a wired or USB headset. A Bluetooth headset works but sounds worse, because it switches to phone-call quality while its microphone is on.
- For the board room: a table microphone or conference speakerphone in the middle of the table. A laptop's own microphone struggles with five people around a room.

## Set it up (once)

1. Get the newest `Afterword-<version>.zip` from whoever supports Afterword. Unzip it to a folder you will keep inside your own user folder, for example `Documents\Afterword`. Do not run it from inside the zip, and do not put it straight on `C:\` or in a shared folder: other people who use the computer could change the app's files there.

   The zip can be checked against its `.sha256` file, if you were sent one, which holds its fingerprint. In PowerShell, `Get-FileHash Afterword-<version>.zip` must show the same letters and numbers (upper or lower case does not matter).
2. Open the `Afterword` folder, then the `scripts` folder, and double-click `install`.
3. If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**.
4. A black window shows the progress. It takes 10 to 30 minutes, depending on your connection. Leave it open until it says **Setup is finished**, then press any key to close it. Setup also puts an **Afterword** shortcut on your desktop and in the Start menu.

If setup stops part-way, double-click `install` again. It carries on from where it stopped.

## Start the app

Double-click **Afterword** on your desktop, or find it in the Start menu. **Start Afterword** in the `Afterword` folder does the same.

To keep it on the taskbar, right-click its icon there while it is running and choose **Pin to taskbar**.

The first time, it asks for your name. That name is used for everything you say in online meetings.

### Closing the window does not stop the app

When you close the window, Afterword keeps running in the notification area, by the clock. It still notices Teams meetings, and a recording or processing carries on.

- Click its icon to open the window again. Starting Afterword from its shortcut does the same: it never opens twice.
- Right-click the icon for **Start recording** (or **Stop recording**) and **Quit Afterword**. Quitting asks first if a meeting is still being recorded or processed.
- While it records, the icon has a red light in its corner.
- When a transcript is ready and the window is closed, a note appears by the clock. Click it to open the transcript.

Windows 11 puts a new icon in the hidden area behind the **^** arrow by the clock, so the first time Afterword starts it brings its icon out by the clock. To hide it, turn Afterword off in Windows Settings, **Personalisation > Taskbar > Other system tray icons**. Afterword leaves that choice alone from then on.

### Start Afterword when you log in

This is on from the start. Setup switches it on (and a copy installed before it was the default switches it on the first time it starts after the update), so Afterword starts in the notification area each time you log in, without opening its window, ready for your first Teams meeting of the day. To stop it, open **Settings** and untick **Start Afterword when I log in to Windows** under **Starting up**; it stays off from then on.

It also appears as **Afterword** in Task Manager's **Startup apps** list, where it can be turned off as well.

## Record a meeting

![The record screen](images/record.png)

1. Choose the meeting type:
   - **Own device** for a Teams call you join from this laptop.
   - **Board room** when everyone is in one room around one microphone.
2. Choose the **Microphone**. In the board room, pick the table microphone here.
3. Click **Check microphone** and talk for five seconds as you would in the meeting. It tells you if the sound is too quiet, too loud or too noisy.
4. For a Teams call, check **Computer sound from**. It must be the device you hear Teams through. If you use a headset, pick the headset.
   Until you pick a device, the app uses whichever one Windows has as its default when recording starts, so a headset that Windows switches to when you plug it in is the one recorded. Picking the device marked *(default)* goes back to that. If Windows moves its sound to another device while you are recording, for example when you plug a headset in, the recording follows it within a few seconds. A device you picked yourself is kept.
5. Optional: type the attendees' names, one per line. They become one-click choices later.
6. Click **Record**. Recording starts at once.
7. Leave the app running during the meeting. The clock counts up, and the small meters beside the microphone and the computer sound at the top should move when people talk. **Live notes** show what has been said so far. The words appear within about a second of being said, first under **Speaker ?**; when several people share a track, who is speaking is filled in about half a minute later. The note above them says how far behind they are. They are a draft: who said what can still change, and names are added after the meeting. **Speaking now**, beside the clock, lists the voices heard so far and marks whoever is talking. You can still add attendees' names under the notes.
8. Click **Stop** at the end. Processing starts at once; nothing is asked. If more than 8 people spoke in the room, or a Teams call had only one other person, you can click **Process again** on the transcript afterwards and enter the number of speakers (see [Check the transcript](#check-the-transcript)).

### Teams meetings are noticed for you

While Afterword is running, open or in the notification area, it notices when you join a Teams meeting and starts recording by itself.

- A note in the corner of the screen says **Afterword is recording this meeting** for ten seconds. It does not take the focus from Teams. Click **Stop** on it to leave this meeting unrecorded.
- Check the meeting type, microphone and **Computer sound from** before the meeting, because the recording uses whatever is chosen at that moment.
- When you leave the meeting, the recording stops by itself and processing starts.
- A recording you started yourself with **Record** is never stopped for you.
- To turn this off, open **Settings** and untick the box under **Teams meetings**.

This works with the Teams app on Windows. It does not notice Teams in a web browser, or meetings in other apps.

### Microsoft 365: people from your calendar and from Teams (optional)

Afterword works without this. Signing in to Microsoft 365 adds three things, the first two with one permission and the third with two more.

**Attendees filled in.** When you click **Record**, Afterword looks in your calendar for the event happening now (or starting within ten minutes). If the **Attendees** box is empty, it fills it with the people invited, leaving out rooms, people who declined and you. Names you typed yourself are kept. A call with one other person is then processed faster, because nobody has to be told apart on the computer sound.

**Voices matched against the invited people first.** The invite also gives each person's email address, which Afterword keeps with the person on the **People** page. When it names voices after a meeting, it compares each voice with the invited people before anyone else it knows. The more people it knows, the more this prevents a wrong name. You can also type a person's email on the **People** page yourself; and without a calendar, the names in the **Attendees** box are used the same way.

**People on a Teams call named from Teams' own transcript.** Teams knows who was speaking on a call. If you tick the box for it in **Settings**, Afterword reads the transcript Teams made of a meeting you recorded and uses only its names and times: it names the voices on the call, and saves their voiceprints so the same people are recognised later, including in a meeting held in a room. This needs transcription switched on in the Teams meeting, and it happens when processing finishes; **Get names from Teams** beside the transcript asks again if Teams was not ready. People sharing one device on the call are left for you to name, because Teams has one name for all of them. A name you typed or confirmed yourself is never changed.

Because people choose how their name shows in Teams, a voice is saved under a Teams name by itself only when that cannot put a stranger's voice under someone the app already knows: the name is not marked as a guest or from outside the organisation, and the person either has no voiceprints yet or already sounds like the voice. Otherwise the voice is still named, and its voiceprint is saved once you confirm the name.

Only your own calendar and meetings are read. Nothing about the recording is sent. If Microsoft 365 cannot be reached, recording and processing go ahead as usual.

To set it up, your IT team registers Afterword once for the organisation:

1. In the Microsoft Entra admin centre, go to **App registrations > New registration**. Name it Afterword and choose **Accounts in this organizational directory only**.
2. Under **Redirect URI**, choose **Public client/native (mobile & desktop)** and enter `http://localhost`.
3. Under **API permissions**, add the Microsoft Graph delegated permission **Calendars.Read**. If staff may not consent to apps themselves, click **Grant admin consent**.
4. Only for names from Teams transcripts: also add the delegated permissions **OnlineMeetings.Read** and **OnlineMeetingTranscript.Read.All**, and click **Grant admin consent** (the second always needs an administrator). Both are delegated, so each person can read only the meetings they could already open in Teams.
5. Give each user the **Application (client) ID** and the **Directory (tenant) ID** from the registration's overview page.

Then, in Afterword, open **Settings**. Under **Microsoft 365 (optional)**, paste the two IDs, tick the Teams box if your IT team added those permissions, click **Sign in** and finish signing in in the browser. **Sign out** removes the saved sign-in from the computer.

## After you press Stop

The app works through the recording by itself. This takes up to half as long as the meeting did, so an hour-long meeting needs up to half an hour. You can keep using the laptop, and you can record another meeting or check an earlier transcript in the meantime.

A **Processing** panel under the list of meetings shows which step it is on and which meetings are waiting. Click the meeting in the list to see every step: each is ticked when done, with the time it took, and the step under way has a bar. Where the app can count the work, such as turning speech into text, the bar fills and shows how many parts are done. The transcript opens when it is ready if you are still on that meeting's page or on the Record page; otherwise the list shows it as ready, and you open it when you like.

To stop, click **Stop** on the panel, or **Stop processing** on the meeting's page, and confirm. The recording is kept, and the meeting shows as not processed yet, so you can process it later. A meeting only waiting its turn has **Remove from the queue** instead.

If processing fails, the meeting's page says why and has a **Try again** button. If the window is closed at the time, a note by the clock says so; click it to see why.

![The transcript screen](images/transcript.png)

## Name the voices

The panel on the right lists each voice in the meeting.

- Click **Play clip** to hear a voice (click **Stop clip** to stop it), type or pick the name, and click **Save name** or press Enter. Every line by that voice updates.
- A voice the app already knows is named for you and marked "named automatically". Click **Confirm name** if it is right, or type the correct name if it is not.
- If two entries are the same person, click **Same person as…** on one of them and pick the other: all their lines go under one voice. Giving both the same name does the same. If the app gave the other voice that name by itself, it asks first whether they are the same person.
- **Undo** at the top, or Ctrl+Z, takes back the last change to the transcript, such as a deleted line or two voices put together.

The app remembers each voice you name, so that person is named for you in later meetings.

## People and their voices

Click **People** in the bar down the left edge. The column where the meetings were now lists everyone the app knows; click a person to see their voiceprints and the meetings they were in. A voiceprint is what lets the app name a voice by itself. Click one of their meetings to open its summary, and **Meetings** in the bar to go back to the meeting you had open.

There are two ways to give someone a voiceprint:

- **Name them in a transcript**, as above. Nothing else is needed: their voice is saved under that name, and another voiceprint is added each time you name or confirm them.
- **Set them up before a meeting.** Click **Add person** and type their name. Ask them to read the passage on the page aloud, on the microphone and at the distance they use in meetings, then click **Record a sample** and **Stop** when they finish. About twenty seconds is enough. The app works out the voiceprint, which takes up to a minute, and deletes the recording.

**Use a recording…** makes the voiceprint from a sound file of that person talking alone. One source is Teams: a person who recorded a voice profile there can export the recording from **Settings**, then **Recognition**, in Teams.

On the same page you can change a person's name, delete one voiceprint or all of them, or delete the person. Deleting a voice removes it everywhere the app keeps it: the saved voiceprints, the voice data kept with each past meeting, and the copy of the data saved before an update. Transcripts already made keep the name and lines. Voiceprints are stored on this laptop only. Record or use someone's voice only with their agreement.

A sample recorded on a laptop microphone matches less well when the same person is later heard through Teams or a table microphone. If someone is not named automatically, name them once in the transcript; that adds a voiceprint from the meeting itself.

## Check the transcript

The **Check** column shows the lines worth a second look.

| It says | What it means | What to do |
|---|---|---|
| Sounds like Priya? | The voice on this line matches someone else better. | Play the line. Click **Accept suggestion** or **Speaker is right**, which sit on that line. |
| Talked over | Two people spoke at once. | Play the line and fix the words if needed. |
| Unsure words | The highlighted words may be wrong. | Read them, and edit the line if needed. If they are right, click **Looks right** in the To check card. |

- The **To check** card, on the right above Who is who, lists the flagged lines with what to look at, from the selected line on. Click one to go to it. The selected one has **Play** and **Edit**, and for unsure words **Looks right**, which takes the flag off and leaves the words as they are. **Undo** puts the flag back.
- **Next flagged** jumps to the next line to check.
- Double-click a line's **time** to hear it, its **speaker** to change who said it, or its **text** to edit it.
- **Split line** cuts the selected line in two, for when a second person starts talking part way through it. Click where the second part starts, then change the speaker of either part., such as a sound the app wrote down as "Mm."
- **Process again** redoes the whole transcript, for example after you add vocabulary or realise the number of speakers was wrong. It replaces your corrections and names for that meeting; the recording is kept. Before it starts, it asks you to confirm, lets you change the number of speakers, and says roughly how long it will take.
- **Copy or export…** shows the transcript as text. Click the text to copy all of it, for pasting into an email or the minutes, or save it as a text file or a Word file wherever you choose. It starts with a heading: the date, how long the meeting lasted, and who spoke, in the order they first spoke. A voice you have not named yet is listed as "Speaker 1", "Speaker 2" and so on, so name the voices first.

## Summaries and word corrections by AI (optional)

Afterword can ask an AI service to do two things with a transcript:

- **Summarise it:** an overview, the key points, decisions, action items with who will do them, and open questions.
- **Correct names and words** the speech engine misheard, such as "Pria" for "Priya". The corrections are made without asking, and each stays marked so you can put the old words back.

Both are off until you switch them on, because they send the transcript's text, names included, over the internet to the service you choose. The recordings and saved voices stay on the laptop.

### Choose a service

Open **Settings**. Under **AI summaries and corrections (optional)**:

1. Tick **Use an AI service to summarise transcripts and correct misheard words**.
2. Pick the **Service** from the drop-down:
   - **Claude (Anthropic)**: a key from [platform.claude.com](https://platform.claude.com), under **API keys**.
   - **OpenAI**: a key from [platform.openai.com](https://platform.openai.com).
   - **Grok (xAI)**: a key from [console.x.ai](https://console.x.ai).
   - **Other OpenAI-compatible service**: any service that accepts OpenAI's request format. Enter its **Web address** too. It must start with `https://`, so the transcript and key are encrypted on the way; `http://` is accepted only for a service on this computer. For Ollama running on this computer, that is `http://localhost:11434/v1`, and no key is needed. Ollama reads only as much as fits its context length, and quietly drops the start of anything longer. An hour's meeting needs about 20,000 tokens, more than Ollama's default, so set the environment variable `OLLAMA_CONTEXT_LENGTH` to `32768` (or more for longer meetings) and restart Ollama. If Ollama reads only part of a transcript, Afterword says so rather than show a summary of the end alone. A key saved for this service is only ever sent to the web address it was saved with: after changing the address, paste the key for the new one.
3. The **Model** starts with a suggestion for each service. **Load models** fills the drop-down with the models your key can use, so you can pick another. For **OpenAI** there is also **Speed**: **Standard**, or **Fast**, which asks OpenAI for its fast tier. That is the same model answering about three times sooner at about twice the price: on a 30-minute test meeting the word check and the summary took about 20 seconds in all instead of about 55, and cost about 6 US cents instead of about 3 (OpenAI's prices in December 2026), with summaries as good. It stays on Standard until you choose Fast.
4. Paste the API key. **Test key** checks the key and the model without spending anything. Each service's key is saved separately, encrypted for your Windows account, and never shown again; **Remove key** deletes the key of the service shown.
5. **Correct misheard names and words** is ticked when you switch the service on. Untick it if you don't want them.
6. **Do this automatically for each new transcript, as soon as the computer is online** is ticked too, so each new meeting is checked and summarised without asking: the words are corrected first, and the summary is written from the corrected transcript. Untick it to do this only when you press **Summarise** or **Check words**.
7. Change the summary prompt if you like (see below), and click **Save**.

Anthropic, OpenAI and xAI each say they do not train their models on what is sent through their APIs unless the account allows it. For another service, check its own terms. Each request is charged to the key's account: a few US cents for a one-hour meeting on a mid-sized model.

### Summaries

Each meeting's **Summary** tab shows its summary, or **Summarise** to make one. **Summarise again** makes a new one, for example after you have named the voices or accepted corrections, and **Copy** copies it, formatted, for an email or the minutes. The summary is shown as text only: any links or pictures the service writes are taken out, so nothing in it can be clicked or fetched. If you have corrected the transcript since the summary was made, or corrections are still waiting, the summary says so. Check a summary against the transcript before you send it on.

**The prompt** is what the AI is asked to do after it reads the transcript. Afterword comes with one that asks for the headings above, in Australian English, using only what is in the transcript. Edit it under **Settings**, or with **Edit prompt…** on the Summary tab. **Reset to default** puts back the one Afterword comes with. The new prompt is used for every summary from then on, whichever service you use.

Until you write your own prompt, Afterword picks the layout to suit the meeting. A formal meeting of a board or committee (its calendar subject says so, or it was run with motions, seconders and apologies) is written up as draft minutes: who was present, each matter in order, each motion with who moved and seconded it and the outcome, the action items, and what was held over. A conversation between two people gets what was discussed, what was agreed, and the actions under each person's name. Every other meeting gets the headings above. For a meeting of 45 minutes or more, the AI is also asked to leave out no decision or task, however small, because in tests summaries of long meetings missed some; such summaries are longer. The line under a summary says which layout was used.

### Word corrections

**Check words** above the transcript asks the service to look for misheard words. It is given the attendees, the names of the voices, the meeting's subject and your vocabulary list, and is told which words the speech engine was unsure of.

Afterword makes the corrections itself, without asking. Each one is marked on its line with a green badge showing the change, such as *Pria → Priya*, and the new words are underlined. Corrected lines get no stripe and do not count as flagged for checking. Under the line, **Put back “Pria”** undoes the correction; hover over it to see the reason the service gave. **Undo** (Ctrl+Z) takes back a Put back.

**Show changes**, at the right of the bar above the transcript, shows what was changed: the words a correction replaced, struck through in grey just before the new ones, and on a line you typed over, the words you took out struck through and the words you typed in underlined. Press it again to hide them. It appears once anything in the transcript has been changed. A line typed over more than once is shown against the words the speech engine heard, not against the last edit. Lines typed over before this version show no changes: their earlier words were not kept.

Transcripts checked before version 0.2.40 may still hold suggestions from that time, with a blue badge such as *Pria → Priya?*: **Use “Priya”** makes the change, **Keep “Pria”** drops it, and **Accept all corrections** makes every one at once.

To keep the record safe, Afterword throws out any correction that:

- would change more than a few words, so a sentence is never rewritten;
- is for words you, or the vocabulary list, already spelled;
- would change a number, amount or date the speech engine was sure of, written in figures or in words ("fifteen", "March", "Tuesday");
- would add or take away a "not", "no", "never" or "-n't" the speech engine was sure of, turning a statement around;
- would change a word the speech engine was sure of into a different word, such as "approved" into "rejected". Such a word may only become a close spelling of itself ("Kaleido" to "Caledo"), or a name Afterword knows: an attendee, a named voice, someone on the **People** page, or a word in your vocabulary list;
- is for words that are not actually in the line.

What was said in the meeting is what the service reads, so someone in the meeting could try to steer its corrections. These rules are applied by Afterword itself, whatever the service answers, and they matter more now that nobody approves a correction before it is made.

A correction keeps the timing of the line, so **Play line** still works. If a name keeps being misheard, add it to the vocabulary list (Settings) so later meetings get it right on the laptop.

### How "as soon as the computer is online" works

Afterword does not check the connection itself. Windows already keeps track of it (it is what puts "No internet" on the network icon by the clock) and tells any app that asks the moment it changes. Afterword asks to be told. So:

- When a meeting finishes processing and the computer is online, it is checked and summarised straight away, the words first.
- When the computer is offline, the meeting is marked as waiting. As soon as Windows reports the connection is back, the waiting meetings are done, one request at a time.
- On a Wi-Fi network that first shows a sign-in page, such as a hotel's, Windows reports that, and the app waits until you have signed in.
- If the service still cannot be reached (an office firewall, say), the meeting keeps waiting. It is tried again every 10 minutes, whenever the connection changes, and each time Afterword starts.
- If the service answers with something Afterword cannot use (empty, cut off, or read from only part of the transcript), it is tried at most 3 times, as each try is charged to your account. Then the meeting stops waiting and says why; **Check words** or **Summarise** still ask again.
- Only meetings processed while the box is ticked are done automatically. Older ones are done when you click **Check words** or **Summarise**.
- A meeting waits for the service that was chosen when it finished. If you switch to another service before it is sent, it is not sent anywhere by itself; click **Check words** or **Summarise** to send it to the new one.

## Find a meeting

The list shows your meetings newest first, in groups: this week, last week, earlier this month, then one group for each month before. Click a group's heading to fold it or open it. The older groups start folded.

- **Search meetings** looks through each meeting's subject, attendees, kind and date. Every word you type must match.
- **The calendar** marks each day that has a meeting with a dot. Click a day, **This week** or the month's name to show only those meetings. In a wide window the calendar sits left of the list; in a narrower one, the calendar button beside the search opens it.
- **Today** and the two arrows over the list step through the dates. The arrows go a day, a week or a month earlier or later, whichever is showing, and **Today** comes back to now. With no dates picked, they start at this week.
- The dates showing, and how many meetings match, are named over the list: "7 – 13 Dec · 4". Click that, or **Show all**, to see every meeting again.
- Under the calendar, untick a kind of meeting to hide it, or tick **Only those needing attention** to see only the meetings that are not processed. While some are hidden this way, **Filtered · Show all** over the list shows them all again.

Click a processed meeting to open it. Its name is at the top, with two tabs under it: **Summary** (who spoke and the summary) and **Transcript**, which also says how many lines are left to check. Click a tab to switch. A meeting you click next opens on the same tab, so you can go down the list reading transcripts. Double-clicking a meeting, or pressing Enter, opens its transcript.

**Focus**, at the top right, hides the calendar and the meetings list to give the meeting the whole window, which helps when checking a long transcript. Click **Show meetings**, or **Meetings** on the left, to bring them back.

## Delete a meeting

Click the **⋯** at the right of the meeting in the list (or right-click the meeting, or select it and press the Menu key or Shift+F10) and choose **Delete meeting…**, or select the meeting and press the Delete key. The same menu has **Open transcript**, **Process again…** and **Show in folder** where they apply. After you confirm, its recording, transcript and exported files go to the Recycle Bin, so you can still restore them until the Recycle Bin is emptied. A meeting restored from the Recycle Bin is back in the list the next time Afterword starts.

If voices were learned from that meeting, the confirmation names those people and offers to forget their voices too. Left unticked, they are still named automatically in later meetings. A meeting that is being recorded or processed cannot be deleted until that has finished, or until you stop processing it.

## Settings

Click **Settings** at the bottom of the bar down the left edge.

- **Teams meetings.** Untick the box if you do not want the app to offer to record when a Teams meeting starts.
- **Microsoft 365 (optional).** Sign in to have the attendees filled in from your calendar, and voices matched against the invited people first. A second box names the people on a Teams call from Teams' own transcript (see above).
- **Processing.** Four boxes choose how a meeting is turned into a transcript. The first, second and fourth are ticked to begin with, and each can be changed at any time:
  - **Start on the transcript while the meeting is still being recorded.** Untick it if calls stutter while you record: the app then does all the work after the meeting, and there are no live notes. While it is ticked, the app gets the live notes ready when you open the Record page or Teams shows its "join" screen, so the first words appear about a second after recording starts. This holds about 0.75 GB of memory until the recording starts, or for ten minutes if none does.
  - **Separate the speakers with the newer model (Nemotron).** Untick it to go back to the earlier model, pyannote, which is slower.
  - **Use the smaller speech model (8-bit).** It needs less memory. Its words differ from the full model's in a few places.
  - **Use the faster voiceprint check.** Untick it to make every voiceprint after the meeting, the earlier way.
- **Processing server (optional).** Off to begin with. If your organisation runs an Afterword processing server, choose **On my organisation's processing server** and enter the address and key your IT team gives you. Each meeting is then sent there when it ends, which leaves the laptop free: its recording, the attendees' names, the vocabulary list and the saved voiceprints, encrypted on the way. The recording is still kept on the laptop, and the server deletes its copy once the transcript is back. **If it cannot be reached** chooses whether the laptop then processes the meeting itself, or waits and sends it when the server answers. **Test connection** checks the settings.
- **AI summaries and corrections (optional).** Choose the AI service from the drop-down, its model and key, whether to correct misheard words, whether new meetings are done automatically, and edit or reset the summary prompt (see [Summaries and word corrections by AI](#summaries-and-word-corrections-by-ai-optional)).
- **Starting up.** Afterword starts in the notification area each time you log in; untick the box to stop it.
- **Vocabulary.** If the app keeps writing a name or project name wrongly, add the wrong and right spellings here. It applies to the next meeting you process.
- **Automatic naming.** How sure the app must be before it names a voice by itself: Stricter, Normal or Looser. To make the app forget someone's voice, use the **People** page.
- **Updates.** Shows which version you have. **Install update from file…** installs a newer version from the zip file you were sent (see below).

## Update Afterword

A new version comes as a file from whoever supports Afterword: usually `Afterword-<version>-update.zip` (about 2 MB), or the full `Afterword-<version>.zip` (about 32 MB). Either works. The update file leaves out the speaker-separation model and keeps the one already installed. Afterword never looks for new versions online.

1. Save the zip somewhere on your computer, such as `Downloads`. If you were also sent its `.sha256` file, save it beside the zip: Afterword then checks the zip against it. Do not unzip it.
2. Open **Settings**, and on the **General** page click **Install update from file…**. Choose the zip.
3. Afterword checks that the file is a newer version of Afterword, then says it is ready to install. Click **Restart to update**. Any changes you made in Settings are saved first.
4. Afterword closes, and a small **Updating Afterword** window shows what it is doing. Leave it to finish. It usually takes a minute or two, longer if the new version needs a new speech model.
5. Afterword opens again by itself and says it is updated. You can then delete the zip.

Your recordings, transcripts, saved voices and settings are kept, because they are stored apart from the app (see [Where your files are](#where-your-files-are)). The first time the new version starts, it may update how they are stored. It saves a copy of the old data first, as `app-layout-1.db` (the number varies) in the same folder. The copy is deleted after 30 days, or as soon as you delete someone's voice, since it holds the voiceprints too.

- **Restart to update** waits while a meeting is being recorded or processed: click it again once that has finished.
- Afterword refuses a file that is not an Afterword update, is the version you already have or an older one, or does not match its `.sha256` file. It refuses an update file when the new version needs a different speaker-separation model: then ask for the full zip. The message says which.
- For a first install, use the full zip. The update file has no model to install.
- If anything goes wrong during the update, Afterword puts the version you had back and opens it, with a message saying what happened. The details are in `update\update.log` in [your data folder](#where-your-files-are).

### Updating by hand

Afterword updates itself only on Windows, and only in a folder set up with `install`. If it cannot, **Install update from file…** says why. Older versions, which have **Check for updates** instead, are also updated this way. Then:

1. Quit Afterword: right-click its icon by the clock and choose **Quit Afterword**. Closing the window is not enough, because the app keeps running there. If a meeting is being processed, let it finish first.
2. Open the zip you were sent (the full one or the update file), then open the `Afterword-<version>` folder inside it.
3. Select everything in that folder (Ctrl+A) and drag it into your existing `Afterword` folder. When Windows asks, choose **Replace the files in the destination**.
4. In your `Afterword` folder, open `scripts` and double-click `install`. It takes a minute or two, longer if the new version needs a new download.
5. Start Afterword as usual.

Unzipping into a new folder instead also works, but `install` then downloads the speech models again and remakes the shortcuts for the new folder. Delete the old folder afterwards.

Updating on a Mac or Linux is the same, with `install.command` (Mac) or `install.sh` (Linux) in step 4. On those, Afterword does not update itself: **Install update from file…** is Windows only for now.

## Light or dark, and small windows

- In **Settings**, the **Look** page offers **Match Windows**, **Light** and **Dark**. The app changes as soon as you pick one, and **Save** keeps it (**Cancel** puts the old look back). The app starts by matching Windows, and follows it when Windows changes, until you pick Light or Dark.
- The window can be made as small as you like. When it is narrow, the list of meetings and the screen you picked take turns: click **Meetings** in the bar down the left edge to go back to the list. Buttons wrap onto a second line, and the panel of voices moves under the transcript.

## Where your files are

Recordings, transcripts and saved voices are in `%LOCALAPPDATA%\Afterword`. To open it, press the Windows key and R, paste that text and press Enter.

Each meeting has its own folder under `meetings`. To delete a meeting, use **Delete meeting…** in the app (see above) rather than deleting its folder, so it also leaves the list.

## If something goes wrong

| Problem | What to try |
|---|---|
| Setup stops with a download error | Check the internet connection and run `install` again. On an office network that blocks downloads, ask IT to allow downloads from `astral.sh`, `github.com`, `pypi.org`, `files.pythonhosted.org` and `huggingface.co` (and the download servers they pass you on to) for the setup, or run the setup on another network. |
| "Start Afterword" says it is not set up yet | Run `install` in the `scripts` folder first. |
| The desktop shortcut does nothing, or is missing | The `Afterword` folder was probably moved after setup. Open the `scripts` folder, right-click `make_shortcut` and choose **Run with PowerShell** to make it again. |
| Afterword no longer starts when you log in | If the `Afterword` folder was moved, make the desktop shortcut again (the row above) and open Afterword once: it updates the login start by itself. Otherwise, check that **Afterword** is turned on in Task Manager's **Startup apps** list. |
| The window does not appear, and the icon by the clock is missing | The icon may be in the hidden area behind the **^** arrow by the clock. Click it there. |
| The computer sound bar never moves in a Teams call | **Computer sound from** is the wrong device. Stop, pick the device you hear Teams through, and record again. |
| Your microphone is not in the list | Plug it in, then open **New recording** again: the list is read afresh each time, and when recording starts. If it is still missing, quit the app (right-click its icon by the clock, **Quit Afterword**) and start it again. |
| Remote people's words also appear under your name | The microphone is picking up the laptop speakers. The app removes most of this, but a headset avoids it. |
| One person shows up as two or three voices | Click **Accept all suggestions** if the extra voices are flagged "Sounds like …?". Otherwise click **Same person as…** on one of them, or click **Process again** and enter the number of speakers. |
| "Processing failed" | The recording is kept. Pick the meeting in the list: its page says why, and **Try again** processes it again. |
| **Install update from file…** says the file is not an Afterword update, or does not match its checksum file | Ask for the zip again: it may have been cut short or changed on the way. Choose the `Afterword-<version>.zip` file itself, not a folder unzipped from it. |
| An update did not work | Afterword put the version you had back, so it works as before. The message names a log file; send it to whoever supports the app. To update anyway, follow [Updating by hand](#updating-by-hand). |
| A summary or word check says it could not reach the service | Check the internet connection. On an office network, ask IT to allow the service's address: `api.anthropic.com`, `api.openai.com` or `api.x.ai`. A meeting waiting for automatic work is tried again by itself. |
| The service did not accept the key, or the credit balance is too low | Ask whoever manages your organisation's account with that service for a new key, or to add credit. Paste the new key in **Settings**. |
| A model is not available | Click **Load models** in Settings and pick one from the list. |
| After an update, the app says the data was saved by a newer version | An older version was installed over a newer one. Install the newest version again. Nothing has been changed or lost. |
| The app shows "Something went wrong" | The message names a log file. Send that file to whoever supports the app. |

## Mac (not tested yet)

The Mac scripts and the Mac sound capture were written on Windows and have not been run on a Mac. Treat this section as a first try, and expect to report problems.

It needs macOS 14.2 or later on an Apple Silicon Mac.

1. Unzip `Afterword` to a folder you will keep.
2. Open the `scripts` folder and double-click `install.command`. macOS may refuse the first time because the file came from the internet. If it does, open **System Settings**, then **Privacy & Security**, and choose **Open Anyway** for it.
3. Wait for **Setup is finished**.
4. Start the app the same way with `Start Afterword.command` in the `Afterword` folder. A Terminal window stays open while the app runs.
5. The first recording should make macOS ask for two permissions: the microphone, and recording system audio. Both requests name **Terminal**, because Terminal started the app. Allow both.

If the computer sound bar never moves, the system-audio permission was probably refused; macOS then records silence without saying so. Open **System Settings**, then **Privacy & Security**, find the setting for recording system audio, allow Terminal, and start the app again.

On a Mac, closing the window leaves Afterword's icon in the menu bar at the top of the screen; click it to open the window again. Setup switches on starting Afterword when you log in, as on Windows; the switch is in **Settings**.

On a Mac, recordings and saved voices are in `~/Library/Application Support/Afterword`.

Teams meetings are not noticed by themselves on a Mac: press **Record** yourself. Saved sign-ins and API keys are kept in a file only your account can read, not encrypted as on Windows.

## Linux (not tested yet)

The Linux scripts and the Linux sound capture were written on Windows and have not been run on Linux. Treat this section as a first try, and expect to report problems.

It needs a 64-bit desktop no older than Ubuntu 22.04, Debian 12 or Fedora 35 (the window library needs glibc 2.34 or later), with PulseAudio or PipeWire, which is the usual sound system on all of them. These come from the system, so whoever looks after the computer may have to install them first (Debian and Ubuntu package names):

- `libportaudio2`, to record the microphone
- `pulseaudio-utils`, to record the computer sound (the `parec` and `pactl` programs; it works with PipeWire too)
- `libxcb-cursor0`, to show the window on X11

1. Unzip `Afterword` to a folder you will keep.
2. In a terminal, run `bash scripts/install.sh` from the `Afterword` folder. It lists anything from the list above that is missing.
3. Wait for **Setup is finished**. The download is larger than on Windows, because the speech library brings graphics-card code with it on Linux.
4. Start Afterword from the applications menu, or run `Start Afterword.sh` in the `Afterword` folder.

The computer sound is what the chosen output device plays (its "monitor"). If the computer sound bar never moves, check in the sound settings that Teams plays through that device, or choose it under the computer sound in Afterword.

Closing the window leaves Afterword's icon in the notification area, where the desktop has one. GNOME has none unless the AppIndicator extension is on; without it, closing the window ends the app. Setup switches on starting Afterword when you log in; the switch is in **Settings**.

On Linux, recordings and saved voices are in `~/.local/share/Afterword`. Teams meetings are not noticed by themselves: press **Record** yourself. Saved sign-ins and API keys are kept in a file only your account can read, not encrypted as on Windows.
