from django.core.mail import EmailMessage, get_connection
from django.conf import settings
from django.contrib.sessions.models import Session
from django.utils import timezone
from django.contrib.auth.models import User
from django.template.loader import render_to_string
from django.db.models import Count, Q, Sum
import sys
import json
import urllib.parse
import os
from datetime import datetime, date
from calendar import monthrange
from django.shortcuts import redirect
from django.contrib import messages

# Optional — only used if you want server-side PDF export
try:
    from weasyprint import HTML
    WEASYPRINT_AVAILABLE = True
except Exception:
    WEASYPRINT_AVAILABLE = False


# ---------------------------------------------------------------------
# 📨 GENERIC EMAIL ALERT UTILITY (PythonAnywhere-ready)
# ---------------------------------------------------------------------
def send_email_alert(subject, message, recipient_list):
    if not recipient_list:
        print("⚠️ No recipients provided for email alert.", file=sys.stderr)
        return
    if not subject.lower().startswith("[update]"):
        subject = f"[Update] {subject}"
    try:
        if os.environ.get("PYTHONANYWHERE_DOMAIN"):
            connection = get_connection(
                host="smtp.pythonanywhere.com",
                port=587,
                username=settings.EMAIL_HOST_USER,
                password=settings.EMAIL_HOST_PASSWORD,
                use_tls=True,
            )
        else:
            connection = get_connection(fail_silently=False)
        email = EmailMessage(
            subject=subject,
            body=message,
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "datamanagementlico@gmail.com"),
            to=recipient_list,
            connection=connection,
        )
        email.send(fail_silently=False)
        print("✅ Email alert sent successfully.")
    except Exception as e:
        print("⚠️ Failed to send email alert:", e, file=sys.stderr)


# ---------------------------------------------------------------------
# 🔢 SAFE CONVERSIONS
# ---------------------------------------------------------------------
def safe_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------
# 🗺️ AUTO ASSIGN FACILITIES TO DISTRICTS
# ---------------------------------------------------------------------
def auto_assign_district_to_facilities():
    from .models import Facility, District

    all_districts = list(District.objects.all())
    if not all_districts:
        print("⚠️ No districts exist. Please create districts first.")
        return

    for facility in Facility.objects.filter(district__isnull=True):
        facility.district = all_districts[0]
        facility.save()
        print(f"✅ Assigned facility '{facility.name}' to district '{facility.district.name}'")


# ---------------------------------------------------------------------
# 🟢 ACTIVE USER TRACKING
# ---------------------------------------------------------------------
def get_active_users():
    sessions = Session.objects.filter(expire_date__gte=timezone.now())
    user_ids = [
        s.get_decoded().get("_auth_user_id")
        for s in sessions
        if s.get_decoded().get("_auth_user_id")
    ]
    return User.objects.filter(id__in=user_ids)


# ---------------------------------------------------------------------
# 🖼️ GENERATE QUICKCHART URL
# ---------------------------------------------------------------------
def generate_quickchart_url(chart_config, width=600, height=300):
    return f"https://quickchart.io/chart?c={urllib.parse.quote(json.dumps(chart_config))}&w={width}&h={height}&bkg=white"


