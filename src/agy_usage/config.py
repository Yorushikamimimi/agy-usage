"""Local configuration, reference pricing, thresholds, and alias management."""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

DEFAULT_DATA_DIR = Path.home() / ".gemini" / "antigravity" / "brain"
DEFAULT_CONFIG_PATH = Path.home() / ".config" / "agy-usage" / "config.json"
FORBIDDEN_WRITE_ROOT = Path.home() / ".gemini" / "antigravity"


@dataclass(slots=True)
class Thresholds:
    """Alert thresholds adapted for Pro subscription quota efficiency."""

    cache_miss_min_context: int = 30_000
    cache_miss_max_hit_rate: float = 0.60
    context_warn: int = 150_000
    context_high: int = 250_000
    personal_5h_budget_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class ModelPrice:
    """Offline reference API equivalent rates in USD per 1M tokens."""

    uncached_input_per_1m: float
    cache_read_per_1m: float
    output_per_1m: float


DEFAULT_PRICING: dict[str, ModelPrice] = {
    "_default": ModelPrice(
        uncached_input_per_1m=1.25,
        cache_read_per_1m=0.125,
        output_per_1m=5.0,
    ),
    "gemini-4-neon-high": ModelPrice(
        uncached_input_per_1m=2.0,
        cache_read_per_1m=0.2,
        output_per_1m=12.0,
    ),
    "gemini-4-neon-medium": ModelPrice(
        uncached_input_per_1m=1.25,
        cache_read_per_1m=0.125,
        output_per_1m=5.0,
    ),
    "gemini-4-neon-low": ModelPrice(
        uncached_input_per_1m=0.5,
        cache_read_per_1m=0.05,
        output_per_1m=2.0,
    ),
    "gemini-2.5-pro": ModelPrice(
        uncached_input_per_1m=1.25,
        cache_read_per_1m=0.125,
        output_per_1m=10.0,
    ),
    "gemini-2.5-flash": ModelPrice(
        uncached_input_per_1m=0.30,
        cache_read_per_1m=0.03,
        output_per_1m=2.50,
    ),
    "claude-sonnet": ModelPrice(
        uncached_input_per_1m=3.0,
        cache_read_per_1m=0.30,
        output_per_1m=15.0,
    ),
    "claude-opus": ModelPrice(
        uncached_input_per_1m=15.0,
        cache_read_per_1m=1.50,
        output_per_1m=75.0,
    ),
}


DEFAULT_MODEL_CONTEXT_WINDOWS: dict[str, int] = {
    "gemini-4-neon": 512_000,
    "gemini-4-hydrogen": 1_000_000,
    "gemini-4-carbon": 1_000_000,
    "gemini-4-argon": 1_000_000,
    "gemini-2.5-pro": 1_000_000,
    "gemini-2.5-flash": 1_000_000,
    "claude-sonnet": 200_000,
    "claude-opus": 200_000,
}


@dataclass(slots=True)
class AppConfig:
    """Top-level local configuration."""

    thresholds: Thresholds = field(default_factory=Thresholds)
    pricing: dict[str, ModelPrice] = field(default_factory=lambda: dict(DEFAULT_PRICING))
    aliases: dict[str, str] = field(default_factory=dict)
    model_context_windows: dict[str, int] = field(
        default_factory=lambda: dict(DEFAULT_MODEL_CONTEXT_WINDOWS)
    )


def default_config() -> AppConfig:
    """Return a fresh copy of the default configuration."""
    return AppConfig(
        thresholds=Thresholds(),
        pricing=dict(DEFAULT_PRICING),
        aliases={},
        model_context_windows=dict(DEFAULT_MODEL_CONTEXT_WINDOWS),
    )


def _to_float(val: object, fallback: float) -> float:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return max(0.0, float(val))
    return fallback


def _to_int(val: object, fallback: int) -> int:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return max(0, int(val))
    return fallback


