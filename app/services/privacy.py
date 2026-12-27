import re


class PrivacySanitizer:
    # 当前覆盖手机号、邮箱、身份证号等明显 PII；新增规则只需往 patterns 里补正则。
    patterns = [
        re.compile(r"1[3-9]\d{9}"),
        re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
        re.compile(r"\b\d{17}[\dXx]\b"),
    ]

    def sanitize(self, text: str) -> str:
        # 返回给模型或短期记忆前统一替换，避免敏感信息进入 prompt 和 Redis。
        sanitized = text or ""
        for pattern in self.patterns:
            sanitized = pattern.sub("[已脱敏]", sanitized)
        return sanitized
