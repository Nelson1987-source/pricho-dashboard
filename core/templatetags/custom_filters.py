from django import template
import calendar

register = template.Library()


@register.filter
def dict_get(dictionary, key):
    """
    Safely get a value from a dictionary in templates.
    Usage:
        {{ mydict|dict_get:"key" }}
    Returns 0 if key is missing.
    """
    try:
        return dictionary.get(key, 0)
    except Exception:
        return 0


@register.filter
def get_item(dictionary, key):
    """
    Alias for dict_get — supports existing templates using get_item.
    """
    return dict_get(dictionary, key)


@register.filter
def get_month_name(month_number):
    """
    Convert month number (1–12) to full month name.
    Example:
        1 → 'January'
    """
    try:
        return calendar.month_name[int(month_number)]
    except (ValueError, TypeError, IndexError):
        return ""


@register.filter
def get_month_abbr(month_number):
    """
    Convert month number (1–12) to abbreviated month name.
    Example:
        1 → 'Jan'
    """
    try:
        return calendar.month_abbr[int(month_number)]
    except (ValueError, TypeError, IndexError):
        return ""


@register.filter
def zip_lists(a, b):
    """
    Zip two lists for simultaneous iteration in templates.
    Example:
        {% for x, y in list1|zip_lists:list2 %}
            {{ x }} - {{ y }}
        {% endfor %}
    """
    try:
        return zip(a, b)
    except Exception:
        return []


@register.filter
def percentage(part, whole):
    """
    Calculate percentage safely.
    Example:
        {{ value|percentage:total }}
    """
    try:
        part = float(part)
        whole = float(whole)
        return round((part / whole) * 100, 1) if whole != 0 else 0
    except Exception:
        return 0


@register.filter
def format_number(value):
    """
    Nicely format large numbers with commas.
    Example:
        12345 → '12,345'
    """
    try:
        return f"{int(value):,}"
    except Exception:
        return value


@register.filter
def replace(value, args):
    """
    Replace substrings in a string.
    Usage:
        {{ mystring|replace:"old,new" }}
    Example:
        {{ "off_track"|replace:"_"," " }} -> "off track"
    """
    try:
        old, new = args.split(',')
        return str(value).replace(old, new)
    except Exception:
        return value


@register.simple_tag
def total(dictionary):
    """
    Sum all values in a dictionary.
    Usage:
        {% total mydict %}
    """
    try:
        return sum(dictionary.values())
    except Exception:
        return 0
