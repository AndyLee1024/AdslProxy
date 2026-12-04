import hashlib
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application

import adslproxy.server.server as server_module
from adslproxy.api_auth import generate_url_signature, signature_payload
from adslproxy.server.server import Server


class FakeRedis(object):
    def __init__(self):
        self.store = {}
        self.states = {}

    def write_if_fresh(self, name, proxy, timestamp, signature):
        current = self.states.get(name)
        if current:
            current_timestamp, current_signature = current.split(':', 1)
            current_timestamp = int(current_timestamp)
            if timestamp < current_timestamp or (
                    timestamp == current_timestamp and signature != current_signature):
                return False
        if proxy:
            self.store[name] = proxy
        else:
            self.store.pop(name, None)
        self.states[name] = '%s:%s' % (timestamp, signature)
        return True

    def random(self):
        return next(iter(self.store.values()), None)

    def proxies(self):
        return list(self.store.values())

    def all(self):
        return dict(self.store)


class ServerWriteTest(AsyncHTTPTestCase):
    def get_app(self):
        self.redis = FakeRedis()
        return Application([
            (r'/', Server, dict(redis=self.redis)),
            (r'/(.*)', Server, dict(redis=self.redis)),
        ])

    def signed_query(self, payload, secret='secret'):
        return generate_url_signature(payload, secret)

    def signed_query_at(self, payload, timestamp, secret='secret'):
        payload = dict(payload)
        payload['timestamp'] = timestamp
        payload['signature'] = hashlib.md5(
            signature_payload(payload, secret).encode('utf-8')
        ).hexdigest()
        return urlencode(payload)

    def test_update_writes_signed_proxy_to_redis(self):
        query = self.signed_query({
            'server': 'adsl1',
            'ip': '1.2.3.4',
            'port': '3128'
        })
        with patch_server_config():
            response = self.fetch('/api/update?' + query)

        self.assertEqual(response.code, 200)
        self.assertEqual(response.body, b'ok')
        self.assertEqual(self.redis.store, {'adsl1': 'user:password@1.2.3.4:3128'})

    def test_remove_deletes_signed_proxy(self):
        self.redis.store['adsl1'] = 'user:password@1.2.3.4:3128'
        query = self.signed_query({'server': 'adsl1'})
        with patch_server_config():
            response = self.fetch('/api/remove?' + query)

        self.assertEqual(response.code, 200)
        self.assertEqual(response.body, b'ok')
        self.assertEqual(self.redis.store, {})

    def test_update_rejects_bad_signature(self):
        query = self.signed_query({
            'server': 'adsl1',
            'ip': '1.2.3.4',
            'port': '3128'
        }, secret='wrong')
        with patch_server_config():
            response = self.fetch('/api/update?' + query)

        self.assertEqual(response.code, 403)
        self.assertEqual(self.redis.store, {})

    def test_update_rejects_missing_fields(self):
        query = self.signed_query({'server': 'adsl1', 'ip': '1.2.3.4'})
        with patch_server_config():
            response = self.fetch('/api/update?' + query)

        self.assertEqual(response.code, 400)
        self.assertEqual(self.redis.store, {})

    def test_update_rejects_duplicate_arguments(self):
        query = self.signed_query({
            'server': 'adsl1',
            'ip': '1.2.3.4',
            'port': '3128'
        })
        with patch_server_config():
            response = self.fetch('/api/update?' + query + '&server=evil')

        self.assertEqual(response.code, 400)
        self.assertEqual(self.redis.store, {})

    def test_remove_rejects_replayed_update_query(self):
        self.redis.store['adsl1'] = 'user:password@1.2.3.4:3128'
        query = self.signed_query({
            'server': 'adsl1',
            'ip': '1.2.3.4',
            'port': '3128'
        })
        with patch_server_config():
            response = self.fetch('/api/remove?' + query)

        self.assertEqual(response.code, 400)
        self.assertEqual(self.redis.store, {'adsl1': 'user:password@1.2.3.4:3128'})

    def test_update_rejects_stale_timestamp(self):
        payload = {
            'server': 'adsl1',
            'ip': '1.2.3.4',
            'port': '3128',
            'timestamp': int(time.time()) - 301
        }
        payload['signature'] = hashlib.md5(
            signature_payload(payload, 'secret').encode('utf-8')
        ).hexdigest()
        with patch_server_config():
            response = self.fetch('/api/update?' + urlencode(payload))

        self.assertEqual(response.code, 403)
        self.assertEqual(self.redis.store, {})

    def test_replayed_update_cannot_replace_newer_proxy(self):
        now = int(time.time())
        first_query = self.signed_query_at({
            'server': 'adsl1',
            'ip': '1.2.3.4',
            'port': '3128'
        }, now)
        second_query = self.signed_query_at({
            'server': 'adsl1',
            'ip': '5.6.7.8',
            'port': '3128'
        }, now + 1)
        with patch_server_config():
            self.assertEqual(self.fetch('/api/update?' + first_query).code, 200)
            self.assertEqual(self.fetch('/api/update?' + second_query).code, 200)
            replay_response = self.fetch('/api/update?' + first_query)

        self.assertEqual(replay_response.code, 409)
        self.assertEqual(self.redis.store, {'adsl1': 'user:password@5.6.7.8:3128'})

    def test_conflicting_write_in_same_second_is_rejected(self):
        now = int(time.time())
        first_query = self.signed_query_at({
            'server': 'adsl1',
            'ip': '1.2.3.4',
            'port': '3128'
        }, now)
        conflicting_query = self.signed_query_at({
            'server': 'adsl1',
            'ip': '5.6.7.8',
            'port': '3128'
        }, now)
        with patch_server_config():
            self.assertEqual(self.fetch('/api/update?' + first_query).code, 200)
            conflicting_response = self.fetch('/api/update?' + conflicting_query)

        self.assertEqual(conflicting_response.code, 409)
        self.assertEqual(self.redis.store, {'adsl1': 'user:password@1.2.3.4:3128'})

    def test_sensitive_reads_require_api_key(self):
        self.redis.store['adsl1'] = 'user:password@1.2.3.4:3128'
        with patch_server_config():
            unauthenticated = self.fetch('/random')
            authenticated = self.fetch('/random', headers={'X-API-Key': 'read-key'})

        self.assertEqual(unauthenticated.code, 403)
        self.assertEqual(authenticated.code, 200)
        self.assertEqual(authenticated.body, b'user:password@1.2.3.4:3128')

    def test_sensitive_reads_can_explicitly_allow_trusted_network(self):
        self.redis.store['adsl1'] = 'user:password@1.2.3.4:3128'
        with patch_server_config(allow_unauthenticated_reads=True):
            response = self.fetch('/random')

        self.assertEqual(response.code, 200)

    def test_update_rejects_invalid_ip_or_port(self):
        for payload in (
                {'server': 'adsl1', 'ip': 'not-an-ip', 'port': '3128'},
                {'server': 'adsl1', 'ip': '1.2.3.4', 'port': '70000'}):
            query = self.signed_query(payload)
            with patch_server_config():
                response = self.fetch('/api/update?' + query)

            self.assertEqual(response.code, 400)
        self.assertEqual(self.redis.store, {})

    def test_write_is_rejected_when_secret_is_not_configured(self):
        query = self.signed_query({'server': 'adsl1'}, secret='')
        with patch_server_config(secret=''):
            response = self.fetch('/api/remove?' + query)

        self.assertEqual(response.code, 403)


class patch_server_config(object):
    def __init__(self, secret='secret', read_key='read-key', allow_unauthenticated_reads=False):
        self.secret = secret
        self.read_key = read_key
        self.allow_unauthenticated_reads = allow_unauthenticated_reads
        self.patches = []

    def __enter__(self):
        self.patches = [
            patch.object(server_module, 'API_SIGNATURE', self.secret),
            patch.object(server_module, 'API_SIGNATURE_TOLERANCE', 300),
            patch.object(server_module, 'PROXY_USERNAME', 'user'),
            patch.object(server_module, 'PROXY_PASSWORD', 'password'),
            patch.object(server_module, 'API_READ_KEY', self.read_key),
            patch.object(server_module, 'API_ALLOW_UNAUTHENTICATED_READS', self.allow_unauthenticated_reads),
        ]
        for patcher in self.patches:
            patcher.start()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        for patcher in reversed(self.patches):
            patcher.stop()


if __name__ == '__main__':
    unittest.main()
