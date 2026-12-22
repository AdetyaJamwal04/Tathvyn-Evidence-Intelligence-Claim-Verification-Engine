"""Sentence-Aware Passage Segmenter with Overlap, Origin Tracking, and Character Offsets."""

import hashlib
import re
from uuid import UUID, uuid4

from tathvyn.common.enums import PassageOrigin
from tathvyn.common.models.source import Passage


def _snap_end_to_sentence(
    word_matches: list[re.Match[str]],
    start_idx: int,
    nominal_end: int,
    total_words: int,
) -> int:
    """Snap nominal_end to a nearby sentence boundary (+-20 words) when available."""
    if nominal_end >= total_words:
        return total_words
    search_lo = max(start_idx + 15, nominal_end - 20)
    search_hi = min(total_words, nominal_end + 20)
    # Prefer snapping forward slightly or cleanly backward to keep whole sentences intact
    for idx in range(nominal_end, search_hi):
        tok = word_matches[idx - 1].group(0)
        if tok.endswith((".", "!", "?", ".”", '."')):
            return idx
    for idx in range(nominal_end - 1, search_lo - 1, -1):
        tok = word_matches[idx - 1].group(0)
        if tok.endswith((".", "!", "?", ".”", '."')):
            return idx
    return nominal_end


def segment_document_text(
    document_id: UUID,
    text: str,
    target_token_size: int = 120,
    overlap_tokens: int = 30,
    origin: PassageOrigin = PassageOrigin.UNKNOWN,
    context_prefix: str = "",
) -> list[Passage]:
    """Segment document text into sentence-aligned overlapping passages with exact char offsets."""
    cleaned_text = text.strip()
    if len(cleaned_text) < 10:
        return []

    word_matches = list(re.finditer(r"\S+", cleaned_text))
    total_words = len(word_matches)
    if total_words == 0:
        return []

    if total_words <= target_token_size:
        char_start = word_matches[0].start()
        char_end = word_matches[-1].end()
        passage_text = cleaned_text[char_start:char_end]
        p_hash = hashlib.sha256(passage_text.encode("utf-8")).hexdigest()
        return [
            Passage(
                passage_id=uuid4(),
                document_id=document_id,
                sequence_order=0,
                text=passage_text,
                char_start=char_start,
                char_end=char_end,
                token_count=total_words,
                content_hash=p_hash,
                origin=origin,
                context_prefix=context_prefix,
            )
        ]

    passages: list[Passage] = []
    start_idx = 0

    while start_idx < total_words:
        nominal_end = min(start_idx + target_token_size, total_words)
        end_idx = _snap_end_to_sentence(word_matches, start_idx, nominal_end, total_words)

        # Merge tiny residual trailing tail into previous passage rather than dropping corrections
        if (total_words - end_idx) > 0 and (total_words - end_idx) < 20:
            end_idx = total_words
        if (end_idx - start_idx) < 20 and len(passages) > 0:
            prev = passages[-1]
            merged_end = word_matches[end_idx - 1].end()
            merged_text = cleaned_text[prev.char_start : merged_end].strip()
            passages[-1] = prev.model_copy(
                update={
                    "text": merged_text,
                    "char_end": merged_end,
                    "token_count": len(merged_text.split()),
                    "content_hash": hashlib.sha256(merged_text.encode("utf-8")).hexdigest(),
                }
            )
            break

        char_start = word_matches[start_idx].start()
        char_end = word_matches[end_idx - 1].end()
        passage_text = cleaned_text[char_start:char_end].strip()
        if len(passage_text) >= 10:
            pipe_count = passage_text.count("|")
            is_table_noise = pipe_count > 15 and (
                "http" in passage_text or not any(c.isalpha() for c in passage_text[:50])
            )
            if not is_table_noise:
                p_hash = hashlib.sha256(passage_text.encode("utf-8")).hexdigest()
                passages.append(
                    Passage(
                        passage_id=uuid4(),
                        document_id=document_id,
                        sequence_order=len(passages),
                        text=passage_text,
                        char_start=char_start,
                        char_end=char_end,
                        token_count=end_idx - start_idx,
                        content_hash=p_hash,
                        origin=origin,
                        context_prefix=context_prefix,
                    )
                )

        if end_idx >= total_words:
            break
        next_start = max(start_idx + 1, end_idx - overlap_tokens)
        # Snap overlap start to sentence start when within +-10 tokens backward
        for back in range(next_start, max(start_idx + 1, next_start - 10), -1):
            if word_matches[back - 1].group(0).endswith((".", "!", "?", ".”", '."')):
                next_start = back
                break
        start_idx = next_start

    return passages
