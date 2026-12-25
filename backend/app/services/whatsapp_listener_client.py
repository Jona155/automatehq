"""
HTTP client for the WhatsApp Listener (Node service).

The listener holds the only WhatsApp session; this client is how the Python
backend talks to it over HTTP. Contract lives in the listener repo at
WhatsApp Listener/API_SPEC.yaml.

Pure requests + stdlib. No Flask dependency so the worker process can import
this too.
"""
from __future__ import annotations

import base64
import os
from typing import Any, Optional

import requests
from urllib3.exceptions import NewConnectionError


class WhatsAppListenerError(Exception):
    """Base class for all listener client errors."""

    def __init__(self, message: str, status_code: Optional[int] = None, body: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class WhatsAppAuthError(WhatsAppListenerError):
    """401 — API key missing or wrong."""


class WhatsAppBadRequestError(WhatsAppListenerError):
    """400 — malformed request (missing chatId, empty text, etc)."""


class WhatsAppNumberNotRegisteredError(WhatsAppListenerError):
    """404 from /api/send — recipient phone number is not on WhatsApp."""


class WhatsAppNotConnectedError(WhatsAppListenerError):
    """503 from /api/send — listener has no live WhatsApp socket."""


class WhatsAppUnreachableError(WhatsAppNotConnectedError):
    """The listener could not be reached at all (connection refused, no route,
    connect timeout). The request never arrived, so nothing was sent."""


class WhatsAppPayloadTooLargeError(WhatsAppListenerError):
    """413 from /api/send-document — file exceeds the listener's 25 MB JSON body cap."""


class WhatsAppServerError(WhatsAppListenerError):
    """Any other 5xx or unexpected response."""


class WhatsAppRateLimitedError(WhatsAppListenerError):
    """429 from /api/send — too many sends are waiting. Nothing was sent."""

    def __init__(self, message: str, status_code: Optional[int] = None, body: Any = None, retry_after: int = 30):
        super().__init__(message, status_code, body)
        self.retry_after = retry_after


class WhatsAppSendUncertainError(WhatsAppListenerError):
    """The send timed out: the message may or may not have gone out. Retrying
    can deliver it twice."""


# A send waits for its turn in the listener's pacing queue (spec: at least 70s).
SEND_TIMEOUT_SECONDS = 75


def _never_connected(exc: Exception) -> bool:
    """True when no connection was made, so the request cannot have been acted
    on. A connection that dropped midway is not this: the send may have happened."""
    if isinstance(exc, requests.ConnectTimeout):
        return True
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, (NewConnectionError, ConnectionRefusedError)):
            return True
        for arg in getattr(exc, 'args', ()):
            reason = getattr(arg, 'reason', None)
            if isinstance(reason, (NewConnectionError, ConnectionRefusedError)):
                return True
        exc = exc.__cause__ or exc.__context__
    return False


