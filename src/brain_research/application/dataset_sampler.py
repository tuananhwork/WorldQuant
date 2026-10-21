"""Dataset Reservoir Sampler for orthogonal dataset pair allocation.

Reads live metadata from data/datasets/datasets.json and selects dataset pairs
using Novelty Score = 1 / sqrt(N_alpha_count + 1) weighted sampling.

This replaces the static DYNAMIC_THEME_TEMPLATES dictionary approach with a
data-driven, self-updating dataset pair allocator that:
  - Automatically covers all available datasets (not just 2 hardcoded ones)
  - Favors underexplored datasets using Novelty Score weighting
  - Produces orthogonal pairs (primary core + auxiliary specialty dataset)
  - Scales naturally when new datasets are added to the account
"""

from __future__ import annotations

import json
import logging
import math
import os
import random
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

# Primary (core) dataset categories — datasets that provide the fundamental signal basis.
_PRIMARY_CATEGORIES: frozenset[str] = frozenset({"fundamental", "analyst", "pv"})

# Auxiliary (specialty) dataset categories — datasets that enrich the core signal.
_AUXILIARY_CATEGORIES: frozenset[str] = frozenset(
    {"news", "option", "model", "socialmedia"}
)


@dataclass(frozen=True)
class DatasetMeta:
    """Metadata for a single dataset from datasets.json."""

    dataset_id: str
    name: str
    description: str
    category: str  # e.g. "fundamental", "analyst", "pv", "news", "option"
    subcategory: str
    region: str
    delay: int
    alpha_count: int  # proxy for usage frequency (higher = more explored)
    user_count: int
    field_count: int
    date_coverage: float
    coverage: float
    value_score: float

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "DatasetMeta":
        """Construct DatasetMeta from a raw datasets.json entry dict."""
        cat = raw.get("category") or {}
        if isinstance(cat, dict):
            category = str(cat.get("id") or "").lower().strip()
        else:
            category = str(cat).lower().strip()

        subcat = raw.get("subcategory") or {}
        if isinstance(subcat, dict):
            subcategory = str(subcat.get("id") or "").lower().strip()
        else:
            subcategory = str(subcat).lower().strip()

        return cls(
            dataset_id=str(raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            description=str(raw.get("description") or ""),
            category=category,
            subcategory=subcategory,
            region=str(raw.get("region") or "USA"),
            delay=int(raw.get("delay") or 0),
            alpha_count=int(raw.get("alphaCount") or 0),
            user_count=int(raw.get("userCount") or 0),
            field_count=int(raw.get("fieldCount") or 0),
            date_coverage=float(raw.get("dateCoverage") or 0.0),
            coverage=float(raw.get("coverage") or 0.0),
            value_score=float(raw.get("valueScore") or 0.0),
        )

    @property
    def is_primary(self) -> bool:
        """True if this is a core/primary category dataset."""
        return self.category in _PRIMARY_CATEGORIES

    @property
    def is_auxiliary(self) -> bool:
        """True if this is a specialty/auxiliary category dataset."""
        return self.category in _AUXILIARY_CATEGORIES


class DatasetReservoirSampler:
    """Sample orthogonal dataset pairs with novelty-weighted priority.

    Reads data/datasets/datasets.json and selects (primary, auxiliary) pairs
    where:
    - Primary dataset: fundamental / analyst / pv (core signal basis)
    - Auxiliary dataset: news / option / model / socialmedia (enrichment layer)

    Priority follows Novelty Score: Priority = 1 / sqrt(N_alpha_count + 1).
    Datasets with fewer existing alphas get higher sampling priority.
    """

    def __init__(self, datasets_path: str = "data/datasets/datasets.json") -> None:
        self._datasets_path = datasets_path
        self._cache: list[DatasetMeta] | None = None

    def load_datasets(self) -> list[DatasetMeta]:
        """Load and deduplicate datasets from the JSON file.

        Deduplication is by dataset_id (first occurrence wins), since
        datasets.json may list the same dataset multiple times per region.

        Returns:
            List of unique DatasetMeta objects sorted by dataset_id.
        """
        if self._cache is not None:
            return self._cache

        path = self._datasets_path
        if not os.path.isabs(path):
            # Resolve relative to the project root (two levels up from this file)
            here = os.path.dirname(os.path.abspath(__file__))
            project_root = os.path.dirname(os.path.dirname(here))
            candidate = os.path.join(project_root, path)
            if os.path.exists(candidate):
                path = candidate

        if not os.path.exists(path):
            logger.warning(
                "DatasetReservoirSampler: datasets.json not found at %s; "
                "returning empty dataset list.",
                path,
            )
            self._cache = []
            return self._cache

        with open(path, encoding="utf-8") as f:
            raw = json.load(f)

        seen_ids: set[str] = set()
        unique: list[DatasetMeta] = []
        for entry in raw.get("datasets", []):
            try:
                meta = DatasetMeta.from_dict(entry)
            except (KeyError, ValueError, TypeError) as exc:
                logger.debug(
                    "DatasetReservoirSampler: skipping malformed entry: %s", exc
                )
                continue
            if not meta.dataset_id or meta.dataset_id in seen_ids:
                continue
            seen_ids.add(meta.dataset_id)
            unique.append(meta)

        self._cache = sorted(unique, key=lambda d: d.dataset_id)
        logger.info(
            "DatasetReservoirSampler: loaded %d unique datasets from %s",
            len(self._cache),
            path,
        )
        return self._cache

    def compute_novelty_score(self, dataset_id: str, alpha_count: int) -> float:
        """Compute the novelty (exploration) priority for a dataset.

        Formula: Priority = 1 / sqrt(N_alpha_count + 1)

        Datasets with fewer existing alphas get higher priority, encouraging
        the system to explore underused data sources.

        Args:
            dataset_id: Dataset identifier (used for logging).
            alpha_count: Number of existing alphas using this dataset.

        Returns:
            Float in (0, 1] — higher means higher exploration priority.
        """
        count = max(0, int(alpha_count))
        return 1.0 / math.sqrt(count + 1)

    def _weighted_sample(
        self,
        datasets: list[DatasetMeta],
        exclude_ids: set[str],
        rng: random.Random,
    ) -> DatasetMeta | None:
        """Sample one dataset with novelty-weighted probability.

        Args:
            datasets: Pool of datasets to sample from.
            exclude_ids: Dataset IDs to exclude from sampling.
            rng: Random number generator for reproducibility.

        Returns:
            Sampled DatasetMeta, or None if pool is empty.
        """
        pool = [d for d in datasets if d.dataset_id not in exclude_ids]
        if not pool:
            return None
        weights = [
            self.compute_novelty_score(d.dataset_id, d.alpha_count) for d in pool
        ]
        total = sum(weights)
        if total <= 0:
            return rng.choice(pool)
        # Weighted sample using cumulative probabilities
        r = rng.random() * total
        cumulative = 0.0
        for dataset, weight in zip(pool, weights):
            cumulative += weight
            if r <= cumulative:
                return dataset
        return pool[-1]

    def sample_orthogonal_pair(
        self,
        cartography: Any | None = None,
        exclude_ids: set[str] | None = None,
        seed: int | None = None,
    ) -> tuple[DatasetMeta, DatasetMeta]:
        """Sample an orthogonal (primary, auxiliary) dataset pair.

        Primary datasets come from: fundamental / analyst / pv
        Auxiliary datasets come from: news / option / model / socialmedia

        Novelty-weighted sampling ensures underexplored datasets get priority.

        Args:
            cartography: Optional FactorCartography for usage-based weighting
                         (currently unused but reserved for future integration).
            exclude_ids: Dataset IDs to exclude from sampling.
            seed: Optional random seed for reproducibility in tests.

        Returns:
            Tuple of (primary_dataset, auxiliary_dataset).

        Raises:
            ValueError: If no valid primary or auxiliary datasets are available.
        """
        datasets = self.load_datasets()
        exclude = exclude_ids or set()
        rng = random.Random(seed)

        primaries = [d for d in datasets if d.is_primary]
        auxiliaries = [d for d in datasets if d.is_auxiliary]

        if not primaries:
            # Fallback: treat all datasets as primary candidates
            logger.warning(
                "DatasetReservoirSampler: no primary-category datasets found; "
                "falling back to all datasets for primary selection."
            )
            primaries = list(datasets)

        if not auxiliaries:
            # Fallback: any dataset not selected as primary becomes auxiliary
            logger.warning(
                "DatasetReservoirSampler: no auxiliary-category datasets found; "
                "any non-primary dataset will be used as auxiliary."
            )
            # Will be handled below after primary selection

        primary = self._weighted_sample(primaries, exclude, rng)
        if primary is None:
            raise ValueError(
                "DatasetReservoirSampler: cannot sample primary dataset — "
                f"all candidates excluded. Available: {[d.dataset_id for d in primaries]}, "
                f"Excluded: {exclude}"
            )

        # Exclude the primary from auxiliary pool for orthogonality
        aux_exclude = exclude | {primary.dataset_id}
        aux_pool = (
            auxiliaries
            if auxiliaries
            else [d for d in datasets if d.dataset_id != primary.dataset_id]
        )
        auxiliary = self._weighted_sample(aux_pool, aux_exclude, rng)

        if auxiliary is None:
            # Last resort: pick any dataset different from primary
            fallback_pool = [
                d
                for d in datasets
                if d.dataset_id != primary.dataset_id and d.dataset_id not in exclude
            ]
            if not fallback_pool:
                raise ValueError(
                    "DatasetReservoirSampler: cannot sample auxiliary dataset — "
                    "only one dataset available or all excluded."
                )
            auxiliary = rng.choice(fallback_pool)

        logger.info(
            "DatasetReservoirSampler: sampled pair — primary=%s (%s), auxiliary=%s (%s)",
            primary.dataset_id,
            primary.category,
            auxiliary.dataset_id,
            auxiliary.category,
        )
        return primary, auxiliary

    def get_dataset_capabilities_brief(self, dataset: DatasetMeta) -> str:
        """Generate a concise capability summary for a dataset.

        Summarizes what the dataset provides based on its metadata,
        for use in AllocationContract.dataset_capabilities_brief.

        Args:
            dataset: The dataset to summarize.

        Returns:
            A human-readable capability brief string.
        """
        parts = []
        if dataset.name:
            parts.append(dataset.name)
        if dataset.field_count > 0:
            parts.append(f"{dataset.field_count} fields")
        if dataset.description:
            # Truncate description to first sentence or 120 chars
            desc = dataset.description.strip()
            first_sentence_end = desc.find(". ")
            if 0 < first_sentence_end <= 200:
                desc = desc[: first_sentence_end + 1]
            elif len(desc) > 120:
                desc = desc[:117] + "..."
            parts.append(desc)
        if not parts:
            return f"Dataset {dataset.dataset_id} ({dataset.category})"
        return " — ".join(parts[:3])
