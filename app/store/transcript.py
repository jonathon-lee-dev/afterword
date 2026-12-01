"""A meeting's transcript as the user sees and corrects it (plan.md sections 3.3, 8 and 9).

Every correction is saved to transcript.json straight away. transcript.raw.json,
the pipeline's own output, is never touched, so scoring measures the engines.
"""

import json
from pathlib import Path

import numpy as np

from app.export.docx import write_docx
from app.export.txt import display_names, write_txt
from app.pipeline.flags import LOW_CONFIDENCE, SPEAKER_DOUBT
from app.pipeline.voiceprints import MIN_PRINT_SECONDS

from .db import Database
from .paths import EMBEDDINGS_NPZ, EXPORT_DIR, EXPORT_DOCX, EXPORT_TXT, MEETING_JSON, TRACK_FILES, TRANSCRIPT_JSON


class MeetingTranscript:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self._path = self.folder / TRANSCRIPT_JSON
        self.data = json.loads(self._path.read_text(encoding="utf-8"))
        meeting_path = self.folder / MEETING_JSON
        self.meeting = json.loads(meeting_path.read_text(encoding="utf-8")) if meeting_path.is_file() else {}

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
        for speaker in self.speakers:  # a speaker with no lines left still needs a label
            names.setdefault(speaker["id"], speaker.get("name") or speaker["id"])
        return names

    def track_file(self, track: str) -> Path:
        return self.folder / TRACK_FILES[track]

    def low_confidence_below(self) -> float:
        return float(self.data.get("meta", {}).get("low_confidence_below", 0.0))

    def save(self) -> None:
        self._path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Review tools

    def flagged(self) -> list[int]:
        """Indexes of the turns that still carry a flag."""
        return [i for i, turn in enumerate(self.turns) if turn.get("flags")]

    def set_text(self, index: int, text: str) -> None:
        """Replace a line's words. Its doubtful-word flag goes: a person has now read it."""
        turn = self.turns[index]
        words = text.split()
        if not words or " ".join(words) == turn["text"]:
            return
        step = (turn["end"] - turn["start"]) / len(words)
        turn["text"] = " ".join(words)
        turn["words"] = [
            {"w": w, "start": round(turn["start"] + i * step, 2), "end": round(turn["start"] + (i + 1) * step, 2), "conf": None}
            for i, w in enumerate(words)
        ]
        turn["flags"] = [flag for flag in turn.get("flags", []) if flag != LOW_CONFIDENCE]
        self.save()

    def set_speaker(self, index: int, speaker_id: str) -> None:
        """Give one line to another speaker. That settles any doubt about who said it."""
        turn = self.turns[index]
        turn["speaker"] = speaker_id
        turn["flags"] = [flag for flag in turn.get("flags", []) if flag != SPEAKER_DOUBT]
        turn.pop("suggested_speaker", None)
        self.save()

    def split(self, index: int, word_count: int) -> bool:
        """Cut a line in two after its first `word_count` words, when two people share it.

        Both halves keep the speaker; the reviewer then changes one of them.
        """
        turn = self.turns[index]
        words = turn["words"]
        if not 0 < word_count < len(words):
            return False
        threshold = self.low_confidence_below()
        halves = []
        for part in (words[:word_count], words[word_count:]):
            half = {**turn, "start": part[0]["start"], "end": part[-1]["end"], "words": part}
            half["text"] = " ".join(word["w"] for word in part)
            doubtful = any(word.get("conf") is not None and word["conf"] < threshold for word in part)
            half["flags"] = [f for f in turn.get("flags", []) if f != LOW_CONFIDENCE or doubtful]
            halves.append(half)
        self.turns[index : index + 1] = halves
        self.save()
        return True

    def delete(self, index: int) -> None:
        """Remove a line that is not speech at all (a ring tone heard as "Mm.", say).

        The pipeline's own output in transcript.raw.json still has it.
        """
        del self.turns[index]
        self.save()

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
        self.set_speaker(index, speaker_id)
        return speaker_id

    # Naming and voiceprints

    def name_speaker(self, speaker_id: str, name: str, db: Database, meeting_id: int | None = None) -> None:
        """Name a voice (F7). Every line by that speaker follows, and the voiceprint is kept (F8).

        Giving two speakers the same name is how two voices that are really one
        person are merged. Renaming a speaker the app named by itself moves the
        voiceprint to the right person.
        """
        name = name.strip()
        if not name:
            return
        person = db.get_or_add_person(name)
        speaker = self.speaker(speaker_id)
        speaker.update(person_id=person.id, name=person.name, auto_named=False)
        speaker["flags"] = [flag for flag in speaker.get("flags", []) if flag != "same-person"]
        speaker.pop("match", None)
        self._keep_voiceprint(speaker, db, meeting_id)
        self.save()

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

    def _keep_voiceprint(self, speaker: dict, db: Database, meeting_id: int | None) -> None:
        path = self.folder / EMBEDDINGS_NPZ
        if speaker.get("person_id") is None or speaker.get("voice_seconds", 0.0) < MIN_PRINT_SECONDS or not path.is_file():
            return
        with np.load(path) as embeddings:
            if speaker["id"] in embeddings:
                db.save_voiceprint(speaker["person_id"], embeddings[speaker["id"]], speaker["track"], meeting_id)

    # Export

    def export(self) -> tuple[Path, Path]:
        """Write the Word and text files from the transcript as it is now (F9)."""
        text, word = self.folder / EXPORT_DIR / EXPORT_TXT, self.folder / EXPORT_DIR / EXPORT_DOCX
        write_txt(self.data, text)
        write_docx(self.data, word)
        return text, word
