"""A meeting's transcript as the user sees and corrects it (plan.md sections 3.3, 8 and 9).

Every correction is saved to transcript.json straight away. transcript.raw.json,
the pipeline's own output, is never touched, so scoring measures the engines.
"""

import json
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np

from app import corrections
from app.export.docx import write_docx
from app.export.txt import display_names, header_lines, render_txt, voice_numbers, write_txt
from app.graph_calendar import email_for
from app.pipeline.flags import CORRECTED_WORDS, FOR_INFORMATION, LOW_CONFIDENCE, SPEAKER_DOUBT, SUGGESTED_WORDS
from app.pipeline.voiceprints import MATCH_THRESHOLD, MIN_PRINT_SECONDS

from . import voice_clips
from .db import Database
from .files import write_json
from .paths import EMBEDDINGS_NPZ, EXPORT_DIR, EXPORT_DOCX, EXPORT_TXT, MEETING_JSON, TRACK_FILES, TRANSCRIPT_JSON


class StaleTranscriptError(OSError):
    """The file changed since this copy was read (the meeting was processed again, say): saving this copy
    would write the old transcript over the new one, so it is not saved."""

    def __init__(self):
        super().__init__(
            "This transcript has changed since it was opened (it may have been processed again), "
            "so the change was not saved. Open the meeting again to see the transcript as it is now."
        )


# A Teams name the participant set themselves, or one from outside the organisation, carries one of these.
_GUEST_MARKS = ("(guest)", "(external)", "(unverified)")

# What a speaker's name is made of: who, whether the app or a person named them, and from what.
_NAMING = ("person_id", "name", "auto_named", "named_from", "teams", "match")

# A line typed over keeps the words it had before under this key (set_text), so the view can show what changed.
TYPED_OVER = "typed_over"


def cut_typed_over(heard: str, words: list[str], at: int) -> tuple[str, str]:
    """A typed-over line cut in two before its word number `at`: the words it had before, cut at the same place.
    Words kept as they were cut where they stand; words typed in place of others go with the half they start in."""
    old = heard.split()
    cut = len(old)
    for tag, i1, i2, j1, j2 in SequenceMatcher(a=old, b=words, autojunk=False).get_opcodes():
        if j1 <= at < j2:
            cut = i1 + (at - j1) if tag == "equal" else (i1 if at == j1 else i2)
            break
    return " ".join(old[:cut]), " ".join(old[cut:])


def teams_name_from_outside(name: str) -> bool:
    """A guest's or an outside participant's Teams name: they chose it, so it may be anyone's."""
    return any(mark in name.lower() for mark in _GUEST_MARKS)


