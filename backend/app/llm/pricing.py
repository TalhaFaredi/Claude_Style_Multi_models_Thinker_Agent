"""Cost of model calls with prompt caching (spec 04 M1, M2)."""
from __future__ import annotations

from app.llm.registry import ModelInfo


def call_cost(price_in: float, price_out: float, *, uncached: int, cached: int = 0, written: int = 0, output: int = 0,
              read_mult: float = 0.1, write_mult: float = 1.0) -> float:
    """M1: cost = (u*Pin + c*Pin*r + w*Pin*m + o*Pout) / 1e6. `output` includes hidden reasoning tokens."""
    return (uncached * price_in + cached * price_in * read_mult + written * price_in * write_mult + output * price_out) / 1e6


def fanout_tokens(prefix: int, suffix: int, agents: int, *, read_mult: float = 0.1, write_mult: float = 1.0) -> tuple[float, float]:
    """M2: billed input-token equivalents (with_cache, without_cache) for k agents sharing one cached prefix."""
    with_cache = prefix * write_mult + (agents - 1) * prefix * read_mult + agents * suffix
    return with_cache, agents * (prefix + suffix)


def fanout_saving(prefix: int, suffix: int, agents: int, *, read_mult: float = 0.1, write_mult: float = 1.0) -> float:
    with_cache, without = fanout_tokens(prefix, suffix, agents, read_mult=read_mult, write_mult=write_mult)
    return 1 - with_cache / without


def expected_call_cost(info: ModelInfo, input_tokens: int, output_tokens: int, cached_share: float = 0.0) -> float:
    """Planning estimate for VOC (not a budget reservation): registry prices, optional cache share."""
    cached = int(input_tokens * cached_share)
    read_mult = (info.price_cache_read / info.price_in) if info.price_cache_read and info.price_in else 0.1
    return call_cost(info.price_in, info.price_out, uncached=input_tokens - cached, cached=cached, output=output_tokens,
                     read_mult=read_mult) + info.price_request
