select payment_id
from {{ ref("fact__payment") }}
where fx_rate_date > payment_date
