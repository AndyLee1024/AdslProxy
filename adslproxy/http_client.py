# coding=utf-8
import asyncio

import aiohttp


class HttpRequestError(Exception):
    pass


class HttpResponse(object):
    def __init__(self, status_code, body):
        self.status_code = status_code
        self.body = body
        self.text = body.decode('utf-8', errors='replace')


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


async def _get(url, timeout, proxy_url=None, max_bytes=None):
    timeout_config = aiohttp.ClientTimeout(total=timeout)
    async with aiohttp.ClientSession(timeout=timeout_config) as session:
        async with session.get(url, proxy=proxy_url) as response:
            body = await _read_body(response, max_bytes)
            return HttpResponse(response.status, body)


def _run_coroutine(coroutine):
    if hasattr(asyncio, 'run'):
        return asyncio.run(coroutine)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coroutine)
    finally:
        pending = asyncio.Task.all_tasks(loop)
        for task in pending:
            task.cancel()
        if pending:
            loop.run_until_complete(asyncio.gather(*pending, loop=loop, return_exceptions=True))
        loop.close()
        asyncio.set_event_loop(None)


def get_with_total_timeout(url, timeout, proxy_url=None, max_bytes=None):
    """
    执行 GET，并把 timeout 作为包含连接、重定向和响应体读取的总截止时间。
    """
    try:
        return _run_coroutine(_get(url, timeout, proxy_url=proxy_url, max_bytes=max_bytes))
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
        message = str(exc) or exc.__class__.__name__
        raise HttpRequestError(message) from exc
