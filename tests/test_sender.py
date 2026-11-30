import hashlib
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs

import adslproxy.sender.sender as sender_module
from adslproxy.sender.sender import Sender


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
        response = Mock(status_code=200, text='ok')
        with patch.object(sender_module, 'API_URL', 'http://api.example.com'), \
                patch.object(sender_module.requests, 'get', return_value=response) as get:
            result = Sender().api_request('/api/remove', {'server': 'adsl1'}, 'remove proxy')

        self.assertIs(result, response)
        self.assertEqual(get.call_count, 1)
        self.assertEqual(get.call_args.kwargs['timeout'], sender_module.API_TIMEOUT)

    def test_api_request_retries_failed_requests(self):
        response = Mock(status_code=200, text='ok')
        with patch.object(sender_module, 'API_URL', 'http://api.example.com'), \
                patch.object(sender_module, 'API_RETRY_ATTEMPTS', 2), \
                patch.object(sender_module, 'API_RETRY_INTERVAL', 0), \
                patch.object(sender_module.requests, 'get', side_effect=[sender_module.RequestException('boom'), response]) as get:
            result = Sender().api_request('/api/remove', {'server': 'adsl1'}, 'remove proxy')

        self.assertIs(result, response)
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
                patch.object(sender_module.time, 'monotonic', side_effect=[100.0, 102.0, 200.0]), \
                patch.object(sender_module.time, 'sleep') as sleep:
            with self.assertRaises(KeyboardInterrupt):
                Sender().loop()

        sleep.assert_called_once_with(5)

    def test_dial_command_times_out(self):
        with patch.object(sender_module, 'DIAL_BASH', 'sleep 2'), \
                patch.object(sender_module, 'DIAL_TIMEOUT', 0.1):
            self.assertFalse(Sender().dial())

    def test_mask_proxy_hides_password(self):
        self.assertEqual(
            Sender.mask_proxy('user:password@1.2.3.4:3128'),
            'user:***@1.2.3.4:3128'
        )


if __name__ == '__main__':
    unittest.main()
