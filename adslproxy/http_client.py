# coding=utf-8
import asyncio
import concurrent.futures
import os
import ssl
import threading
import time

import aiohttp

try:
    import uvloop
except ImportError:
    uvloop = None


class HttpRequestError(Exception):
    pass


class HttpResponse(object):
    def __init__(self, status_code, body):
        self.status_code = status_code
        self.body = body
        self.text = body.decode('utf-8', errors='replace')


_loop = None
_loop_thread = None
_loop_lock = threading.Lock()


async def _read_body(response, max_bytes):
    if max_bytes is None:
        return await response.read()
    remaining = max(1, max_bytes)
    chunks = []
    while remaining > 0:
        chunk = await response.content.read(remaining)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b''.join(chunks)


async def _get(url, timeout, proxy_url=None, max_bytes=None, ssl_context=None, started_at=None):
    effective_timeout = timeout
    if timeout is not None and started_at is not None:
        effective_timeout = max(0.001, timeout - (time.monotonic() - started_at))
    timeout_config = aiohttp.ClientTimeout(total=effective_timeout)
    async with aiohttp.ClientSession(
            timeout=timeout_config,
            trust_env=proxy_url is None) as session:
        request_kwargs = {'proxy': proxy_url}
        if ssl_context is not None:
            request_kwargs['ssl'] = ssl_context
        async with session.get(url, **request_kwargs) as response:
            body = await _read_body(response, max_bytes)
            return HttpResponse(response.status, body)


def _new_event_loop():
    if uvloop is not None:
        return uvloop.new_event_loop()
    return asyncio.new_event_loop()


def _loop_main(loop, started):
    asyncio.set_event_loop(loop)
    started.set()
    loop.run_forever()


def _get_loop():
    global _loop, _loop_thread
    with _loop_lock:
        if _loop is not None and _loop_thread is not None and _loop_thread.is_alive():
            return _loop
        loop = _new_event_loop()
        started = threading.Event()
        thread = threading.Thread(target=_loop_main, args=(loop, started), daemon=True)
        thread.start()
        started.wait(5)
        _loop = loop
        _loop_thread = thread
        return loop


def _run_coroutine(coroutine, timeout):
    loop = _get_loop()
    future = asyncio.run_coroutine_threadsafe(coroutine, loop)
    try:
        if timeout is None:
            return future.result()
        # aiohttp 的 total timeout 在事件循环内按原截止时间失效；外层只作为调度异常的兜底，
        # 留出很小余量以便读取并传播内层异常，避免并发 future 与内部 timeout 同时到期。
        guard_timeout = timeout + min(1, max(0.05, timeout * 0.1))
        return future.result(timeout=guard_timeout)
    except concurrent.futures.TimeoutError:
        future.cancel()

        def consume_result(done_future):
            try:
                done_future.result()
            except BaseException:
                pass

        future.add_done_callback(consume_result)
        raise


def _ssl_context():
    cafile = os.environ.get('REQUESTS_CA_BUNDLE') or os.environ.get('CURL_CA_BUNDLE')
    if not cafile:
        return None
    return ssl.create_default_context(cafile=cafile)


def get_with_total_timeout(url, timeout, proxy_url=None, max_bytes=None):
    """
    执行 GET，并把 timeout 作为包含 DNS、连接、重定向和响应体读取的总截止时间。
    """
    started_at = time.monotonic()
    try:
        coroutine = _get(
            url,
            timeout,
            proxy_url=proxy_url,
            max_bytes=max_bytes,
            ssl_context=_ssl_context(),
            started_at=started_at
        )
        return _run_coroutine(coroutine, timeout)
    except (aiohttp.ClientError, asyncio.TimeoutError, concurrent.futures.TimeoutError,
            OSError, ValueError) as exc:
        message = str(exc) or exc.__class__.__name__
        raise HttpRequestError(message) from exc
