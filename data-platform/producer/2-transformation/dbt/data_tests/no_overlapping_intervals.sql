select earlier.card_id as entity_id
from {{ ref("dim__card") }} as earlier
inner join {{ ref("dim__card") }} as later
    on earlier.card_id = later.card_id and earlier.card_sk <> later.card_sk
where
    earlier.valid_from <= later.valid_from
    and (earlier.valid_to is null or later.valid_from < earlier.valid_to)
union all
select earlier.merchant_id as entity_id
from {{ ref("dim__merchant") }} as earlier
inner join {{ ref("dim__merchant") }} as later
    on earlier.merchant_id = later.merchant_id and earlier.merchant_sk <> later.merchant_sk
where
    earlier.valid_from <= later.valid_from
    and (earlier.valid_to is null or later.valid_from < earlier.valid_to)
