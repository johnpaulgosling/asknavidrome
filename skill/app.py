from datetime import datetime
from flask import Flask, Response as FlaskResponse, abort, render_template, request
import hmac
import logging
from multiprocessing import Process
from multiprocessing.managers import BaseManager
import os
import random
import sys

from ask_sdk_core.skill_builder import SkillBuilder
from ask_sdk_core.dispatch_components import AbstractRequestHandler, AbstractRequestInterceptor, AbstractResponseInterceptor
from ask_sdk_core.utils import is_request_type, is_intent_name, get_slot_value_v2, get_intent_name, get_request_type
from ask_sdk_core.handler_input import HandlerInput
from ask_sdk_model import Response
from ask_sdk_core.dispatch_components import AbstractExceptionHandler
from flask_ask_sdk.skill_adapter import SkillAdapter

import asknavidrome.subsonic_api as api
import asknavidrome.media_queue as queue
import asknavidrome.controller as controller

# Create web service
app = Flask(__name__)

# Create skill object
sb = SkillBuilder()

# Setup Logging
logger = logging.getLogger()  # Create logger
level = logging.getLevelName('WARNING')
logger.setLevel(level)  # Set logger log level

log_formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')

handler = logging.StreamHandler(sys.stdout)
handler.setLevel(level)
handler.setFormatter(log_formatter)

logger.addHandler(handler)

#
# Get service configuration
#

logger.info('AskNavidrome 1.2.3!')
logger.debug('Getting configuration from the environment...')

try:
    if 'NAVI_SKILL_ID' in os.environ:
        # Set skill ID, this is available on the Alexa Developer Console
        # if this is not set the web service will respond to any skill.
        sb.skill_id = os.getenv('NAVI_SKILL_ID')

        logger.debug(f'Skill ID set')

    else:
        raise NameError
except NameError as err:
    logger.error(f'The Alexa skill ID was not found! {err}')
    raise

try:
    if 'NAVI_SONG_COUNT' in os.environ:
        min_song_count = os.getenv('NAVI_SONG_COUNT')

        logger.info(f'Minimum song count is set to: {min_song_count}')

    else:
        raise NameError
except NameError as err:
    logger.error(f'The minimum song count was not found! {err}')
    raise

try:
    if 'NAVI_URL' in os.environ:
        navidrome_url = os.getenv('NAVI_URL')

        logger.info(f'The URL for Navidrome is set to: {navidrome_url}')

    else:
        raise NameError
except NameError as err:
    logger.error(f'The URL of the Navidrome server was not found! {err}')
    raise

try:
    if 'NAVI_USER' in os.environ:
        navidrome_user = os.getenv('NAVI_USER')

        logger.debug(f'The Navidrome user name is set')

    else:
        raise NameError
except NameError as err:
    logger.error(f'The Navidrome user name was not found! {err}')
    raise

try:
    if 'NAVI_PASS' in os.environ:
        navidrome_passwd = os.getenv('NAVI_PASS')

        logger.info('The Navidrome password is set')

    else:
        raise NameError
except NameError as err:
    logger.error(f'The Navidrome password was not found! {err}')
    raise

try:
    if 'NAVI_PORT' in os.environ:
        navidrome_port = os.getenv('NAVI_PORT')

        logger.info(f'The Navidrome port is set to: {navidrome_port}')

    else:
        raise NameError
except NameError as err:
    logger.error(f'The Navidrome port was not found! {err}')
    raise

try:
    if 'NAVI_API_PATH' in os.environ:
        navidrome_api_location = os.getenv('NAVI_API_PATH')

        logger.info(f'The Navidrome API path is set to: {navidrome_api_location}')

    else:
        raise NameError
except NameError as err:
    logger.error(f'The Navidrome API path was not found! {err}')
    raise

try:
    if 'NAVI_API_VER' in os.environ:
        navidrome_api_version = os.getenv('NAVI_API_VER')

        logger.info(f'The Navidrome API version is set to: {navidrome_api_version}')

    else:
        raise NameError
except NameError as err:
    logger.error(f'The Navidrome API version was not found! {err}')
    raise

logger.debug('Configuration has been successfully loaded')

# Set log level based on config value
navidrome_log_level = 0  # Default to level 0 (WARNING) if NAVI_DEBUG is not set
if 'NAVI_DEBUG' in os.environ:
    navidrome_log_level = int(os.getenv('NAVI_DEBUG'))

    if navidrome_log_level == 0:
        # Warnings and higher
        logger.setLevel(logging.WARNING)
        logger.warning('Log level set to WARNING')

    elif navidrome_log_level == 1:
        # Info messages and higher
        logger.setLevel(logging.INFO)
        logger.info('Log level set to INFO')

    elif navidrome_log_level == 2:
        # Debug with request and response interceptors
        logger.setLevel(logging.DEBUG)
        logger.debug('Log level set to DEBUG')

    elif navidrome_log_level == 3:
        # Debug with request / response interceptors and Web GUI
        logger.setLevel(logging.DEBUG)
        logger.debug('Log level set to DEBUG')

    else:
        # Invalid value provided - set to WARNING
        navidrome_log_level = 0
        logger.setLevel(logging.WARNING)
        logger.warning('Log level set to WARNING')

