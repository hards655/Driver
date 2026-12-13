"""Retry interrupted package transfers, with a fresh staging file each time."""
from http.client import IncompleteRead, RemoteDisconnected
from urllib.error import HTTPError, URLError
import time


class ShortDownload(IOError):
    pass


def retry_download(attempt):
    transient = (TimeoutError, ConnectionError, IncompleteRead, RemoteDisconnected)
    for number in range(3):
        try:
            return attempt()
        except HTTPError as error:
            error.close()
            if error.code not in (408, 502, 503, 504) or error.headers.get('Retry-After'):
                raise
            if number == 2:
                raise
        except URLError as error:
            if number == 2 or not isinstance(error.reason, transient):
                raise
        except (*transient, ShortDownload):
            if number == 2:
                raise
        time.sleep(2 ** number)
