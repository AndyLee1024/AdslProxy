import os
import socket
import socketserver
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

import adslproxy.http_client as http_client
from adslproxy.http_client import HttpRequestError, get_with_total_timeout


class ThreadingHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True


class CaptureProxyHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self.server.requests.append(self.path)
        body = b'ok'
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class HttpClientTest(unittest.TestCase):
    def start_capture_server(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), CaptureProxyHandler)
        server.requests = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.stop_server, server, thread)
        return server

    @staticmethod
    def stop_server(server, thread):
        server.shutdown()
        server.server_close()
        thread.join()

    def test_environment_proxy_is_used_for_plain_api_requests(self):
        proxy_server = self.start_capture_server()
        proxy_url = 'http://127.0.0.1:%s' % proxy_server.server_address[1]
        with patch.dict(os.environ, {'HTTP_PROXY': proxy_url, 'NO_PROXY': ''}, clear=True):
            response = get_with_total_timeout('http://example.invalid/', timeout=1, max_bytes=16)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(proxy_server.requests, ['http://example.invalid/'])

    def test_explicit_proxy_overrides_environment_proxy(self):
        proxy_server = self.start_capture_server()
        explicit_url = 'http://127.0.0.1:%s' % proxy_server.server_address[1]
        with patch.dict(os.environ, {'HTTP_PROXY': 'http://127.0.0.1:1', 'NO_PROXY': ''}, clear=True):
            response = get_with_total_timeout(
                'http://example.invalid/',
                timeout=1,
                proxy_url=explicit_url,
                max_bytes=16
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(proxy_server.requests, ['http://example.invalid/'])

    def test_requests_ca_bundle_is_used_to_build_ssl_context(self):
        with patch.dict(os.environ, {'REQUESTS_CA_BUNDLE': '/tmp/custom-ca.pem'}, clear=True), \
                patch.object(http_client.ssl, 'create_default_context', return_value='context') as create_default_context:
            self.assertEqual(http_client._ssl_context(), 'context')

        create_default_context.assert_called_once_with(cafile='/tmp/custom-ca.pem')

    def test_slow_dns_does_not_block_past_total_timeout(self):
        def slow_getaddrinfo(*args, **kwargs):
            time.sleep(0.5)
            raise socket.gaierror('slow dns')

        with patch.object(socket, 'getaddrinfo', side_effect=slow_getaddrinfo):
            started_at = time.monotonic()
            with self.assertRaises(HttpRequestError):
                get_with_total_timeout('http://slow-dns.invalid/', timeout=0.1, max_bytes=1)
            elapsed = time.monotonic() - started_at

        self.assertLess(elapsed, 0.4)


if __name__ == '__main__':
    unittest.main()
