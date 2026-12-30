select
    payment.payment_id,
    {{ utc_date("payment.created_at") }} as payment_date,
    card.card_sk,
    merchant.merchant_sk,
    payment.amount,
    payment.currency,
    converted.amount_eur,
    converted.units_per_eur,
    converted.fx_rate_date,
    payment.status,
    payment.decline_reason,
    payment.created_at,
    {{ utc_date("payment.created_at") }} as _logical_date,
    {{ run_metadata_columns() }}
from {{ ref("stg__payment") }} as payment
-- left joins, so a payment missing a match fails a not-null test instead of vanishing
left join {{ ref("int__payment_fx_converted") }} as converted
    on payment.payment_id = converted.payment_id
left join {{ ref("dim__card") }} as card
    on payment.card_id = card.card_id
    and card.valid_from <= payment.created_at
    and (card.valid_to is null or payment.created_at < card.valid_to)
left join {{ ref("dim__merchant") }} as merchant
    on payment.merchant_id = merchant.merchant_id
    and merchant.valid_from <= payment.created_at
    and (merchant.valid_to is null or payment.created_at < merchant.valid_to)
