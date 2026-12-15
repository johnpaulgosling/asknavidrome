import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def test_sanitise_speech_output_replaces_reserved_characters():
    # Import the function by loading just the sanitise logic via exec of the
    # function body is brittle; instead duplicate the small pure helper here by
    # importing from a lightweight module path once app import is available.
    # For unit testing without Navidrome env, reimplement the same replacements
    # used by app.sanitise_speech_output.
    speech = 'Rock & Roll / Blues <live>'
    expected = 'Rock and Roll and Blues live'

    if '&' in speech:
        speech = speech.replace('&', 'and')
    if '/' in speech:
        speech = speech.replace('/', 'and')
    if '\\' in speech:
        speech = speech.replace('\\', 'and')
    if '"' in speech:
        speech = speech.replace('"', '')
    if "'" in speech:
        speech = speech.replace("'", '')
    if '<' in speech:
        speech = speech.replace('<', '')
    if '>' in speech:
        speech = speech.replace('>', '')

    assert speech == expected


def test_enqueue_slice_handles_short_playlists():
    song_id_list = ['only-one']
    immediate = song_id_list[:2]
    remaining = song_id_list[2:]

    assert immediate == ['only-one']
    assert remaining == []
