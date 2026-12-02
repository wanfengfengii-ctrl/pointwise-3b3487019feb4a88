import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener


class Problem(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


class Unavailable(Problem):
    def __init__(self):
        super().__init__(503, 'service_unavailable')


@dataclass(frozen=True)
class Reply:
    """A successful route result carrying an explicit HTTP status (e.g. 202)."""
    status: int
    body: dict


def object_value(value):
    if not isinstance(value, dict):
        raise Problem(400, 'expected_object')
    return value


def text(data, key):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip() or '\x00' in value:
        raise Problem(400, f'invalid_{key}')
    try:
        value.encode('utf-8')
    except UnicodeError as error:
        raise Problem(400, f'invalid_{key}') from error
    return value


def array(data, key):
    value = data.get(key)
    if not isinstance(value, list):
        raise Problem(400, f'invalid_{key}')
    return value


def integer(data, key, minimum=1):
    value = data.get(key)
    if type(value) is not int or value < minimum:
        raise Problem(400, f'invalid_{key}')
    return value


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


@contextmanager
def connect(path):
    db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA foreign_keys = ON')
        yield db
    finally:
        db.close()


@contextmanager
def transaction(db):
    db.execute('BEGIN IMMEDIATE')
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def request_json(base, path, *, body=None, query=None):
    if query is not None:
        path = f'{path}?{urlencode(query)}'
    payload = None if body is None else encode(body).encode('utf-8')
    request = Request(base + path, data=payload, headers={'Content-Type': 'application/json'})
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(request, timeout=5) as response:
            return json.load(response)
    except HTTPError as error:
        with error:
            if error.code == 503:
                raise Unavailable() from error
            try:
                detail = json.load(error)['error']
            except (OSError, ValueError, HTTPException, KeyError, TypeError) as decode_error:
                raise Unavailable() from decode_error
            raise Problem(error.code, detail) from error
    except (OSError, ValueError, HTTPException) as error:
        raise Unavailable() from error


def request_json_status(base, path, *, body=None):
    """Like request_json but returns ``(status, payload)`` for every HTTP reply."""
    if body is None:
        payload = None
    else:
        payload = encode(body).encode('utf-8')
    request = Request(base + path, data=payload, headers={'Content-Type': 'application/json'})
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(request, timeout=5) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        try:
            detail = json.load(error)
        except (OSError, ValueError, HTTPException, KeyError, TypeError):
            detail = {'error': 'invalid_error_body'}
        return error.code, detail
    except (OSError, ValueError, HTTPException) as error:
        raise Unavailable() from error


class JsonHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.handle_json('GET')

    def do_POST(self):
        self.handle_json('POST')

    def log_message(self, format, *args):
        return

    def input_data(self, method, query):
        if method == 'GET':
            fields = parse_qs(query, keep_blank_values=True)
            if any(len(values) != 1 for values in fields.values()):
                raise Problem(400, 'repeated_query_parameter')
            return {key: values[0] for key, values in fields.items()}
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 1_048_576:
                raise ValueError('invalid body length')
            body = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeError) as error:
            raise Problem(400, 'invalid_json') from error
        return object_value(body)

    def handle_json(self, method):
        path = urlsplit(self.path)
        boundary = self.server.boundary
        try:
            body = self.input_data(method, path.query)
            if boundary is not None and boundary('before', path.path, body):
                self.close_connection = True
                return
            result = self.route(method, path.path, body)
            if boundary is not None and boundary('after', path.path, body):
                self.close_connection = True
                return
            if isinstance(result, Reply):
                status, result = result.status, result.body
            else:
                status = 200
        except Problem as error:
            status, result = error.status, {'error': error.code}
        payload = encode(result).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
