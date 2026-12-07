{#
  A model's schema is its Iceberg namespace, used as written: schema shop_mart lands in
  <catalog>.shop_mart. dbt's own version would prefix it with the target's schema
  (the transformation's default namespace), as in analytics_shop_mart.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ custom_schema_name | trim if custom_schema_name else target.schema }}
{%- endmacro %}
