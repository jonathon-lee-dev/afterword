"""Plain data passed between pipeline steps. Times are seconds from recording start."""

from dataclasses import dataclass, field


@dataclass
class Word:
    text: str
    start: float
    end: float
    conf: float | None = None


@dataclass
class SpeakerSegment:
    """One stretch of speech the diarizer gave to one speaker."""

    start: float
    end: float
    speaker: str
    # Another speaker whose voice matches this stretch better than its own label
    # (voiceprints.py). The label is kept; the stretch is flagged for review.
    suggested: str | None = None


@dataclass
class Turn:
    start: float
    end: float
    speaker: str
    track: str
    words: list[Word] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    suggested: str | None = None

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)
