# -*- coding: utf-8 -*-
import time
import hmac
import hashlib
import base64
import urllib.parse
import requests
import logging

from src.config import Config
from src.formatters import chunk_content_by_max_bytes, strip_hidden_markdown_metadata  # <-- 引入项目内置的切片器

logger = logging.getLogger(__name__)


def _failure_reason(result: dict) -> str:
    """Only return fixed categories. API messages can contain private values."""
    message = str(result.get("errmsg", "")).lower()
    for markers, hint in (
        (("keyword", "关键词", "关键字"), "请核对机器人自定义关键词 DINGTALK_WEBHOOK_KEYWORD。"),
        (("sign not match", "signature", "签名", "timestamp"), "请核对机器人签名密钥和时间。"),
        (("ip not", "ip address", "ip白名单", "ip 地址"), "请核对机器人 IP 白名单。"),
        (("token", "机器人不存在"), "请核对机器人地址和启用状态。"),
    ):
        if any(marker in message for marker in markers):
            return hint
    return "请检查机器人设置和调用限制。"


class DingtalkSender:
    def __init__(self, config: Config):
        self.webhook_url = config.dingtalk_webhook_url
        self.secret = config.dingtalk_secret
        keyword = getattr(config, "dingtalk_webhook_keyword", None)
        self.keyword = keyword.strip() if isinstance(keyword, str) else ""
        self.last_error = ""

    def send_to_dingtalk(self, content: str, title: str = "", timeout_seconds: int = 10) -> bool:
        """发送 Markdown 消息到钉钉群 (Send DingTalk Markdown message)"""
        self.last_error = ""
        if not self.webhook_url:
            self.last_error = "未配置机器人地址。"
            return False
        if len(self.keyword) > 64 or len(self.keyword.splitlines()) > 1:
            self.last_error = "请提供一个不超过 64 个字符的单行机器人关键词。"
            return False
        sanitized_content = strip_hidden_markdown_metadata(content).strip()
        if not sanitized_content:
            self.last_error = "消息内容为空。"
            return False

        # 1. 签名逻辑 (Security Signature)
        if self.secret:
            timestamp = str(round(time.time() * 1000))
            secret_enc = self.secret.encode('utf-8')
            string_to_sign = f'{timestamp}\n{self.secret}'
            string_to_sign_enc = string_to_sign.encode('utf-8')
            hmac_code = hmac.new(secret_enc, string_to_sign_enc, digestmod=hashlib.sha256).digest()
            sign = urllib.parse.quote_plus(base64.b64encode(hmac_code))
            
            if "?" in self.webhook_url:
                url = f"{self.webhook_url}&timestamp={timestamp}&sign={sign}"
            else:
                url = f"{self.webhook_url}?timestamp={timestamp}&sign={sign}"
        else:
            url = self.webhook_url

        # 2. 限制标题长度，防止极端长标题吃掉过多 JSON 字节预算
        if self.keyword:
            title = f"【{self.keyword}】{title or ''}"
        safe_title = (title[:100] + "...") if title and len(title) > 100 else title

        # 3. 切片逻辑 (Chunking for DingTalk's 20,000 byte limit)
        # 预留 1000 bytes 的安全预算，用于 JSON 结构、标题和分页后缀的额外开销
        safe_max_bytes = 19000
        chunks = chunk_content_by_max_bytes(sanitized_content, max_bytes=safe_max_bytes)
        if not chunks:
            self.last_error = "消息内容为空。"
            return False

        for index, chunk in enumerate(chunks):
            text = f"### {safe_title}\n\n{chunk}" if safe_title and (index == 0 or self.keyword) else chunk
            
            display_title = safe_title or "通知 (Notification)"
            if len(chunks) > 1:
                display_title = f"{display_title} ({index + 1}/{len(chunks)})"
            
            payload = {
                "msgtype": "markdown",
                "markdown": {
                    "title": display_title,
                    "text": text
                }
            }
            headers = {'Content-Type': 'application/json'}

            # 4. 发送请求
            try:
                response = requests.post(url, json=payload, headers=headers, timeout=timeout_seconds)
                response.raise_for_status()
                
                result = response.json()
                if result.get("errcode") == 0:
                    logger.info(f"钉钉消息分段 {index + 1} 发送成功 (Chunk {index + 1} sent successfully)")
                else:
                    self.last_error = _failure_reason(result)
                    logger.error("钉钉消息分段 %d 发送失败。%s", index + 1, self.last_error)
                    return False
            except Exception:
                self.last_error = "网络、HTTP 请求或响应解析异常。"
                logger.error("钉钉消息分段 %d 发送异常。%s", index + 1, self.last_error)
                return False
            
            if len(chunks) > 1 and index < len(chunks) - 1:
                time.sleep(0.5)

        return True
