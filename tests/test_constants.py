from __future__ import annotations


def test_max_external_hosts_default_is_50() -> None:
    from argus.constants import MAX_EXTERNAL_HOSTS_DEFAULT

    assert isinstance(MAX_EXTERNAL_HOSTS_DEFAULT, int)
    assert MAX_EXTERNAL_HOSTS_DEFAULT == 50


def test_max_external_pages_per_host_default_is_1() -> None:
    from argus.constants import MAX_EXTERNAL_PAGES_PER_HOST_DEFAULT

    assert isinstance(MAX_EXTERNAL_PAGES_PER_HOST_DEFAULT, int)
    assert MAX_EXTERNAL_PAGES_PER_HOST_DEFAULT == 1


def test_constants_in_dunder_all() -> None:
    from argus import constants

    assert "MAX_EXTERNAL_HOSTS_DEFAULT" in constants.__all__
    assert "MAX_EXTERNAL_PAGES_PER_HOST_DEFAULT" in constants.__all__
    assert "MAX_PAGES_DEFAULT" in constants.__all__
