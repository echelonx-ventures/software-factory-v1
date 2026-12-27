"""
Everything an operator configures in the admin panel instead of in code.

Shared by the API and the worker, so it only needs the standard library and
``cryptography`` (``signin`` also needs httpx and is used by the API alone).
"""
