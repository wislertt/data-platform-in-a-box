from pathlib import Path

import pytest

from platform_kit.naming import (
    PolarisPrincipal,
    load_platform_config,
    platform_buckets,
)


def write_config(
    tmp_path: Path,
    code: str = "abc",
    suffix: str = "x1y2",
    principals: str = "    polaris: {}\n    store: {}\n    postgres: {}\n",
) -> Path:
    path = tmp_path / "platform.yaml"
    path.write_text(
        "business_unit:\n"
        f"    code: {code}\n"
        "    name: example\n"
        f"bucket_suffix: {suffix}\n"
        "buckets:\n"
        "    - prefix: raw\n"
        "    - prefix: exp\n"
        "      platform: site\n"
        "catalog: abc\n"
        "namespaces: [raw]\n"
        "principals:\n" + principals
    )
    return path


def test_bucket_names_carry_the_env_business_unit_prefix_platform_and_suffix(
    tmp_path: Path,
) -> None:
    config = load_platform_config(write_config(tmp_path))

    assert platform_buckets("d", config) == [
        "bkt-d-abc-raw-x1y2",
        "bkt-d-abc-exp-site-x1y2",
    ]
    assert platform_buckets("n", config) == [
        "bkt-n-abc-raw-x1y2",
        "bkt-n-abc-exp-site-x1y2",
    ]


@pytest.mark.parametrize("code", ["pa", "paym", "1ay", "Pay", "p-y"])
def test_a_business_unit_code_other_than_three_lowercase_characters_starting_with_a_letter_is_refused(
    tmp_path: Path, code: str
) -> None:
    with pytest.raises(ValueError, match="business unit code"):
        load_platform_config(write_config(tmp_path, code=code))


@pytest.mark.parametrize("suffix", ["k3f", "k3f9a", "K3F9", "k3-9"])
def test_a_bucket_suffix_other_than_four_lowercase_characters_is_refused(
    tmp_path: Path, suffix: str
) -> None:
    with pytest.raises(ValueError, match="bucket suffix"):
        load_platform_config(write_config(tmp_path, suffix=suffix))


def test_the_committed_config_loads() -> None:
    assert load_platform_config().business_unit.name == "payments"


@pytest.mark.parametrize(
    ("principals", "unknown"),
    [
        (
            "    polaris:\n        sa-x:\n            write: [nope]\n",
            "namespace 'nope'",
        ),
        ("    polaris:\n        sa-x:\n            read: [exp]\n", "namespace 'exp'"),
        ("    store:\n        sa-x:\n            write: [nope/a/*]\n", "bucket 'nope'"),
        ("    store:\n        sa-x:\n            vends: [exp]\n", "bucket 'exp'"),
    ],
)
def test_a_grant_on_an_unknown_namespace_or_bucket_is_refused(
    tmp_path: Path, principals: str, unknown: str
) -> None:
    others = "".join(
        f"    {kind}: {{}}\n"
        for kind in ("polaris", "store", "postgres")
        if f"    {kind}:" not in principals
    )
    path = write_config(tmp_path, principals=principals + others)

    with pytest.raises(ValueError, match=f"sa-x.*unknown {unknown}"):
        load_platform_config(path)


def test_a_namespace_without_a_bucket_of_its_name_is_refused(tmp_path: Path) -> None:
    path = write_config(tmp_path)
    path.write_text(path.read_text().replace("namespaces: [raw]", "namespaces: [int]"))

    with pytest.raises(ValueError, match="namespace 'int' has no bucket"):
        load_platform_config(path)


def test_the_committed_config_has_the_platforms_buckets_and_namespaces() -> None:
    config = load_platform_config()

    assert platform_buckets("d", config) == [
        "bkt-d-pay-raw-k3f9",
        "bkt-d-pay-int-k3f9",
        "bkt-d-pay-stg-k3f9",
        "bkt-d-pay-dim-k3f9",
        "bkt-d-pay-fact-k3f9",
        "bkt-d-pay-mart-k3f9",
        "bkt-d-pay-exp-site-k3f9",
    ]
    assert config.catalog == "pay"
    assert config.namespaces == ("raw", "int", "stg", "dim", "fact", "mart")


def test_the_committed_config_grants_each_polaris_principal_its_namespaces() -> None:
    grants = load_platform_config().polaris_principals

    assert grants == (
        PolarisPrincipal("sa-spark", write=("raw",)),
        PolarisPrincipal(
            "sa-dbt",
            write=("int", "stg", "dim", "fact", "mart"),
            read=("raw",),
            table_drop=True,
        ),
        PolarisPrincipal("sa-trino", read=("dim", "fact", "mart")),
    )