class MeetingTranscript:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self._path = self.folder / TRANSCRIPT_JSON
        self._read_as = self._stamp()
        self.data = json.loads(self._path.read_text(encoding="utf-8"))
        meeting_path = self.folder / MEETING_JSON
        self.meeting = json.loads(meeting_path.read_text(encoding="utf-8")) if meeting_path.is_file() else {}
        # Each voice without a name keeps the number it is first shown with ("Speaker 2") for the life of the
        # transcript: saved with the next change, and the same until then, as it is worked out the same way.
        self._number_voices()

    @property
    def turns(self) -> list[dict]:
        return self.data["turns"]

    @property
    def speakers(self) -> list[dict]:
        return self.data["speakers"]

    def speaker(self, speaker_id: str) -> dict:
        return next(s for s in self.speakers if s["id"] == speaker_id)

    def names(self) -> dict[str, str]:
        """Speaker id to the name on screen ("Speaker 2" for a voice not named yet)."""
        names = display_names(self.data)
        numbers = voice_numbers(self.data)
        for speaker in self.speakers:  # a speaker with no lines left still needs a label, the same as it had
            names.setdefault(speaker["id"], speaker.get("name") or f"Speaker {numbers[speaker['id']]}")
        return names

    def labels(self, speaker_ids: list[str]) -> list[str]:
        """The names of these voices, for a list to pick one from: two voices of one name are told apart by
        their place among the voices of that name ("Priya (voice 2)")."""
        names = self.names()
        shown = [names[sid] for sid in speaker_ids]
        seen: dict[str, int] = {}
        labels = []
        for name in shown:
            if shown.count(name) > 1:
                seen[name] = seen.get(name, 0) + 1
                labels.append(f"{name} (voice {seen[name]})")
            else:
                labels.append(name)
        return labels

    def _number_voices(self) -> None:
        """Store each unnamed voice's number on it (voice_numbers), so it never changes."""
        numbers = voice_numbers(self.data)
        for speaker in self.speakers:
            if speaker["id"] in numbers:
                speaker["number"] = numbers[speaker["id"]]

    def track_file(self, track: str) -> Path:
        return self.folder / TRACK_FILES[track]

    def low_confidence_below(self) -> float:
        return float(self.data.get("meta", {}).get("low_confidence_below", 0.0))

    def _stamp(self) -> tuple[int, int] | None:
        """When the file was last written, and its size: what tells that someone else has written it since."""
        try:
            status = self._path.stat()
        except OSError:
            return None
        return status.st_mtime_ns, status.st_size

    def changed_on_disk(self) -> bool:
        """Whether something else has written the file since this copy was read or saved."""
        return self._stamp() != self._read_as

    def save(self) -> None:
        """Write the transcript, through a second file so a crash never leaves half of it. Raises
        StaleTranscriptError, and writes nothing, if the file was written by something else since this copy
        was read, and OSError if it cannot be written."""
        if self._stamp() != self._read_as:
            raise StaleTranscriptError()
        write_json(self._path, self.data)
        self._read_as = self._stamp()

    # Review tools

    def flagged(self) -> list[int]:
        """Indexes of the turns that still carry a flag calling for a look (a correction made only marks its line)."""
        return [i for i, turn in enumerate(self.turns) if set(turn.get("flags", [])) - FOR_INFORMATION]

    def set_text(self, index: int, text: str) -> None:
        """Replace a line's words. Its doubtful-word flag goes: a person has now read it.

        The first time a line is typed over, its words as the speech engine heard them (any corrections the word
        check made put back) are kept in "typed_over", for Show changes in the transcript view."""
        turn = self.turns[index]
        words = text.split()
        if not words or " ".join(words) == turn["text"]:
            return
        if TYPED_OVER not in turn:
            heard = json.loads(json.dumps(turn))
            for item in reversed(heard.get("corrected_words") or []):
                corrections.put_back(heard, item, self.low_confidence_below())
            turn[TYPED_OVER] = heard["text"]
        if turn[TYPED_OVER] == " ".join(words):
            del turn[TYPED_OVER]  # typed back to what was heard: nothing changed
        step = (turn["end"] - turn["start"]) / len(words)
        turn["text"] = " ".join(words)
        turn["words"] = [
            {"w": w, "start": round(turn["start"] + i * step, 2), "end": round(turn["start"] + (i + 1) * step, 2), "conf": None}
            for i, w in enumerate(words)
        ]
        turn["flags"] = [flag for flag in turn.get("flags", []) if flag not in (LOW_CONFIDENCE, SUGGESTED_WORDS, CORRECTED_WORDS)]
        # The person has rewritten the line: suggestions for the old words no longer fit, and the words corrected
        # are now theirs, with nothing to put back.
        turn.pop("suggested_words", None)
        turn.pop("corrected_words", None)
        self.save()

    # Corrections to words (app/corrections.py)

    def correct_words(self, found: dict[int, list[dict]], model: str) -> int:
        """Make the word check's corrections, by line index, each marked on its line with the words it replaced,
        so it can be put back. Suggestions left from a check before 0.2.40 go: this check replaces them.
        Returns how many corrections were made."""
        for turn in self.turns:
            self._drop_suggestions(turn)
        threshold = self.low_confidence_below()
        made = 0
        for index, items in found.items():
            if not 0 <= index < len(self.turns):
                continue
            turn = self.turns[index]
            for item in items:
                was = corrections.apply(turn, item, threshold)
                if was is None:
                    continue  # an earlier correction in the line already changed these words
                turn.setdefault("corrected_words", []).append(
                    {"wrong": item["wrong"], "right": item["right"], "reason": item.get("reason", ""), "was": was}
                )
                made += 1
            if turn.get("corrected_words") and CORRECTED_WORDS not in turn["flags"]:
                turn["flags"] = [*turn["flags"], CORRECTED_WORDS]
        self.data.setdefault("meta", {})["words_checked"] = {
            "model": model,
            "at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "corrected": made,
        }
        self.save()
        return made

    def word_corrections(self, index: int) -> list[dict]:
        return self.turns[index].get("corrected_words") or []

    def put_back_words(self, index: int, number: int) -> bool:
        """Undo a correction the word check made: the line gets its old words back. False when the corrected
        words are no longer in the line; then only the mark goes."""
        turn = self.turns[index]
        made = list(turn.get("corrected_words") or [])
        if not 0 <= number < len(made):
            return False
        done = corrections.put_back(turn, made.pop(number), self.low_confidence_below())
        self._set_corrected(turn, made)
        self.save()
        return done

    @staticmethod
    def _set_corrected(turn: dict, made: list[dict]) -> None:
        if made:
            turn["corrected_words"] = made
            if CORRECTED_WORDS not in turn.get("flags", []):
                turn["flags"] = [*turn.get("flags", []), CORRECTED_WORDS]
        else:
            turn.pop("corrected_words", None)
            turn["flags"] = [flag for flag in turn.get("flags", []) if flag != CORRECTED_WORDS]

    # Suggested corrections to words, from a check before 0.2.40 (app/corrections.py)

    def word_suggestions(self, index: int) -> list[dict]:
        return self.turns[index].get("suggested_words") or []

    def has_word_suggestions(self) -> bool:
        return any(turn.get("suggested_words") for turn in self.turns)

    def set_word_suggestions(self, found: dict[int, list[dict]], model: str) -> int:
        """Replace every suggestion with these, by line index. Returns how many there are."""
        for turn in self.turns:
            self._drop_suggestions(turn)
        for index, suggestions in found.items():
            if 0 <= index < len(self.turns) and suggestions:
                turn = self.turns[index]
                turn["suggested_words"] = list(suggestions)
                turn["flags"] = [*turn.get("flags", []), SUGGESTED_WORDS]
        self.data.setdefault("meta", {})["words_checked"] = {
            "model": model,
            "at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        self.save()
        return sum(len(turn.get("suggested_words") or []) for turn in self.turns)

    def accept_word_suggestion(self, index: int, number: int) -> bool:
        """Make a suggested correction. False when its words are no longer in the line (it is dropped)."""
        turn = self.turns[index]
        suggestions = list(turn.get("suggested_words") or [])
        if not 0 <= number < len(suggestions):
            return False
        made = corrections.apply(turn, suggestions.pop(number), self.low_confidence_below()) is not None
        # Another suggestion for the words just changed no longer fits.
        self._set_suggestions(turn, [item for item in suggestions if corrections.find(turn["words"], item["wrong"])])
        self.save()
        return made

    def keep_words(self, index: int, number: int) -> None:
        """The words were right: drop the suggestion."""
        turn = self.turns[index]
        suggestions = list(turn.get("suggested_words") or [])
        if 0 <= number < len(suggestions):
            suggestions.pop(number)
            self._set_suggestions(turn, suggestions)
            self.save()

    def accept_all_word_suggestions(self) -> int:
        made = 0
        for index, turn in enumerate(self.turns):
            while turn.get("suggested_words"):
                made += self.accept_word_suggestion(index, 0)
        return made

    @staticmethod
    def _set_suggestions(turn: dict, suggestions: list[dict]) -> None:
        if suggestions:
            turn["suggested_words"] = suggestions
        else:
            MeetingTranscript._drop_suggestions(turn)

    @staticmethod
    def _drop_suggestions(turn: dict) -> None:
        turn.pop("suggested_words", None)
        turn["flags"] = [flag for flag in turn.get("flags", []) if flag != SUGGESTED_WORDS]

    def set_speaker(self, index: int, speaker_id: str) -> None:
        """Give one line to another speaker. That settles any doubt about who said it."""
        turn = self.turns[index]
        turn["speaker"] = speaker_id
        turn["flags"] = [flag for flag in turn.get("flags", []) if flag != SPEAKER_DOUBT]
        turn.pop("suggested_speaker", None)
        self.save()

    def split(self, index: int, at: int) -> None:
        """Cut a line in two before its word number `at`, where a second voice starts in it, say. The two
        halves keep the speaker and the flags; the second starts at its first word's time. Each keeps
        the suggested corrections and the corrections made whose words it holds, and is unsure only if its own
        words are."""
        turn = self.turns[index]
        words = self._timed_words(turn)
        if not 0 < at < len(words):
            raise ValueError(f"a line of {len(words)} words cannot be split before word {at}")
        halves = []
        heard = cut_typed_over(turn[TYPED_OVER], [word["w"] for word in words], at) if TYPED_OVER in turn else None
        cuts = ((words[:at], turn["start"], words[at - 1]["end"]), (words[at:], words[at]["start"], turn["end"]))
        for number, (part, start, end) in enumerate(cuts):
            half = json.loads(json.dumps(turn))  # a copy all the way down: the halves share nothing
            half.update(start=start, end=max(end, start), words=part, text=" ".join(word["w"] for word in part))
            if heard is not None:  # each half keeps its own share of the words it was typed over
                half[TYPED_OVER] = heard[number]
                if half[TYPED_OVER] == half["text"]:
                    del half[TYPED_OVER]
            flags = [flag for flag in half.get("flags", []) if flag != LOW_CONFIDENCE]
            if any(corrections.unsure(word, self.low_confidence_below()) for word in part) and LOW_CONFIDENCE in turn.get("flags", []):
                flags.append(LOW_CONFIDENCE)
            half["flags"] = flags
            self._set_suggestions(half, [item for item in half.get("suggested_words") or [] if corrections.find(part, item["wrong"])])
            starts = {word.get("start") for word in part if word.get("conf") is None}
            self._set_corrected(half, [item for item in half.get("corrected_words") or [] if (item.get("was") or [{}])[0].get("start") in starts])
            halves.append(half)
        self.turns[index:index + 1] = halves
        self.save()

    @staticmethod
    def _timed_words(turn: dict) -> list[dict]:
        """A line's words with their times. Each holds one word of the text; a line whose stored words
        no longer match its text has the text's words spread evenly over its time."""
        tokens = turn["text"].split()
        words = turn.get("words") or []
        if [word["w"] for word in words] == tokens:
            return [dict(word) for word in words]
        step = (turn["end"] - turn["start"]) / max(len(tokens), 1)
        return [
            {"w": w, "start": round(turn["start"] + i * step, 2), "end": round(turn["start"] + (i + 1) * step, 2), "conf": None}
            for i, w in enumerate(tokens)
        ]

    def merge_speakers(self, speaker_id: str, into_id: str, db: Database, meeting_id: int | None = None) -> str:
        """Two voices that are one person: every line of `speaker_id` goes to `into_id`, on the same track,
        and `speaker_id` is gone. `into_id` keeps its name, or takes the other's when it has none. A voice
        saved under another person's name moves to the person it was merged into.

        Of the two, the voice with more speech is the one kept: its voiceprint and clip are the surer.
        It then carries the name, as `into_id` would have. Returns the id of the voice kept."""
        speaker, into = self.speaker(speaker_id), self.speaker(into_id)
        if speaker is into or speaker["track"] != into["track"]:
            raise ValueError("only two different voices on the same track can be merged")
        if into.get("person_id") is not None and speaker.get("person_id") not in (None, into["person_id"]) and not speaker.get("auto_named"):
            # Its voiceprint was kept under the wrong person when it was named: give it to the right one.
            self._keep_voiceprint(dict(speaker, person_id=into["person_id"]), db, meeting_id)
        named = into if into.get("name") else speaker  # whose name the one voice goes by
        keep, drop = (speaker, into) if speaker.get("voice_seconds", 0.0) > into.get("voice_seconds", 0.0) else (into, speaker)
        if named is not keep:
            for key in _NAMING:
                if key in named:
                    keep[key] = named[key]
                else:
                    keep.pop(key, None)
        if not keep.get("clip") and drop.get("clip"):
            keep["clip"] = drop["clip"]
        self._move_lines(drop, keep)
        self._mark_same_person()
        self.save()
        return keep["id"]

    def delete(self, index: int) -> None:
        """Remove a line that is not speech at all (a ring tone heard as "Mm.", say).

        The pipeline's own output in transcript.raw.json still has it.
        """
        del self.turns[index]
        self.save()

    def words_checked(self, index: int) -> bool:
        """The reviewer listened to a line the speech engine was unsure of, and its words are right: the flag goes
        and the words stay as they are. False when the line had no such flag."""
        turn = self.turns[index]
        flags = turn.get("flags", [])
        if LOW_CONFIDENCE not in flags:
            return False
        turn["flags"] = [flag for flag in flags if flag != LOW_CONFIDENCE]
        self.save()
        return True

    def keep_speaker(self, index: int) -> None:
        """The reviewer checked a doubted line and its speaker is right."""
        self.set_speaker(index, self.turns[index]["speaker"])

    def accept_suggestion(self, index: int) -> bool:
        suggested = self.turns[index].get("suggested_speaker")
        if not suggested:
            return False
        self.set_speaker(index, suggested)
        return True

    def accept_all_suggestions(self) -> int:
        return sum(self.accept_suggestion(i) for i in range(len(self.turns)))

    def add_speaker(self, index: int) -> str:
        """A new, unnamed speaker for a line the pipeline gave to someone else."""
        turn = self.turns[index]
        number = max((int(s["id"][1:]) for s in self.speakers if s["id"][1:].isdigit()), default=0) + 1
        speaker_id = f"S{number}"
        self.speakers.append(
            {
                "id": speaker_id,
                "track": turn["track"],
                "person_id": None,
                "name": None,
                "auto_named": False,
                "clip": {"start": turn["start"], "end": turn["end"]},
                "voice_seconds": 0.0,
                "flags": [],
            }
        )
        self._number_voices()  # the next number after every voice's so far
        self.set_speaker(index, speaker_id)
        return speaker_id

    # Naming and voiceprints

    def name_speaker(
        self, speaker_id: str, name: str, db: Database, meeting_id: int | None = None, same_as_guess: bool = False
    ) -> str | None:
        """Name a voice (F7). Every line by that speaker follows, and the voiceprint is kept (F8).

        Giving two speakers the same name is how two voices that are really one
        person are merged: on the same track they become one speaker. That is done
        at once when a person gave the other voice its name. When only the app did
        (same_name_guess finds it), it is done when `same_as_guess` says the user
        agreed; otherwise the app's name was wrong, and the other voice goes back to
        having none. Renaming a speaker the app named by itself moves the voiceprint
        to the right person.

        Returns the id of the one voice when two were merged, else None.
        """
        name = name.strip()
        if not name:
            return None
        speaker = self.speaker(speaker_id)
        person = self._person_for(speaker, name, db)
        speaker.update(person_id=person.id, name=person.name, auto_named=False)
        speaker["flags"] = [flag for flag in speaker.get("flags", []) if flag != "same-person"]
        speaker.pop("match", None)
        speaker.pop("named_from", None)
        self._keep_voiceprint(speaker, db, meeting_id)
        same = self._same_person_voice(speaker)
        merged = None
        if same is not None and same.get("auto_named") and not same_as_guess:
            self._unname(same)
        elif same is not None:
            self._merge(speaker, same)
            merged = same["id"]
        self.save()
        return merged

    def same_name_guess(self, speaker_id: str, name: str, db: Database) -> dict | None:
        """The other voice on this voice's track that the app, not a person, gave the person this name means.

        Naming this voice the same would make the two one voice, so the user is asked first whether they
        are the same person (name_speaker's `same_as_guess`). Nothing is added to the database here.
        """
        name = name.strip()
        if not name:
            return None
        speaker = self.speaker(speaker_id)
        person = self._person_for(speaker, name, db, add=False)
        if person is None:
            return None
        same = self._same_person_voice(dict(speaker, person_id=person.id))
        return same if same is not None and same.get("auto_named") else None

    def _same_person_voice(self, speaker: dict) -> dict | None:
        """Another voice on the same track that is the same person as `speaker`."""
        return next(
            (s for s in self.speakers
             if s["id"] != speaker["id"] and s.get("person_id") == speaker["person_id"] and s["track"] == speaker["track"]),
            None,
        )

    def _person_for(self, speaker: dict, name: str, db: Database, add: bool = True):
        """The person a name typed for a voice means; with `add`, someone new when nobody has it.

        The name still on the voice, or the current name of its person, means that person: renamed on the
        People page since this transcript was made, they are not taken for someone new of the old spelling.
        Otherwise a name from the calendar invite brings the person's email, which is how they are known again.
        """
        known = db.person(speaker["person_id"]) if speaker.get("person_id") is not None else None
        if known is not None and name.casefold() in {(speaker.get("name") or "").strip().casefold(), known.name.casefold()}:
            return known
        email = email_for(self.meeting, name)
        if add:
            return db.get_or_add_person(name, email)
        return db.person_with_email(email) or db.person_named(name)

    def _unname(self, speaker: dict) -> None:
        """The app's name for a voice was wrong: the voice has no name again, and its own number back."""
        for key in _NAMING:
            speaker.pop(key, None)
        speaker.update(person_id=None, name=None, auto_named=False)
        speaker["flags"] = [flag for flag in speaker.get("flags", []) if flag != "same-person"]
        self._number_voices()

    def _merge(self, speaker: dict, into: dict) -> None:
        """Give every line of `speaker` to `into`, the same person on the same track, and drop `speaker`."""
        into.update(name=speaker["name"], auto_named=False)
        into["flags"] = [flag for flag in into.get("flags", []) if flag != "same-person"]
        into.pop("match", None)
        self._move_lines(speaker, into)

    def _move_lines(self, speaker: dict, into: dict) -> None:
        """Every line of `speaker`, and every suggestion of it, goes to `into`; `speaker` is dropped."""
        into["voice_seconds"] = into.get("voice_seconds", 0.0) + speaker.get("voice_seconds", 0.0)
        for turn in self.turns:
            if turn["speaker"] == speaker["id"]:
                turn["speaker"] = into["id"]
            if turn.get("suggested_speaker") == speaker["id"]:
                turn["suggested_speaker"] = into["id"]
            if turn.get("suggested_speaker") == turn["speaker"]:  # the doubt was between two halves of one voice
                turn.pop("suggested_speaker")
                turn["flags"] = [flag for flag in turn.get("flags", []) if flag != SPEAKER_DOUBT]
        self.speakers.remove(speaker)

    def keep_certain_voiceprints(self, db: Database, meeting_id: int | None = None) -> None:
        """After processing: keep the voiceprint of the owner's own microphone track.

        In own-laptop mode that track is the owner by definition, so no one has
        to confirm it. Voices the app named by matching are not kept until the
        user confirms the name.
        """
        if self.data.get("meta", {}).get("mode") != "own-laptop":
            return
        owner = db.owner()
        for speaker in self.speakers:
            if owner and speaker["track"] == "mic" and speaker.get("person_id") == owner.id:
                self._keep_voiceprint(speaker, db, meeting_id)

    def name_from_teams(
        self, names: list, db: Database, meeting_id: int | None = None, saved: list[str] | None = None
    ) -> list[str]:
        """Give remote speakers the names Teams' own transcript has for them (teams_names.py).

        Returns the names given; `saved`, when given, gets those whose voice was saved
        for later meetings as well. A name the user typed or confirmed is never
        changed; one the app guessed from a voiceprint is, because Teams knows
        which participant was talking. The voiceprint is kept under the person,
        found by their email when the calendar invite has it, so the app knows
        the voice again in a meeting with no Teams transcript. Two speakers that
        come out as one person are both flagged, never merged: the user decides.

        A participant chooses how their name shows in Teams, so a voice is only
        saved under a name when that cannot plant someone else's voice under a
        person the app already knows (_teams_voice_safe). Otherwise the speaker
        is still named, and the voice is kept once the user confirms the name.
        """
        given = []
        for found in names:
            speaker = next((s for s in self.speakers if s["id"] == found.speaker_id), None)
            if speaker is None or (speaker.get("name") and not speaker.get("auto_named")):
                continue
            person = db.get_or_add_person(found.name, email_for(self.meeting, found.name))
            speaker.update(person_id=person.id, name=person.name, auto_named=True, named_from="teams")
            speaker["teams"] = {"name": found.name, "seconds": found.seconds, "share": found.share}
            speaker.pop("match", None)
            if self._teams_voice_safe(speaker, found.name, person.id, db) and self._keep_voiceprint(speaker, db, meeting_id):
                if saved is not None:
                    saved.append(person.name)
            given.append(person.name)
        if given:
            self._mark_same_person()
            self.save()
        return given

    def _mark_same_person(self) -> None:
        """Flag every voice that shares its person with another voice in this meeting, and no other."""
        counts: dict[int, int] = {}
        for speaker in self.speakers:
            if speaker.get("person_id") is not None:
                counts[speaker["person_id"]] = counts.get(speaker["person_id"], 0) + 1
        for speaker in self.speakers:
            again = counts.get(speaker.get("person_id"), 0) > 1
            flags = [flag for flag in speaker.get("flags", []) if flag != "same-person"]
            speaker["flags"] = flags + ["same-person"] if again else flags

    def _teams_voice_safe(self, speaker: dict, teams_name: str, person_id: int, db: Database) -> bool:
        """Whether a voice named only by Teams may be saved under the person: not a guest's or outsider's
        name, and either the person has no voiceprints yet or this voice already sounds like them."""
        if teams_name_from_outside(teams_name):
            return False
        prints = [item.embedding for item in db.voiceprints() if item.person_id == person_id]
        if not prints:
            return True
        path = self.folder / EMBEDDINGS_NPZ
        if not path.is_file():
            return False
        with np.load(path) as embeddings:
            if speaker["id"] not in embeddings:
                return False
            voice = np.asarray(embeddings[speaker["id"]], dtype=np.float32)
        threshold = float(db.get_setting("match_threshold", MATCH_THRESHOLD) or MATCH_THRESHOLD)
        return max(float(np.dot(saved, voice)) for saved in prints) >= threshold

    def _keep_voiceprint(self, speaker: dict, db: Database, meeting_id: int | None) -> bool:
        """Save the voice under its person. False when it is not kept: too little speech, or no voiceprint of it."""
        path = self.folder / EMBEDDINGS_NPZ
        if speaker.get("person_id") is None or speaker.get("voice_seconds", 0.0) < MIN_PRINT_SECONDS or not path.is_file():
            return False
        with np.load(path) as embeddings:
            if speaker["id"] not in embeddings:
                return False
            clip = self.speaker_clip(speaker)
            db.save_voiceprint(speaker["person_id"], embeddings[speaker["id"]], speaker["track"], meeting_id, clip)
        return True

    def speaker_clip(self, speaker: dict) -> bytes | None:
        """A few seconds of the speaker's voice: the stretch the transcript plays when naming them."""
        clip = speaker.get("clip")
        if not clip or speaker.get("track") not in TRACK_FILES:
            return None
        return voice_clips.cut(self.track_file(speaker["track"]), clip["start"], clip["end"])

    def clip_for_voiceprint(self, embedding: np.ndarray) -> bytes | None:
        """The clip of the speaker whose voiceprint this is: for one saved before clips were kept with them."""
        path = self.folder / EMBEDDINGS_NPZ
        if not path.is_file():
            return None
        with np.load(path) as embeddings:
            for speaker in self.speakers:
                if speaker["id"] in embeddings and np.array_equal(np.asarray(embeddings[speaker["id"]], np.float32), embedding):
                    return self.speaker_clip(speaker)
        return None

    # Export

    def header(self) -> list[str]:
        """The lines over every export: a title, the date, how long the meeting lasted and who spoke."""
        return header_lines(self.meeting, self.data, self.folder)

    def export(self) -> tuple[Path, Path]:
        """Write the Word and text files from the transcript as it is now (F9)."""
        text, word = self.folder / EXPORT_DIR / EXPORT_TXT, self.folder / EXPORT_DIR / EXPORT_DOCX
        write_txt(self.data, text, self.header())
        write_docx(self.data, word, self.header())
        return text, word

    def text(self) -> str:
        """The transcript as it is now, exactly as the text export writes it."""
        return render_txt(self.data, self.header())

    def save_as(self, path: Path) -> None:
        """Write the transcript to a file the user picked: Word for .docx, plain text for anything else."""
        path = Path(path)
        if path.suffix.lower() == ".docx":
            write_docx(self.data, path, self.header())
        else:
            write_txt(self.data, path, self.header())
