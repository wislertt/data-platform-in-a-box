with fact as (
    select
        payment_date,
        count(*) as payment_count,
        count(case when status = 'approved' then 1 end) as approved_count,
        count(case when status = 'declined' then 1 end) as declined_count,
        sum(amount_eur) as amount_eur,
        coalesce(sum(case when status = 'approved' then amount_eur end), 0) as approved_amount_eur
    from {{ ref("fact__payment") }}
    group by payment_date
),

mart as (
    select
        payment_date,
        sum(payment_count) as payment_count,
        sum(approved_count) as approved_count,
        sum(declined_count) as declined_count,
        sum(amount_eur) as amount_eur,
        sum(approved_amount_eur) as approved_amount_eur
    from {{ ref("mart__payment_daily") }}
    group by payment_date
)

select coalesce(fact.payment_date, mart.payment_date) as payment_date
from fact
full join mart on fact.payment_date = mart.payment_date
where
    fact.payment_count is distinct from mart.payment_count
    or fact.approved_count is distinct from mart.approved_count
    or fact.declined_count is distinct from mart.declined_count
    or fact.amount_eur is distinct from mart.amount_eur
    or fact.approved_amount_eur is distinct from mart.approved_amount_eur
