from app.pipeline.transcribe import words_from_tokens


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