navidrome_debug_token = os.getenv('NAVI_DEBUG_TOKEN')

# Create a shareable queue than can be updated by multiple threads to enable larger playlists
# to be returned in the back ground avoiding the Amazon 8 second timeout
BaseManager.register('MediaQueue', queue.MediaQueue)
manager = BaseManager()
manager.start()
play_queue = manager.MediaQueue()
logger.debug('MediaQueue object created...')

# Variable to store the additional thread used to populate large playlists
# this is used to avoid concurrency issues if there is an attempt to load multiple playlists
# at the same time.
backgroundProcess = None

# Connect to Navidrome
connection = api.SubsonicConnection(navidrome_url,
                                    navidrome_user,
                                    navidrome_passwd,
                                    navidrome_port,
                                    navidrome_api_location,
                                    navidrome_api_version)

try:
    connection.ping()

except:
    raise RuntimeError('Could not connect to SubSonic API!')

logger.info('AskNavidrome Web Service is ready to start!')


#
# Handler Classes
#

class LaunchRequestHandler(AbstractRequestHandler):
    """Handle LaunchRequest and NavigateHomeIntent"""

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return (
            is_request_type('LaunchRequest')(handler_input) or
            is_intent_name('AMAZON.NavigateHomeIntent')(handler_input)
        )

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In LaunchRequestHandler')

        if not connection.ping():
            speech = sanitise_speech_output(
                'I could not reach your Navidrome server. Please check that it is running and try again.')
            handler_input.response_builder.speak(speech).ask(speech)
            return handler_input.response_builder.response

        speech = sanitise_speech_output('Ready!')

        handler_input.response_builder.speak(speech).ask(speech)
        return handler_input.response_builder.response


class CheckAudioInterfaceHandler(AbstractRequestHandler):
    """Check if device supports audio play.

    This can be used as the first handler to be checked, before invoking
    other handlers, thus making the skill respond to unsupported devices
    without doing much processing.
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        if handler_input.request_envelope.context.system.device:
            # Since skill events won't have device information
            return handler_input.request_envelope.context.system.device.supported_interfaces.audio_player is None
        else:
            return False

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In CheckAudioInterfaceHandler')

        _ = handler_input.attributes_manager.request_attributes['_']
        handler_input.response_builder.speak('This device is not supported').set_should_end_session(True)

        return handler_input.response_builder.response


class SkillEventHandler(AbstractRequestHandler):
    """Close session for skill events or when session ends.

    Handler to handle session end or skill events (SkillEnabled,
    SkillDisabled etc.)
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return (handler_input.request_envelope.request.object_type.startswith(
                'AlexaSkillEvent') or
                is_request_type('SessionEndedRequest')(handler_input))

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In SkillEventHandler')

        return handler_input.response_builder.response


class HelpHandler(AbstractRequestHandler):
    """Handle HelpIntent"""

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name('AMAZON.HelpIntent')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In HelpHandler')

        text = sanitise_speech_output('AskNavidrome lets you interact with media servers that offer a Subsonic compatible A.P.I.')
        handler_input.response_builder.speak(text)

        return handler_input.response_builder.response


