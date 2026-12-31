from pathlib import Path

import httpx
import pytest

from rodlesans.feed.ingest import IngestReport, ingest

SAMPLE = Path(__file__).parent.joinpath("fixtures/feed_sample.json").read_bytes()
URL = "https://exemple.test/flux.json"


class FakeRepo:
    def __init__(self):
        self.stored = []
        self.reports = []

    def upsert(self, stations):
        self.stored.extend(stations)
        return len(stations)

    def record_ingest(self, report):
        self.reports.append(report)

    def count(self):
        return 0

    def remove_missing(self, seen_ids):
        return 0


def client_answering(status, content=b""):
    return httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(status, content=content))
    )


def test_ingest_stores_valid_and_counts_skipped():
    repo = FakeRepo()
    report = ingest(repo, client_answering(200, SAMPLE), URL)
    assert report == IngestReport(received=53, stored=52, skipped=1)
    assert len(repo.stored) == 52
    assert repo.reports == [report]


def test_http_error_raises_and_stores_nothing():
    repo = FakeRepo()
    with pytest.raises(httpx.HTTPStatusError):
        ingest(repo, client_answering(503), URL)
    assert repo.stored == [] and repo.reports == []


def test_non_json_body_raises():
    repo = FakeRepo()
    with pytest.raises(ValueError):
        ingest(repo, client_answering(200, b"<html>"), URL)
    assert repo.stored == []


def test_json_that_is_not_a_list_raises():
    repo = FakeRepo()
    with pytest.raises(ValueError):
        ingest(repo, client_answering(200, b'{"error": "quota"}'), URL)
    assert repo.stored == []


def test_empty_feed_raises_instead_of_looking_like_a_success():
    repo = FakeRepo()
    with pytest.raises(ValueError):
        ingest(repo, client_answering(200, b"[]"), URL)
    assert repo.reports == []


class PruningRepo(FakeRepo):
    def __init__(self, known):
        super().__init__()
        self.known = known
        self.kept = []

    def count(self):
        return self.known

    def remove_missing(self, seen_ids):
        self.kept.append(set(seen_ids))
        return 0


def test_stations_gone_from_the_feed_are_removed_after_a_full_import():
    """Revue finale : une station fermée, sortie du flux, ne doit plus être proposée."""
    repo = PruningRepo(known=55)  # 52 reçues pour 55 connues : import complet
    ingest(repo, client_answering(200, SAMPLE), URL)
    assert len(repo.kept) == 1 and len(repo.kept[0]) == 52 and 25115001 in repo.kept[0]


def test_a_truncated_feed_removes_nothing():
    repo = PruningRepo(known=9846)  # 52 reçues pour 9 846 connues : flux tronqué
    report = ingest(repo, client_answering(200, SAMPLE), URL)
    assert repo.kept == [] and report.stored == 52