def _merge_thresholds(raw: object, base: Thresholds) -> Thresholds:
    if not isinstance(raw, dict):
        return base
    budget_raw = raw.get("personal_5h_budget_tokens")
    budget_tokens = base.personal_5h_budget_tokens
    if (
        isinstance(budget_raw, (int, float))
        and not isinstance(budget_raw, bool)
        and math.isfinite(float(budget_raw))
        and int(budget_raw) > 0
    ):
        budget_tokens = int(budget_raw)
    return Thresholds(
        cache_miss_min_context=_to_int(raw.get("cache_miss_min_context"), base.cache_miss_min_context),
        cache_miss_max_hit_rate=min(
            1.0,
            _to_float(raw.get("cache_miss_max_hit_rate"), base.cache_miss_max_hit_rate),
        ),
        context_warn=_to_int(raw.get("context_warn"), base.context_warn),
        context_high=_to_int(raw.get("context_high"), base.context_high),
        personal_5h_budget_tokens=budget_tokens,
    )


def _merge_pricing(raw: object, base: dict[str, ModelPrice]) -> dict[str, ModelPrice]:
    merged = dict(base)
    if not isinstance(raw, dict):
        return merged
    fallback = merged["_default"]
    for key, entry in raw.items():
        if not isinstance(key, str) or not key.strip() or not isinstance(entry, dict):
            continue
        k = key.strip()
        prev = merged.get(k, fallback)
        merged[k] = ModelPrice(
            uncached_input_per_1m=_to_float(entry.get("uncached_input_per_1m"), prev.uncached_input_per_1m),
            cache_read_per_1m=_to_float(entry.get("cache_read_per_1m"), prev.cache_read_per_1m),
            output_per_1m=_to_float(entry.get("output_per_1m"), prev.output_per_1m),
        )
    return merged


def _merge_aliases(raw: object) -> dict[str, str]:
    aliases: dict[str, str] = {}
    if not isinstance(raw, dict):
        return aliases
    for k, v in raw.items():
        if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip():
            aliases[k.strip()] = v.strip()
    return aliases


def _merge_model_context_windows(raw: object, base: dict[str, int]) -> dict[str, int]:
    merged = dict(base)
    if not isinstance(raw, dict):
        return merged
    for key, val in raw.items():
        if not isinstance(key, str) or not key.strip():
            continue
        if (
            isinstance(val, (int, float))
            and not isinstance(val, bool)
            and math.isfinite(float(val))
        ):
            int_val = int(val)
            if int_val > 0:
                merged[key.strip()] = int_val
    return merged


def load_config(config_path: Path | None = None) -> AppConfig:
    """Load local config if present, otherwise return defaults without writing."""
    target = (config_path or DEFAULT_CONFIG_PATH).expanduser()
    cfg = default_config()
    if not target.is_file():
        return cfg

    raw = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return cfg

    cfg.thresholds = _merge_thresholds(raw.get("thresholds"), cfg.thresholds)
    cfg.pricing = _merge_pricing(raw.get("pricing"), cfg.pricing)
    cfg.aliases = _merge_aliases(raw.get("aliases"))
    cfg.model_context_windows = _merge_model_context_windows(
        raw.get("model_context_windows"), cfg.model_context_windows
    )
    return cfg


def _assert_safe_write_path(target: Path) -> Path:
    resolved = target.expanduser().resolve()
    forbidden = FORBIDDEN_WRITE_ROOT.expanduser().resolve()
    if resolved == forbidden or forbidden in resolved.parents:
        raise ValueError(
            f"Refusing to write inside read-only Antigravity directory: {resolved}"
        )
    return resolved


def config_to_dict(cfg: AppConfig) -> dict[str, object]:
    """Serialize AppConfig into a plain JSON-compatible dict."""
    return {
        "thresholds": asdict(cfg.thresholds),
        "pricing": {k: asdict(v) for k, v in cfg.pricing.items()},
        "aliases": dict(cfg.aliases),
        "model_context_windows": dict(cfg.model_context_windows),
    }


