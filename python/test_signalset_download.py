import io
import json
import urllib.error

import pytest

from can import command_registry

SIGNALSET = json.dumps({"commands": [{
    "hdr": "7E0", "cmd": {"01": "0D"}, "freq": 1,
    "signals": [{"id": "VSS", "path": "Movement", "fmt": {"len": 8, "max": 255, "unit": "kilometersPerHour"}, "name": "Speed"}],
}]})


@pytest.fixture
def download(monkeypatch, tmp_path):
    """Answers each download with the next item: text, or an error to raise."""
    def answer_with(*answers):
        answers = iter(answers)

        def urlopen(url, timeout):
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(answer.encode())

        monkeypatch.setattr(command_registry.urllib.request, "urlopen", urlopen)

    monkeypatch.setattr(command_registry, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(command_registry.time, "sleep", lambda seconds: None)
    return answer_with


def http_error(code):
    return urllib.error.HTTPError("https://example.com", code, "refused", None, None)


def fetch(**options):
    return command_registry.get_cached_signalset("https://example.com", "test_signals", **options)


def test_a_failed_download_is_tried_again(download):
    download(http_error(429), OSError("reset"), SIGNALSET)
    assert len(fetch()) == 1


def test_a_download_that_keeps_failing_raises(download):
    download(*[http_error(429)] * 4)
    with pytest.raises(RuntimeError, match="Could not download test_signals"):
        fetch()


def test_an_old_copy_is_used_at_once_when_the_download_fails(download, tmp_path):
    (tmp_path / "test_signals.json").write_text(SIGNALSET)
    command_registry.os.utime(tmp_path / "test_signals.json", (0, 0))
    download(http_error(503))
    assert len(fetch()) == 1


def test_only_an_optional_signalset_may_be_missing(download):
    download(http_error(404), http_error(404))
    assert fetch(optional=True) == []
    with pytest.raises(RuntimeError):
        fetch()


def test_the_cache_holds_one_whole_file(download, tmp_path):
    download(SIGNALSET)
    fetch()
    assert [path.name for path in tmp_path.iterdir()] == ["test_signals.json"]
    assert (tmp_path / "test_signals.json").read_text() == SIGNALSET
