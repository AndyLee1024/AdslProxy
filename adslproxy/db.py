# coding=utf-8
import redis
import random
from adslproxy.settings import *


class RedisClient(object):
    def __init__(self, host=REDIS_HOST, port=REDIS_PORT, password=REDIS_PASSWORD, redis_key=REDIS_KEY):
        """
        初始化Redis连接
        :param host: Redis 地址
        :param port: Redis 端口
        :param password: Redis 密码
        :param redis_key: Redis 哈希表名
        """
        self.db = redis.StrictRedis(host=host, port=port, password=password, decode_responses=True)
        self.redis_key = redis_key
        self.write_if_fresh_script = self.db.register_script("""
local current = redis.call('HGET', KEYS[2], ARGV[1])
if current then
  local separator = string.find(current, ':', 1, true)
  if not separator then
    return 0
  end
  local current_timestamp = tonumber(string.sub(current, 1, separator - 1))
  local current_signature = string.sub(current, separator + 1)
  local incoming_timestamp = tonumber(ARGV[2])
  if not current_timestamp or incoming_timestamp < current_timestamp or
      (incoming_timestamp == current_timestamp and ARGV[3] ~= current_signature) then
    return 0
  end
end
if ARGV[4] == '' then
  redis.call('HDEL', KEYS[1], ARGV[1])
else
  redis.call('HSET', KEYS[1], ARGV[1], ARGV[4])
end
redis.call('HSET', KEYS[2], ARGV[1], ARGV[2] .. ':' .. ARGV[3])
return 1
""")

    def write_if_fresh(self, name, proxy, timestamp, signature):
        """
        仅在请求不落后于已接受的写入时原子写入代理或删除代理。
        proxy 为空字符串表示删除。
        """
        return bool(self.write_if_fresh_script(
            keys=[self.redis_key, self.redis_key + ':write-state'],
            args=[name, str(timestamp), signature, proxy]
        ))

    def set(self, name, proxy):
        """
        设置代理
        :param name: 主机名称
        :param proxy: 代理
        :return: 设置结果
        """
        return self.db.hset(self.redis_key, name, proxy)

    def get(self, name):
        """
        获取代理
        :param name: 主机名称
        :return: 代理
        """
        return self.db.hget(self.redis_key, name)

    def count(self):
        """
        获取代理总数
        :return: 代理总数
        """
        return self.db.hlen(self.redis_key)

    def remove(self, name):
        """
        删除代理
        :param name: 主机名称
        :return: 删除结果
        """
        return self.db.hdel(self.redis_key, name)

    def names(self):
        """
        获取主机名称列表
        :return: 获取主机名称列表
        """
        return self.db.hkeys(self.redis_key)

    def proxies(self):
        """
        获取代理列表
        :return: 代理列表
        """
        return self.db.hvals(self.redis_key)

    def random(self):
        """
        随机获取代理
        :return:
        """
        proxies = self.proxies()
        return random.choice(proxies)

    def all(self):
        """
        获取字典
        :return:
        """
        return self.db.hgetall(self.redis_key)

    def close(self):
        """
        关闭 Redis 连接
        :return:
        """
        del self.db
