# coding=utf-8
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

        self.redis.set(payload['server'], proxy)
        self.write('ok')

    def remove_proxy(self):
        """
        删除代理。删除不存在的代理也按幂等成功处理。
        """
        payload = self.write_payload(('server',))
        if payload is None:
            return
        self.redis.remove(payload['server'])
        self.write('ok')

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
