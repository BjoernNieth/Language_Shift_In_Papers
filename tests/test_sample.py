"""Tests for language_shift.sample on a small made-up metadata table.

`draw` ranks every paper within its field and month; the download takes the first n of each. So "raising n keeps
the first n" holds as long as ranks do not change when the list is drawn again, which these tests check.

    uv run pytest tests/test_sample.py -v
"""

import polars as pl

from language_shift.sample import draw


def paper(i, category="cs.CL", last="2020-06-01", versions=1) -> dict:
    return {"id": i, "primary_category": category, "archive": category.split(".")[0],
            "group": category.split(".")[0], "last_date": last, "n_versions": str(versions)}


def meta(n_per_year: int, years=(2020, 2021), prefix="p") -> pl.DataFrame:
    rows = [paper(f"{prefix}{y}.{i:04d}", last=f"{y}-06-01") for y in years for i in range(n_per_year)]
    rows.append(paper("other.0001", "q-bio.NC"))  # not in the field
    rows.append(paper("november.0001", last="2021-11-02"))  # after date_until
    return pl.DataFrame(rows)


def cfg(seed: int = 1) -> dict:
    return {"seed": seed, "date_from": "2020-01-01", "date_until": "2021-10-31", "papers_per_field_month": 10,
            "fields": ["cs"]}


def test_every_paper_of_the_field_is_ranked_once():
    out = draw(meta(50), cfg())
    assert out.group_by("year").agg(pl.col("rank").sort()).sort("year")["rank"].to_list() == \
        [list(range(1, 51))] * 2
    assert "other.0001" not in out["id"].to_list()  # not in the field
    assert "november.0001" not in out["id"].to_list()  # after date_until


def test_adding_a_year_changes_no_rank_of_the_other_years():
    out = draw(meta(50), cfg())
    wider = draw(meta(50, years=(2019, 2020, 2021)), {**cfg(), "date_from": "2019-01-01"})
    assert wider.filter(pl.col("year") >= 2020).equals(out)


def test_each_month_is_ranked_on_its_own():
    rows = [paper(f"m{m}.{i:04d}", last=f"2020-{m:02d}-15") for m in (1, 2) for i in range(30)]
    out = draw(pl.DataFrame(rows), cfg())
    assert out.group_by("month").agg(pl.col("rank").sort()).sort("month")["rank"].to_list() == \
        [list(range(1, 31))] * 2
    assert out.filter(pl.col("month") == 1)["id"].str.starts_with("m1.").all()


def test_a_paper_is_dated_by_its_latest_version_and_takes_it():
    # first submitted in 2019 (before date_from), revised twice, last in March 2021
    out = draw(pl.DataFrame([paper("1901.00001", last="2021-03-04", versions=3)]), cfg())
    assert out.select("year", "month", "id", "version").row(0) == (2021, 3, "1901.00001", "v3")


def test_the_seed_decides_the_order():
    assert draw(meta(50), cfg(seed=1)).equals(draw(meta(50), cfg(seed=1)))
    assert not draw(meta(50), cfg(seed=1)).equals(draw(meta(50), cfg(seed=2)))


def test_order_does_not_depend_on_row_order():
    m = meta(50)
    assert draw(m, cfg()).equals(draw(m.reverse(), cfg()))


def test_every_prefix_has_the_subfields_in_proportion():
    # 2020: 60 cs.CL and 20 cs.LG papers (75% / 25%) in one field
    rows = [paper(f"{c}.{i:04d}", c) for c, k in [("cs.CL", 60), ("cs.LG", 20)] for i in range(k)]
    out = draw(pl.DataFrame(rows), cfg())
    for n in [4, 8, 20, 40, 80]:
        counts = out.filter(pl.col("rank") <= n)["subfield"].value_counts()
        assert dict(zip(counts["subfield"], counts["count"])) == {"cs.CL": 3 * n // 4, "cs.LG": n // 4}


def test_ids_survive_a_round_trip_through_the_csv(tmp_path, monkeypatch):
    import language_shift.sample as sample
    m = pl.DataFrame([paper("1811.01990")])
    monkeypatch.setattr(sample, "CANDIDATES", tmp_path / "c.csv")
    draw(m, cfg()).write_csv(sample.CANDIDATES)
    monkeypatch.setattr(sample, "METADATA", tmp_path / "m.csv")
    m.write_csv(sample.METADATA)
    monkeypatch.setattr(sample, "CONFIG", tmp_path / "config.toml")
    sample.CONFIG.write_text('seed = 1\ndate_from = "2020-01-01"\ndate_until = "2021-10-31"\n'
                             'papers_per_field_month = 1\nfields = ["cs"]\n')
    sample.main()
    assert pl.read_csv(sample.CANDIDATES, infer_schema_length=0)["id"].to_list() == ["1811.01990"]