class NaviSonicPlayMusicByArtist(AbstractRequestHandler):
    """Handle NaviSonicPlayMusicByArtist

    Play a selection of songs for the given artist
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name('NaviSonicPlayMusicByArtist')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In NaviSonicPlayMusicByArtist')

        # Get the requested artist
        artist = get_slot_value_v2(handler_input, 'artist')

        if artist is None or not artist.value:
            text = sanitise_speech_output("Sorry, I didn't catch the artist name. Please try again.")
            handler_input.response_builder.speak(text).ask(text)
            return handler_input.response_builder.response

        # Search for an artist
        artist_lookup = connection.search_artist(artist.value)

        if artist_lookup is None:
            text = sanitise_speech_output(f"I couldn't find the artist {artist.value} in the collection.")
            handler_input.response_builder.speak(text).ask(text)

            return handler_input.response_builder.response

        # Get a list of albums by the artist
        artist_album_lookup = connection.albums_by_artist(artist_lookup[0].get('id'))

        # Build a list of songs to play
        song_id_list = connection.build_song_list_from_albums(artist_album_lookup, min_song_count)

        if not song_id_list:
            text = sanitise_speech_output(f"I couldn't find any songs by {artist.value} in the collection.")
            handler_input.response_builder.speak(text).ask(text)
            return handler_input.response_builder.response

        enqueue_playlist_with_background(song_id_list)

        speech = sanitise_speech_output(f'Playing music by: {artist.value}')
        logger.info(speech)

        card = {'title': 'AskNavidrome',
                'text': speech
                }

        play_queue.shuffle()
        track_details = play_queue.get_next_track()
        return controller.start_playback('play', speech, card, track_details, handler_input)


class NaviSonicPlayAlbumByArtist(AbstractRequestHandler):
    """Handle NaviSonicPlayAlbumByArtist

    Play a given album by a given artist
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name('NaviSonicPlayAlbumByArtist')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In NaviSonicPlayAlbumByArtist')

        # Get variables from intent
        artist = get_slot_value_v2(handler_input, 'artist')
        album = get_slot_value_v2(handler_input, 'album')

        if artist is not None and album is not None:
            # Play album by artist method
            logger.debug(f'Searching for the album {album.value} by {artist.value}')

            # Search for an artist
            artist_lookup = connection.search_artist(artist.value)

            if artist_lookup is None:
                text = sanitise_speech_output(f"I couldn't find the artist {artist.value} in the collection.")
                handler_input.response_builder.speak(text).ask(text)

                return handler_input.response_builder.response

            artist_album_lookup = connection.albums_by_artist(artist_lookup[0].get('id'))

            # Search the list of dictionaries for the requested album
            # Strings are all converted to lower case to minimise matching errors
            result = [album_result for album_result in artist_album_lookup
                      if (album_result.get('name') or '').lower() == album.value.lower()]

            if not result:
                text = sanitise_speech_output(f"I couldn't find an album called {album.value} by {artist.value} in the collection.")
                handler_input.response_builder.speak(text).ask(text)

                return handler_input.response_builder.response

            # At this point we have found an album that matches
            song_id_list = connection.build_song_list_from_albums(result, -1)

            if not song_id_list:
                text = sanitise_speech_output(f"I couldn't find any songs on {album.value} by {artist.value}.")
                handler_input.response_builder.speak(text).ask(text)
                return handler_input.response_builder.response

            enqueue_playlist_with_background(song_id_list)

            speech = sanitise_speech_output(f'Playing {album.value} by: {artist.value}')
            logger.info(speech)
            card = {'title': 'AskNavidrome',
                    'text': speech
                    }
            track_details = play_queue.get_next_track()

            return controller.start_playback('play', speech, card, track_details, handler_input)

        elif artist is None and album:
            # Play album method
            logger.debug(f'Searching for the album {album.value}')

            result = connection.search_album(album.value)

            if result is None:
                text = sanitise_speech_output(f"I couldn't find the album {album.value} in the collection.")
                handler_input.response_builder.speak(text).ask(text)

                return handler_input.response_builder.response

            song_id_list = connection.build_song_list_from_albums(result, -1)

            if not song_id_list:
                text = sanitise_speech_output(f"I couldn't find any songs on the album {album.value}.")
                handler_input.response_builder.speak(text).ask(text)
                return handler_input.response_builder.response

            enqueue_playlist_with_background(song_id_list)

            speech = sanitise_speech_output(f'Playing {album.value}')
            logger.info(speech)
            card = {'title': 'AskNavidrome',
                    'text': speech
                    }
            track_details = play_queue.get_next_track()

            return controller.start_playback('play', speech, card, track_details, handler_input)

        text = sanitise_speech_output("Sorry, I didn't catch the album name. Please try again.")
        handler_input.response_builder.speak(text).ask(text)
        return handler_input.response_builder.response


class NaviSonicPlaySongByArtist(AbstractRequestHandler):
    """Handle the NaviSonicPlaySongByArtist intent

    Play the given song by the given artist if it exists in the
    collection.
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name('NaviSonicPlaySongByArtist')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In NaviSonicPlaySongByArtist')

        # Get variables from intent
        artist = get_slot_value_v2(handler_input, 'artist')
        song = get_slot_value_v2(handler_input, 'song')

        if artist is None or song is None or not artist.value or not song.value:
            text = sanitise_speech_output("Sorry, I didn't catch the song or artist. Please try again.")
            handler_input.response_builder.speak(text).ask(text)
            return handler_input.response_builder.response

        logger.debug(f'Searching for the song {song.value} by {artist.value}')

        # Search for the artist
        artist_lookup = connection.search_artist(artist.value)

        if artist_lookup is None:
            text = sanitise_speech_output(f"I couldn't find the artist {artist.value} in the collection.")
            handler_input.response_builder.speak(text).ask(text)

            return handler_input.response_builder.response

        artist_id = artist_lookup[0].get('id')

        # Search for song; search_song returns None when there are no matches
        song_list = connection.search_song(song.value) or []

        # Search for song by given artist.
        song_dets = [item.get('id') for item in song_list if item.get('artistId') == artist_id]

        if not song_dets:
            text = sanitise_speech_output(f"I couldn't find a song called {song.value} by {artist.value} in the collection.")
            handler_input.response_builder.speak(text).ask(text)

            return handler_input.response_builder.response

        play_queue.clear()
        controller.enqueue_songs(connection, play_queue, song_dets)

        speech = sanitise_speech_output(f'Playing {song.value} by {artist.value}')
        logger.info(speech)
        card = {'title': 'AskNavidrome',
                'text': speech
                }
        track_details = play_queue.get_next_track()

        return controller.start_playback('play', speech, card, track_details, handler_input)


class NaviSonicPlaySong(AbstractRequestHandler):
    """Handle NaviSonicPlaySong

    Play a song by title only, using the first result returned by Navidrome
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name('NaviSonicPlaySong')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In NaviSonicPlaySong')

        song = get_slot_value_v2(handler_input, 'song')

        if song is None or not song.value:
            text = sanitise_speech_output("Sorry, I didn't catch the song name. Please try again.")
            handler_input.response_builder.speak(text).ask(text)
            return handler_input.response_builder.response

        logger.debug(f'Searching for the song {song.value}')

        song_list = connection.search_song(song.value) or []

        if not song_list:
            text = sanitise_speech_output(f"I couldn't find a song called {song.value} in the collection.")
            handler_input.response_builder.speak(text).ask(text)

            return handler_input.response_builder.response

        song_dets = [song_list[0].get('id')]

        play_queue.clear()
        controller.enqueue_songs(connection, play_queue, song_dets)

        first_song = song_list[0]
        speech = sanitise_speech_output(f"Playing {first_song.get('title')} by {first_song.get('artist')}")
        logger.info(speech)
        card = {'title': 'AskNavidrome',
                'text': speech
                }
        track_details = play_queue.get_next_track()

        return controller.start_playback('play', speech, card, track_details, handler_input)