def save_config(cfg: AppConfig, config_path: Path | None = None) -> Path:
    """Write configuration JSON to disk, guarding against writing to source logs."""
    target = _assert_safe_write_path(config_path or DEFAULT_CONFIG_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(config_to_dict(cfg), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def init_config(config_path: Path | None = None, force: bool = False) -> tuple[Path, bool]:
    """Create default config file if absent (or overwrite when force=True)."""
    target = (config_path or DEFAULT_CONFIG_PATH).expanduser()
    if target.exists() and not force:
        return target.resolve(), False
    written_path = save_config(default_config(), target)
    return written_path, True


def _lookup_exact_or_prefix(
    key_name: str, items: dict[str, object]
) -> object | None:
    """Resolve item by exact case-insensitive match then longest prefix."""
    normalized = (key_name or "").strip().lower()
    if not normalized or normalized == "unknown" or not items:
        return None
    if normalized in items:
        return items[normalized]

    best_key = ""
    for candidate in items:
        if normalized.startswith(candidate) and len(candidate) > len(best_key):
            best_key = candidate
    return items[best_key] if best_key else None


def resolve_model_price(model: str, pricing: dict[str, ModelPrice]) -> ModelPrice:
    """Resolve model pricing via exact match, longest prefix match, then _default."""
    default_price = pricing.get("_default", DEFAULT_PRICING["_default"])
    lowered_map: dict[str, object] = {
        k.lower(): v for k, v in pricing.items() if k != "_default"
    }
    matched = _lookup_exact_or_prefix(model, lowered_map)
    return matched if isinstance(matched, ModelPrice) else default_price


def resolve_model_context_window(model: str, windows: dict[str, int]) -> int | None:
    """Resolve official context window via exact match then longest prefix match."""
    lowered_map: dict[str, object] = {
        k.strip().lower(): v for k, v in windows.items() if k.strip() and v > 0
    }
    matched = _lookup_exact_or_prefix(model, lowered_map)
    return int(matched) if isinstance(matched, int) else None


def resolve_alias(conv_id: str, aliases: dict[str, str]) -> str | None:
    """Resolve manual alias by exact match or longest case-insensitive UUID prefix."""
    if not conv_id or not aliases:
        return None
    if conv_id in aliases:
        return aliases[conv_id]

    lowered_id = conv_id.lower()
    best_prefix = ""
    best_alias: str | None = None
    for prefix, name in aliases.items():
        clean_prefix = prefix.strip().lower()
        if not clean_prefix:
            continue
        if lowered_id == clean_prefix:
            return name
        if lowered_id.startswith(clean_prefix) and len(clean_prefix) > len(best_prefix):
            best_prefix = clean_prefix
            best_alias = name
    return best_alias


def set_alias(prefix: str, name: str, config_path: Path | None = None) -> Path:
    """Persist a manual conversation alias mapping in local config."""
    clean_prefix = prefix.strip()
    clean_name = name.strip()
    if not clean_prefix or not clean_name:
        raise ValueError("Alias prefix and name must both be non-empty.")
    cfg = load_config(config_path)
    cfg.aliases[clean_prefix] = clean_name
    return save_config(cfg, config_path)


def remove_alias(prefix: str, config_path: Path | None = None) -> tuple[Path, bool]:
    """Remove a manual conversation alias mapping from local config."""
    clean_prefix = prefix.strip()
    target = (config_path or DEFAULT_CONFIG_PATH).expanduser()
    cfg = load_config(target)
    removed = False
    if clean_prefix in cfg.aliases:
        del cfg.aliases[clean_prefix]
        removed = True
    else:
        matched = [k for k in cfg.aliases if k.lower() == clean_prefix.lower()]
        for k in matched:
            del cfg.aliases[k]
            removed = True
    if removed:
        saved = save_config(cfg, target)
        return saved, True
    return target.resolve(), False