# ---------------------------------------------------------------------
# 📊 MANAGEMENT REPORT GENERATION
# ---------------------------------------------------------------------
def generate_summary_data(month=None, year=None):
    from .models import Project, MonthlyEntry

    today = timezone.now().date()
    month, year = month or today.month, year or today.year

    label = f"{timezone.datetime(year, month, 1).strftime('%B %Y')}"

    total_projects = Project.objects.count()
    total_kpis = MonthlyEntry.objects.filter(month=month, year=year).count()

    # Top 5 projects by KPI entries
    top_projects_qs = Project.objects.annotate(
        entries_count=Count(
            "indicators__entries",
            filter=Q(indicators__entries__month=month, indicators__entries__year=year)
        )
    ).order_by("-entries_count")[:5]
    top_projects = [{"name": p.name, "entries_count": p.entries_count} for p in top_projects_qs]

    # KPI trend per month
    monthly_labels = [timezone.datetime(year, m, 1).strftime('%b') for m in range(1, 13)]
    monthly_values = [MonthlyEntry.objects.filter(month=m, year=year).count() for m in range(1, 13)]

    # KPI aggregation per project & unit
    all_projects = []
    all_units = set()
    for project in Project.objects.all().order_by("name"):
        entries = MonthlyEntry.objects.filter(indicator__project=project, month=month, year=year).select_related("indicator")
        unit_totals = {}
        for entry in entries:
            unit = entry.indicator.unit or "N/A"
            unit_totals[unit] = unit_totals.get(unit, 0) + (entry.value or 0)
            all_units.add(unit)
        all_projects.append({"name": project.name, "units": unit_totals})
    unit_names = sorted(list(all_units))

    # People reached per project
    people_reached_labels = []
    people_reached_values = []
    for project in Project.objects.all().order_by("name"):
        entries = MonthlyEntry.objects.filter(indicator__project=project, month=month, year=year).select_related("indicator")
        total_reached = sum(e.value or 0 for e in entries if (e.indicator.unit or "").lower() == "people reached")
        people_reached_labels.append(project.name)
        people_reached_values.append(total_reached)

    # Charts config
    trend_chart_config = {
        "type": "line",
        "data": {"labels": monthly_labels, "datasets": [{"label": "KPI Entries", "data": monthly_values, "borderColor": "#1f4e79", "backgroundColor": "#1f4e79", "fill": False, "tension": 0.3}]},
        "options": {"plugins": {"legend": {"position": "bottom"}}}
    }
    top_projects_config = {
        "type": "bar",
        "data": {"labels": [p["name"] for p in top_projects], "datasets": [{"label": "Entries", "data": [p["entries_count"] for p in top_projects], "backgroundColor": "#1f4e79"}]},
        "options": {"plugins": {"legend": {"position": "bottom"}}}
    }
    people_reached_config = {
        "type": "bar",
        "data": {"labels": people_reached_labels, "datasets": [{"label": "People Reached", "data": people_reached_values, "backgroundColor": "#28a745"}]},
        "options": {"plugins": {"legend": {"position": "bottom"}}}
    }

    kpi_trend_url = generate_quickchart_url(trend_chart_config)
    top_projects_url = generate_quickchart_url(top_projects_config)
    people_reached_url = generate_quickchart_url(people_reached_config)

    chart_data = {
        "kpi_trend": {"labels": monthly_labels, "values": monthly_values},
        "top_projects": {"labels": [p["name"] for p in top_projects], "values": [p["entries_count"] for p in top_projects]},
        "people_reached": {"labels": people_reached_labels, "values": people_reached_values}
    }

    return {
        "label": label,
        "month": month,
        "year": year,
        "report_month": timezone.datetime(year, month, 1).strftime('%B'),
        "report_year": year,
        "total_projects": total_projects,
        "total_kpis": total_kpis,
        "top_projects": top_projects,
        "all_projects": all_projects,
        "unit_names": unit_names,
        "chart_data_json": json.dumps(chart_data),
        "chart_data": chart_data,
        "kpi_trend_url": kpi_trend_url,
        "top_projects_url": top_projects_url,
        "people_reached_url": people_reached_url
    }


# ---------------------------------------------------------------------
# 🆚 COMPARE REPORTS
# ---------------------------------------------------------------------
def compare_reports(current_month, current_year):
    from .models import MonthlyEntry
    prev_month = current_month - 1 or 12
    prev_year = current_year - 1 if current_month == 1 else current_year
    current_entries = MonthlyEntry.objects.filter(month=current_month, year=current_year)
    prev_entries = MonthlyEntry.objects.filter(month=prev_month, year=prev_year)

    comparisons = []
    for entry in current_entries:
        prev = prev_entries.filter(indicator=entry.indicator).first()
        change = ((entry.value - prev.value) / prev.value * 100) if (prev and prev.value) else 0
        comparisons.append({
            "indicator": entry.indicator.name,
            "current_value": entry.value,
            "previous_value": prev.value if prev else None,
            "change_percent": round(change, 2)
        })
    return comparisons


# ---------------------------------------------------------------------
# ✉️ SEND MANAGEMENT REPORT
# ---------------------------------------------------------------------

def send_summary_report(recipients, month=None, year=None, subject=None, message=None):
    if not recipients:
        print("⚠️ No recipients provided for management report email.", file=sys.stderr)
        return False

    summary_data = generate_summary_data(month, year)

    try:
        # Use provided message or render HTML template
        html_message = message or render_to_string("core/emails/summary_report.html", summary_data)
        email_subject = subject or f"{summary_data.get('label', 'Summary')} - Performance Summary"
        from_email = getattr(settings, "DEFAULT_FROM_EMAIL", settings.EMAIL_HOST_USER)

        # Always use Gmail SMTP
        connection = get_connection(
            host='smtp.gmail.com',
            port=587,
            username=settings.EMAIL_HOST_USER,
            password=settings.EMAIL_HOST_PASSWORD,
            use_tls=True,
            fail_silently=False
        )

        # Prepare email
        email = EmailMessage(
            subject=email_subject,
            body=html_message,
            from_email=from_email,
            to=recipients,
            connection=connection,
        )
        email.content_subtype = "html"  # Send as HTML
        email.send(fail_silently=False)
        print("✅ Management report sent successfully.")
        return True

    except Exception as e:
        print("⚠️ Failed to send summary report:", e, file=sys.stderr)
        return False


