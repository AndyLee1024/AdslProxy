## 拨号主机设置

首先配置好代理，如使用 Squid，运行在 3128 端口，并设置好用户名和密码。

配置好代理之后，即可使用本工具定时拨号，并将有效代理上报到代理池写入 API。写入 API 可以使用本项目自带的 `adslproxy serve`，也可以使用兼容的外部服务。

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
# 拨号云主机配置的代理端口和代理服务协议（TLS 代理使用 https）
export PROXY_PORT=
export PROXY_SCHEME=http
# 拨号云主机的代理用户名，无认证则留空
export PROXY_USERNAME=
# 拨号云主机配置的代理密码，无认证则留空
export PROXY_PASSWORD=
# 代理池写入 API 地址和签名密钥（可指向 adslproxy serve 或兼容外部 API）
export API_URL=
export API_SIGNATURE=
# serve 读取完整代理时要求的 X-API-Key；仅在可信网络运行时才允许设为 true
export API_READ_KEY=
export API_ALLOW_UNAUTHENTICATED_READS=false
```

### 写入 API 拓扑

使用内置服务时，在能访问 Redis 的机器上运行 `adslproxy serve`，并将拨号主机的 `API_URL` 指向该服务，例如 `http://<server>:8425`（生产环境建议通过 HTTPS 反向代理暴露）。拨号主机和服务端必须配置相同的 `API_SIGNATURE`；服务端会校验签名的参数、timestamp 新鲜度和 IP/端口格式，然后用 Redis 原子操作拒绝过期或重放的旧写入，再写入 Redis。`API_SIGNATURE` 为空时写入请求会被拒绝。

如果代理启用了用户名和密码认证，运行 `adslproxy serve` 的机器也要配置相同的 `PROXY_USERNAME` 和 `PROXY_PASSWORD`。服务端会在本机重建 `user:password@ip:port` 形式的代理，避免把代理密码放到 URL 中传输。

读取完整代理（`random`、`proxies`、`all`）默认需要在请求头携带 `X-API-Key: $API_READ_KEY`，避免代理密码被未认证访问者获取；只有在可信内网或上游已有认证时，才应设置 `API_ALLOW_UNAUTHENTICATED_READS=true`。

也可以使用兼容的外部写入 API。该 API 需要接收带签名的 GET 请求：`/api/update` 参数为 `server`、`ip`、`port`、`timestamp`、`signature`，`/api/remove` 参数为 `server`、`timestamp`、`signature`；签名内容是除 `signature` 外按 key 排序后的 key/value 拼接，再拼接 `API_SIGNATURE`，取 MD5 十六进制摘要。内置服务端会拒绝缺少或额外携带参数的写入请求；`update` 成功时返回 HTTP 200 且正文为 `ok`。为兼容已有外部服务，sender 只要求 `remove` 返回 HTTP 200，不强制正文为 `ok`。

Docker Compose 和 Kubernetes 示例都预留了 `API_SIGNATURE`、`API_READ_KEY`、`PROXY_USERNAME`、`PROXY_PASSWORD` 配置入口；Kubernetes 使用名为 `adslproxy-api` 的 Secret，键分别为 `signature`、`read-key`、`proxy-username`、`proxy-password`。

### 拨号效率参数

以下参数均有默认值，通常只需要调整 `DIAL_CYCLE`：

| 环境变量 | 默认值 | 说明 |
| --- | ---: | --- |
| `DIAL_CYCLE` | 100 | 成功拨号时，两次拨号开始时间的间隔（秒） |
| `DIAL_ERROR_CYCLE` | 5 | 拨号失败后的基础重试间隔（秒） |
| `DIAL_ERROR_BACKOFF_FACTOR` | 2 | 拨号连续失败时重试间隔的指数退避倍数：第 n 次连续失败的间隔为 `DIAL_ERROR_CYCLE × DIAL_ERROR_BACKOFF_FACTOR^(n-1)`，拨号成功后计数清零 |
| `DIAL_ERROR_CYCLE_MAX` | 300 | 拨号失败重试间隔的上限（秒） |
| `DIAL_ERROR_JITTER` | 0.1 | 拨号失败重试间隔的随机抖动比例（±，如 0.1 表示 ±10%），避免多台机器同一时刻重拨 |
| `DIAL_TIMEOUT` | 60 | 拨号命令最长执行时间（秒） |
| `DIAL_IP_TIMEOUT` | 20 | 等待拨号网卡获取 IP 的最长时间（秒） |
| `DIAL_IP_POLL_INTERVAL` | 0.5 | 拨号网卡 IP 轮询间隔（秒） |
| `PROXY_READY_TIMEOUT` | 30 | 等待代理可用的最长时间（秒） |
| `PROXY_TEST_TIMEOUT` | 20 | 单次代理可用性测试的总截止时间（秒），默认继承 `TEST_TIMEOUT` |
| `PROXY_TEST_MAX_BYTES` | 65536 | 单次代理可用性测试最多读取的响应体字节数 |
| `PROXY_READY_INTERVAL` | 2 | 代理可用性轮询间隔（秒） |
| `PROXY_SCHEME` | http | 连接代理服务本身使用的协议；TLS 代理设为 `https`（依赖 uvloop 或 Python 3.11+ 的 TLS-in-TLS 支持） |
| `API_TIMEOUT` | 5 | 代理池 API 单次请求总截止时间（秒），包含连接和响应体读取 |
| `API_SIGNATURE_TOLERANCE` | 300 | 写入 API 签名 timestamp 允许的最大时间偏差（秒） |
| `API_RETRY_ATTEMPTS` | 3 | 代理池 API 请求总尝试次数 |
| `API_RETRY_INTERVAL` | 1 | 代理池 API 请求重试间隔（秒） |
| `API_READ_KEY` | 空 | 读取完整代理时要求的 `X-API-Key`；为空则拒绝未认证读取 |
| `API_ALLOW_UNAUTHENTICATED_READS` | false | 是否允许未认证读取完整代理，仅限可信网络 |

拨号成功后会立即开始检测代理可用性，代理就绪后马上上报，不再固定等待 10 秒；成功的拨号周期也不会重复休眠两次 `DIAL_CYCLE`。

### 执行

```
adslproxy send
```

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

此时有效代理已经上报到 `API_URL` 对应的写入服务。如果该地址指向 `adslproxy serve`，服务端会直接写入 Redis，之后可以通过 `random`、`proxies`、`all` 等读取 API 或 checker 使用这些代理。

