import hashlib
import os
import random
import socketserver
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

import adslproxy.sender.sender as sender_module
from adslproxy.sender.sender import Sender


class ThreadingHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True


class QuietHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class ApiHandler(QuietHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        self.server.events.append((parsed.path, query))
        if parsed.path not in ('/api/remove', '/api/update'):
            self.send_response(404)
            self.end_headers()
            return
        body = b'ok'
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class ProxyHandler(QuietHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-Length', '0')
        self.end_headers()


class TrickleHandler(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            self.request.recv(4096)
            self.request.sendall(b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n')
            while True:
                self.request.sendall(b'1\r\nx\r\n')
                time.sleep(0.05)
        except OSError:
            pass


class SenderTest(unittest.TestCase):
    def test_generate_url_signature_uses_secret_in_signed_payload(self):
        with patch.object(sender_module, 'API_SIGNATURE', 'secret'), \
                patch.object(sender_module.time, 'time', return_value=1234567890):
            qs = Sender().generate_url_signature({
                'server': 'adsl1',
                'ip': '1.2.3.4',
                'port': '3128'
            })

        params = parse_qs(qs)
        signed = 'ip1.2.3.4port3128serveradsl1timestamp1234567890secret'
        self.assertEqual(params['timestamp'], ['1234567890'])
        self.assertEqual(
            params['signature'],
            [hashlib.md5(signed.encode('utf-8')).hexdigest()]
        )

    def test_api_request_uses_timeout(self):
        response = Mock(status_code=200, text='')
        with patch.object(sender_module, 'API_URL', 'http://api.example.com'), \
                patch.object(sender_module, 'get_with_total_timeout', return_value=response) as get:
            result = Sender().api_request('/api/remove', {'server': 'adsl1'}, 'remove proxy')

        self.assertIs(result, response)
        self.assertEqual(get.call_count, 1)
        self.assertEqual(get.call_args[1]['timeout'], sender_module.API_TIMEOUT)
        self.assertEqual(get.call_args[1]['max_bytes'], sender_module.API_RESPONSE_MAX_BYTES)

    def test_api_request_retries_failed_requests(self):
        response = Mock(status_code=200, text='ok')
        with patch.object(sender_module, 'API_URL', 'http://api.example.com'), \
                patch.object(sender_module, 'API_RETRY_ATTEMPTS', 2), \
                patch.object(sender_module, 'API_RETRY_INTERVAL', 0), \
                patch.object(sender_module, 'get_with_total_timeout', side_effect=[sender_module.HttpRequestError('boom'), response]) as get:
            result = Sender().api_request('/api/remove', {'server': 'adsl1'}, 'remove proxy')

        self.assertIs(result, response)
        self.assertEqual(get.call_count, 2)

    def test_api_request_retries_unexpected_ok_response_body(self):
        response = Mock(status_code=200, text='busy')
        with patch.object(sender_module, 'API_URL', 'http://api.example.com'), \
                patch.object(sender_module, 'API_RETRY_ATTEMPTS', 2), \
                patch.object(sender_module, 'API_RETRY_INTERVAL', 0), \
                patch.object(sender_module, 'get_with_total_timeout', return_value=response) as get:
            result = Sender().api_request('/api/update', {'server': 'adsl1'}, 'set proxy', expected_text='ok')

        self.assertIsNone(result)
        self.assertEqual(get.call_count, 2)

    def test_extract_ip_reads_only_requested_interface(self):
        ifconfig_output = '''
eth0: flags=4163<UP,BROADCAST,RUNNING,MULTICAST>  mtu 1500
        inet 10.0.0.2  netmask 255.255.255.0  broadcast 10.0.0.255

ppp0: flags=4305<UP,POINTOPOINT,RUNNING,NOARP,MULTICAST>  mtu 1492
        inet 113.128.9.239  netmask 255.255.255.255  destination 10.10.10.10

'''
        outputs = {
            'ip': '',
            'ifconfig': ifconfig_output,
        }

        def command_output(command, timeout=2):
            return outputs[command[0]]

        with patch.object(Sender, 'command_output', side_effect=command_output):
            self.assertEqual(Sender().extract_ip(), '113.128.9.239')

    def test_extract_ip_supports_ifconfig_inet_addr_format(self):
        ifconfig_output = '''
ppp0      Link encap:Point-to-Point Protocol
          inet addr:113.128.9.239  P-t-P:10.10.10.10  Mask:255.255.255.255

'''

        def command_output(command, timeout=2):
            return ifconfig_output if command[0] == 'ifconfig' else ''

        with patch.object(Sender, 'command_output', side_effect=command_output):
            self.assertEqual(Sender().extract_ip(), '113.128.9.239')

    def test_test_proxy_uses_total_timeout_client(self):
        response = Mock(status_code=200)
        with patch.object(sender_module, 'get_with_total_timeout', return_value=response) as get:
            self.assertTrue(Sender().test_proxy('1.2.3.4:3128'))

        self.assertEqual(get.call_args[1]['proxy_url'], 'http://1.2.3.4:3128')
        self.assertEqual(get.call_args[1]['max_bytes'], sender_module.PROXY_TEST_MAX_BYTES)

    def test_test_proxy_fails_when_http_client_fails(self):
        with patch.object(sender_module, 'get_with_total_timeout', side_effect=sender_module.HttpRequestError('connection dropped')):
            self.assertFalse(Sender().test_proxy('1.2.3.4:3128'))

    def test_test_proxy_supports_tls_proxy_scheme(self):
        response = Mock(status_code=200)
        with patch.object(sender_module, 'PROXY_SCHEME', 'https'), \
                patch.object(sender_module, 'get_with_total_timeout', return_value=response) as get:
            self.assertTrue(Sender().test_proxy('1.2.3.4:3128'))

        self.assertEqual(get.call_args[1]['proxy_url'], 'https://1.2.3.4:3128')

    def test_test_proxy_rejects_unknown_proxy_scheme(self):
        with patch.object(sender_module, 'PROXY_SCHEME', 'socks5'):
            with self.assertRaises(ValueError):
                Sender().test_proxy('1.2.3.4:3128')

    def start_trickle_server(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), TrickleHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.stop_server, server, thread)
        return server

    @staticmethod
    def stop_server(server, thread):
        server.shutdown()
        server.server_close()
        thread.join()

    def test_proxy_probe_uses_end_to_end_timeout(self):
        server = self.start_trickle_server()
        proxy = '127.0.0.1:%s' % server.server_address[1]
        with patch.object(sender_module, 'TEST_URL', 'http://example.com/'):
            started_at = time.monotonic()
            self.assertFalse(Sender().test_proxy(proxy, timeout=0.2))
            elapsed = time.monotonic() - started_at

        self.assertLess(elapsed, 1.5)

    def test_api_request_uses_end_to_end_timeout(self):
        server = self.start_trickle_server()
        with patch.object(sender_module, 'API_URL', 'http://127.0.0.1:%s' % server.server_address[1]), \
                patch.object(sender_module, 'API_TIMEOUT', 0.2), \
                patch.object(sender_module, 'API_RETRY_ATTEMPTS', 1):
            started_at = time.monotonic()
            self.assertIsNone(Sender().api_request('/api/remove', {'server': 'adsl1'}, 'remove proxy'))
            elapsed = time.monotonic() - started_at

        self.assertLess(elapsed, 1.5)

    def test_wait_for_ip_polls_until_ip_is_ready(self):
        with patch.object(Sender, 'extract_ip', side_effect=[None, None, '1.2.3.4']) as extract_ip, \
                patch.object(sender_module, 'DIAL_IP_TIMEOUT', 1), \
                patch.object(sender_module, 'DIAL_IP_POLL_INTERVAL', 0.01), \
                patch.object(sender_module.time, 'sleep') as sleep:
            ip = Sender().wait_for_ip()

        self.assertEqual(ip, '1.2.3.4')
        self.assertEqual(extract_ip.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_wait_for_valid_proxy_polls_until_proxy_is_ready(self):
        with patch.object(Sender, 'test_proxy', side_effect=[False, False, True]) as test_proxy, \
                patch.object(sender_module, 'PROXY_READY_TIMEOUT', 1), \
                patch.object(sender_module, 'PROXY_READY_INTERVAL', 0.01), \
                patch.object(sender_module.time, 'sleep') as sleep:
            ready = Sender().wait_for_valid_proxy('1.2.3.4:3128')

        self.assertTrue(ready)
        self.assertEqual(test_proxy.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_successful_run_has_no_fixed_sleep(self):
        with patch.object(Sender, 'remove_proxy', return_value=True), \
                patch.object(Sender, 'dial', return_value=True), \
                patch.object(Sender, 'wait_for_ip', return_value='1.2.3.4'), \
                patch.object(Sender, 'wait_for_valid_proxy', return_value=True), \
                patch.object(Sender, 'set_proxy', return_value=True), \
                patch.object(sender_module.time, 'sleep') as sleep:
            self.assertTrue(Sender().run())

        sleep.assert_not_called()

    def test_run_returns_false_instead_of_recursing_when_ip_is_missing(self):
        with patch.object(Sender, 'remove_proxy', return_value=True), \
                patch.object(Sender, 'dial', return_value=True), \
                patch.object(Sender, 'wait_for_ip', return_value=None) as wait_for_ip:
            self.assertFalse(Sender().run())

        self.assertEqual(wait_for_ip.call_count, 1)

    def test_successful_cycle_sleep_is_reduced_by_elapsed_dial_time(self):
        with patch.object(Sender, 'run', side_effect=[True, KeyboardInterrupt]), \
                patch.object(sender_module, 'DIAL_CYCLE', 100), \
                patch.object(sender_module.time, 'monotonic', side_effect=[100.0, 110.0, 200.0]), \
                patch.object(sender_module.time, 'sleep') as sleep:
            with self.assertRaises(KeyboardInterrupt):
                Sender().loop()

        sleep.assert_called_once_with(90.0)

    def test_failed_cycle_uses_error_retry_interval(self):
        with patch.object(Sender, 'run', side_effect=[False, KeyboardInterrupt]), \
                patch.object(sender_module, 'DIAL_ERROR_CYCLE', 5), \
                patch.object(sender_module, 'DIAL_ERROR_JITTER', 0), \
                patch.object(sender_module.time, 'monotonic', side_effect=[100.0, 102.0, 200.0]), \
                patch.object(sender_module.time, 'sleep') as sleep:
            with self.assertRaises(KeyboardInterrupt):
                Sender().loop()

        sleep.assert_called_once_with(5)

    def test_failed_cycles_back_off_exponentially(self):
        with patch.object(Sender, 'run', side_effect=[False, False, False, KeyboardInterrupt]), \
                patch.object(sender_module, 'DIAL_ERROR_CYCLE', 5), \
                patch.object(sender_module, 'DIAL_ERROR_BACKOFF_FACTOR', 2), \
                patch.object(sender_module, 'DIAL_ERROR_JITTER', 0), \
                patch.object(sender_module.time, 'monotonic',
                             side_effect=[100.0, 102.0, 200.0, 202.0, 300.0, 302.0, 400.0]), \
                patch.object(sender_module.time, 'sleep') as sleep, \
                patch.object(sender_module, 'logger') as logger:
            with self.assertRaises(KeyboardInterrupt):
                Sender().loop()

        self.assertEqual([call.args[0] for call in sleep.call_args_list], [5, 10, 20])
        warning_messages = [call.args[0] for call in logger.warning.call_args_list]
        self.assertEqual(len(warning_messages), 3)
        self.assertIn('consecutive failures 3', warning_messages[-1])
        self.assertIn('retrying in 20.0s', warning_messages[-1])

    def test_failed_cycle_backoff_caps_at_max(self):
        with patch.object(Sender, 'run', side_effect=[False, False, False, False, KeyboardInterrupt]), \
                patch.object(sender_module, 'DIAL_ERROR_CYCLE', 5), \
                patch.object(sender_module, 'DIAL_ERROR_BACKOFF_FACTOR', 2), \
                patch.object(sender_module, 'DIAL_ERROR_CYCLE_MAX', 15), \
                patch.object(sender_module, 'DIAL_ERROR_JITTER', 0), \
                patch.object(sender_module.time, 'monotonic',
                             side_effect=[100.0, 102.0, 200.0, 202.0, 300.0, 302.0, 400.0, 402.0, 500.0]), \
                patch.object(sender_module.time, 'sleep') as sleep:
            with self.assertRaises(KeyboardInterrupt):
                Sender().loop()

        self.assertEqual([call.args[0] for call in sleep.call_args_list], [5, 10, 15, 15])

    def test_failed_cycle_backoff_jitter_uses_injected_random_source(self):
        class FakeRandom(object):
            def __init__(self, values):
                self.values = list(values)

            def uniform(self, low, high):
                return self.values.pop(0)

        with patch.object(Sender, 'run', side_effect=[False, False, KeyboardInterrupt]), \
                patch.object(sender_module, 'DIAL_ERROR_CYCLE', 5), \
                patch.object(sender_module, 'DIAL_ERROR_BACKOFF_FACTOR', 2), \
                patch.object(sender_module, 'DIAL_ERROR_JITTER', 0.1), \
                patch.object(sender_module, 'random', FakeRandom([0.05, -0.05])), \
                patch.object(sender_module.time, 'monotonic', side_effect=[100.0, 102.0, 200.0, 202.0, 300.0]), \
                patch.object(sender_module.time, 'sleep') as sleep:
            with self.assertRaises(KeyboardInterrupt):
                Sender().loop()

        self.assertEqual([call.args[0] for call in sleep.call_args_list], [5.25, 9.5])

    def test_failed_cycle_backoff_jitter_stays_in_configured_range(self):
        seeded_random = random.Random(42)
        with patch.object(Sender, 'run', side_effect=[False] * 4 + [KeyboardInterrupt]), \
                patch.object(sender_module, 'DIAL_ERROR_CYCLE', 5), \
                patch.object(sender_module, 'DIAL_ERROR_BACKOFF_FACTOR', 2), \
                patch.object(sender_module, 'DIAL_ERROR_JITTER', 0.1), \
                patch.object(sender_module, 'random', seeded_random), \
                patch.object(sender_module.time, 'monotonic',
                             side_effect=[100.0, 102.0, 200.0, 202.0, 300.0, 302.0,
                                          400.0, 402.0, 500.0, 502.0, 600.0]), \
                patch.object(sender_module.time, 'sleep') as sleep:
            with self.assertRaises(KeyboardInterrupt):
                Sender().loop()

        waits = [call.args[0] for call in sleep.call_args_list]
        self.assertEqual(len(waits), 4)
        for wait, base in zip(waits, [5, 10, 20, 40]):
            self.assertGreaterEqual(wait, base * 0.9)
            self.assertLessEqual(wait, base * 1.1)

    def test_successful_cycle_resets_consecutive_failure_count(self):
        with patch.object(Sender, 'run', side_effect=[False, False, True, False, KeyboardInterrupt]), \
                patch.object(sender_module, 'DIAL_CYCLE', 100), \
                patch.object(sender_module, 'DIAL_ERROR_CYCLE', 5), \
                patch.object(sender_module, 'DIAL_ERROR_BACKOFF_FACTOR', 2), \
                patch.object(sender_module, 'DIAL_ERROR_JITTER', 0), \
                patch.object(sender_module.time, 'monotonic',
                             side_effect=[100.0, 102.0, 200.0, 202.0, 300.0, 310.0, 400.0, 402.0, 500.0]), \
                patch.object(sender_module.time, 'sleep') as sleep:
            with self.assertRaises(KeyboardInterrupt):
                Sender().loop()

        self.assertEqual([call.args[0] for call in sleep.call_args_list], [5, 10, 90, 5])

    def test_dial_command_times_out(self):
        with patch.object(sender_module, 'DIAL_BASH', 'sleep 2'), \
                patch.object(sender_module, 'DIAL_TIMEOUT', 0.1):
            self.assertFalse(Sender().dial())

    def test_dial_timeout_does_not_wait_for_detached_pipe_holders(self):
        if os.name != 'posix':
            self.skipTest('POSIX process group test')
        with patch.object(sender_module, 'DIAL_BASH', 'setsid sleep 5 & sleep 5'), \
                patch.object(sender_module, 'DIAL_TIMEOUT', 0.1):
            started_at = sender_module.time.monotonic()
            self.assertFalse(Sender().dial())
            elapsed = sender_module.time.monotonic() - started_at

        self.assertLess(elapsed, 2)

    def test_dial_interrupt_cleans_up_process(self):
        process = Mock()
        process.communicate.side_effect = KeyboardInterrupt
        with patch.object(sender_module.subprocess, 'Popen', return_value=process), \
                patch.object(Sender, 'kill_process') as kill_process, \
                patch.object(Sender, 'reap_process') as reap_process, \
                self.assertRaises(KeyboardInterrupt):
            Sender().dial()

        kill_process.assert_called_once_with(process)
        reap_process.assert_called_once_with(process)

    def test_run_integrates_dial_proxy_check_and_api_update(self):
        api_server = ThreadingHTTPServer(('127.0.0.1', 0), ApiHandler)
        api_server.events = []
        proxy_server = ThreadingHTTPServer(('127.0.0.1', 0), ProxyHandler)
        api_thread = threading.Thread(target=api_server.serve_forever, daemon=True)
        proxy_thread = threading.Thread(target=proxy_server.serve_forever, daemon=True)
        api_thread.start()
        proxy_thread.start()

        try:
            with tempfile.TemporaryDirectory() as directory:
                ip_path = os.path.join(directory, 'ip')
                with open(ip_path, 'w') as file:
                    file.write("#!/bin/sh\n")
                    file.write("echo '2: ppp0    inet 127.0.0.1 peer 10.0.0.1/32 scope global ppp0'\n")
                os.chmod(ip_path, 0o755)

                proxy_port = proxy_server.server_address[1]
                with patch.object(sender_module, 'API_URL', 'http://127.0.0.1:%s' % api_server.server_address[1]), \
                        patch.object(sender_module, 'API_TIMEOUT', 1), \
                        patch.object(sender_module, 'DIAL_BASH', 'true'), \
                        patch.object(sender_module, 'DIAL_TIMEOUT', 2), \
                        patch.object(sender_module, 'DIAL_IP_TIMEOUT', 2), \
                        patch.object(sender_module, 'DIAL_IP_POLL_INTERVAL', 0.01), \
                        patch.object(sender_module, 'PROXY_PORT', proxy_port), \
                        patch.object(sender_module, 'PROXY_USERNAME', ''), \
                        patch.object(sender_module, 'PROXY_PASSWORD', ''), \
                        patch.object(sender_module, 'PROXY_READY_TIMEOUT', 2), \
                        patch.object(sender_module, 'PROXY_TEST_TIMEOUT', 1), \
                        patch.object(sender_module, 'PROXY_READY_INTERVAL', 0.01), \
                        patch.object(sender_module, 'TEST_URL', 'http://example.com/'), \
                        patch.dict(os.environ, {'PATH': directory + os.pathsep + os.environ['PATH']}):
                    self.assertTrue(Sender().run())
        finally:
            api_server.shutdown()
            proxy_server.shutdown()
            api_server.server_close()
            proxy_server.server_close()
            api_thread.join()
            proxy_thread.join()

        paths = [path for path, query in api_server.events]
        self.assertEqual(paths, ['/api/remove', '/api/update'])
        update_query = api_server.events[1][1]
        self.assertEqual(update_query['ip'], ['127.0.0.1'])
        self.assertEqual(update_query['port'], [str(proxy_server.server_address[1])])

    def test_mask_proxy_hides_password(self):
        self.assertEqual(
            Sender.mask_proxy('user:password@1.2.3.4:3128'),
            'user:***@1.2.3.4:3128'
        )


if __name__ == '__main__':
    unittest.main()