class WhatsAppListenerClient:
    def __init__(self, base_url: str, api_key: str, timeout: int = 30):
        self.base_url = base_url.rstrip('/')
        self.api_key = api_key
        self.timeout = timeout
        self._session = requests.Session()
        self._session.headers.update({'Authorization': f'Bearer {api_key}'})

    @classmethod
    def from_env(cls) -> Optional['WhatsAppListenerClient']:
        """Build a client from WA_LISTENER_URL / WA_LISTENER_API_KEY. Returns None if URL is unset."""
        base_url = os.environ.get('WA_LISTENER_URL')
        if not base_url:
            return None
        api_key = os.environ.get('WA_LISTENER_API_KEY', 'local-test-key-change-me')
        return cls(base_url=base_url, api_key=api_key)

    # ----- discovery -----

    def status(self) -> dict:
        return self._get('/api/status')

    def qr(self) -> dict:
        return self._get('/api/qr')

    def list_chats(self) -> dict[str, str]:
        return self._get('/api/chats')

    def list_groups(self) -> dict[str, str]:
        return {cid: name for cid, name in self.list_chats().items() if cid.endswith('@g.us')}

    # ----- listen -----

    def get_listen_list(self) -> list[str]:
        return self._get('/api/listen').get('chatIds', [])

    def register(self, chat_id: str) -> list[str]:
        return self._post('/api/listen', {'chatId': chat_id}).get('chatIds', [])

    def unregister(self, chat_id: str) -> list[str]:
        return self._delete(f'/api/listen/{chat_id}').get('chatIds', [])

    # ----- messages -----

    def fetch_messages(
        self,
        chat_id: Optional[str] = None,
        since: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> list[dict]:
        params: dict[str, Any] = {}
        if chat_id is not None:
            params['chatId'] = chat_id
        if since is not None:
            params['since'] = since
        if limit is not None:
            params['limit'] = limit
        return self._get('/api/messages', params=params)

    def fetch_direct(self, after: Optional[int] = None, limit: int = 100) -> list[dict]:
        """One-to-one replies from everyone we messaged, oldest first, in
        arrival order. Page with the ``cursor`` of the last entry as ``after``."""
        params: dict[str, Any] = {'scope': 'direct', 'limit': limit}
        if after is not None:
            params['after'] = after
        return self._get('/api/messages', params=params) or []

    # ----- group feed (listener spec 0.3.0) -----

    def register_group_feed(self, chat_id: str) -> int:
        """Start capturing a group; returns the cursor to read it from."""
        return self._post('/api/group-feed', {'chatId': chat_id})['cursor']

    def unregister_group_feed(self, chat_id: str) -> None:
        self._delete(f'/api/group-feed/{chat_id}')

    def fetch_group_feed(self, chat_id: str, after: int, limit: int = 50) -> list[dict]:
        """A registered group's messages, oldest first, after ``after``."""
        params = {'scope': 'group', 'chatId': chat_id, 'after': after, 'limit': limit}
        return self._get('/api/messages', params=params) or []

    def fetch_media(self, media_id: str) -> bytes:
        return self._request('GET', f'/api/media/{media_id}', raw=True)

    # ----- send -----

    def send(self, chat_id: str, text: str) -> Optional[str]:
        """Send a text; returns the WhatsApp id of the sent message when the
        listener reports one. The listener paces sends to phone numbers, so
        call this one at a time."""
        try:
            result = self._request('POST', '/api/send', json={'chatId': chat_id, 'text': text},
                                   timeout=max(self.timeout, SEND_TIMEOUT_SECONDS))
        except WhatsAppServerError as exc:
            if 'timed out' in str(exc.body).lower():
                raise WhatsAppSendUncertainError(str(exc), exc.status_code, exc.body) from exc
            raise
        return (result or {}).get('messageId') if isinstance(result, dict) else None

    # ----- session -----

    def disconnect(self) -> None:
        """
        Logs out the active WhatsApp socket and wipes stored credentials.
        Listener restarts into QR-wait state. Raises WhatsAppBadRequestError
        (400) if there's no active connection to disconnect.
        """
        self._post('/api/disconnect', {})

    def send_document(
        self,
        chat_id: str,
        file_bytes: bytes,
        filename: str,
        caption: Optional[str] = None,
        mimetype: Optional[str] = None,
    ) -> None:
        payload: dict[str, Any] = {
            'chatId': chat_id,
            'fileBase64': base64.b64encode(file_bytes).decode('ascii'),
            'filename': filename,
        }
        if caption is not None:
            payload['caption'] = caption
        if mimetype is not None:
            payload['mimetype'] = mimetype
        self._post('/api/send-document', payload)

    def send_image(
        self,
        chat_id: str,
        file_bytes: bytes,
        caption: Optional[str] = None,
        mimetype: Optional[str] = None,
    ) -> None:
        """Send an image that renders inline as a photo (not a file attachment)."""
        payload: dict[str, Any] = {
            'chatId': chat_id,
            'fileBase64': base64.b64encode(file_bytes).decode('ascii'),
        }
        if caption is not None:
            payload['caption'] = caption
        if mimetype is not None:
            payload['mimetype'] = mimetype
        self._post('/api/send-image', payload)

    # ----- internals -----

    def _get(self, path: str, params: Optional[dict] = None) -> Any:
        return self._request('GET', path, params=params)

    def _post(self, path: str, body: dict) -> Any:
        return self._request('POST', path, json=body)

    def _delete(self, path: str) -> Any:
        return self._request('DELETE', path)

    def _request(self, method: str, path: str, raw: bool = False, **kwargs) -> Any:
        url = f'{self.base_url}{path}'
        kwargs.setdefault('timeout', self.timeout)
        try:
            resp = self._session.request(method, url, **kwargs)
        except requests.RequestException as e:
            if _never_connected(e):
                raise WhatsAppUnreachableError(f'Listener unreachable calling {method} {path}: {e}') from e
            if isinstance(e, requests.Timeout) and path == '/api/send':
                raise WhatsAppSendUncertainError(f'{method} {path} timed out: {e}') from e
            raise WhatsAppListenerError(f'Network error calling {method} {path}: {e}') from e

        if resp.ok:
            if raw:
                return resp.content
            if resp.status_code == 204 or not resp.content:
                return None
            return resp.json()

        body: Any = None
        try:
            body = resp.json()
        except ValueError:
            body = resp.text

        message = f'{method} {path} failed with {resp.status_code}: {body}'
        if resp.status_code == 401:
            raise WhatsAppAuthError(message, resp.status_code, body)
        if resp.status_code == 400:
            raise WhatsAppBadRequestError(message, resp.status_code, body)
        if resp.status_code == 404:
            raise WhatsAppNumberNotRegisteredError(message, resp.status_code, body)
        if resp.status_code == 413:
            raise WhatsAppPayloadTooLargeError(message, resp.status_code, body)
        if resp.status_code == 503:
            raise WhatsAppNotConnectedError(message, resp.status_code, body)
        if resp.status_code == 429:
            try:
                retry_after = int(resp.headers.get('Retry-After', 30))
            except ValueError:
                retry_after = 30
            raise WhatsAppRateLimitedError(message, resp.status_code, body, retry_after)
        raise WhatsAppServerError(message, resp.status_code, body)
