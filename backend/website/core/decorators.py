import inspect
from contextvars import ContextVar
from functools import wraps


_metric_labels: ContextVar[dict[str, str]] = ContextVar("metric_labels", default={})


def get_metric_labels() -> dict[str, str]:
    """Return a copy of the labels attached to the active view invocation."""
    return _metric_labels.get().copy()


def metric_labels(**labels):
    """Attach low-cardinality Prometheus label values to a view invocation."""
    normalized = {name: str(value) for name, value in labels.items()}

    def decorator(view_func):
        if inspect.iscoroutinefunction(view_func):
            @wraps(view_func)
            async def async_wrapped_view(*args, **kwargs):
                token = _metric_labels.set({**_metric_labels.get(), **normalized})
                try:
                    return await view_func(*args, **kwargs)
                finally:
                    _metric_labels.reset(token)

            async_wrapped_view.metric_labels = normalized
            return async_wrapped_view

        @wraps(view_func)
        def wrapped_view(*args, **kwargs):
            token = _metric_labels.set({**_metric_labels.get(), **normalized})
            try:
                return view_func(*args, **kwargs)
            finally:
                _metric_labels.reset(token)

        wrapped_view.metric_labels = normalized
        return wrapped_view

    return decorator


def no_gzip(view_func):
    """Prevent GZipMiddleware from compressing a streaming response."""
    @wraps(view_func)
    def wrapped_view(request, *args, **kwargs):
        request.META["HTTP_ACCEPT_ENCODING"] = "identity"
        return view_func(request, *args, **kwargs)
    return wrapped_view


def disable_common_errors(view_func):
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        setattr(wrapper, "disable_common_errors", True)
        return view_func(*args, **kwargs)
    return wrapper
