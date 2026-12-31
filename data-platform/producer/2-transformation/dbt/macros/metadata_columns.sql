{% macro run_metadata_columns() -%}
    cast('{{ var("loaded_at") }}' as {{ timestamptz_type() }}) as _loaded_at,
    cast('dbt.{{ this.schema }}.{{ this.identifier }}' as varchar) as _source
{%- endmacro %}
