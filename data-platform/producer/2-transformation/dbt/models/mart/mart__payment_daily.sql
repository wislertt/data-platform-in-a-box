select
    payment.payment_date,
    merchant.risk_category,
    count(*) as payment_count,
    count(case when payment.status = 'approved' then 1 end) as approved_count,
    count(case when payment.status = 'declined' then 1 end) as declined_count,
    cast(sum(payment.amount_eur) as decimal(18, 2)) as amount_eur,
    cast(
        coalesce(sum(case when payment.status = 'approved' then payment.amount_eur end), 0)
        as decimal(18, 2)
    ) as approved_amount_eur,
    payment.payment_date as _logical_date,
    {{ run_metadata_columns() }}
from {{ ref("fact__payment") }} as payment
inner join {{ ref("dim__merchant") }} as merchant
    on payment.merchant_sk = merchant.merchant_sk
group by payment.payment_date, merchant.risk_category
