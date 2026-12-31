{% macro timestamptz_type() -%}
    {{ adapter.dispatch("timestamptz_type")() }}
{%- endmacro %}

{% macro default__timestamptz_type() -%}
    timestamp with time zone
{%- endmacro %}

{% macro trino__timestamptz_type() -%}
    timestamp(6) with time zone
{%- endmacro %}

{# dbt-trino asks for microseconds on Iceberg #}
{% macro trino__current_timestamp() -%}
    current_timestamp(6)
{%- endmacro %}

{% macro utc_date(timestamp_column) -%}
    cast({{ timestamp_column }} at time zone 'UTC' as date)
{%- endmacro %}