class NaviSonicPlayPlaylist(AbstractRequestHandler):
    """Handle NaviSonicPlayPlaylist

    Play the given playlist
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name('NaviSonicPlayPlaylist')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In NaviSonicPlayPlaylist')

        # Get the requested playlist
        playlist = get_slot_value_v2(handler_input, 'playlist')

        if playlist is None or not playlist.value:
            text = sanitise_speech_output("Sorry, I didn't catch the playlist name. Please try again.")
            handler_input.response_builder.speak(text).ask(text)
            return handler_input.response_builder.response

        # Search for a playlist
        playlist_id = connection.search_playlist(playlist.value)

        if playlist_id is None:
            text = sanitise_speech_output("I couldn't find the playlist " + str(playlist.value) + ' in the collection.')
            handler_input.response_builder.speak(text).ask(text)

            return handler_input.response_builder.response

        song_id_list = connection.build_song_list_from_playlist(playlist_id)

        if not song_id_list:
            text = sanitise_speech_output(f'The playlist {playlist.value} does not contain any songs.')
            handler_input.response_builder.speak(text).ask(text)
            return handler_input.response_builder.response

        enqueue_playlist_with_background(song_id_list)

        speech = sanitise_speech_output('Playing playlist ' + str(playlist.value))
        logger.info(speech)
        card = {'title': 'AskNavidrome',
                'text': speech
                }
        track_details = play_queue.get_next_track()

        return controller.start_playback('play', speech, card, track_details, handler_input)


class NaviSonicShufflePlaylist(AbstractRequestHandler):
    """Handle NaviSonicShufflePlaylist

    Play the given playlist in shuffle mode.
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name('NaviSonicShufflePlaylist')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In NaviSonicShufflePlaylist')

        # Get the requested playlist
        playlist = get_slot_value_v2(handler_input, 'playlist')

        if playlist is None or not playlist.value:
            text = sanitise_speech_output("Sorry, I didn't catch the playlist name. Please try again.")
            handler_input.response_builder.speak(text).ask(text)
            return handler_input.response_builder.response

        # Search for a playlist
        playlist_id = connection.search_playlist(playlist.value)

        if playlist_id is None:
            text = sanitise_speech_output("I couldn't find the playlist " + str(playlist.value) + ' in the collection.')
            handler_input.response_builder.speak(text).ask(text)

            return handler_input.response_builder.response

        song_id_list = connection.build_song_list_from_playlist(playlist_id)

        if not song_id_list:
            text = sanitise_speech_output(f'The playlist {playlist.value} does not contain any songs.')
            handler_input.response_builder.speak(text).ask(text)
            return handler_input.response_builder.response

        random.shuffle(song_id_list)
        enqueue_playlist_with_background(song_id_list)

        speech = sanitise_speech_output('Shuffling playlist ' + str(playlist.value))
        logger.info(speech)
        card = {'title': 'AskNavidrome',
                'text': speech
                }
        track_details = play_queue.get_next_track()

        return controller.start_playback('play', speech, card, track_details, handler_input)


