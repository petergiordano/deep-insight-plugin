"""Batches by document budget, and parts for a document longer than one call (spec 2 step 4).

`DEEP_INSIGHT_BATCH_CHARS` in the runner's environment sets the most document characters one worker
call may carry (CONTRACT.md item 5). Whole documents are packed in inventory order; a document over
the budget gets a batch of its own, split at section or page boundaries into parts, one call each.
The default leaves room in a call's context for the brief and for every fitting quote in the reply.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import List

from .contracts import Document, Part

DEFAULT_BATCH_CHARS = 120_000


def budget() -> int:
    try:
        n = int(os.environ.get('DEEP_INSIGHT_BATCH_CHARS', DEFAULT_BATCH_CHARS))
    except ValueError:
        n = DEFAULT_BATCH_CHARS
    return max(1, n)


@dataclass
class Unit:
    """One worker call's slice: one batch, or one part of a split document."""
    batch: int                       # N in b<N>
    docs: List[Document]
    part: Part = None                # set only for a split document
    parts_total: int = 0

    @property
    def tag(self) -> str:            # b1 or b1.p2, as the call id writes it
        return f'b{self.batch}' + (f'.p{self.part.index}' if self.part else '')


@dataclass
class Batch:
    number: int
    docs: List[Document]
    units: List[Unit] = field(default_factory=list)


def make_batches(documents: List[Document], max_chars: int) -> List[Batch]:
    """Readable documents only; NOT READ documents never reach a worker."""
    batches: List[Batch] = []
    cur: List[Document] = []
    size = 0

    def close():
        nonlocal cur, size
        if cur:
            b = Batch(number=len(batches) + 1, docs=cur)
            b.units = [Unit(batch=b.number, docs=cur)]
            batches.append(b)
        cur, size = [], 0

    for doc in documents:
        if not doc.read:
            continue
        if doc.chars > max_chars:
            close()
            parts = doc.split(max_chars)
            b = Batch(number=len(batches) + 1, docs=[doc])
            if len(parts) <= 1:
                b.units = [Unit(batch=b.number, docs=[doc])]
            else:
                b.units = [Unit(batch=b.number, docs=[doc], part=p, parts_total=len(parts)) for p in parts]
            batches.append(b)
            continue
        if cur and size + doc.chars > max_chars:
            close()
        cur.append(doc)
        size += doc.chars
    close()
    return batches
