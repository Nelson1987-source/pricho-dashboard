from django import template
import calendar
from decimal import Decimal, InvalidOperation

register = template.Library()

# -------------------------
# ✅ DICTIONARY ACCESS
# -------------------------

@register.filter
def dict_get(dictionary, key):
    """Safely retrieve a value from a dictionary in templates."""
    if isinstance(dictionary, dict):
        return dictionary.get(key, 0)
    return 0

@register.filter
def get_item(dictionary, key):
    """Alias for dict_get."""
    return dict_get(dictionary, key)

# -------------------------
# ✅ MONTH NAME UTILITIES
# -------------------------

@register.filter
def get_month_name(month_number):
    """Convert a month number (1–12) to its full month name."""
    try:
        return calendar.month_name[int(month_number)]
    except (ValueError, TypeError, IndexError):
        return ""

@register.filter
def get_month_abbr(month_number):
    """Convert a month number (1–12) to its abbreviated month name."""
    try:
        return calendar.month_abbr[int(month_number)]
    except (ValueError, TypeError, IndexError):
        return ""

# -------------------------
# ✅ LIST & ITERABLE HELPERS
# -------------------------

@register.filter
def zip_lists(a, b):
    """Combine two lists for parallel iteration in templates."""
    try:
        return zip(a, b)
    except Exception:
        return []

@register.filter
def list_sum(values):
    """Returns the sum of a list of numbers."""
    try:
        return sum(values)
    except Exception:
        return 0

# -------------------------
# ✅ NUMERIC UTILITIES
# -------------------------

@register.filter
def safe_divide(numerator, denominator):
    """Safe division filter. Returns 0 if denominator is 0 or invalid."""
    try:
        num = Decimal(numerator)
        den = Decimal(denominator)
        if den == 0:
            return 0
        return round(num / den, 2)
    except (InvalidOperation, TypeError, ZeroDivisionError):
        return 0

@register.filter
def as_percent(value, decimals=1):
    """Format a decimal or float as a percentage."""
    try:
        val = float(value) * 100
        return f"{val:.{int(decimals)}f}%"
    except (ValueError, TypeError):
        return "0%"

# -------------------------
# ✅ RANGE UTILITIES
# -------------------------

@register.filter
def get_range_backward(value, start=0):
    """Returns a reversed range from value down to start (inclusive)."""
    try:
        val = int(value)
        start = int(start)
        return range(val, start - 1, -1)
    except (ValueError, TypeError):
        return []

# -------------------------
# ✅ DISPLAY UTILITIES
# -------------------------

@register.filter
def default_blank(value, default="—"):
    """Return default string if value is None or empty."""
    if value in [None, "", "None"]:
        return default
    return value

@register.filter
def highlight_zero(value):
    """Returns CSS style for highlighting zero values."""
    try:
        val = float(value)
        if val == 0:
            return "color:#999;"
        elif val < 0:
            return "color:#dc3545; font-weight:600;"
        return "color:#212529;"
    except (ValueError, TypeError):
        return ""

# -------------------------
# ✅ TABLE HELPERS
# -------------------------

@register.filter
def rowspan_count(items):
    """
    Return the number of rows needed for rowspan.
    Expects a list or queryset.
    """
    try:
        return len(items)
    except Exception:
        return 1

# -------------------------
# ✅ STATUS FORMATTING
# -------------------------

@register.filter
def format_status(value):
    """
    Convert internal status string to human-readable:
    'on_track' -> 'On Track', 'at_risk' -> 'At Risk', etc.
    """
    if not value:
        return "Unknown"
    return str(value).replace("_", " ").title()

# -------------------------
# ✅ REPLACE FILTER
# -------------------------

@register.filter
def replace(value, args):
    """
    Replace substrings in a string.
    Usage: {{ value|replace:"old,new" }}
    Example: "on_track"|replace:"_," " -> "on track"
    """
    try:
        old, new = args.split(",")
        return str(value).replace(old, new)
    except Exception:
        return value

# -------------------------
# ✅ PROGRESS BAR HELPERS
# -------------------------

@register.filter
def progress_color(percent):
    """Return a Bootstrap color class for a progress bar."""
    try:
        p = float(percent)
        if p >= 95:
            return "bg-success"
        elif p >= 80:
            return "bg-warning"
        else:
            return "bg-danger"
    except Exception:
        return "bg-secondary"

# -------------------------
# ✅ SAFE IMAGE RENDERING
# -------------------------

@register.filter
def safe_img(src, alt="Chart"):
    """
    Return HTML for an image tag safely.
    Usage: {{ image_url|safe_img:"Alt Text" }}
    """
    if not src:
        return f'<span style="color:#999;">No image</span>'
    return f'<img src="{src}" class="img-fluid" alt="{alt}">'
