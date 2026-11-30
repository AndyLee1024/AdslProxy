# coding=utf-8
import hashlib
import hmac
import time
from urllib.parse import urlencode


def signature_payload(payload, secret):
    """
    生成待签名内容：按 key 排序后的 key/value 拼接，再拼接共享密钥。
    """
    return ''.join(f'{key}{value}' for key, value in sorted(payload.items())) + secret


def generate_url_signature(payload, secret):
    """
    生成带 timestamp 和 signature 的查询字符串。
    """
    payload = dict(payload)
    payload['timestamp'] = int(time.time())
    payload['signature'] = hashlib.md5(signature_payload(payload, secret).encode('utf-8')).hexdigest()
    return urlencode(payload)


def verify_signature(payload, secret, max_age, now=None):
    """
    校验签名和 timestamp 新鲜度。payload 中的 signature 不参与签名。
    """
    if not secret:
        return False
    signature = payload.get('signature')
    if not signature:
        return False
    try:
        timestamp = int(payload.get('timestamp', ''))
    except (TypeError, ValueError):
        return False
    if now is None:
        now = time.time()
    if max_age > 0 and abs(now - timestamp) > max_age:
        return False

    signed_payload = {key: value for key, value in payload.items() if key != 'signature'}
    expected = hashlib.md5(signature_payload(signed_payload, secret).encode('utf-8')).hexdigest()
    return hmac.compare_digest(expected, str(signature))
