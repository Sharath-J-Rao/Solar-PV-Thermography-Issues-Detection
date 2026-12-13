"""Small framework-free host for services executed inside worker processes."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any


class HeadlessWorkerHost:
    """Provide application state and route-shaped decorators without an ASGI app.

    Worker execution handlers are composed from framework-independent runners.
    This host provides only the small application-state surface those runners need;
    it never constructs FastAPI or registers HTTP routes in a child process.
    """

    def __init__(self, version: str) -> None:
        self.state = SimpleNamespace()
        self.version = version

    @staticmethod
    def _identity_decorator(*args: Any, **kwargs: Any):
        """Accept FastAPI-style decorator arguments and return the callable."""
        if len(args) == 1 and callable(args[0]) and not kwargs:
            return args[0]

        def decorate(function):
            return function

        return decorate

    get = post = put = patch = delete = options = head = middleware = on_event = _identity_decorator

    @staticmethod
    def include_router(*args: Any, **kwargs: Any) -> None:
        """Ignore API routers because a worker never serves HTTP requests."""
        return None