# ---------------------------------------------------------------------
# 📝 MANAGEMENT REPORT PREVIEW
# ---------------------------------------------------------------------
def generate_summary_report_preview(recipients, month=None, year=None):
    month_str = f"Month: {month}" if month else ""
    year_str = f"Year: {year}" if year else f"Year: {datetime.now().year}"

    preview_lines = [
        "----- Monthly Management Report Preview -----",
        f"Recipients: {', '.join(recipients) if recipients else 'No recipients selected'}",
        month_str,
        year_str,
        "---------------------------------------------",
        "Summary of KPIs and performance metrics would appear here.",
        "Charts including KPI trend, top projects, and People Reached per project will render in the actual email using chart_data_json.",
        "---------------------------------------------",
        "This is only a preview. No email is sent."
    ]
    return "\n".join(preview_lines)



# ---------------------------------------------------------------------
# 📆 HELPER FUNCTIONS
# ---------------------------------------------------------------------
def get_month_name(month_number):
    try:
        return timezone.datetime(2000, month_number, 1).strftime("%B")
    except Exception:
        return "Unknown"


def previous_month_year(month=None, year=None):
    if not (month and year):
        today = timezone.now()
        month, year = today.month, today.year
    return (12, year - 1) if month == 1 else (month - 1, year)


def next_month_year(month=None, year=None):
    if not (month and year):
        today = timezone.now()
        month, year = today.month, today.year
    return (1, year + 1) if month == 12 else (month + 1, year)


# ---------------------------------------------------------------------
# ✅ AGGREGATE KPI BY UNIT
# ---------------------------------------------------------------------
def aggregate_kpi_by_unit(projects=None, month=None, year=None):
    from .models import MonthlyEntry, Project

    month, year = month or timezone.now().month, year or timezone.now().year
    result = {}
    if projects is None:
        projects = Project.objects.all()
    for project in projects:
        entries = MonthlyEntry.objects.filter(indicator__project=project, month=month, year=year).select_related("indicator")
        for entry in entries:
            unit = entry.indicator.unit or "N/A"
            result[unit] = result.get(unit, 0) + (entry.value or 0)
    return result


# ---------------------------------------------------------------------
# -------------------- PERIOD PARSING HELPER --------------------
# ---------------------------------------------------------------------

def parse_period_params(request):
    """
    Parse GET parameters for reporting periods.
    Supports yearly, quarterly, monthly, or custom from/to.
    Returns: (from_date, to_date, label, period_type)
    """
    period_type = request.GET.get('period_type', 'yearly')
    from_raw = request.GET.get('from')
    to_raw = request.GET.get('to')
    today = datetime.today().date()

    # explicit from/to given
    if from_raw and to_raw:
        def parse_any(d):
            if len(d) == 7:  # YYYY-MM
                return datetime.strptime(d + "-01", "%Y-%m-%d").date()
            return datetime.strptime(d, "%Y-%m-%d").date()
        try:
            from_date = parse_any(from_raw)
            to_date = parse_any(to_raw)
            if len(to_raw) == 7:  # adjust end-of-month
                last_day = monthrange(to_date.year, to_date.month)[1]
                to_date = datetime(to_date.year, to_date.month, last_day).date()
        except Exception:
            raise ValueError("Invalid from/to date format. Use YYYY-MM or YYYY-MM-DD.")
        label = f"{from_date.isoformat()} → {to_date.isoformat()}"
        return from_date, to_date, label, period_type

    # yearly
    if period_type == 'yearly':
        year = int(request.GET.get('year', today.year))
        return datetime(year, 1, 1).date(), datetime(year, 12, 31).date(), f"Year {year}", 'yearly'

    # quarterly
    if period_type == 'quarterly':
        year = int(request.GET.get('year', today.year))
        quarter = int(request.GET.get('quarter', 1))
        if quarter not in (1, 2, 3, 4):
            raise ValueError("Quarter must be 1..4")
        start_month = 3 * (quarter - 1) + 1
        end_month = start_month + 2
        from_date = datetime(year, start_month, 1).date()
        last_day = monthrange(year, end_month)[1]
        to_date = datetime(year, end_month, last_day).date()
        label = f"Q{quarter} {year}"
        return from_date, to_date, label, 'quarterly'

    # monthly
    if period_type == 'monthly':
        from_month = request.GET.get('from', f"{today.year}-{today.month:02d}")
        to_month = request.GET.get('to', from_month)
        fm = datetime.strptime(from_month + "-01", "%Y-%m-%d").date() if len(from_month) == 7 else datetime.strptime(from_month, "%Y-%m-%d").date()
        tm = datetime.strptime(to_month + "-01", "%Y-%m-%d").date() if len(to_month) == 7 else datetime.strptime(to_month, "%Y-%m-%d").date()
        last_day = monthrange(tm.year, tm.month)[1]
        return datetime(fm.year, fm.month, 1).date(), datetime(tm.year, tm.month, last_day).date(), f"{fm.strftime('%b %Y')} → {tm.strftime('%b %Y')}", 'monthly'

    # fallback
    year = today.year
    return datetime(year, 1, 1).date(), datetime(year, 12, 31).date(), f"Year {year}", 'yearly'



