"""Token-bucket rate limiter per tool (settings.web_rate_limit_per_min). Owner: B (EdwardHuang777).

When the bucket is empty the tool returns ToolError(error='rate_limited', retry_after_s=...).
"""