class NaviSonicPlayMusicByGenre(AbstractRequestHandler):
    """ Play songs from the given genre

    50 tracks from the given genre are shuffled and played
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name('NaviSonicPlayMusicByGenre')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In NaviSonicPlayMusicByGenre')

        # Get the requested genre
        genre = get_slot_value_v2(handler_input, 'genre')

        if genre is None or not genre.value:
            text = sanitise_speech_output("Sorry, I didn't catch the genre. Please try again.")
            handler_input.response_builder.speak(text).ask(text)
            return handler_input.response_builder.response

        song_id_list = connection.build_song_list_from_genre(genre.value, min_song_count)

        if not song_id_list:
            text = sanitise_speech_output(f"I couldn't find any {genre.value} songs in the collection.")
            handler_input.response_builder.speak(text).ask(text)

            return handler_input.response_builder.response

        random.shuffle(song_id_list)
        enqueue_playlist_with_background(song_id_list)

        speech = sanitise_speech_output(f'Playing {genre.value} music')
        logger.info(speech)
        card = {'title': 'AskNavidrome',
                'text': speech
                }
        track_details = play_queue.get_next_track()

        return controller.start_playback('play', speech, card, track_details, handler_input)


class NaviSonicPlayMusicRandom(AbstractRequestHandler):
    """Handle the NaviSonicPlayMusicRandom intent

    Play a random selection of music.
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name('NaviSonicPlayMusicRandom')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In NaviSonicPlayMusicRandom')

        song_id_list = connection.build_random_song_list(min_song_count)

        if not song_id_list:
            text = sanitise_speech_output("I couldn't find any songs in the collection.")
            handler_input.response_builder.speak(text).ask(text)

            return handler_input.response_builder.response

        random.shuffle(song_id_list)
        enqueue_playlist_with_background(song_id_list)

        speech = sanitise_speech_output('Playing random music')
        logger.info(speech)
        card = {'title': 'AskNavidrome',
                'text': speech
                }
        track_details = play_queue.get_next_track()

        return controller.start_playback('play', speech, card, track_details, handler_input)


class NaviSonicPlayFavouriteSongs(AbstractRequestHandler):
    """Handle the NaviSonicPlayFavouriteSongs intent

    Play all starred / liked songs, songs are automatically shuffled.
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name('NaviSonicPlayFavouriteSongs')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In NaviSonicPlayFavouriteSongs')

        song_id_list = connection.build_song_list_from_favourites()

        if not song_id_list:
            text = sanitise_speech_output("You don't have any favourite songs in the collection.")
            handler_input.response_builder.speak(text).ask(text)

            return handler_input.response_builder.response

        random.shuffle(song_id_list)
        enqueue_playlist_with_background(song_id_list)

        speech = sanitise_speech_output('Playing your favourite tracks.')
        logger.info(speech)
        card = {'title': 'AskNavidrome',
                'text': speech
                }
        track_details = play_queue.get_next_track()

        return controller.start_playback('play', speech, card, track_details, handler_input)


class NaviSonicRandomiseQueue(AbstractRequestHandler):
    """Handle NaviSonicRandomiseQueue Intent

    Shuffle the current play queue
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name('NaviSonicRandomiseQueue')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In NaviSonicRandomiseQueue Handler')

        play_queue.shuffle()
        play_queue.sync()

        return handler_input.response_builder.response


class NaviSonicSongDetails(AbstractRequestHandler):
    """Handle NaviSonicSongDetails Intent

    Returns information on the track that is currently playing
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name('NaviSonicSongDetails')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In NaviSonicSongDetails Handler')

        current_track = play_queue.get_current_track()

        if current_track is None or not current_track.id:
            text = sanitise_speech_output('Nothing is currently playing.')
            handler_input.response_builder.speak(text)
            return handler_input.response_builder.response

        title = sanitise_speech_output(current_track.title)
        artist = sanitise_speech_output(current_track.artist)
        album = sanitise_speech_output(current_track.album)

        text = f'This is {title} by {artist}, from the album {album}'
        handler_input.response_builder.speak(text)

        return handler_input.response_builder.response


class NaviSonicStarSong(AbstractRequestHandler):
    """Handle NaviSonicStarSong Intent

    Star / favourite the current song
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name('NaviSonicStarSong')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In NaviSonicStarSong Handler')

        current_track = play_queue.get_current_track()

        if current_track is None or not current_track.id:
            return handler_input.response_builder.response

        connection.star_entry(current_track.id, 'song')

        return handler_input.response_builder.response


class NaviSonicUnstarSong(AbstractRequestHandler):
    """Handle NaviSonicUnstarSong Intent

    Star / favourite the current song
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name('NaviSonicUnstarSong')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In NaviSonicUnstarSong Handler')

        current_track = play_queue.get_current_track()

        if current_track is None or not current_track.id:
            return handler_input.response_builder.response

        connection.unstar_entry(current_track.id, 'song')

        return handler_input.response_builder.response

#
# AudioPlayer Handlers
#


class PlaybackStartedHandler(AbstractRequestHandler):
    """AudioPlayer.PlaybackStarted Directive received.

    Confirming that the requested audio file began playing.
    Do not send any specific response.
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_request_type('AudioPlayer.PlaybackStarted')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In PlaybackStartedHandler')
        logger.info('Playback started')

        return handler_input.response_builder.response


class PlaybackStoppedHandler(AbstractRequestHandler):
    """AudioPlayer.PlaybackStopped Directive received.

    Confirming that the requested audio file stopped playing.
    Do not send any specific response.
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_request_type('AudioPlayer.PlaybackStopped')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In PlaybackStoppedHandler')

        # store the current offset for later resumption
        play_queue.set_current_track_offset(handler_input.request_envelope.request.offset_in_milliseconds)

        current_track = play_queue.get_current_track()
        logger.debug(f'Stored track offset of: {current_track.offset} ms for {current_track.title}')
        logger.info('Playback stopped')

        return handler_input.response_builder.response


class PlaybackNearlyFinishedHandler(AbstractRequestHandler):
    """AudioPlayer.PlaybackNearlyFinished Directive received.

    Replacing queue with the URL again. This should not happen on live streams.
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_request_type('AudioPlayer.PlaybackNearlyFinished')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In PlaybackNearlyFinishedHandler')
        logger.info('Queuing next track...')
        track_details = play_queue.enqueue_next_track()

        if track_details is None:
            logger.debug('No next track to enqueue, end of queue reached')
            return handler_input.response_builder.response

        return controller.start_playback('continue', None, None, track_details, handler_input)


