-- a day that was never landed would otherwise build without an error
select count(*) as currencies
from {{ ref("stg__fx_rate") }}
where _logical_date = cast('{{ var("logical_date") }}' as date)
having count(*) <> 5
