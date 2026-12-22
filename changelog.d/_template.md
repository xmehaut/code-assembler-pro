{#
  towncrier template for CHANGELOG.md. Renders a release in the same shape
  as the entries written by hand before 4.8.0:

      ## [X.Y.Z] - YYYY-MM-DD      <- title_format in pyproject.toml

      ### Fixed

      - Prose bullet, wrapped
        with a two-space indent.

  Sections follow the [[tool.towncrier.type]] order. A type declared with
  showcontent = false ("internal") is never rendered.
#}
{% for section in sections %}
{% for category, definition in definitions.items() if category in sections[section] and definition.showcontent %}

### {{ definition.name }}

{% for text, issues in sections[section][category].items() %}
- {{ text }}{% if issues %} ({{ issues | join(", ") }}){% endif %}

{% endfor %}
{% endfor %}
{% endfor %}
{#- One blank line before the previous release: Jinja drops the
    template's trailing newline, so it is written explicitly. #}
{{ "\n" }}
