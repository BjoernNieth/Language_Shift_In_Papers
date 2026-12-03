from __future__ import annotations

import hashlib
import tomllib
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config.toml"
METADATA = ROOT / "data" / "metadata" / "arxiv_metadata.csv"
CANDIDATES = ROOT / "data" / "sample" / "candidates.csv"


def rank_key(seed: int, arxiv_id: str) -> str:
    """ Get a hash out of seed and archive ID. This hash is used for random sampling. """
    return hashlib.sha256(f"{seed}:{arxiv_id}".encode()).hexdigest()


def draw(meta: pl.DataFrame, cfg: dict) -> pl.DataFrame:
    """Rank every paper of the configured fields within its field and month, at random but repeatably.

    A paper is dated by its latest version (the version the download takes; pinned to the number of
    versions in the metadata harvest), so a 2019 paper revised in 2024 belongs to 2024-xx."""
    # A paper's field is its arXiv group (cs, physics, math), taken from its primary category
    papers = (meta
              .filter(pl.col("group").is_in(cfg["fields"]),
                      pl.col("last_date").is_between(pl.lit(cfg["date_from"]), pl.lit(cfg["date_until"])))
              .select(pl.col("group").alias("field"),
                      pl.col("last_date").str.slice(0, 4).cast(pl.Int64).alias("year"),
                      pl.col("last_date").str.slice(5, 2).cast(pl.Int64).alias("month"),
                      "id", ("v" + pl.col("n_versions").cast(pl.String)).alias("version"),
                      pl.col("primary_category").alias("subfield")))
    # Stratify by field and month; within a month, subfields in proportion
    stratum, cell = ["field", "year", "month"], ["field", "year", "month", "subfield"]
    papers = (papers
              # Get a hash of id and random seed for every paper
              .with_columns(pl.col("id").map_elements(lambda i: rank_key(cfg["seed"], i),
                                                      return_dtype=pl.String).alias("key"))
              # Sort by this key to get a repeatable random sampling
              .sort("key")
              # Assign a running number within the same field, month and subfield
              .with_columns(pl.int_range(1, pl.len() + 1).over(cell).alias("i_sub"),
                            # Get the share of the subfield for each field and month
                            (pl.len().over(cell) / pl.len().over(stratum)).alias("share"))
              # Produce final sampling order by dividing the position within a subfield by
              # the share of the subfield. -0.5 Avoids small subfields not beeing sampled for small
              .with_columns(((pl.col("i_sub") - 0.5) / pl.col("share")).alias("position"))
              .sort("position", "key")
              .with_columns(pl.int_range(1, pl.len() + 1).over(stratum).alias("rank"))
              .select("field", "year", "month", "rank", "id", "version", "subfield")
              .sort("field", "year", "month", "rank"))
    return papers


def update_candidates() -> pl.DataFrame:
    """Update the candidate list in case the config has changed"""
    cfg = tomllib.loads(CONFIG.read_text())
    # Read in the collected metadata from ArXiv
    meta = pl.read_csv(METADATA, infer_schema_length=0)
    # Update the candidate list
    out = draw(meta, cfg)
    CANDIDATES.parent.mkdir(parents=True, exist_ok=True)

    # Save the updated candidate list
    out.write_csv(CANDIDATES)
    print(f"{CANDIDATES}: {out.height} candidates")
    return out


def main() -> None:
    out = update_candidates()
    print(out.group_by("field", "year").len().pivot("year", index="field", values="len",
                                                    sort_columns=True))


if __name__ == "__main__":
    main()