class PlaybackFinishedHandler(AbstractRequestHandler):
    """AudioPlayer.PlaybackFinished Directive received.

    Confirming that the requested audio file completed playing.
    Do not send any specific response.
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_request_type('AudioPlayer.PlaybackFinished')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In PlaybackFinishedHandler')

        # Generate a timestamp in milliseconds for scrobbling
        timestamp_ms = datetime.now().timestamp()
        current_track = play_queue.get_current_track()

        if current_track is not None and current_track.id:
            try:
                connection.scrobble(current_track.id, timestamp_ms)
            except Exception as err:
                logger.error('Failed to scrobble track %s: %s', current_track.id, err)

        # Advance the queue if more tracks remain. An empty queue is expected
        # when the final track finishes, so do not raise.
        if play_queue.get_queue_count() > 0:
            play_queue.get_next_track()
        else:
            logger.debug('Playback finished with an empty queue')

        return handler_input.response_builder.response


class PausePlaybackHandler(AbstractRequestHandler):
    """Handler for stopping audio.

    Handles Stop, Cancel and Pause Intents and PauseCommandIssued event.
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return (is_intent_name('AMAZON.StopIntent')(handler_input) or
                is_intent_name('AMAZON.CancelIntent')(handler_input) or
                is_intent_name('AMAZON.PauseIntent')(handler_input))

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In PausePlaybackHandler')
        play_queue.sync()

        return controller.stop(handler_input)


class ResumePlaybackHandler(AbstractRequestHandler):
    """Handler for resuming audio on different events.

    Handles PlayAudio Intent, Resume Intent.
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return (is_intent_name('AMAZON.ResumeIntent')(handler_input) or
                is_intent_name('PlayAudio')(handler_input))

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In ResumePlaybackHandler')

        current_track = play_queue.get_current_track()

        if current_track is not None and current_track.id and current_track.offset > 0:
            # There is a paused track, continue
            logger.info('Resuming ' + str(current_track.title))
            logger.info('Offset ' + str(current_track.offset))

            return controller.start_playback('play', None, None, current_track, handler_input)

        if play_queue.get_queue_count() > 0:
            # No paused tracks but tracks in queue
            logger.info('Resuming - There was no paused track, getting next track from queue')
            track_details = play_queue.get_next_track()

            if track_details is None:
                return handler_input.response_builder.response

            return controller.start_playback('play', None, None, track_details, handler_input)

        logger.info('Resume requested but nothing is available to play')
        return handler_input.response_builder.response


class NextPlaybackHandler(AbstractRequestHandler):
    """Handle NextIntent"""

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return (is_intent_name('AMAZON.NextIntent')(handler_input) or
                is_request_type('PlaybackController.NextCommandIssued')(handler_input))

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In NextPlaybackHandler')

        track_details = play_queue.get_next_track()

        if track_details is None:
            logger.info('Next requested but the queue is empty')
            return controller.stop(handler_input)

        # Set the offset to 0 as we are skipping we want to start at the beginning
        track_details.offset = 0

        return controller.start_playback('play', None, None, track_details, handler_input)


class PreviousPlaybackHandler(AbstractRequestHandler):
    """Handle PreviousIntent"""

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return (is_intent_name('AMAZON.PreviousIntent')(handler_input) or
                is_request_type('PlaybackController.PreviousCommandIssued')(handler_input))

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In PreviousPlaybackHandler')
        track_details = play_queue.get_previous_track()

        if track_details is None:
            logger.info('Previous requested but there is no history')
            current_track = play_queue.get_current_track()
            if current_track is not None and current_track.id:
                current_track.offset = 0
                return controller.start_playback('play', None, None, current_track, handler_input)
            return handler_input.response_builder.response

        # Set the offset to 0 as we are skipping we want to start at the beginning
        track_details.offset = 0

        return controller.start_playback('play', None, None, track_details, handler_input)


class PlaybackFailedEventHandler(AbstractRequestHandler):
    """AudioPlayer.PlaybackFailed Directive received.

    Logging the error and restarting playing with no output speech.
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_request_type('AudioPlayer.PlaybackFailed')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In PlaybackFailedHandler')

        current_track = play_queue.get_current_track()
        song_id = current_track.id if current_track is not None else None

        # Log failure and track ID
        logger.error(f'Playback Failed: {handler_input.request_envelope.request.error}')
        logger.error(f'Failed playing track with ID: {song_id}')

        # Skip to the next track instead of stopping
        track_details = play_queue.get_next_track()

        if track_details is None:
            logger.info('Playback failed and no further tracks are available')
            return controller.stop(handler_input)

        # Set the offset to 0 as we are skipping we want to start at the beginning
        track_details.offset = 0

        return controller.start_playback('play', None, None, track_details, handler_input)


