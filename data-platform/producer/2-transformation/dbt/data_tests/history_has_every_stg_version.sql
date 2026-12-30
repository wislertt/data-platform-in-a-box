-- the way back: drop `dim.card_history` and `dim.merchant_history`, then run `build-day` for every landed date, oldest first
select seen.card_id as entity_id, seen.updated_at
from {{ ref("stg__card") }} as seen
left join {{ ref("dim__card") }} as kept
    on seen.card_id = kept.card_id and seen.updated_at = kept.valid_from
where seen._logical_date <= cast('{{ var("logical_date") }}' as date) and kept.card_id is null
union all
select seen.merchant_id as entity_id, seen.updated_at
from {{ ref("stg__merchant") }} as seen
left join {{ ref("dim__merchant") }} as kept
    on seen.merchant_id = kept.merchant_id and seen.updated_at = kept.valid_from
where seen._logical_date <= cast('{{ var("logical_date") }}' as date) and kept.merchant_id is null
