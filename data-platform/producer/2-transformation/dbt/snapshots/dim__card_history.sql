{% snapshot dim__card_history %}

{{
    config(
        strategy="timestamp",
        unique_key="card_id",
        updated_at="updated_at",
        hard_deletes="ignore",
        snapshot_meta_column_names={
            "dbt_scd_id": "card_sk",
            "dbt_valid_from": "valid_from",
            "dbt_valid_to": "valid_to",
            "dbt_updated_at": "source_updated_at",
        },
    )
}}

with versions as (
    select
        *,
        row_number() over (partition by card_id order by updated_at desc) as age
    from {{ ref("stg__card") }}
    where _logical_date <= cast('{{ var("logical_date") }}' as date)
)

select
    card_id,
    customer_id,
    brand,
    last4,
    status,
    created_at,
    updated_at,
    {{ utc_date("updated_at") }} as _logical_date,
    {{ run_metadata_columns() }}
from versions
where age = 1

{% endsnapshot %}
