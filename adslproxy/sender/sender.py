# coding=utf-8
import os
import random
import re
import signal
import subprocess
import time

from loguru import logger

from adslproxy.api_auth import generate_url_signature as build_url_signature
from adslproxy.http_client import HttpRequestError, get_with_total_timeout
from adslproxy.settings import *

IP_PATTERN = re.compile(r'\binet\s+(?:addr:)?((?:\d{1,3}\.){3}\d{1,3})\b')
API_RESPONSE_MAX_BYTES = 1024


class Sender(object):
    """
    拨号并发送到 API
    """

    def generate_url_signature(self, payload):
        """
        生成带签名的查询字符串。签名内容为按 key 排序后的 key/value 拼接，再拼接 API_SIGNATURE。
        :param payload: 请求参数
        :return: URL 查询字符串
        """
        return build_url_signature(payload, API_SIGNATURE)

    def api_request(self, path, payload, action, expected_text=None):
        """
        调用代理池 API，带超时和有限重试，避免网络异常时永久阻塞拨号流程。
        :param path: API 路径
        :param payload: 请求参数
        :param action: 日志中的操作名称
        :param expected_text: 可选的成功响应正文
        :return: 成功时的响应，失败返回 None
        """
        if not API_URL:
            logger.error('API_URL is not configured')
            return None

        attempts = max(1, API_RETRY_ATTEMPTS)
        base_url = API_URL.rstrip('/')
        for attempt in range(1, attempts + 1):
            qs = self.generate_url_signature(payload)
            url = f'{base_url}{path}?{qs}'
            try:
                response = get_with_total_timeout(
                    url,
                    timeout=API_TIMEOUT,
                    max_bytes=API_RESPONSE_MAX_BYTES
                )
            except HttpRequestError as exc:
                logger.warning(f'{action} attempt {attempt}/{attempts} failed: {exc}')
            else:
                if response.status_code == 200 and (
                        expected_text is None or response.text == expected_text):
                    return response
                logger.warning(
                    f'{action} attempt {attempt}/{attempts} returned '
                    f'{response.status_code}: {response.text[:200]}'
                )
            if attempt < attempts:
                time.sleep(API_RETRY_INTERVAL)
        return None

    def remove_proxy(self):
        """
        移除代理。移除失败不阻止拨号，避免因为控制面故障错过拨号周期。
        :return: 是否移除成功
        """
        logger.info(f'Removing {CLIENT_NAME}...')
        response = self.api_request('/api/remove', {'server': CLIENT_NAME}, 'remove proxy')
        if response is not None:
            logger.info(f'Removed {CLIENT_NAME} successfully')
            return True
        logger.warning(f'Remove {CLIENT_NAME} failed, continue dialing')
        return False

    def set_proxy(self, proxy):
        """
        设置代理
        :param proxy: 代理
        :return: 是否设置成功
        """
        ip, port = proxy.rsplit('@', 1)[-1].split(':', 1)
        response = self.api_request('/api/update', {
            'server': CLIENT_NAME,
            'ip': ip,
            'port': port
        }, 'set proxy', expected_text='ok')
        if response is not None:
            logger.info(f'Successfully set proxy {self.mask_proxy(proxy)}')
            return True
        logger.error(f'Set proxy {self.mask_proxy(proxy)} failed')
        return False

    @staticmethod
    def mask_proxy(proxy):
        """
        日志中隐藏代理密码。
        """
        if '@' not in proxy:
            return proxy
        credentials, address = proxy.rsplit('@', 1)
        username = credentials.split(':', 1)[0]
        return f'{username}:***@{address}'

    @staticmethod
    def command_output(command, timeout=2):
        """
        获取命令输出，命令不存在或超时都返回空字符串。
        """
        try:
            result = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                timeout=timeout
            )
            return result.stdout or ''
        except (OSError, subprocess.SubprocessError):
            return ''

    def extract_ip(self):
        """
        获取拨号网卡 IP。优先使用 ip 命令，兼容回退到 ifconfig。
        :return: IP 地址或 None
        """
        output = self.command_output(['ip', '-4', '-o', 'addr', 'show', 'dev', DIAL_IFNAME])
        result = IP_PATTERN.search(output)
        if result:
            return result.group(1)

        output = self.command_output(['ifconfig'])
        interface_pattern = re.compile(
            r'^' + re.escape(DIAL_IFNAME) + r'(?:\s|:).*?(?=^\S|\Z)',
            re.MULTILINE | re.DOTALL
        )
        interface = interface_pattern.search(output)
        if interface:
            result = IP_PATTERN.search(interface.group(0))
            if result:
                return result.group(1)
        return None

    def test_proxy(self, proxy, timeout=PROXY_TEST_TIMEOUT):
        """
        测试代理，返回测试结果。最多读取 PROXY_TEST_MAX_BYTES，避免下载完整响应体。
        :param proxy: 代理
        :param timeout: 请求超时时间
        :return: 测试结果
        """
        scheme = PROXY_SCHEME.lower()
        if scheme not in ('http', 'https'):
            raise ValueError('PROXY_SCHEME must be http or https')
        try:
            response = get_with_total_timeout(
                TEST_URL,
                timeout=timeout,
                proxy_url=scheme + '://' + proxy,
                max_bytes=PROXY_TEST_MAX_BYTES
            )
            return response.status_code == 200
        except HttpRequestError:
            return False

    def kill_process(self, process):
        """
        终止拨号命令及其子进程，避免超时后多个拨号进程并发运行。
        """
        try:
            if os.name == 'posix':
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            else:
                process.kill()
        except (ProcessLookupError, PermissionError):
            try:
                process.kill()
            except ProcessLookupError:
                pass

    def reap_process(self, process, timeout=1):
        """
        有界地回收拨号进程，并关闭管道，避免脱离进程组的子进程持有管道导致永久等待。
        """
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                logger.warning(f'Dial process {process.pid} did not exit during cleanup')
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                stream.close()

    def dial(self):
        """
        执行拨号命令，并限制最长执行时间。
        :return: 拨号命令是否成功
        """
        popen_kwargs = {}
        if os.name == 'posix':
            popen_kwargs['start_new_session'] = True
        try:
            process = subprocess.Popen(
                DIAL_BASH,
                shell=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                **popen_kwargs
            )
        except OSError as exc:
            logger.error(f'Dial command failed to start: {exc}')
            return False

        started_at = time.monotonic()
        try:
            stdout, stderr = process.communicate(timeout=DIAL_TIMEOUT)
        except subprocess.TimeoutExpired:
            self.kill_process(process)
            self.reap_process(process)
            logger.error(f'Dial command timed out after {DIAL_TIMEOUT}s')
            return False
        except KeyboardInterrupt:
            self.kill_process(process)
            self.reap_process(process)
            logger.warning('Dial interrupted, terminated dial command')
            raise

        elapsed = time.monotonic() - started_at
        if process.returncode != 0:
            error = (stderr or stdout or '').strip()[-500:]
            logger.error(f'Dial command exited with {process.returncode}: {error}')
            return False
        logger.info(f'Dial command completed in {elapsed:.1f}s')
        return True

    def wait_for_ip(self):
        """
        轮询等待拨号网卡获取 IP，代替拨号后固定 sleep。
        :return: IP 地址或 None
        """
        deadline = time.monotonic() + DIAL_IP_TIMEOUT
        while True:
            ip = self.extract_ip()
            if ip:
                return ip
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            time.sleep(min(DIAL_IP_POLL_INTERVAL, remaining))

    def wait_for_valid_proxy(self, proxy):
        """
        在代理就绪后立即返回，避免固定等待；代理慢启动时也不会过早判定失败。
        :param proxy: 代理
        :return: 代理是否在限定时间内可用
        """
        deadline = time.monotonic() + PROXY_READY_TIMEOUT
        attempts = 0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            attempts += 1
            if self.test_proxy(proxy, timeout=min(PROXY_TEST_TIMEOUT, remaining)):
                logger.debug(f'Proxy {self.mask_proxy(proxy)} became ready after {attempts} attempts')
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(min(PROXY_READY_INTERVAL, remaining))

    def build_proxy(self, ip):
        """
        构造代理字符串。
        """
        if PROXY_USERNAME and PROXY_PASSWORD:
            return '{username}:{password}@{ip}:{port}'.format(
                username=PROXY_USERNAME,
                password=PROXY_PASSWORD,
                ip=ip,
                port=PROXY_PORT
            )
        return '{ip}:{port}'.format(ip=ip, port=PROXY_PORT)

    def loop(self):
        """
        循环拨号。成功后按 DIAL_CYCLE 控制两次拨号的起点间隔，并清零连续失败计数；
        连续失败时按指数退避加随机抖动重试：间隔为 DIAL_ERROR_CYCLE 乘
        DIAL_ERROR_BACKOFF_FACTOR 的连续失败次数次方，上限 DIAL_ERROR_CYCLE_MAX。
        """
        consecutive_failures = 0
        while True:
            cycle_started_at = time.monotonic()
            logger.info('Starting dial...')
            success = self.run()
            elapsed = time.monotonic() - cycle_started_at
            if success:
                consecutive_failures = 0
                sleep_seconds = max(0, DIAL_CYCLE - elapsed)
                logger.info(f'Dial cycle completed in {elapsed:.1f}s, next dial in {sleep_seconds:.1f}s')
            else:
                consecutive_failures += 1
                backoff_seconds = min(
                    DIAL_ERROR_CYCLE * DIAL_ERROR_BACKOFF_FACTOR ** (consecutive_failures - 1),
                    DIAL_ERROR_CYCLE_MAX
                )
                sleep_seconds = max(0, backoff_seconds * (
                    1 + random.uniform(-DIAL_ERROR_JITTER, DIAL_ERROR_JITTER)))
                logger.warning(
                    f'Dial cycle failed in {elapsed:.1f}s, consecutive failures '
                    f'{consecutive_failures}, retrying in {sleep_seconds:.1f}s')
            if sleep_seconds > 0:
                time.sleep(sleep_seconds)

    def run(self):
        """
        执行一次拨号流程。
        :return: 拨号、代理验证和上报是否全部成功
        """
        started_at = time.monotonic()
        self.remove_proxy()

        if not self.dial():
            return False

        ip = self.wait_for_ip()
        if not ip:
            logger.error(f'Get IP failed after {DIAL_IP_TIMEOUT}s')
            return False
        logger.info(f'Get new IP {ip}')

        proxy = self.build_proxy(ip)
        if not self.wait_for_valid_proxy(proxy):
            logger.error(f'Proxy invalid after {PROXY_READY_TIMEOUT}s: {self.mask_proxy(proxy)}')
            return False

        elapsed = time.monotonic() - started_at
        logger.info(f'Valid proxy {self.mask_proxy(proxy)}, ready in {elapsed:.1f}s')
        if not self.set_proxy(proxy):
            return False
        logger.info(f'Dial completed in {time.monotonic() - started_at:.1f}s')
        return True


def send(loop=True):
    sender = Sender()
    sender.loop() if loop else sender.run()


if __name__ == '__main__':
    send()
