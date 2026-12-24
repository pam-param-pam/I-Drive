from prometheus_client import Counter, REGISTRY
from prometheus_client.registry import DuplicateTimeseries

from website.core.decorators import get_metric_labels


def _counter(name: str, documentation: str, labels: tuple[str, ...] = ()) -> Counter:
    registry_name = name.removesuffix("_total")
    existing = REGISTRY._names_to_collectors.get(registry_name)
    if existing is not None:
        return existing

    try:
        return Counter(name, documentation, labelnames=labels)
    except DuplicateTimeseries:
        return REGISTRY._names_to_collectors[registry_name]


STREAMED_BYTES = _counter(
    "idrive_streamed_bytes_total",
    "Number of bytes returned by media stream views.",
    labels=("endpoint_type",),
)

def record_stream_response(response) -> None:
    """Count response bytes without consuming streaming responses early."""
    counter = STREAMED_BYTES.labels(
        endpoint_type=get_metric_labels().get("endpoint_type", "unlabelled")
    )

    if not response.streaming:
        counter.inc(len(response.content))
        return

    content = response.streaming_content

    if response.is_async:
        async def counted_content():
            async for chunk in content:
                counter.inc(len(chunk))
                yield chunk
    else:
        def counted_content():
            for chunk in content:
                counter.inc(len(chunk))
                yield chunk

    response.streaming_content = counted_content()
