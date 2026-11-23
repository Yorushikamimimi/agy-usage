"""agy-usage: pure-local, read-only Antigravity usage and context CLI."""

__version__ = "1.0.0"

ALLOWED_FIELDS: tuple[str, ...] = (
    "step_index",
    "type",
    "status",
    "created_at",
    "model",
    "input_tokens",
    "cache_read_tokens",
    "output_tokens",
)

__all__ = ["ALLOWED_FIELDS", "__version__"]
