from types import SimpleNamespace

from app.pipeline.transcribe import words_from_tokens, words_from_whisper


def test_whisper_pieces_without_a_leading_space_join_the_word_before():
    pieces = [
        SimpleNamespace(word=" spent", start=1.0, end=1.3, probability=0.99),
        SimpleNamespace(word=" 82", start=1.3, end=1.7, probability=0.9),
        SimpleNamespace(word="%", start=1.7, end=1.8, probability=0.5),
        SimpleNamespace(word=" $15", start=2.0, end=2.4, probability=0.95),
        SimpleNamespace(word=",000", start=2.4, end=2.9, probability=0.8),
    ]
    words = words_from_whisper(pieces)
    assert [(w.text, w.start, w.end, w.conf) for w in words] == [
        ("spent", 1.0, 1.3, 0.99),
        ("82%", 1.3, 1.8, 0.9),
        ("$15,000", 2.0, 2.9, 0.8),
    ]


def test_pieces_join_into_words_with_punctuation_attached():
    tokens = [" M", "or", "ning", " every", "one", "."]
    times = [0.16, 0.24, 0.32, 0.48, 0.64, 0.80]
    words = words_from_tokens(tokens, times, None)
    assert [w.text for w in words] == ["Morning", "everyone."]
    assert words[0].start == 0.16
    assert words[0].end == 0.48  # ends where the next word starts


def test_segment_offset_is_added_and_last_word_stays_inside_segment():
    words = words_from_tokens([" Bye", "."], [0.2, 0.3], None, offset=10.0, segment_end=10.5)
    assert (words[0].start, words[0].end) == (10.2, 10.5)


def test_word_before_a_pause_does_not_stretch_across_it():
    words = words_from_tokens([" Yes", " okay"], [1.0, 5.0], None)
    assert words[0].end == 1.4


def test_number_after_a_separate_space_piece_is_its_own_word():
    tokens = [" the", " ", "1", "4", "th", " of", " ", "$", "1", "5", ",", "0", "0", "0"]
    times = [i * 0.08 for i in range(len(tokens))]
    words = words_from_tokens(tokens, times, None)
    assert [w.text for w in words] == ["the", "14th", "of", "$15,000"]


def test_confidence_is_the_least_certain_piece():
    words = words_from_tokens([" Har", "bour", "line"], [0.0, 0.1, 0.2], [-0.01, -1.6, -0.02])
    assert words[0].conf == 0.202


def test_punctuation_does_not_lower_a_words_confidence():
    words = words_from_tokens([" clear", ".", " $", "5"], [0.0, 0.1, 0.5, 0.6], [-0.01, -1.6, -2.0, -0.1])
    assert [(w.text, w.conf) for w in words] == [("clear.", 0.99), ("$5", 0.905)]
