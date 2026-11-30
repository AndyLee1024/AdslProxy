import unittest
from unittest.mock import Mock, patch

import adslproxy.checker.checker as checker_module
from adslproxy.checker.checker import Checker


class CheckerTest(unittest.TestCase):
    def test_check_uses_configured_proxy_transport_and_total_timeout_client(self):
        response = Mock(status_code=200)
        with patch.object(checker_module.settings, 'PROXY_SCHEME', 'https'), \
                patch.object(checker_module, 'get_with_total_timeout', return_value=response) as get:
            self.assertTrue(Checker().check('user:password@1.2.3.4:3128'))

        self.assertEqual(get.call_args[1]['proxy_url'], 'https://user:password@1.2.3.4:3128')
        self.assertEqual(get.call_args[1]['timeout'], checker_module.settings.TEST_TIMEOUT)
        self.assertEqual(get.call_args[1]['max_bytes'], checker_module.settings.PROXY_TEST_MAX_BYTES)

    def test_check_returns_false_when_http_client_fails(self):
        with patch.object(checker_module, 'get_with_total_timeout', side_effect=checker_module.HttpRequestError('failed')):
            self.assertFalse(Checker().check('1.2.3.4:3128'))


if __name__ == '__main__':
    unittest.main()