#
# Exception Handers
#


class SystemExceptionEncounteredHandler(AbstractRequestHandler):
    """Handle System.ExceptionEncountered requests from Alexa.

    Alexa sends this when a previous skill response was invalid. The reply must
    be empty: no outputSpeech, reprompt, or shouldEndSession.
    """

    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_request_type('System.ExceptionEncountered')(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        logger.debug('In SystemExceptionEncounteredHandler')

        error = handler_input.request_envelope.request.to_dict()
        error_details = error.get('error') or {}
        logger.error('System.ExceptionEncountered: %s', error_details.get('message'))
        cause = error.get('cause') or {}
        if cause:
            logger.error('Caused by request type: %s', cause.get('request_type') or cause.get('type'))

        return handler_input.response_builder.response


class GeneralExceptionHandler(AbstractExceptionHandler):
    """Handle general exceptions

    Handles exceptions and prints error information
    in the log
    """

    def can_handle(self, handler_input: HandlerInput, exception: Exception) -> bool:
        return True

    def handle(self, handler_input: HandlerInput, exception: Exception) -> Response:
        logger.debug('In GeneralExceptionHandler')

        request_type = get_request_type(handler_input)

        # Log the exception
        logger.error(f'General Exception: {exception}')
        logger.error(f'Request Type Was: {request_type}')

        if request_type == 'IntentRequest':
            logger.error(f'Intent Name Was: {get_intent_name(handler_input)}')

        # AudioPlayer, PlaybackController and System events must not include speech
        if request_type.startswith(('AudioPlayer.', 'PlaybackController.', 'System.')):
            return handler_input.response_builder.response

        speech = sanitise_speech_output("Sorry, I didn't get that. Can you please say it again!!")
        handler_input.response_builder.speak(speech).ask(speech)

        return handler_input.response_builder.response


#
# Request Interceptors
#


class LoggingRequestInterceptor(AbstractRequestInterceptor):
    """Intercept all requests

    Intercepts all requests sent to the skill and prints them in the log
    """

    def process(self, handler_input: HandlerInput):
        request_type = get_request_type(handler_input)
        intent_name = get_intent_name(handler_input) if request_type == 'IntentRequest' else None
        logger.debug('Request metadata: type=%s intent=%s', request_type, intent_name)


class LoggingResponseInterceptor(AbstractResponseInterceptor):
    """Intercept all responses

    Intercepts all responses sent from the skill and prints them in the log
    """

    def process(self, handler_input: HandlerInput, response: Response):
        directives = len(response.directives) if response and response.directives else 0
        has_output_speech = bool(response and response.output_speech)
        should_end_session = response.should_end_session if response else None
        logger.debug('Response metadata: directives=%d has_output_speech=%s should_end_session=%s',
                     directives, has_output_speech, should_end_session)

#
# Functions
#


def sanitise_speech_output(speech_string: str) -> str:
    """Sanitise speech output inline with the SSML standard

    Speech Synthesis Markup Language (SSML) has certain ASCII characters that are
    reserved.  This function replaces them with alternatives.

    :param speech_string: The string to process
    :type speech_string: str
    :return: The processed SSML compliant string
    :rtype: str
    """

    logger.debug('In sanitise_speech_output()')

    if '&' in speech_string:
        speech_string = speech_string.replace('&', 'and')
    if '/' in speech_string:
        speech_string = speech_string.replace('/', 'and')
    if '\\' in speech_string:
        speech_string = speech_string.replace('\\', 'and')
    if '"' in speech_string:
        speech_string = speech_string.replace('"', '')
    if "'" in speech_string:
        speech_string = speech_string.replace("'", "")
    if "<" in speech_string:
        speech_string = speech_string.replace('<', '')
    if ">" in speech_string:
        speech_string = speech_string.replace('>', '')

    return speech_string


def queue_worker_thread(connection: object, play_queue: object, song_id_list: list) -> None:
    """Media queue worker

    This function allows media queues to be populated in the background enabling multithreading
    and increasing skill response times.

    :param connection: A SubSonic API connection object
    :type connection: object
    :param play_queue: A MediaQueue object
    :type play_queue: object
    :param song_id_list: A list containing Navidrome song IDs
    :type song_id_list: list
    """

    logger.debug('In playlist processing thread!')
    controller.enqueue_songs(connection, play_queue, song_id_list)
    play_queue.sync()
    logger.debug('Finished playlist processing!')


def enqueue_playlist_with_background(song_id_list: list) -> None:
    """Enqueue the first tracks immediately and load the rest in the background.

    Avoids IndexError when a playlist contains fewer than two songs, and only
    starts a background process when there are remaining tracks to load.

    :param song_id_list: Song IDs to enqueue
    :type song_id_list: list
    :return: None
    """

    global backgroundProcess

    # Check if a background process is already running, if it is then terminate
    # the process in favour of the new process.
    if backgroundProcess is not None:
        backgroundProcess.terminate()
        backgroundProcess.join()
        backgroundProcess = None

    play_queue.clear()
    immediate = song_id_list[:2]
    remaining = song_id_list[2:]
    controller.enqueue_songs(connection, play_queue, immediate)

    if remaining:
        # Work around the Amazon / Alexa 8 second timeout.
        backgroundProcess = Process(target=queue_worker_thread, args=(connection, play_queue, remaining))
        backgroundProcess.start()


# Register Intent Handlers
sb.add_request_handler(LaunchRequestHandler())
sb.add_request_handler(CheckAudioInterfaceHandler())
sb.add_request_handler(SkillEventHandler())
sb.add_request_handler(HelpHandler())
sb.add_request_handler(NaviSonicPlayMusicByArtist())
sb.add_request_handler(NaviSonicPlayAlbumByArtist())
sb.add_request_handler(NaviSonicPlaySongByArtist())
sb.add_request_handler(NaviSonicPlaySong())
sb.add_request_handler(NaviSonicPlayPlaylist())
sb.add_request_handler(NaviSonicShufflePlaylist())
sb.add_request_handler(NaviSonicPlayFavouriteSongs())
sb.add_request_handler(NaviSonicPlayMusicByGenre())
sb.add_request_handler(NaviSonicPlayMusicRandom())
sb.add_request_handler(NaviSonicRandomiseQueue())
sb.add_request_handler(NaviSonicSongDetails())
sb.add_request_handler(NaviSonicStarSong())
sb.add_request_handler(NaviSonicUnstarSong())

# Register AutoPlayer Handlers
sb.add_request_handler(PlaybackStartedHandler())
sb.add_request_handler(PlaybackStoppedHandler())
sb.add_request_handler(PlaybackNearlyFinishedHandler())
sb.add_request_handler(PlaybackFinishedHandler())
sb.add_request_handler(PausePlaybackHandler())
sb.add_request_handler(NextPlaybackHandler())
sb.add_request_handler(PreviousPlaybackHandler())
sb.add_request_handler(ResumePlaybackHandler())
sb.add_request_handler(PlaybackFailedEventHandler())
sb.add_request_handler(SystemExceptionEncounteredHandler())


# Register Exception Handlers
sb.add_exception_handler(GeneralExceptionHandler())

if navidrome_log_level >= 2:
    # Register Interceptors (log all requests)
    sb.add_global_request_interceptor(LoggingRequestInterceptor())
    sb.add_global_response_interceptor(LoggingResponseInterceptor())

sa = SkillAdapter(skill=sb.create(), skill_id='test', app=app)
sa.register(app=app, route='/')


@app.before_request
def reject_empty_skill_posts():
    """Reject empty POSTs to the skill endpoint.

    Health checks and probes that POST an empty body otherwise trigger
    ask_sdk SerializationException / JSONDecodeError noise in the logs.
    """

    if request.method == 'POST' and request.path == '/' and not request.data:
        logger.warning('Rejected empty POST to skill endpoint')
        return FlaskResponse('', status=400)


@app.route('/health', methods=['GET'])
def health_check():
    """Lightweight health endpoint for container probes."""

    return FlaskResponse('ok', status=200, mimetype='text/plain')


# Enable queue and history diagnostics
if navidrome_log_level == 3:
    logger.warning('AskNavidrome debugging has been enabled, this should only be used when testing!')
    if not navidrome_debug_token:
        logger.warning('NAVI_DEBUG_TOKEN is not set. Debug endpoints are disabled.')
    else:
        logger.warning('The /buffer, /queue and /history http endpoints are enabled and require token auth.')

    def validate_debug_token() -> None:
        if not navidrome_debug_token:
            abort(404)
        supplied_token = request.args.get('token')
        if not supplied_token or not hmac.compare_digest(supplied_token, navidrome_debug_token):
            abort(403)

    @app.route('/queue')
    def view_queue():
        """View the contents of play_queue.queue

        Creates a tabulated page containing the contents of the play_queue.queue deque.
        """

        validate_debug_token()
        current_track = play_queue.get_current_track()

        return render_template('table.html', title='AskNavidrome - Queued Tracks',
                               tracks=play_queue.get_current_queue(), current=current_track)

    @app.route('/history')
    def view_history():
        """View the contents of play_queue.history

        Creates a tabulated page containing the contents of the play_queue.history deque.
        """

        validate_debug_token()
        current_track = play_queue.get_current_track()

        return render_template('table.html', title='AskNavidrome - Track History',
                               tracks=play_queue.get_history(), current=current_track)

    @app.route('/buffer')
    def view_buffer():
        """View the contents of play_queue.buffer

        Creates a tabulated page containing the contents of the play_queue.buffer deque.
        """

        validate_debug_token()
        current_track = play_queue.get_current_track()

        return render_template('table.html', title='AskNavidrome - Buffered Tracks',
                               tracks=play_queue.get_buffer(), current=current_track)


# Run web app by default when file is executed.
if __name__ == '__main__':
    # Start the web service
    app.run(host='0.0.0.0')
