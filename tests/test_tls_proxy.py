import os
import select
import shutil
import socket
import socketserver
import ssl
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

import adslproxy.http_client as http_client
from adslproxy.http_client import get_with_total_timeout


class ThreadingHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True


class TLSServer(ThreadingHTTPServer):
    def __init__(self, address, handler, certfile, keyfile):
        self.tls_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls_context.load_cert_chain(certfile, keyfile)
        super(TLSServer, self).__init__(address, handler)

    def get_request(self):
        sock, address = super(TLSServer, self).get_request()
        return self.tls_context.wrap_socket(sock, server_side=True), address


class QuietHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-Length', '0')
        self.end_headers()


class ConnectProxyHandler(socketserver.BaseRequestHandler):
    def handle(self):
        upstream = None
        try:
            data = b''
            while b'\r\n\r\n' not in data and len(data) < 8192:
                chunk = self.request.recv(1024)
                if not chunk:
                    return
                data += chunk
            target = data.split(b'\r\n', 1)[0].split()[1].decode('ascii')
            port = int(target.rsplit(':', 1)[1])
            upstream = socket.create_connection(('127.0.0.1', port), timeout=5)
            self.request.sendall(b'HTTP/1.1 200 Connection Established\r\n\r\n')
            self.tunnel(upstream)
        except (OSError, ValueError, IndexError, ssl.SSLError):
            pass
        finally:
            if upstream is not None:
                upstream.close()

    def tunnel(self, upstream):
        self.request.setblocking(False)
        upstream.setblocking(False)
        sockets = [self.request, upstream]
        while True:
            readable, _, _ = select.select(sockets, [], [], 10)
            if not readable:
                return
            for source in readable:
                data = source.recv(8192)
                if not data:
                    return
                (upstream if source is self.request else self.request).sendall(data)


class TLSProxyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if http_client.uvloop is None or shutil.which('openssl') is None:
            raise unittest.SkipTest('uvloop and openssl are required')
        cls.directory = tempfile.mkdtemp()
        cls.ca = os.path.join(cls.directory, 'ca.pem')
        cls.ca_key = os.path.join(cls.directory, 'ca.key')
        cls.cert = os.path.join(cls.directory, 'server.pem')
        cls.key = os.path.join(cls.directory, 'server.key')
        csr = os.path.join(cls.directory, 'server.csr')
        config = os.path.join(cls.directory, 'openssl.cnf')
        with open(config, 'w') as file:
            file.write('[req]\ndistinguished_name=dn\n[dn]\n[ext]\nsubjectAltName=DNS:test.local,IP:127.0.0.1\n')
        commands = [
            ['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj', '/CN=test-ca', '-keyout', cls.ca_key, '-out', cls.ca],
            ['openssl', 'req', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=test.local', '-keyout', cls.key, '-out', csr],
            ['openssl', 'x509', '-req', '-in', csr, '-CA', cls.ca, '-CAkey', cls.ca_key, '-CAcreateserial', '-days', '1', '-extensions', 'ext', '-extfile', config, '-out', cls.cert],
        ]
        for command in commands:
            subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, 'directory', ''), True)

    def start_server(self, server):
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.stop_server, server, thread)
        return server

    @staticmethod
    def stop_server(server, thread):
        server.shutdown()
        server.server_close()
        thread.join()

    def test_https_request_through_tls_proxy(self):
        target = self.start_server(TLSServer(('127.0.0.1', 0), QuietHandler, self.cert, self.key))
        proxy = self.start_server(TLSServer(('127.0.0.1', 0), ConnectProxyHandler, self.cert, self.key))
        proxy_url = 'https://127.0.0.1:%s' % proxy.server_address[1]
        target_url = 'https://test.local:%s/' % target.server_address[1]
        with patch.dict(os.environ, {'REQUESTS_CA_BUNDLE': self.ca}, clear=True):
            response = get_with_total_timeout(target_url, timeout=3, proxy_url=proxy_url, max_bytes=16)

        self.assertEqual(response.status_code, 200)


if __name__ == '__main__':
    unittest.main()
