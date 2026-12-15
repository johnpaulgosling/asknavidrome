import sys
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from asknavidrome.subsonic_api import SubsonicConnection


def _connection() -> SubsonicConnection:
    api = SubsonicConnection('https://example.test', 'user', 'pass', 443, '/rest', '1.16.1')
    api.conn = MagicMock()
    return api


def test_search_song_returns_none_when_song_key_missing():
    api = _connection()
    api.conn.search3.return_value = {'searchResult3': {'artist': [{'id': 'a1'}]}}

    assert api.search_song('Missing Song') is None


def test_search_song_returns_songs_when_present():
    api = _connection()
    songs = [{'id': 's1', 'title': 'Song', 'artistId': 'a1'}]
    api.conn.search3.return_value = {'searchResult3': {'song': songs}}

    assert api.search_song('Song') == songs


def test_search_artist_handles_empty_result():
    api = _connection()
    api.conn.search3.return_value = {'searchResult3': {}}

    assert api.search_artist('Nobody') is None


def test_albums_by_artist_handles_missing_album_list():
    api = _connection()
    api.conn.getArtist.return_value = {'artist': {'id': 'a1', 'name': 'Artist'}}

    assert api.albums_by_artist('a1') == []


def test_build_song_list_from_favourites_handles_missing_songs():
    api = _connection()
    api.conn.getStarred2.return_value = {'starred2': {}}

    assert api.build_song_list_from_favourites() is None


def test_build_song_list_from_playlist_handles_missing_entries():
    api = _connection()
    api.conn.getPlaylist.return_value = {'playlist': {'id': 'p1', 'name': 'Empty'}}

    assert api.build_song_list_from_playlist('p1') == []


def test_play_song_by_artist_filter_handles_none_search_result():
    """Reproduce the NaviSonicPlaySongByArtist NoneType iterable failure."""
    api = _connection()
    api.conn.search3.return_value = {'searchResult3': {}}

    song_list = api.search_song('Unknown') or []
    song_dets = [item.get('id') for item in song_list if item.get('artistId') == 'a1']

    assert song_dets == []
