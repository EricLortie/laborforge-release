# Workflow Template Syntax Guide

**Last Updated**: November 2025  
**Status**: Production-Ready  
**Template Engine**: Jinja2

---

## Overview

The `TemplateRenderNode` uses **Jinja2** as its template engine, providing powerful template rendering with conditionals, loops, filters, and more.

**Note**: While workflow YAML files use `{{state.key}}` for state interpolation, the `TemplateRenderNode` uses full Jinja2 syntax for more advanced templating needs.

---

## Basic Syntax

### Variables

```jinja2
Hello, {{ username }}!
Your email is: {{ user.email }}
```

### Accessing Nested Data

```jinja2
{{ user.profile.name }}
{{ data.results[0].title }}
```

### Default Values

```jinja2
{{ username | default('Guest') }}
{{ user.age | default(0) }}
```

---

## Conditional Logic

### If/Else Statements

```jinja2
{% if user.is_premium %}
  Welcome, premium user!
{% else %}
  Upgrade to premium for more features.
{% endif %}
```

### Multiple Conditions

```jinja2
{% if user.age < 18 %}
  You are a minor.
{% elif user.age < 65 %}
  You are an adult.
{% else %}
  You are a senior.
{% endif %}
```

### Logical Operators

```jinja2
{% if user.is_active and user.email_verified %}
  Account is fully active.
{% endif %}

{% if user.is_admin or user.is_moderator %}
  You have elevated permissions.
{% endif %}

{% if not user.is_banned %}
  Welcome back!
{% endif %}
```

### Comparison Operators

```jinja2
{% if score > 90 %}
  Excellent!
{% elif score >= 70 %}
  Good job!
{% elif score >= 50 %}
  Passing grade.
{% else %}
  Needs improvement.
{% endif %}
```

---

## Loops

### For Loops

```jinja2
<ul>
{% for item in items %}
  <li>{{ item.name }} - ${{ item.price }}</li>
{% endfor %}
</ul>
```

### Loop with Index

```jinja2
{% for item in items %}
  {{ loop.index }}. {{ item.name }}
{% endfor %}
```

### Loop Variables

- `loop.index`: Current iteration (1-indexed)
- `loop.index0`: Current iteration (0-indexed)
- `loop.first`: True if first iteration
- `loop.last`: True if last iteration
- `loop.length`: Total number of items

```jinja2
{% for item in items %}
  {% if loop.first %}
    <strong>{{ item.name }}</strong> (First item)
  {% elif loop.last %}
    {{ item.name }} (Last item)
  {% else %}
    {{ item.name }}
  {% endif %}
{% endfor %}
```

### Loop with Else

```jinja2
{% for user in users %}
  - {{ user.name }}
{% else %}
  No users found.
{% endfor %}
```

---

## Filters

### String Filters

```jinja2
{{ name | upper }}                    {# JOHN #}
{{ name | lower }}                    {# john #}
{{ name | title }}                    {# John Doe #}
{{ name | capitalize }}               {# John #}
{{ text | truncate(50) }}             {# First 50 chars... #}
{{ text | wordcount }}                {# Number of words #}
{{ text | replace("old", "new") }}    {# Replace text #}
```

### List Filters

```jinja2
{{ items | length }}                  {# Number of items #}
{{ items | first }}                   {# First item #}
{{ items | last }}                    {# Last item #}
{{ items | join(", ") }}              {# Join with comma #}
{{ items | sort }}                    {# Sorted list #}
{{ items | reverse }}                 {# Reversed list #}
```

### Number Filters

```jinja2
{{ price | round(2) }}                {# Round to 2 decimals #}
{{ number | abs }}                    {# Absolute value #}
{{ number | int }}                    {# Convert to integer #}
{{ number | float }}                  {# Convert to float #}
```

### Date Filters (requires datetime objects)

```jinja2
{{ timestamp | datetimeformat }}
{{ timestamp | dateformat }}
```

### JSON Filter

```jinja2
{{ data | tojson }}                   {# Convert to JSON string #}
{{ data | tojson(indent=2) }}         {# Pretty JSON #}
```

