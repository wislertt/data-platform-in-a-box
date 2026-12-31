select 1 as mismatch
where
    (select count(*) from {{ ref("fact__payment") }})
    <> (select count(*) from {{ ref("stg__payment") }})
