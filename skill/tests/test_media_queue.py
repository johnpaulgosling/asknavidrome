import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from asknavidrome.media_queue import MediaQueue
from asknavidrome.track import Track


def _track(track_id: str, title: str = 'Track') -> Track:
    return Track(id=track_id, title=title, artist='Artist', uri=f'https://example.test/{track_id}')


def test_get_next_track_returns_none_when_queue_empty():
    queue = MediaQueue()
    assert queue.get_next_track() is None


def test_get_next_track_advances_and_records_history():
    queue = MediaQueue()
    queue.add_track(_track('1', 'One'))
    queue.add_track(_track('2', 'Two'))

    first = queue.get_next_track()
    second = queue.get_next_track()

    assert first.id == '1'
    assert second.id == '2'
    assert queue.get_history_count() == 1
    assert queue.get_queue_count() == 0


def test_get_next_track_after_last_song_does_not_raise():
    queue = MediaQueue()
    queue.add_track(_track('1'))
    assert queue.get_next_track().id == '1'
    assert queue.get_next_track() is None


def test_get_previous_track_returns_none_when_history_empty():
    queue = MediaQueue()
    queue.add_track(_track('1'))
    queue.get_next_track()
    assert queue.get_previous_track() is None


def test_enqueue_next_track_returns_none_when_buffer_empty():
    queue = MediaQueue()
    assert queue.enqueue_next_track() is None
