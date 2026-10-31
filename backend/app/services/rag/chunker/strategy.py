"""Adaptive strategy entry points and parent-child chunking orchestration.

Ported from WeKnora's chunker/strategy.go, replacing internal WeKnora logger
with standard Python ``logging``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from .heading_splitter import split_by_headings
from .heuristic_splitter import split_by_heuristics
from .profiler import (
    TIER_HEADING,
    TIER_HEURISTIC,
    TIER_LEGACY,
    DocProfile,
    StrategyTier,
    profile_document,
    select_strategy,
)
from .splitter import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    ChildChunk,
    Chunk,
    ParentChildResult,
    SplitterConfig,
    map_children_to_source,
    split_text,
)
from .tokens import LANG_MIXED, chars_for_token_limit
from .validator import validate_chunks

logger = logging.getLogger(__name__)

STRATEGY_AUTO = "auto"
STRATEGY_HEADING = "heading"
STRATEGY_HEURISTIC = "heuristic"
STRATEGY_RECURSIVE = "recursive"
STRATEGY_LEGACY = "legacy"


@dataclass(frozen=True)
class TierRejection:
    tier: StrategyTier
    reason: str


@dataclass
class Diagnostics:
    selected_tier: StrategyTier = TIER_LEGACY
    tier_chain: list[StrategyTier] = field(default_factory=list)
    rejected: list[TierRejection] = field(default_factory=list)
    profile: DocProfile | None = None


def _default_chunk_size_and_overlap(cfg: SplitterConfig) -> SplitterConfig:
    out = cfg.copy()
    size_unset = out.chunk_size <= 0
    if size_unset:
        out.chunk_size = DEFAULT_CHUNK_SIZE
    if out.chunk_overlap < 0 or (out.chunk_overlap == 0 and size_unset):
        out.chunk_overlap = DEFAULT_CHUNK_OVERLAP
    return out


def normalize_splitter_config(cfg: SplitterConfig) -> SplitterConfig:
    out = _default_chunk_size_and_overlap(cfg)
    if not out.separators:
        out.separators = ["\n\n", "\n", "。"]
    return out


def normalize_line_endings(text: str) -> str:
    if "\r" not in text:
        return text
    return text.replace("\r\n", "\n").replace("\r", "\n")


def ensure_defaults(cfg: SplitterConfig) -> SplitterConfig:
    out = normalize_splitter_config(cfg)
    if out.token_limit > 0:
        lang = out.languages[0] if out.languages else LANG_MIXED
        char_budget = chars_for_token_limit(out.token_limit, lang)
        if char_budget > 0 and (out.chunk_size == 0 or char_budget < out.chunk_size):
            out.chunk_size = char_budget
    if out.chunk_size > 0 and out.chunk_overlap > out.chunk_size // 2:
        out.chunk_overlap = out.chunk_size // 2
    return out


def derive_parent_child_configs(
    base: SplitterConfig,
    parent_size: int = 0,
    child_size: int = 0,
) -> tuple[SplitterConfig, SplitterConfig]:
    if parent_size <= 0:
        parent_size = 4096
    if child_size <= 0:
        child_size = 384

    parent = SplitterConfig(
        chunk_size=parent_size,
        chunk_overlap=base.chunk_overlap,
        separators=list(base.separators),
        strategy=base.strategy,
        languages=list(base.languages),
    )
    child = SplitterConfig(
        chunk_size=child_size,
        chunk_overlap=child_size // 5,
        separators=list(base.separators),
        strategy=base.strategy,
        token_limit=base.token_limit,
        languages=list(base.languages),
    )
    return parent, child


def merge_breadcrumbs(parent: str, child: str) -> str:
    if not parent:
        return child
    if not child:
        return parent
    parent_lines = parent.split("\n")
    child_lines = child.split("\n")
    if parent_lines and child_lines and parent_lines[-1].strip() == child_lines[0].strip():
        child_lines = child_lines[1:]
    if not child_lines:
        return parent
    return parent + "\n" + "\n".join(child_lines)


def _resolve_chain_with_profile(
    text: str, cfg: SplitterConfig
) -> tuple[list[StrategyTier], DocProfile | None]:
    strat = cfg.strategy
    if strat == STRATEGY_HEADING:
        return [TIER_HEADING, TIER_LEGACY], None
    if strat == STRATEGY_HEURISTIC:
        return [TIER_HEURISTIC, TIER_LEGACY], None
    if strat in (STRATEGY_RECURSIVE, STRATEGY_LEGACY, ""):
        return [TIER_LEGACY], None
    profile = profile_document(text)
    return select_strategy(profile), profile


def _run_tier(
    tier: StrategyTier,
    text: str,
    cfg: SplitterConfig,
    profile: DocProfile | None,
) -> list[Chunk]:
    if tier == TIER_HEADING:
        return split_by_headings(text, cfg, profile)
    if tier == TIER_HEURISTIC:
        return split_by_heuristics(text, cfg, profile)
    return split_text(text, cfg)


def split(text: str, cfg: SplitterConfig) -> list[Chunk]:
    """Chunk *text* using the adaptive strategy chain configured in *cfg*."""
    if not text:
        return []
    resolved_cfg = ensure_defaults(cfg)
    chain, profile = _resolve_chain_with_profile(text, resolved_cfg)
    total_chars = len(text)

    last_out: list[Chunk] | None = None
    last_idx = len(chain) - 1
    for i, tier in enumerate(chain):
        out = _run_tier(tier, text, resolved_cfg, profile)
        verdict = validate_chunks(out, total_chars, resolved_cfg.chunk_size)
        if verdict.ok:
            return out
        logger.debug("chunker: tier %s rejected: %s", tier, verdict.reason)
        if tier == TIER_LEGACY and i == last_idx:
            last_out = out

    if last_out is not None:
        return last_out
    return split_text(text, resolved_cfg)


def split_with_diagnostics(text: str, cfg: SplitterConfig) -> tuple[list[Chunk], Diagnostics]:
    """Same as :func:`split` but returns the :class:`Diagnostics` trace."""
    diag = Diagnostics(selected_tier=TIER_LEGACY)
    if not text:
        return [], diag

    resolved_cfg = ensure_defaults(cfg)
    chain, profile = _resolve_chain_with_profile(text, resolved_cfg)
    diag.tier_chain = list(chain)
    diag.profile = profile
    total_chars = len(text)

    last_out: list[Chunk] | None = None
    last_tier: StrategyTier = TIER_LEGACY
    last_idx = len(chain) - 1

    for i, tier in enumerate(chain):
        out = _run_tier(tier, text, resolved_cfg, profile)
        verdict = validate_chunks(out, total_chars, resolved_cfg.chunk_size)
        if verdict.ok:
            diag.selected_tier = tier
            return out, diag
        diag.rejected.append(TierRejection(tier=tier, reason=verdict.reason))
        logger.debug("chunker: tier %s rejected: %s", tier, verdict.reason)
        if tier == TIER_LEGACY and i == last_idx:
            last_out = out
            last_tier = tier

    if last_out is not None:
        diag.selected_tier = last_tier
        return last_out, diag
    return split_text(text, resolved_cfg), diag


def _split_parent_child_impl(
    text: str,
    parent_cfg: SplitterConfig,
    child_cfg: SplitterConfig,
    with_diagnostics: bool,
) -> tuple[ParentChildResult, Diagnostics | None]:
    p_cfg = ensure_defaults(parent_cfg)
    c_cfg = ensure_defaults(child_cfg)

    diag: Diagnostics | None = None
    if with_diagnostics:
        parents, diag = split_with_diagnostics(text, p_cfg)
    else:
        parents = split(text, p_cfg)

    if not parents:
        return ParentChildResult(), diag

    new_parents: list[Chunk] = []
    children: list[ChildChunk] = []
    child_seq = 0

    for parent in parents:
        subs = map_children_to_source(parent, split(parent.content, c_cfg))
        parent_index = -1
        if len(subs) > 1 or (len(subs) == 1 and subs[0].content != parent.content):
            parent_index = len(new_parents)
            new_parents.append(parent)
        for sub in subs:
            sub.seq = child_seq
            sub.context_header = merge_breadcrumbs(parent.context_header, sub.context_header)
            children.append(ChildChunk(chunk=sub, parent_index=parent_index))
            child_seq += 1

    return ParentChildResult(parents=new_parents, children=children), diag


def split_parent_child(
    text: str,
    parent_cfg: SplitterConfig,
    child_cfg: SplitterConfig,
) -> ParentChildResult:
    result, _ = _split_parent_child_impl(text, parent_cfg, child_cfg, False)
    return result


def split_parent_child_with_diagnostics(
    text: str,
    parent_cfg: SplitterConfig,
    child_cfg: SplitterConfig,
) -> tuple[ParentChildResult, Diagnostics]:
    result, diag = _split_parent_child_impl(text, parent_cfg, child_cfg, True)
    assert diag is not None
    return result, diag

