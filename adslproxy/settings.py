# coding=utf-8
from environs import Env

env = Env()

# 拨号间隔，单位秒
DIAL_CYCLE = env.float('DIAL_CYCLE', 100)
# 拨号出错重试间隔
DIAL_ERROR_CYCLE = env.float('DIAL_ERROR_CYCLE', 5)
# 拨号失败重试间隔的指数退避倍数，第 n 次连续失败的间隔为 DIAL_ERROR_CYCLE * DIAL_ERROR_BACKOFF_FACTOR ** (n - 1)
DIAL_ERROR_BACKOFF_FACTOR = env.float('DIAL_ERROR_BACKOFF_FACTOR', 2)
# 拨号失败重试间隔上限
DIAL_ERROR_CYCLE_MAX = env.float('DIAL_ERROR_CYCLE_MAX', 300)
# 拨号失败重试间隔的随机抖动比例（正负百分比），避免多台机器同一时刻重拨
DIAL_ERROR_JITTER = env.float('DIAL_ERROR_JITTER', 0.1)
# 拨号命令
DIAL_BASH = env.str('DIAL_BASH', 'adsl-stop;adsl-start')
# 拨号命令超时时间
DIAL_TIMEOUT = env.float('DIAL_TIMEOUT', 60)
# 拨号网卡
DIAL_IFNAME = env.str('DIAL_IFNAME', 'ppp0')
# 等待拨号网卡获取 IP 的最长时间
DIAL_IP_TIMEOUT = env.float('DIAL_IP_TIMEOUT', 20)
# 拨号网卡 IP 轮询间隔
DIAL_IP_POLL_INTERVAL = env.float('DIAL_IP_POLL_INTERVAL', 0.5)
# 测试超时时间
TEST_TIMEOUT = env.float('TEST_TIMEOUT', 20)
# 等待代理可用的最长时间
PROXY_READY_TIMEOUT = env.float('PROXY_READY_TIMEOUT', 30)
# 单次代理可用性测试超时时间，默认继承 TEST_TIMEOUT
PROXY_TEST_TIMEOUT = env.float('PROXY_TEST_TIMEOUT', TEST_TIMEOUT)
# 代理可用性测试最多读取的响应体字节数
PROXY_TEST_MAX_BYTES = env.int('PROXY_TEST_MAX_BYTES', 65536)
# 代理可用性轮询间隔
PROXY_READY_INTERVAL = env.float('PROXY_READY_INTERVAL', 2)

# 客户端唯一标识
CLIENT_NAME = env.str('CLIENT_NAME', 'adsl1')

# Redis数据库IP
REDIS_HOST = env.str('REDIS_HOST', 'localhost')
# Redis数据库密码, 如无则填None
REDIS_PASSWORD = env.str('REDIS_PASSWORD', 'foobared')
# Redis数据库端口
REDIS_PORT = env.int('REDIS_PORT', 6379)
# 代理池键名
REDIS_KEY = env.str('REDIS_KEY', 'adsl')

# 测试URL
TEST_URL = env.str('TEST_URL', 'http://www.baidu.com')
# 测试最大失败次数
TEST_MAX_ERROR_COUNT = env.int('TEST_MAX_ERROR_COUNT', 10)
# 测试周期
TEST_CYCLE = env.int('TEST_CYCLE', 100)

# 服务器端口
SERVER_PORT = env.int('SERVER_PORT', 8425)
SERVER_HOST = env.str('SERVER_HOST', '0.0.0.0')

# 代理端口
PROXY_PORT = env.int('PROXY_PORT', 3128)
# 连接代理服务本身使用的协议；TLS 代理设为 https
PROXY_SCHEME = env.str('PROXY_SCHEME', 'http')
PROXY_USERNAME = env.str('PROXY_USERNAME', '')
PROXY_PASSWORD = env.str('PROXY_PASSWORD', '')

# 更新代理相关API参数
API_URL = env.str('API_URL', '')
API_SIGNATURE = env.str('API_SIGNATURE', '')
# API 签名 timestamp 允许的最大时间偏差
API_SIGNATURE_TOLERANCE = env.float('API_SIGNATURE_TOLERANCE', 300)
# API 请求超时时间
API_TIMEOUT = env.float('API_TIMEOUT', 5)
# API 请求失败重试次数
API_RETRY_ATTEMPTS = env.int('API_RETRY_ATTEMPTS', 3)
# API 请求失败重试间隔
API_RETRY_INTERVAL = env.float('API_RETRY_INTERVAL', 1)
# 代理读取 API 密钥，通过 X-API-Key 请求头传入
API_READ_KEY = env.str('API_READ_KEY', '')
# 是否允许未认证的代理读取 API（仅限可信网络）
API_ALLOW_UNAUTHENTICATED_READS = env.bool('API_ALLOW_UNAUTHENTICATED_READS', False)



