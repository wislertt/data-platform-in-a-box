{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ custom_schema_name | trim if custom_schema_name else target.schema }}
{%- endmacro %}

{# `stg__payment.sql` builds `stg.payment`: model names are unique in dbt, table names only in a schema #}
{% macro generate_alias_name(custom_alias_name=none, node=none) -%}
    {{ custom_alias_name | trim if custom_alias_name else node.name.split("__")[-1] }}
{%- endmacro %}
