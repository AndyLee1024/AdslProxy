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

    def set(self, name, proxy):
        self.store[name] = proxy

    def remove(self, name):
        self.store.pop(name, None)


class ServerWriteTest(AsyncHTTPTestCase):
    def get_app(self):
        self.redis = FakeRedis()
        return Application([
            (r'/', Server, dict(redis=self.redis)),
            (r'/(.*)', Server, dict(redis=self.redis)),
        ])

    def signed_query(self, payload, secret='secret'):
        return generate_url_signature(payload, secret)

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
    def __init__(self, secret='secret'):
        self.secret = secret
        self.patches = []

    def __enter__(self):
        self.patches = [
            patch.object(server_module, 'API_SIGNATURE', self.secret),
            patch.object(server_module, 'API_SIGNATURE_TOLERANCE', 300),
            patch.object(server_module, 'PROXY_USERNAME', 'user'),
            patch.object(server_module, 'PROXY_PASSWORD', 'password'),
        ]
        for patcher in self.patches:
            patcher.start()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        for patcher in reversed(self.patches):
            patcher.stop()


if __name__ == '__main__':
    unittest.main()