# ---------------------------------------------------------------------
# -------------------- MONTHS BETWEEN --------------------
# ---------------------------------------------------------------------
def months_between(start_date, end_date):
    """Return list of (year, month) tuples from start_date to end_date inclusive."""
    months = []
    year, month = start_date.year, start_date.month
    while (year < end_date.year) or (year == end_date.year and month <= end_date.month):
        months.append((year, month))
        if month == 12:
            month = 1
            year += 1
        else:
            month += 1
    return months


# ---------------------------------------------------------------------
# -------------------- KPI STATUS --------------------
# ---------------------------------------------------------------------
def determine_status(value, target_sum):
    """Return status string based on value vs target_sum."""
    if not target_sum:
        return "unknown"
    pct = (value / target_sum) * 100
    if pct >= 95:
        return "on_track"
    if pct >= 80:
        return "at_risk"
    return "off_track"


# ---------------------------------------------------------------------
# -------------------- INDICATOR VALUE & TARGET --------------------
# ---------------------------------------------------------------------
def indicator_value_in_range(indicator, from_date, to_date):
    fy, fm = from_date.year, from_date.month
    ty, tm = to_date.year, to_date.month
    q_lower = Q(entries__year__gt=fy) | (Q(entries__year=fy) & Q(entries__month__gte=fm))
    q_upper = Q(entries__year__lt=ty) | (Q(entries__year=ty) & Q(entries__month__lte=tm))
    qs = indicator.entries.filter(q_lower & q_upper)
    total = qs.aggregate(total=Sum('value'))['total'] or 0
    trend = []
    for (y, m) in months_between(from_date, to_date):
        val = indicator.entries.filter(year=y, month=m).aggregate(total=Sum('value'))['total'] or 0
        trend.append({'year': y, 'month': m, 'value': int(val)})
    return int(total), trend


def indicator_target_sum_in_range(indicator, from_date, to_date):
    fy, ty = from_date.year, to_date.year
    from .models import IndicatorTarget
    return IndicatorTarget.objects.filter(indicator=indicator, year__gte=fy, year__lte=ty).aggregate(s=Sum('value'))['s'] or 0


# ---------------------------------------------------------------------
# -------------------- ACTIVE PROJECTS --------------------
# ---------------------------------------------------------------------
def get_active_projects_qs(from_date, to_date, include_inactive=False, project_ids=None):
    from .models import Project
    fy, fm = from_date.year, from_date.month
    ty, tm = to_date.year, to_date.month
    q_lower = Q(indicators__entries__year__gt=fy) | (Q(indicators__entries__year=fy) & Q(indicators__entries__month__gte=fm))
    q_upper = Q(indicators__entries__year__lt=ty) | (Q(indicators__entries__year=ty) & Q(indicators__entries__month__lte=tm))
    qs = Project.objects.filter(q_lower & q_upper).distinct()
    if not include_inactive:
        qs = qs.filter(is_active=True)
    if project_ids:
        qs = qs.filter(id__in=project_ids)
    return qs


#Non staf restrictioon
def staff_required(view_func):
    def _wrapped_view(request, *args, **kwargs):

        if not request.user.is_staff:

            # Show warning only once per session flow
            if not request.session.get("permission_denied_shown", False):
                messages.warning(
                    request,
                    "You do not have permission to perform this action."
                )
                request.session["permission_denied_shown"] = True

            return redirect(
                request.META.get("HTTP_REFERER", "dashboard")
            )

        # Clear flag when staff user accesses a valid view
        request.session.pop("permission_denied_shown", None)

        return view_func(request, *args, **kwargs)

    return _wrapped_view

