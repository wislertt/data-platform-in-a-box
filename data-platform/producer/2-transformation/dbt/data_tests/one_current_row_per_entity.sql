select card_id as entity_id
from {{ ref("dim__card") }}
group by card_id
having count(case when is_current then 1 end) <> 1
union all
select merchant_id as entity_id
from {{ ref("dim__merchant") }}
group by merchant_id
having count(case when is_current then 1 end) <> 1
