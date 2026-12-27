import re  # 逐行注释：导入当前文件需要的模块。


class PrivacySanitizer:  # 逐行注释：定义 PrivacySanitizer 类。
    # 当前覆盖手机号、邮箱、身份证号等明显 PII；新增规则只需往 patterns 里补正则。
    patterns = [  # 逐行注释：设置或更新 patterns 的值。
        re.compile(r"1[3-9]\d{9}"),  # 逐行注释：调用 compile 完成当前操作。
        re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),  # 逐行注释：调用 compile 完成当前操作。
        re.compile(r"\b\d{17}[\dXx]\b"),  # 逐行注释：调用 compile 完成当前操作。
    ]  # 逐行注释：结束当前多行表达式。

    def sanitize(self, text: str) -> str:  # 逐行注释：定义函数 sanitize。
        # 返回给模型或短期记忆前统一替换，避免敏感信息进入 prompt 和 Redis。
        sanitized = text or ""  # 逐行注释：设置或更新 sanitized 的值。
        for pattern in self.patterns:  # 逐行注释：遍历集合并逐项处理。
            sanitized = pattern.sub("[已脱敏]", sanitized)  # 逐行注释：设置或更新 sanitized 的值。
        return sanitized  # 逐行注释：返回当前计算结果。