---

## Workflow-Specific Context

The `TemplateRenderNode` automatically includes workflow metadata in the template context:

```jinja2
Workflow ID: {{ workflow_id }}
Execution ID: {{ execution_id }}
Ecosystem ID: {{ ecosystem_id }}
```

---

## Examples

### Example 1: Email Template

```jinja2
Subject: Welcome to {{ company_name }}

Dear {{ user.first_name }},

{% if user.is_premium %}
Thank you for upgrading to our premium plan!
{% else %}
Thank you for signing up for our free plan.
{% endif %}

Your account details:
- Email: {{ user.email }}
- Username: {{ user.username }}
- Account created: {{ user.created_at }}

{% if user.referral_code %}
Your referral code is: {{ user.referral_code }}
Share it with friends to earn rewards!
{% endif %}

Best regards,
The {{ company_name }} Team
```

### Example 2: Report Generation

```jinja2
# System Report - {{ report_date }}

## Summary
- Total users: {{ stats.total_users }}
- Active users: {{ stats.active_users }}
- New signups: {{ stats.new_signups }}

## Top Performing Agents
{% for agent in top_agents %}
{{ loop.index }}. **{{ agent.name }}**
   - Conversations: {{ agent.conversation_count }}
   - Avg Response Time: {{ agent.avg_response_time }}ms
   - Success Rate: {{ (agent.success_rate * 100) | round(1) }}%
{% endfor %}

## Recent Issues
{% if issues %}
{% for issue in issues %}
- [{{ issue.severity | upper }}] {{ issue.title }}
  Status: {{ issue.status }}
{% endfor %}
{% else %}
No issues reported.
{% endif %}
```

### Example 3: Dynamic Prompt Generation

```jinja2
You are {{ agent.name }}, {{ agent.role }}.

{% if agent.personality %}
Your personality traits:
{% for trait in agent.personality %}
- {{ trait }}
{% endfor %}
{% endif %}

Current context:
- User: {{ user.name }}
- Conversation history: {{ conversation.message_count }} messages
{% if conversation.last_topic %}
- Last topic: {{ conversation.last_topic }}
{% endif %}

{% if user.preferences %}
User preferences:
{% for key, value in user.preferences.items() %}
- {{ key }}: {{ value }}
{% endfor %}
{% endif %}

Respond to the user's query professionally and helpfully.
```

### Example 4: Conditional Branding (from workflows.yaml)

```jinja2
{% if image_type == 'logo' %}
A professional logo for {{ company_name }}, modern and minimalist design,
vector style, clean lines, {{ primary_color }} and {{ secondary_color }} color scheme,
suitable for digital and print media, white background
{% elif image_type == 'banner' %}
A banner image for {{ company_name }}, {{ banner_width }}x{{ banner_height }} pixels,
featuring {{ theme }} theme, {{ primary_color }} dominant color,
professional and eye-catching design
{% else %}
A generic image for {{ company_name }}, {{ image_type }} style
{% endif %}
```

---

## Advanced Features

### Macros (Reusable Template Blocks)

```jinja2
{% macro render_user(user) %}
  <div class="user-card">
    <h3>{{ user.name }}</h3>
    <p>{{ user.email }}</p>
  </div>
{% endmacro %}

{% for user in users %}
  {{ render_user(user) }}
{% endfor %}
```

### Template Inheritance (File-based)

**base.html**:
```jinja2
<!DOCTYPE html>
<html>
<head>
  <title>{% block title %}Default Title{% endblock %}</title>
</head>
<body>
  {% block content %}{% endblock %}
</body>
</html>
```

**page.html**:
```jinja2
{% extends "base.html" %}

{% block title %}My Page{% endblock %}

{% block content %}
  <h1>Welcome!</h1>
{% endblock %}
```

### Whitespace Control

```jinja2
{%- if condition -%}
  No extra whitespace
{%- endif -%}
```

### Comments

```jinja2
{# This is a comment and won't be rendered #}
```

---

## Workflow Configuration

### Using TemplateRenderNode in Workflows

