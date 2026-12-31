{% snapshot dim__merchant_history %}

{{
    config(
        strategy="timestamp",
        unique_key="merchant_id",
        updated_at="updated_at",
        hard_deletes="ignore",
        snapshot_meta_column_names={
            "dbt_scd_id": "merchant_sk",
            "dbt_valid_from": "valid_from",
            "dbt_valid_to": "valid_to",
            "dbt_updated_at": "source_updated_at",
        },
    )
}}

with versions as (
    select
        *,
        row_number() over (partition by merchant_id order by updated_at desc) as age
    from {{ ref("stg__merchant") }}
    where _logical_date <= cast('{{ var("logical_date") }}' as date)
)

select
    merchant_id,
    name,
    risk_category,
    country_code,
    tz,
    created_at,
    updated_at,
    {{ utc_date("updated_at") }} as _logical_date,
    {{ run_metadata_columns() }}
from versions
where age = 1

{% endsnapshot %}
