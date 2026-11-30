## 拨号主机设置

首先配置好代理，如使用 Squid，运行在 3128 端口，并设置好用户名和密码。

配置好代理之后，即可使用本工具定时拨号，并将有效代理上报到外部代理池写入 API。

### 安装 ADSLProxy

```
pip3 install -U adslproxy
```

### 设置环境变量

```
# Redis 数据库地址、端口和密码（仅运行 serve/checker 时需要）
export REDIS_HOST=
export REDIS_PORT=
export REDIS_PASSWORD=
# 拨号云主机配置的代理端口
export PROXY_PORT=
# 拨号云主机的代理用户名，无认证则留空
export PROXY_USERNAME=
# 拨号云主机配置的代理密码，无认证则留空
export PROXY_PASSWORD=
# 外部代理池写入 API 地址和签名密钥（建议 HTTPS；不是 adslproxy serve 的只读 API）
export API_URL=
export API_SIGNATURE=
```

### 拨号效率参数

以下参数均有默认值，通常只需要调整 `DIAL_CYCLE`：

| 环境变量 | 默认值 | 说明 |
| --- | ---: | --- |
| `DIAL_CYCLE` | 100 | 成功拨号时，两次拨号开始时间的间隔（秒） |
| `DIAL_ERROR_CYCLE` | 5 | 拨号失败后的重试间隔（秒） |
| `DIAL_TIMEOUT` | 60 | 拨号命令最长执行时间（秒） |
| `DIAL_IP_TIMEOUT` | 20 | 等待拨号网卡获取 IP 的最长时间（秒） |
| `DIAL_IP_POLL_INTERVAL` | 0.5 | 拨号网卡 IP 轮询间隔（秒） |
| `PROXY_READY_TIMEOUT` | 30 | 等待代理可用的最长时间（秒） |
| `PROXY_TEST_TIMEOUT` | 20 | 单次代理可用性测试超时时间（秒），默认继承 `TEST_TIMEOUT` |
| `PROXY_TEST_MAX_BYTES` | 65536 | 单次代理可用性测试最多读取的响应体字节数 |
| `PROXY_READY_INTERVAL` | 2 | 代理可用性轮询间隔（秒） |
| `API_TIMEOUT` | 5 | 代理池 API 请求超时时间（秒） |
| `API_RETRY_ATTEMPTS` | 3 | 代理池 API 请求总尝试次数 |
| `API_RETRY_INTERVAL` | 1 | 代理池 API 请求重试间隔（秒） |

拨号成功后会立即开始检测代理可用性，代理就绪后马上上报，不再固定等待 10 秒；成功的拨号周期也不会重复休眠两次 `DIAL_CYCLE`。

### 执行

```
adslproxy send
```

运行结果：

运行结果：

```
2020-04-13 01:39:30.811 | INFO     | adslproxy.sender.sender:loop:90 - Starting dial...
2020-04-13 01:39:30.812 | INFO     | adslproxy.sender.sender:run:99 - Dial Started, Remove Proxy
2020-04-13 01:39:30.812 | INFO     | adslproxy.sender.sender:remove_proxy:62 - Removing adsl1...
2020-04-13 01:39:30.893 | INFO     | adslproxy.sender.sender:remove_proxy:69 - Removed adsl1 successfully
2020-04-13 01:39:37.034 | INFO     | adslproxy.sender.sender:run:108 - Get New IP 113.128.9.239
2020-04-13 01:39:42.221 | INFO     | adslproxy.sender.sender:run:117 - Valid proxy 113.128.9.239:3389
2020-04-13 01:39:42.458 | INFO     | adslproxy.sender.sender:set_proxy:82 - Successfully Set Proxy
2020-04-13 01:43:02.560 | INFO     | adslproxy.sender.sender:loop:90 - Starting dial...
2020-04-13 01:43:02.561 | INFO     | adslproxy.sender.sender:run:99 - Dial Started, Remove Proxy
2020-04-13 01:43:02.561 | INFO     | adslproxy.sender.sender:remove_proxy:62 - Removing adsl1...
2020-04-13 01:43:02.630 | INFO     | adslproxy.sender.sender:remove_proxy:69 - Removed adsl1 successfully
2020-04-13 01:43:08.770 | INFO     | adslproxy.sender.sender:run:108 - Get New IP 113.128.31.230
2020-04-13 01:43:13.955 | INFO     | adslproxy.sender.sender:run:117 - Valid proxy 113.128.31.230:3389
2020-04-13 01:43:14.037 | INFO     | adslproxy.sender.sender:set_proxy:82 - Successfully Set Proxy
2020-04-13 01:46:34.216 | INFO     | adslproxy.sender.sender:loop:90 - Starting dial...
2020-04-13 01:46:34.217 | INFO     | adslproxy.sender.sender:run:99 - Dial Started, Remove Proxy
2020-04-13 01:46:34.217 | INFO     | adslproxy.sender.sender:remove_proxy:62 - Removing adsl1...
2020-04-13 01:46:34.298 | INFO     | adslproxy.sender.sender:remove_proxy:69 - Removed adsl1 successfully
```

此时有效代理就会发送到 Redis。