```yaml
nodes:
  - id: "render_email"
    type: "template_render"
    data:
      config:
        template: |
          Subject: {{ subject }}
          
          Dear {{ user_name }},
          
          {% if is_premium %}
          Thank you for being a premium member!
          {% else %}
          Consider upgrading to premium.
          {% endif %}
        context_keys:
          - subject
          - user_name
          - is_premium
        output_key: "email_body"
        output_format: "text"
```

### State Interpolation vs. Template Rendering

**State Interpolation** (`{{state.key}}`):
- Used in workflow node configurations
- Simple variable replacement
- Evaluated by workflow compiler
- Example: `file_path: "{{state.document_path}}"`

**Template Rendering** (Jinja2):
- Used in `TemplateRenderNode`
- Full template engine with conditionals, loops, filters
- Evaluated at runtime
- Example: `{% if condition %}...{% endif %}`

---

## Limitations & Best Practices

### Limitations

1. **No Arbitrary Code Execution**: Jinja2 sandboxes templates for security
2. **No File System Access**: Templates can't read/write files directly
3. **No Network Requests**: Templates can't make HTTP requests

### Best Practices

1. **Keep Templates Simple**: Complex logic should be in nodes, not templates
2. **Use Filters**: Leverage built-in filters instead of complex expressions
3. **Validate Context**: Ensure required variables exist before rendering
4. **Escape HTML**: Use `{{ variable | e }}` or `{{ variable | escape }}` for HTML output
5. **Use Defaults**: Provide default values for optional variables
6. **Test Templates**: Test with various input scenarios

### Security Considerations

1. **Never Trust User Input**: Always escape user-provided content
2. **Limit Template Complexity**: Avoid deeply nested logic
3. **Use Autoescape**: Enable autoescape for HTML templates
4. **Validate Context Data**: Sanitize data before passing to templates

---

## Testing Templates

### Test Template Rendering

```python
from jinja2 import Template

# Test basic rendering
template = Template("Hello, {{ name }}!")
result = template.render(name="World")
assert result == "Hello, World!"

# Test conditionals
template = Template("""
{% if score > 90 %}
Excellent
{% else %}
Good
{% endif %}
""")
result = template.render(score=95)
assert "Excellent" in result

# Test loops
template = Template("""
{% for item in items %}
- {{ item }}
{% endfor %}
""")
result = template.render(items=["apple", "banana", "cherry"])
assert "apple" in result
assert "banana" in result
```

---

## Comparison: Handlebars vs. Jinja2

The workflows.yaml uses Handlebars-style syntax (`{{#if}}`), but `TemplateRenderNode` uses Jinja2. Here's the conversion:

| Handlebars | Jinja2 | Notes |
|------------|--------|-------|
| `{{#if condition}}` | `{% if condition %}` | If statement |
| `{{else}}` | `{% else %}` | Else clause |
| `{{/if}}` | `{% endif %}` | End if |
| `{{#each items}}` | `{% for item in items %}` | Loop |
| `{{/each}}` | `{% endfor %}` | End loop |
| `{{this}}` | `{{ item }}` | Current item |
| `{{@index}}` | `{{ loop.index0 }}` | Loop index (0-based) |
| `{{variable}}` | `{{ variable }}` | Variable (same) |

**Note**: Workflow YAML files should use Jinja2 syntax in `TemplateRenderNode`, not Handlebars.

---

## Conclusion

The `TemplateRenderNode` provides full Jinja2 templating capabilities, including:
- ✅ Conditional logic (`{% if %}`)
- ✅ Loops (`{% for %}`)
- ✅ Filters (string, list, number)
- ✅ Macros and template inheritance
- ✅ Whitespace control
- ✅ Safe variable access with defaults

For simple variable substitution in workflow configurations, use state interpolation (`{{state.key}}`). For complex template rendering with logic, use the `TemplateRenderNode` with Jinja2 syntax.

---

**References**:
- Jinja2 Documentation: https://jinja.palletsprojects.com/
- LaborForge Implementation: `modules/workflows/nodes/transformations.py`

