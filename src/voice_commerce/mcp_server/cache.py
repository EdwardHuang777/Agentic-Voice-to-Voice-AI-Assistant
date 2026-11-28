"""TTL cache for web.search (settings.web_cache_ttl_s, 60–300 s). Owner: B.

Key = normalized (query, max_results, mode). A hit returns the stored output with cached=True.
"""
