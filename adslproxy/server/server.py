# coding=utf-8
import hmac
import ipaddress
import json

import tornado.ioloop
import tornado.web
from loguru import logger
from tornado.web import Application, RequestHandler

from adslproxy.api_auth import verify_signature
from adslproxy.db import RedisClient
from adslproxy.settings import *


class Server(RequestHandler):
    """
    服务器，对接 Redis 并提供 API
    """

    def initialize(self, redis):
        """
        初始化
        :param redis:
        :return:
        """
        self.redis = redis

    def fail(self, status, message):
        self.set_status(status)
        self.write(message)

    def write_payload(self, required_fields):
        """
        读取并校验写入 API 的签名参数。重复、缺失或签名错误都会拒绝请求。
        """
        payload = {}
        try:
            for key, values in self.request.query_arguments.items():
                if len(values) != 1:
                    raise ValueError('duplicate query argument')
                payload[key] = values[0].decode('utf-8')
        except (UnicodeDecodeError, ValueError):
            self.fail(400, 'bad request')
            return None

        allowed_fields = set(required_fields) | {'timestamp', 'signature'}
        if any(field not in payload or payload[field] == '' for field in required_fields):
            self.fail(400, 'bad request')
            return None
        if any(field not in allowed_fields for field in payload):
            self.fail(400, 'bad request')
            return None
        if not verify_signature(payload, API_SIGNATURE, API_SIGNATURE_TOLERANCE):
            self.fail(403, 'forbidden')
            return None
        return payload

    def read_authorized(self, api):
        if api not in ('random', 'proxies', 'all'):
            return True
        if API_ALLOW_UNAUTHENTICATED_READS:
            return True
        if not API_READ_KEY:
            return False
        provided = self.request.headers.get('X-API-Key', '')
        return hmac.compare_digest(provided, API_READ_KEY)

    def apply_write(self, payload, proxy):
        """
        原子拒绝落后于已接受写入的请求，防止捕获的旧请求覆盖新代理。
        """
        try:
            timestamp = int(payload['timestamp'])
        except (TypeError, ValueError):
            self.fail(400, 'bad request')
            return
        accepted = self.redis.write_if_fresh(
            payload['server'],
            proxy,
            timestamp,
            payload['signature']
        )
        if not accepted:
            self.fail(409, 'stale write')
            return
        self.write('ok')

    @staticmethod
    def proxy_address(ip, port):
        ip_object = ipaddress.ip_address(ip)
        if isinstance(ip_object, ipaddress.IPv6Address):
            ip = f'[{ip}]'
        if PROXY_USERNAME and PROXY_PASSWORD:
            return f'{PROXY_USERNAME}:{PROXY_PASSWORD}@{ip}:{port}'
        return f'{ip}:{port}'

    def update_proxy(self):
        """
        写入代理。代理认证凭据由服务端环境变量重建，避免通过 URL 传递密码。
        """
        payload = self.write_payload(('server', 'ip', 'port'))
        if payload is None:
            return
        try:
            port = int(payload['port'])
            if not 1 <= port <= 65535:
                raise ValueError('invalid port')
            proxy = self.proxy_address(payload['ip'], port)
        except ValueError:
            self.fail(400, 'bad request')
            return

        self.apply_write(payload, proxy)

    def remove_proxy(self):
        """
        删除代理。删除不存在的代理也按幂等成功处理。
        """
        payload = self.write_payload(('server',))
        if payload is None:
            return
        self.apply_write(payload, '')

    def get(self, api=''):
        """
        API 列表
        :param api:
        :return:
        """
        if api in ('api/update', 'update'):
            self.update_proxy()
            return
        if api in ('api/remove', 'remove'):
            self.remove_proxy()
            return
        if not self.read_authorized(api):
            self.fail(403, 'forbidden')
            return

        if not api:
            links = ['random', 'proxies', 'names', 'all', 'count']
            self.write('<h4>Welcome to ADSL Proxy API</h4>')
            for link in links:
                self.write('<a href=' + link + '>' + link + '</a><br>')
            return

        if api == 'random':
            result = self.redis.random()
            if result:
                self.write(result)
        elif api == 'names':
            result = self.redis.names()
            if result:
                self.write(json.dumps(result))
        elif api == 'proxies':
            result = self.redis.proxies()
            if result:
                self.write(json.dumps(result))
        elif api == 'all':
            result = self.redis.all()
            if result:
                self.write(json.dumps(result))
        elif api == 'count':
            self.write(str(self.redis.count()))


def serve(redis=None, port=SERVER_PORT, address=SERVER_HOST):
    if not redis:
        redis = RedisClient()
    application = Application([
        (r'/', Server, dict(redis=redis)),
        (r'/(.*)', Server, dict(redis=redis)),
    ])
    application.listen(port, address=address)
    logger.info(f'API listening on http://{address}:{port}')
    tornado.ioloop.IOLoop.instance().start()


if __name__ == '__main__':
    serve()
