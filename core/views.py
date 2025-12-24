from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db import transaction
from django.http import HttpResponse
import datetime
from django.db.models import Sum
from django.contrib.auth.models import User
from collections import defaultdict
import csv
from django.db.models.functions import TruncMonth
from .models import Project, Indicator, MonthlyEntry
from .forms import ProjectForm, IndicatorForm
from django.shortcuts import render
from django.db.models import Count
from core.models import Report
from core.templatetags.custom_tags import get_month_name
import calendar
import json
from .models import Indicator
from decimal import Decimal
from django.db.models import F, ExpressionWrapper, FloatField
from django.utils.timezone import now
from datetime import timedelta
from django.db.models import Max
from django.template.loader import render_to_string
from datetime import date
from decimal import Decimal, DivisionUndefined, InvalidOperation
from django.shortcuts import render, get_object_or_404, redirect
from django.forms import modelformset_factory
from django.utils import timezone
from .models import Indicator, IndicatorTarget
from .forms import IndicatorTargetForm #from django.shortcuts import render
from decimal import Decimal, InvalidOperation
from django.db import transaction, IntegrityError
import datetime
from collections import defaultdict
from .forms import IndicatorForm
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from django.http import HttpResponse
from openpyxl.utils import get_column_letter
from openpyxl.drawing.image import Image  # for logo
import os
from django.conf import settings
from django.db import models
from django.views.decorators.cache import cache_page
from django.views.decorators.cache import never_cache
from django.contrib.auth.decorators import login_required
from core.utils import staff_required

def safe_int(value, default=0):
    """
    Safely converts a value to integer.
    Returns `default` if value is None, empty string, or invalid.
    """
    try:
        if value in [None, '']:
            return default
        return int(value)
    except (ValueError, TypeError):
        return default


# -----------------------------
# Dashboard
# -----------------------------

from django.db.models import Sum, Prefetch, Q
from .utils import safe_int
import re
from django.contrib.sessions.models import Session
from .models import Project, Indicator, MonthlyEntry, IndicatorTarget, District, Facility
from django.shortcuts import render
from django.views.decorators.cache import cache_page


@never_cache
@login_required
def dashboard(request):
    # Extra safety for installed app
    if not request.user.is_authenticated:
        return redirect('/login/')
    """Dashboard view showing KPIs, comparative analysis, trend analysis, rotating indicators,
    gamification stats, system-wide highlights/risks, and district/facility coverage."""

    today_year = datetime.date.today().year
    selected_year = safe_int(request.GET.get("year"), default=today_year)

    # -----------------------------
    # Selected month for trend display; leaderboard uses last completed month
    # -----------------------------
    from django.utils import timezone as _tz
    now_dt = _tz.now()
    current_month = now_dt.month
    selected_month = safe_int(request.GET.get("month"), default=current_month)
    last_month = current_month - 1 if current_month > 1 else 12
    last_month_year = selected_year if current_month > 1 else selected_year - 1

    # -----------------------------
    # Available years for dropdown
    # -----------------------------
    years_set = set(
        list(MonthlyEntry.objects.values_list("year", flat=True).distinct()) +
        list(IndicatorTarget.objects.values_list("year", flat=True).distinct()) +
        [today_year]
    )
    years = sorted(years_set, reverse=True)

    # -----------------------------
    # Active projects & indicators
    # -----------------------------
    projects = Project.objects.filter(is_active=True)
    total_projects = projects.count()
    all_indicators = Indicator.objects.filter(project__is_active=True, is_active=True).select_related("project")
    total_indicators = all_indicators.count()
    total_entries = MonthlyEntry.objects.filter(year=selected_year, indicator__is_active=True).count()

    # -----------------------------
    # Annual totals & users
    # -----------------------------
    annual_total = safe_int(
        MonthlyEntry.objects.filter(
            year=selected_year,
            indicator__is_active=True,
            indicator__unit__iexact="People Reached"
        ).aggregate(total=Sum("value"))["total"]
    )
    user_count = User.objects.filter(is_active=True).count()

    # -----------------------------
    # Currently active/logged-in users (robust + cleanup)
    # -----------------------------
    from django.utils import timezone
    from datetime import timedelta

    STALE_THRESHOLD = timedelta(minutes=10)
    now = timezone.now()

    user_profile_model = None
    try:
        from core.models import UserProfile as _UP  # noqa: F401
        user_profile_model = _UP
    except Exception:
        user_profile_model = None

    profiles_by_last_activity = False
    if user_profile_model:
        if hasattr(user_profile_model, 'last_activity'):
            profiles_by_last_activity = True
            stale_cutoff = now - STALE_THRESHOLD
            try:
                user_profile_model.objects.filter(last_activity__lt=stale_cutoff, is_online=True).update(is_online=False)
            except Exception:
                pass

    profile_user_ids = []
    if user_profile_model:
        try:
            if profiles_by_last_activity:
                recent_cutoff = now - STALE_THRESHOLD
                recent_profiles = user_profile_model.objects.filter(is_online=True, last_activity__gte=recent_cutoff)
                profile_user_ids = list(recent_profiles.values_list('user_id', flat=True))
            else:
                profile_user_ids = list(user_profile_model.objects.filter(is_online=True).values_list('user_id', flat=True))
        except Exception:
            profile_user_ids = []

    session_user_ids = []
    try:
        sessions = Session.objects.filter(expire_date__gte=now)
        for session in sessions:
            try:
                data = session.get_decoded()
            except Exception:
                continue
            uid = data.get('_auth_user_id') or data.get('_auth_user_backend_user_id')
            if uid:
                try:
                    session_user_ids.append(int(uid))
                except Exception:
                    session_user_ids.append(uid)
    except Exception:
        session_user_ids = []

    combined_user_ids = set([int(u) for u in profile_user_ids if u]) | set([int(u) for u in session_user_ids if u])
    if combined_user_ids:
        active_users_qs = User.objects.filter(id__in=combined_user_ids, is_active=True).order_by('first_name')
    else:
        active_users_qs = User.objects.none()
    active_user_first_names = [u.first_name or u.username for u in active_users_qs]

    # -----------------------------
    # System-wide KPI performance
    # -----------------------------
    system_achieved = system_pending = system_behind = 0
    indicator_entries = MonthlyEntry.objects.filter(
        year=selected_year,
        indicator__is_active=True
    ).values('indicator').annotate(total=Sum('value'))
    indicator_totals = {entry['indicator']: entry['total'] for entry in indicator_entries}

    for ind in all_indicators:
        total_actual = safe_int(indicator_totals.get(ind.id, 0))
        target_obj = IndicatorTarget.objects.filter(indicator=ind, year=selected_year).first()
        target_value = safe_int(target_obj.value) if target_obj else 0

        if target_value == 0:
            system_pending += 1
            continue

        ratio = (total_actual / target_value) * 100
        if ratio >= 90:
            system_achieved += 1
        elif ratio >= 60:
            system_pending += 1
        else:
            system_behind += 1

    system_progress = round((system_achieved / total_indicators) * 100, 2) if total_indicators else 0
    overall_progress = system_progress

    # -----------------------------
    # Overall Trend Calculation (All KPIs)
    # -----------------------------
    monthly_totals = (
        MonthlyEntry.objects.filter(year=selected_year, indicator__is_active=True)
        .values("month")
        .annotate(total=Sum("value"))
        .order_by("month")
    )

    monthly_dict = {entry["month"]: safe_int(entry["total"]) for entry in monthly_totals}

    # Only consider months where total actual > 0
    months_with_positive = [m for m, v in monthly_dict.items() if v > 0]

    if months_with_positive:
        last_month_in_data = max(months_with_positive)
        last_value = monthly_dict[last_month_in_data]

        # Only months with positive values BEFORE last month
        prev_months = [m for m in months_with_positive if m < last_month_in_data]
    else:
        last_month_in_data = 0
        last_value = 0
        prev_months = []

    # Previous month value (if exists)
    prev_value = monthly_dict[max(prev_months)] if prev_months else 0

    # Trend calculation
    if prev_value == 0 and last_value == 0:
        overall_trend = 0
    elif prev_value == 0 and last_value > 0:
        overall_trend = 100
    else:
        overall_trend = round(((last_value - prev_value) / prev_value) * 100, 2)

    # -----------------------------
    # System-wide Highlights & Risks
    # -----------------------------
    highlights, risks = [], []

    for ind in all_indicators:
        total_actual = safe_int(indicator_totals.get(ind.id, 0))
        target_obj = IndicatorTarget.objects.filter(indicator=ind, year=selected_year).first()
        target_value = safe_int(target_obj.value) if target_obj else None
        ratio = (total_actual / target_value * 100) if target_value else 0

        if target_value and ratio >= 90:
            highlights.append({
                "name": ind.name,
                "project": ind.project.name if ind.project else "—",
                "value": total_actual,
                "target": target_value,
                "ratio": round(ratio, 1),
            })
        if target_value and ratio < 60:
            risks.append({
                "name": ind.name,
                "project": ind.project.name if ind.project else "—",
                "value": total_actual,
                "target": target_value,
                "ratio": round(ratio, 1),
            })

    if not highlights:
        temp = []
        for ind in all_indicators:
            total_actual = safe_int(indicator_totals.get(ind.id, 0))
            target_obj = IndicatorTarget.objects.filter(indicator=ind, year=selected_year).first()
            target_value = safe_int(target_obj.value) if target_obj else 0
            ratio = (total_actual / target_value * 100) if target_value else 0
            temp.append({
                "name": ind.name,
                "project": ind.project.name if ind.project else "—",
                "value": total_actual,
                "target": target_value,
                "ratio": round(ratio, 1),
            })
        highlights = sorted(temp, key=lambda x: x['ratio'], reverse=True)[:3]

    if not risks:
        temp = []
        for ind in all_indicators:
            total_actual = safe_int(indicator_totals.get(ind.id, 0))
            target_obj = IndicatorTarget.objects.filter(indicator=ind, year=selected_year).first()
            target_value = safe_int(target_obj.value) if target_obj else 0
            ratio = (total_actual / target_value * 100) if target_value else 0
            temp.append({
                "name": ind.name,
                "project": ind.project.name if ind.project else "—",
                "value": total_actual,
                "target": target_value,
                "ratio": round(ratio, 1),
            })
        risks = sorted(temp, key=lambda x: x['ratio'])[:3]

    # -----------------------------
    # User projects & gamification
    # -----------------------------
    user_projects = Project.objects.filter(coordinator=request.user, is_active=True)
    if not user_projects.exists():
        user_projects = Project.objects.filter(
            coordinator__first_name=request.user.first_name,
            coordinator__last_name=request.user.last_name,
            is_active=True
        )

    user_projects_count = user_projects.count()
    user_project_indicators = Indicator.objects.filter(project__in=user_projects, is_active=True)
    user_total_indicators = user_project_indicators.count()
    user_kpi_url = f"/projects/{user_projects.first().id}/kpis/" if user_projects.exists() else "#"

    # -----------------------------
    # Corrected User KPI Progress (YTD vs Annual) — consider all entries for user's project
    # -----------------------------
    user_achieved = user_pending = user_behind = 0

    # Remove 'created_by=request.user' to include all entries for the user's project indicators
    user_entries = MonthlyEntry.objects.filter(
        year=selected_year,
        indicator__in=user_project_indicators
    ).values('indicator').annotate(total=Sum('value'))

    user_totals = {entry['indicator']: entry['total'] for entry in user_entries}

    for ind in user_project_indicators:
        # YTD actual (sum of all entries for this indicator)
        ytd_actual = safe_int(user_totals.get(ind.id, 0))

        # Annual target
        target_obj = IndicatorTarget.objects.filter(indicator=ind, year=selected_year).first()
        annual_target = safe_int(target_obj.value) if target_obj else 0

        # Status
        if annual_target == 0:
            user_pending += 1
        else:
            progress_pct = (ytd_actual / annual_target) * 100
            if progress_pct >= 100:
                user_achieved += 1
            elif ytd_actual == 0:
                user_pending += 1
            else:
                user_behind += 1

    user_progress = round((user_achieved / user_total_indicators) * 100, 2) if user_total_indicators else 0


    # -----------------------------
    # Comparative & Trend Analysis (People Reached only)
    # -----------------------------
    comparative_labels, comparative_actuals, comparative_targets = [], [], []
    for proj in projects:
        comparative_labels.append(proj.name)
        active_indicators = Indicator.objects.filter(project=proj, is_active=True)
        actual_total = safe_int(
            MonthlyEntry.objects.filter(
                year=selected_year,
                indicator__in=active_indicators,
                indicator__unit__iexact="People Reached"
            ).aggregate(total=Sum("value"))["total"]
        )
        indicator_total = safe_int(
            IndicatorTarget.objects.filter(
                indicator__in=active_indicators,
                year=selected_year,
                indicator__unit__iexact="People Reached"
            ).aggregate(total=Sum("value"))["total"]
        )
        comparative_actuals.append(actual_total)
        comparative_targets.append(indicator_total)

    trend_months, trend_actuals, trend_targets = [], [], []
    total_annual_target = safe_int(
        IndicatorTarget.objects.filter(
            year=selected_year,
            indicator__unit__iexact="People Reached",
            indicator__is_active=True
        ).aggregate(total=Sum("value"))["total"]
    )
    monthly_target = int(total_annual_target / 12) if total_annual_target else 0
    for month_num in range(1, 13):
        trend_months.append(datetime.date(1900, month_num, 1).strftime("%b"))
        monthly_actual = safe_int(
            MonthlyEntry.objects.filter(
                year=selected_year,
                month=month_num,
                indicator__unit__iexact="People Reached",
                indicator__is_active=True
            ).aggregate(total=Sum("value"))["total"]
        )
        trend_actuals.append(monthly_actual)
        trend_targets.append(monthly_target)

    # -----------------------------
    # Rotating Indicators
    # -----------------------------
    indicators_data = []
    for ind in all_indicators:
        total_actual = safe_int(indicator_totals.get(ind.id, 0))
        last_entry = MonthlyEntry.objects.filter(indicator=ind, year=selected_year).order_by("-id").first()
        prev_entry_qs = MonthlyEntry.objects.filter(indicator=ind, year=selected_year).order_by("-id")[1:2]
        previous_value = safe_int(prev_entry_qs[0].value) if prev_entry_qs else 0
        last_value = safe_int(last_entry.value) if last_entry else 0
        target_obj = IndicatorTarget.objects.filter(indicator=ind, year=selected_year).first()
        target_value = safe_int(target_obj.value) if target_obj else 0
        indicators_data.append({
            "id": ind.id,
            "name": ind.name,
            "project": ind.project.name if ind.project else None,
            "value": total_actual,
            "target": target_value,
            "previous_value": previous_value,
            "last_month_value": last_value,
        })

    # -----------------------------
    # Districts & Facilities Coverage (ACTIVE ONLY)
    # -----------------------------
    districts = District.objects.filter(is_active=True)
    facilities = Facility.objects.filter(is_active=True, projects__is_active=True).distinct()
    total_facilities = facilities.count()
    district_coverage = []

    for district in districts:
        district_facilities_count = facilities.filter(district=district).count()
        percentage = round((district_facilities_count / total_facilities) * 100, 2) if total_facilities else 0
        district_coverage.append({
            "district": district,
            "facility_count": district_facilities_count,
            "percentage": percentage,
            "display": f"{district.name} ({percentage}%)"
        })

    total_covered_facilities = sum(d['facility_count'] for d in district_coverage)
    total_coverage_percent = round((total_covered_facilities / total_facilities) * 100, 2) if total_facilities else 0

    # -----------------------------
    # Gender KPI Calculations
    # -----------------------------
    male_terms = ["male", "males", "man", "men", "boy", "boys"]
    female_terms = ["female", "females", "woman", "women", "girl", "girls", "agyw", "agyws"]

    male_regex = re.compile(r'\b(' + '|'.join(male_terms) + r')\b', re.IGNORECASE)
    female_regex = re.compile(r'\b(' + '|'.join(female_terms) + r')\b', re.IGNORECASE)

    gender_counts = {"male": 0, "female": 0, "neutral": 0}

    for ind in all_indicators:
        name = ind.name.lower().strip()
        if female_regex.search(name):
            gender_counts["female"] += 1
        elif male_regex.search(name):
            gender_counts["male"] += 1
        else:
            gender_counts["neutral"] += 1

    total_gender = sum(gender_counts.values()) or 1
    overall_gender = {
        "female_count": gender_counts["female"],
        "male_count": gender_counts["male"],
        "neutral_count": gender_counts["neutral"],
        "total_gender_kpis": total_gender,
        "female_percent": round(gender_counts["female"] / total_gender * 100, 1),
        "male_percent": round(gender_counts["male"] / total_gender * 100, 1),
        "neutral_percent": round(gender_counts["neutral"] / total_gender * 100, 1),
    }

    # -----------------------------
    # KPI Summary Cards
    # -----------------------------
    stats = [
        {"label": "Projects", "value": total_projects, "icon": "fas fa-folder-open", "bg_gradient": "linear-gradient(135deg, #6a11cb, #2575fc)", "url": "/projects/"},
        {"label": "Indicators", "value": total_indicators, "icon": "fas fa-bullseye", "bg_gradient": "linear-gradient(135deg, #11998e, #38ef7d)", "url": "/projects/"},
        {"label": f"People Reached ({selected_year})", "value": annual_total, "icon": "fas fa-calendar-alt", "bg_gradient": "linear-gradient(135deg, #f7971e, #ffd200)", "url": "#"},
        {"label": "Active Users", "value": user_count, "icon": "fas fa-users", "bg_gradient": "linear-gradient(135deg, #ff416c, #ff4b2b)", "url": "/profile/"},
    ]

    # -----------------------------
    # Leaderboard (LAST MONTH)
    # -----------------------------
    coordinator_stats = {}
    targets_qs = IndicatorTarget.objects.filter(year=last_month_year)
    targets_map = {t.indicator_id: safe_int(t.value) for t in targets_qs}

    monthly_entries_qs = MonthlyEntry.objects.filter(year=last_month_year, month=last_month)
    monthly_indicator_agg = monthly_entries_qs.values('indicator').annotate(total=Sum('value'))
    monthly_actuals_map = {e['indicator']: safe_int(e['total']) for e in monthly_indicator_agg}

    for proj in Project.objects.filter(is_active=True).select_related('coordinator'):
        coordinator = proj.coordinator
        if not coordinator:
            continue
        coord_id = coordinator.id
        if coord_id not in coordinator_stats:
            coordinator_stats[coord_id] = {"sum_pct": 0.0, "count_pct": 0, "monthly_total": 0}

        proj_indicators = Indicator.objects.filter(project=proj, is_active=True).values_list('id', flat=True)
        for ind_id in proj_indicators:
            monthly_actual = monthly_actuals_map.get(ind_id, 0)
            annual_target = targets_map.get(ind_id, 0)
            monthly_target = int(annual_target / 12) if annual_target else 0
            coordinator_stats[coord_id]["monthly_total"] += monthly_actual
            if monthly_target > 0:
                pct = (monthly_actual / monthly_target) * 100
                coordinator_stats[coord_id]["sum_pct"] += pct
                coordinator_stats[coord_id]["count_pct"] += 1

    leaderboard_candidates = []
    for uid, stats_ in coordinator_stats.items():
        user_obj = User.objects.filter(id=uid).first()
        if not user_obj:
            continue
        count_pct = stats_.get("count_pct", 0)
        avg_pct = (stats_["sum_pct"] / count_pct) if count_pct else None
        monthly_total = stats_.get("monthly_total", 0)
        avg_pct_for_sort = avg_pct if avg_pct is not None else 0.0
        leaderboard_candidates.append({
            "user": user_obj,
            "username": f"{user_obj.first_name} {user_obj.last_name}".strip() or user_obj.username,
            "avg_achievement_pct": round(avg_pct, 1) if avg_pct is not None else None,
            "avg_achievement_for_sort": avg_pct_for_sort,
            "monthly_points": monthly_total,
        })

    top_users = sorted(
        leaderboard_candidates,
        key=lambda x: (x['avg_achievement_for_sort'], x['monthly_points']),
        reverse=True
    )[:3]

    for tu in top_users:
        pts = tu['monthly_points']
        badges = []
        if pts >= 1000:
            badges.append("Gold")
        elif pts >= 500:
            badges.append("Silver")
        elif pts >= 100:
            badges.append("Bronze")
        tu['badges'] = badges

    # -----------------------------
    # User Badges
    # -----------------------------
    user_badges = []
    if user_total_indicators:
        if user_progress >= 90:
            user_badges.append("Gold")
        elif user_progress >= 60:
            user_badges.append("Silver")
        elif user_progress > 0:
            user_badges.append("Bronze")
        else:
            user_badges.append("No Badge")

    # -----------------------------
    # Context
    # -----------------------------
    context = {
        "projects": projects,
        "total_projects": total_projects,
        "total_indicators": total_indicators,
        "total_entries": total_entries,
        "current_year": today_year,
        "selected_year": selected_year,
        "selected_month": selected_month,
        "years": years,
        "annual_total": annual_total,
        "user_count": user_count,
        "active_users": active_users_qs,
        "active_user_first_names": active_user_first_names,
        "comparative_labels": comparative_labels,
        "comparative_actuals": comparative_actuals,
        "comparative_targets": comparative_targets,
        "trend_months": trend_months,
        "trend_actuals": trend_actuals,
        "trend_targets": trend_targets,
        "indicators": indicators_data,
        "districts": districts,
        "facilities": facilities,
        "district_coverage": district_coverage,
        "total_coverage_percent": total_coverage_percent,
        "stats": stats,
        "system_achieved": system_achieved,
        "system_pending": system_pending,
        "system_behind": system_behind,
        "system_progress": system_progress,
        "overall_progress": overall_progress,
        "overall_trend": overall_trend,
        "user_achieved": user_achieved,
        "user_pending": user_pending,
        "user_behind": user_behind,
        "user_progress": user_progress,
        "highlights": highlights,
        "risks": risks,
        "user_projects_count": user_projects_count,
        "user_total_indicators": user_total_indicators,
        "user_kpi_url": user_kpi_url,
        "top_users": [
            {
                "username": t["username"],
                "total_points": t["monthly_points"],
                "badges": t.get("badges", []),
                "avg_achievement_pct": t["avg_achievement_pct"],
            } for t in top_users
        ],
        "user_badges": user_badges,
        "gender_counts": gender_counts,
        "overall_gender": overall_gender,
    }

    return render(request, "core/dashboard.html", context)




@login_required
def project_detail(request, pk):
    """
    Show project details with monthly KPI grid.
    Only includes active projects and active indicators.
    """
    # Ensure project is active
    project = get_object_or_404(Project.objects.filter(is_active=True), pk=pk)

    # Only active indicators for this project
    indicators = Indicator.objects.filter(project=project, is_active=True)

    months = list(range(1, 13))
    year = int(request.GET.get("year", datetime.datetime.now().year))

    # --- Build KPI grid ---
    grid = {}
    for ind in indicators:
        grid[ind.id] = {}
        for month in months:
            entry = MonthlyEntry.objects.filter(
                indicator=ind, year=year, month=month
            ).first()
            grid[ind.id][month] = entry.value if entry else None

    return render(request, "core/project_detail.html", {
        "project": project,
        "indicators": indicators,
        "months": months,
        "year": year,
        "grid": grid,
    })


# -----------------------------
# KPI Data Entry View (Strict Numeric Validation)
# -----------------------------

@login_required
def project_kpis(request, pk):
    """
    KPI Data entry for a project.
    Only active projects and active indicators are included.
    Handles monthly entries and optional annual target updates.
    Strictly rejects non-numeric values (letters, commas, dots, symbols).
    """
    # Ensure project is active
    project = get_object_or_404(Project.objects.filter(is_active=True), pk=pk)

    # Only active indicators
    indicators = Indicator.objects.filter(project=project, is_active=True)

    months = list(range(1, 13))
    year = int(request.GET.get("year", request.POST.get("year", datetime.datetime.now().year)))

    errors = defaultdict(dict)  # {indicator_id: {month: error_message}}

    # -------------------------
    # Handle POST: bulk monthly values + optional target updates
    # -------------------------
    if request.method == "POST":
        with transaction.atomic():
            for ind in indicators:
                # --- Update monthly entries ---
                for month in months:
                    field_name = f"val_{ind.id}_{month}"
                    raw_val = request.POST.get(field_name, "").strip()
                    if raw_val == "":
                        continue
                    if not raw_val.isdigit():
                        errors[ind.id][month] = "Only whole numbers allowed"
                        continue
                    val = int(raw_val)
                    MonthlyEntry.objects.update_or_create(
                        indicator=ind,
                        year=year,
                        month=month,
                        defaults={"value": val, "created_by": request.user},
                    )

                # --- Update annual target if provided ---
                target_field = f"target_{ind.id}"
                raw_target = request.POST.get(target_field, "").strip()
                if raw_target != "":
                    if not raw_target.isdigit():
                        errors[ind.id]["target"] = "Only whole numbers allowed"
                        continue
                    target_val = int(raw_target)
                    IndicatorTarget.objects.update_or_create(
                        indicator=ind,
                        year=year,
                        defaults={"value": target_val},
                    )

                # --- Update indicator progress ---
                total_val = MonthlyEntry.objects.filter(indicator=ind, year=year).aggregate(
                    total=Sum("value")
                )["total"] or 0
                ind.current_value = total_val
                ind.update_progress()

        # -------------------------
        # Handle messages and redirect
        # -------------------------
        if any(errors[ind.id] for ind in indicators):
            messages.warning(request, "Some cells contained invalid values. Only whole numbers are allowed. Please correct them.")
        else:
            messages.success(request, "KPI data and targets saved successfully!")
            return redirect("project_kpis", pk=project.id)

    # -------------------------
    # Prepare grid + totals
    # -------------------------
    grid = defaultdict(dict)
    totals = {}              # Row totals per indicator
    monthly_totals = {}      # Column totals across indicators
    grand_total = 0          # Bottom-right grand total

    # Fetch targets for all indicators for this year
    targets = IndicatorTarget.objects.filter(indicator__in=indicators, year=year)
    target_dict = {t.indicator_id: int(t.value) for t in targets}

    # --- Auto-create target for new indicators ---
    for ind in indicators:
        if ind.id not in target_dict:
            target_obj, created = IndicatorTarget.objects.get_or_create(
                indicator=ind,
                year=year,
                defaults={"value": 0},  # integer default
            )
            target_dict[ind.id] = int(target_obj.value)

    # Build grid and row totals
    for ind in indicators:
        row_total = 0
        for month in months:
            entry = MonthlyEntry.objects.filter(indicator=ind, year=year, month=month).first()
            val = int(entry.value) if entry else 0
            grid[ind.id][month] = val if val != 0 else None
            row_total += val
        totals[ind.id] = row_total
        grand_total += row_total

    # Build column totals
    for month in months:
        monthly_totals[month] = sum(grid[ind.id].get(month, 0) or 0 for ind in indicators)

    context = {
        "project": project,
        "indicators": indicators,
        "months": months,
        "year": year,
        "grid": grid,
        "totals": totals,
        "monthly_totals": monthly_totals,
        "grand_total": grand_total,
        "target_dict": target_dict,
        "errors": errors,  # Pass errors to template
    }

    return render(request, "core/project_kpis.html", context)


# -------------------------
# ADD PROJECT (Active Facilities + Active Districts + Active Users)
# -------------------------
from django.contrib.auth import get_user_model

User = get_user_model()
@login_required
@staff_required
def project_add(request):
    all_donors = Donor.objects.all().order_by('name')

    # ✅ Only active facilities, districts, and users
    all_facilities = Facility.objects.filter(is_active=True).order_by('name')
    all_districts = District.objects.filter(is_active=True).order_by('name')
    all_users = User.objects.filter(is_active=True).order_by('username')

    form = ProjectForm(request.POST or None)

    # Precompute selected values for template
    selected_donors = request.POST.getlist('donors') if request.method == "POST" else []
    selected_facilities = request.POST.getlist('facilities') if request.method == "POST" else []
    selected_districts = request.POST.getlist('districts') if request.method == "POST" else []
    selected_coordinator = request.POST.get('coordinator') if request.method == "POST" else None
    selected_main_donor = request.POST.get('main_donor') if request.method == "POST" else None

    if request.method == "POST" and form.is_valid():
        project = form.save(commit=False)

        # Assign coordinator (only active users allowed)
        project.coordinator = User.objects.filter(id=selected_coordinator, is_active=True).first() if selected_coordinator else None

        project.save()

        # Assign ManyToMany fields (only active facilities/districts allowed)
        project.donors.set(selected_donors)
        project.facilities.set(Facility.objects.filter(id__in=selected_facilities, is_active=True))
        project.districts.set(District.objects.filter(id__in=selected_districts, is_active=True))

        messages.success(request, "Project added successfully!")
        return redirect("projects")

    context = {
        "form": form,
        "title": "Add Project",
        "all_donors": all_donors,
        "all_facilities": all_facilities,
        "all_districts": all_districts,
        "all_users": all_users,
        "project": None,
        "selected_donors": selected_donors,
        "selected_facilities": selected_facilities,
        "selected_districts": selected_districts,
        "selected_coordinator": selected_coordinator,
        "selected_main_donor": selected_main_donor,
    }
    return render(request, "core/project_form.html", context)



# -------------------------
# EDIT PROJECT (Active Facilities + Active Districts + Active Users)
# -------------------------
@login_required
@staff_required
def project_edit(request, pk):
    project = get_object_or_404(Project, pk=pk)

    # Dropdowns for template (only active options)
    all_donors = Donor.objects.all().order_by('name')
    all_facilities = Facility.objects.filter(is_active=True).order_by('name')
    all_districts = District.objects.filter(is_active=True).order_by('name')
    all_users = User.objects.filter(is_active=True).order_by('username')

    # Form instance handles initial values including coordinator, donors, main_donor
    form = ProjectForm(request.POST or None, instance=project)

    if request.method == "POST" and form.is_valid():
        project = form.save(commit=False)
        project.save()

        # Save M2M fields
        selected_donors = request.POST.getlist('donors')
        selected_facilities = request.POST.getlist('facilities')
        selected_districts = request.POST.getlist('districts')

        project.donors.set(selected_donors)
        project.facilities.set(Facility.objects.filter(id__in=selected_facilities, is_active=True))
        project.districts.set(District.objects.filter(id__in=selected_districts, is_active=True))

        messages.success(request, "Project updated successfully!")
        return redirect("projects")

    # Pre-selected values for template rendering
    selected_donors = [str(d.id) for d in project.donors.all()]
    selected_facilities = [str(f.id) for f in project.facilities.filter(is_active=True)]
    selected_districts = [str(d.id) for d in project.districts.filter(is_active=True)]
    selected_main_donor = str(project.main_donor.id) if project.main_donor else None
    selected_coordinator = project.coordinator.id if project.coordinator else None

    context = {
        "form": form,
        "title": "Edit Project",
        "all_donors": all_donors,
        "all_facilities": all_facilities,
        "all_districts": all_districts,
        "all_users": all_users,
        "project": project,
        "selected_donors": selected_donors,
        "selected_facilities": selected_facilities,
        "selected_districts": selected_districts,
        "selected_main_donor": selected_main_donor,
        "selected_coordinator": selected_coordinator,  # passes to template if needed
    }
    return render(request, "core/project_form.html", context)




@login_required
@staff_required
def project_delete(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if request.method == "POST":
        project.delete()
        messages.success(request, "Project deleted successfully!")
        return redirect("projects")
    return render(request, "core/project_confirm_delete.html", {"project": project})




# -----------------------------
# Add KPI view
# -----------------------------
@login_required
@staff_required
def indicator_add(request, project_pk):
    project = get_object_or_404(Project, pk=project_pk)
    current_year = timezone.now().year
    years = [current_year - 2, current_year - 1, current_year, current_year + 1, current_year + 2]

    if request.method == "POST":
        form = IndicatorForm(request.POST)
        if form.is_valid():
            # Save Indicator instance first
            indicator = form.save(commit=False)
            indicator.project = project
            indicator.save()

            # Handle KPI target for selected year
            target_val_raw = form.cleaned_data.get("target")
            target_year_raw = request.POST.get("year", current_year)

            try:
                target_year = int(target_year_raw)
            except (ValueError, TypeError):
                target_year = current_year

            # Validate numeric target before saving
            if target_val_raw is not None and str(target_val_raw).strip() != "":
                try:
                    target_val = safe_int(target_val_raw)
                except ValueError:
                    messages.warning(
                        request,
                        "Invalid target value. Only whole numbers are allowed."
                    )
                    return render(
                        request,
                        "core/indicators/indicator_form.html",
                        {
                            "form": form,
                            "project": project,
                            "title": "Add KPI",
                            "now": timezone.now(),
                            "years": years,
                            "selected_year": target_year,
                        },
                    )

                IndicatorTarget.objects.update_or_create(
                    indicator=indicator,
                    year=target_year,
                    defaults={"value": target_val},
                )
            else:
                # If target is empty, default to 0
                IndicatorTarget.objects.update_or_create(
                    indicator=indicator,
                    year=target_year,
                    defaults={"value": 0},
                )

            messages.success(request, "KPI added successfully!")
            return redirect("project_detail", pk=project.pk)
        else:
            messages.warning(request, "Please correct the errors in the form.")
    else:
        form = IndicatorForm()

    return render(
        request,
        "core/indicators/indicator_form.html",
        {
            "form": form,
            "project": project,
            "title": "Add KPI",
            "now": timezone.now(),
            "years": years,
            "selected_year": current_year,
        },
    )




# -----------------------------
# Edit KPI view
# -----------------------------

@login_required
@staff_required
def indicator_edit(request, project_pk, pk):
    project = get_object_or_404(Project, pk=project_pk)
    indicator = get_object_or_404(Indicator, pk=pk, project=project)
    current_year = timezone.now().year
    years = [current_year - 2, current_year - 1, current_year, current_year + 1, current_year + 2]

    # Pre-fill current-year target if it exists
    try:
        current_target = IndicatorTarget.objects.get(indicator=indicator, year=current_year)
        initial_data = {"target": current_target.value}
        selected_year = current_year
    except IndicatorTarget.DoesNotExist:
        initial_data = {}
        selected_year = current_year

    if request.method == "POST":
        form = IndicatorForm(request.POST, instance=indicator, initial=initial_data)
        if form.is_valid():
            indicator = form.save(commit=False)
            indicator.project = project
            indicator.save()

            # Handle KPI target for selected year
            target_val_raw = form.cleaned_data.get("target")
            target_year_raw = request.POST.get("year", current_year)

            try:
                target_year = int(target_year_raw)
            except (ValueError, TypeError):
                target_year = current_year

            # Validate numeric target before saving
            if target_val_raw is not None and str(target_val_raw).strip() != "":
                try:
                    target_val = safe_int(target_val_raw)
                    IndicatorTarget.objects.update_or_create(
                        indicator=indicator,
                        year=target_year,
                        defaults={"value": target_val},
                    )
                    messages.success(request, "KPI updated successfully!")
                    return redirect("project_detail", pk=project.pk)
                except ValueError:
                    messages.warning(
                        request,
                        "Invalid target value. Only whole numbers are allowed."
                    )
            else:
                # If target is empty, default to 0
                IndicatorTarget.objects.update_or_create(
                    indicator=indicator,
                    year=target_year,
                    defaults={"value": 0},
                )
                messages.success(request, "KPI updated successfully!")
                return redirect("project_detail", pk=project.pk)
        else:
            messages.warning(request, "Please correct the errors in the form.")
    else:
        form = IndicatorForm(instance=indicator, initial=initial_data)

    return render(
        request,
        "core/indicators/indicator_form.html",
        {
            "form": form,
            "project": project,
            "indicator": indicator,
            "title": "Edit KPI",
            "now": timezone.now(),
            "years": years,
            "selected_year": selected_year,
        },
    )


@login_required
@staff_required
def indicator_delete(request, project_pk, pk):
    project = get_object_or_404(Project, pk=project_pk)
    indicator = get_object_or_404(Indicator, pk=pk, project=project)
    if request.method == "POST":
        indicator.delete()
        messages.success(request, "KPI deleted successfully!")
        return redirect("project_detail", pk=project.pk)
    return render(request, "core/indicators/indicator_confirm_delete.html",
                  {"project": project, "indicator": indicator})


# views.py
from .models import Project

# -------------------------
# USER PROFILE
# -------------------------
@login_required
def profile(request):
    user = request.user

    # -------------------------
    # Fetch projects coordinated by this user
    # -------------------------
    # Option 1 (Preferred): Match by user FK directly
    projects_coordinated = (
        Project.objects.filter(coordinator=user)
        .select_related('main_donor')      # reduce DB queries for main_donor
        .prefetch_related('facilities')    # reduce DB queries for facilities
        .order_by('name')                  # sort alphabetically
    )

    # Option 2: Match by full name (first + last name)
    if not projects_coordinated.exists():
        projects_coordinated = (
            Project.objects.filter(
                coordinator__first_name=user.first_name,
                coordinator__last_name=user.last_name
            )
            .select_related('main_donor')
            .prefetch_related('facilities')
            .order_by('name')
        )

    # Count to simplify template conditional checks
    projects_count = projects_coordinated.count()

    context = {
        'user': user,
        'projects_coordinated': projects_coordinated,
        'projects_count': projects_count,
    }

    return render(request, "core/profile.html", context)



# -------------------------
# LIST PROJECTS WITH FACILITIES, DISTRICTS & MULTIPLE DONORS
# -------------------------
@login_required
def projects(request):
    """
    List all projects with active facilities/districts only.
    Handle updates via POST (form or AJAX) and persist changes correctly.
    """
    # -----------------------------
    # Only active facilities/districts/donors
    # -----------------------------
    projects_qs = Project.objects.all().order_by('name')
    all_facilities = Facility.objects.filter(is_active=True).order_by('name')
    all_districts = District.objects.filter(is_active=True).order_by('name')
    all_donors = Donor.objects.all().order_by('name')

    # -----------------------------
    # Handle updates (AJAX or form)
    # -----------------------------
    if request.method == "POST":
        # AJAX JSON request
        if request.content_type == "application/json":
            try:
                data = json.loads(request.body)
                project_id = data.get("project_id")
                project = get_object_or_404(Project, pk=project_id)

                facilities_ids = data.get("facilities")
                if facilities_ids is not None:
                    # Only active facilities
                    active_facilities = all_facilities.filter(id__in=facilities_ids)
                    project.facilities.set(active_facilities)

                    # Only active districts linked to selected facilities
                    active_districts = District.objects.filter(
                        facilities__in=active_facilities, is_active=True
                    ).distinct()
                    project.districts.set(active_districts)

                districts_ids = data.get("districts")
                if districts_ids is not None:
                    # Only active districts
                    active_districts = all_districts.filter(id__in=districts_ids)
                    project.districts.set(active_districts)

                project.save()
                return JsonResponse({"status": "success"})
            except (json.JSONDecodeError, KeyError):
                return JsonResponse({"status": "error", "message": "Invalid JSON"}, status=400)

        # Standard form submission
        if "facilities_submit" in request.POST or "districts_submit" in request.POST:
            project_id = request.POST.get("project_id")
            project = get_object_or_404(Project, pk=project_id)

            if "facilities_submit" in request.POST:
                selected_facilities = request.POST.getlist("facilities")
                active_facilities = all_facilities.filter(id__in=selected_facilities)
                project.facilities.set(active_facilities)

                # Only active districts linked to selected facilities
                active_districts = District.objects.filter(
                    facilities__in=active_facilities, is_active=True
                ).distinct()
                project.districts.set(active_districts)
                messages.success(request, f"Facilities and districts updated for project '{project.name}'.")

            if "districts_submit" in request.POST:
                selected_districts = request.POST.getlist("districts")
                active_districts = all_districts.filter(id__in=selected_districts)
                project.districts.set(active_districts)
                messages.success(request, f"Districts updated for project '{project.name}'.")

            project.save()
            return redirect('projects')

    # -----------------------------
    # Prepare projects for display
    # -----------------------------
    today = date.today()
    projects_with_status = []

    for proj in projects_qs:
        # -----------------------------
        # Timeline-based status
        # -----------------------------
        if proj.start_date and proj.end_date:
            if today < proj.start_date:
                status_text = "Upcoming"
            elif proj.start_date <= today <= proj.end_date:
                status_text = "Active"
            else:
                status_text = "Completed"
        else:
            status_text = "Unknown"

        # -----------------------------
        # Admin warnings
        # -----------------------------
        recommendation = None
        if status_text == "Active" and not proj.is_active:
            recommendation = "Project is within its timeline but marked inactive."
        if status_text == "Completed" and proj.is_active:
            recommendation = "Project has ended but is still marked active."

        # -----------------------------
        # Coordinator info
        # -----------------------------
        coordinator_info = None
        if proj.coordinator:
            coordinator_info = {
                "first_name": proj.coordinator.first_name,
                "last_name": proj.coordinator.last_name,
                "is_active": proj.coordinator.is_active,  # ✅ Correct use of User.is_active
            }

        # -----------------------------
        # Only active districts and facilities
        # -----------------------------
        districts_qs = proj.districts.filter(is_active=True).order_by("name")
        facilities_qs = proj.facilities.filter(is_active=True).order_by("name")
        district_ids = list(districts_qs.values_list("id", flat=True))

        # -----------------------------
        # Progress calculation based on timeline
        # -----------------------------
        if proj.start_date and proj.end_date:
            total_days = (proj.end_date - proj.start_date).days
            days_passed = (today - proj.start_date).days
            if today < proj.start_date:
                progress_percent = 0
            elif today > proj.end_date:
                progress_percent = 100
            else:
                progress_percent = int((days_passed / total_days) * 100)
        else:
            progress_percent = 0

        projects_with_status.append({
            "project": proj,
            "status_text": status_text,
            "recommendation": recommendation,
            "main_donor": proj.main_donor,
            "donors": proj.donors.all(),
            "coordinator": coordinator_info,
            "facilities": facilities_qs,
            "districts": districts_qs,
            "district_ids": district_ids,
            "progress_percent": progress_percent,
        })

    context = {
        "projects_with_status": projects_with_status,
        "all_facilities": all_facilities,
        "all_districts": all_districts,
        "all_donors": all_donors,
    }

    return render(request, "core/projects.html", context)






# -----------------------------
# Bulk Save Entries View
# -----------------------------

@login_required
def bulk_save_entries(request, pk):
    """
    Allows bulk saving of monthly KPI entries for a project.
    Only active projects and active indicators are included.
    Rejects any non-numeric input (commas, dots, letters, symbols).
    """
    # Ensure project is active
    project = get_object_or_404(Project.objects.filter(is_active=True), pk=pk)

    # Only active indicators for the project
    indicators = Indicator.objects.filter(project=project, is_active=True)

    now = timezone.now()
    current_year = now.year
    current_month = now.month

    if request.method == "POST":
        year = int(request.POST.get("year", current_year))
        month = int(request.POST.get("month", current_month))
        invalid_entries = []

        with transaction.atomic():
            for indicator in indicators:
                raw_value = request.POST.get(f"indicator_{indicator.id}")
                if raw_value not in [None, ""]:
                    raw_value = raw_value.strip()
                    # Reject if not a whole number
                    if not raw_value.isdigit():
                        invalid_entries.append(indicator.name)
                        continue

                    numeric_value = int(raw_value)
                    MonthlyEntry.objects.update_or_create(
                        indicator=indicator,
                        year=year,
                        month=month,
                        defaults={"value": numeric_value, "created_by": request.user},
                    )
                    # Update indicator progress after entry
                    indicator.update_progress()

        if invalid_entries:
            messages.warning(
                request,
                f"Some entries were not saved because they were not valid whole numbers: {', '.join(invalid_entries)}"
            )
        else:
            messages.success(request, f"Entries for {month}/{year} saved successfully!")

        return redirect("project_detail", pk=project.id)

    return render(request, "core/bulk_save_entries.html", {
        "project": project,
        "indicators": indicators,
        "year": current_year,
        "month": current_month,
    })


# -------------------------
# REPORTS (Fully Fixed: Projects, Units, Indicators)
# -------------------------
import datetime
from django.views.decorators.cache import cache_page
from .models import Project, Indicator, MonthlyEntry

#@cache_page(60 * 5)
@login_required
def reports(request):
    import datetime
    from collections import defaultdict
    from django.db.models import Sum
    import json

    current_year = datetime.datetime.now().year
    year = int(request.GET.get("year", current_year))

    # Active projects & indicators
    all_projects = Project.objects.filter(is_active=True)
    all_indicators = Indicator.objects.filter(is_active=True, project__in=all_projects)

    # Filters
    selected_project = request.GET.get("project")
    selected_unit = request.GET.get("unit")
    selected_indicator_ids = [int(i) for i in request.GET.getlist("indicators") if i.isdigit()]

    # Units dropdown
    units_qs = all_indicators
    if selected_project and selected_project.isdigit():
        units_qs = units_qs.filter(project__id=int(selected_project))
    units = sorted([u for u in units_qs.values_list("unit", flat=True).distinct() if u])

    # Indicators dropdown
    indicators_qs = all_indicators
    if selected_project and selected_project.isdigit():
        indicators_qs = indicators_qs.filter(project__id=int(selected_project))
    if selected_unit:
        indicators_qs = indicators_qs.filter(unit=selected_unit)
    if selected_indicator_ids:
        indicators_qs = indicators_qs.filter(id__in=selected_indicator_ids)

    # Base QuerySet
    base_qs = MonthlyEntry.objects.filter(year=year, indicator__in=indicators_qs)

    # Preload entries
    entries = base_qs.values(
        "indicator__id",
        "indicator__name",
        "indicator__unit",
        "indicator__project__name",
        "month",
    ).annotate(total=Sum("value"))

    # Aggregations
    ind_month_data = defaultdict(lambda: defaultdict(float))
    unit_month_data = defaultdict(lambda: defaultdict(float))
    proj_unit_data = defaultdict(lambda: defaultdict(float))
    unit_indicator_map = defaultdict(lambda: defaultdict(list))  # unit -> month -> indicators

    for e in entries:
        ind_id = e["indicator__id"]
        ind_name = e["indicator__name"]
        unit = e["indicator__unit"] or "Other"
        project = e["indicator__project__name"]
        month = e["month"]
        val = e["total"] or 0

        ind_month_data[ind_id][month] += val
        unit_month_data[unit][month] += val
        proj_unit_data[project][unit] += val
        unit_indicator_map[unit][month].append({"id": ind_id, "name": ind_name, "value": val})

    # Selected indicators data for table
    selected_indicators_data = []
    overall_total = 0
    for ind in indicators_qs:
        total_val = sum(ind_month_data[ind.id].values())
        selected_indicators_data.append({
            "id": ind.id,
            "name": ind.name,
            "unit": ind.unit,
            "value": total_val,
        })
        overall_total += total_val

    # Months
    month_numbers = list(range(1, 13))
    month_names = [
        "January","February","March","April","May","June",
        "July","August","September","October","November","December"
    ]

    # YTD Chart datasets (per unit)
    ytd_units = []
    ytd_datasets = []
    for unit, months_dict in unit_month_data.items():
        ytd_units.append(unit)
        ytd_datasets.append({
            "label": unit,
            "data": [months_dict.get(m, 0) for m in month_numbers],
        })

    # Monthly & Quarterly tables (with indicator list per unit)
    monthly_data = []
    quarterly_data = []
    for unit, months_dict in unit_month_data.items():
        month_vals = [months_dict.get(m, 0) for m in month_numbers]
        # Collect unique indicators contributing to this unit
        unit_indicators = []
        for m in month_numbers:
            unit_indicators.extend([i["name"] for i in unit_indicator_map[unit][m]])
        unit_indicators = sorted(list(set(unit_indicators)))
        monthly_data.append({
            "unit": unit,
            "values": month_vals,
            "indicators": unit_indicators
        })
        quarterly_data.append({
            "unit": unit,
            "values": [
                sum(month_vals[0:3]), sum(month_vals[3:6]),
                sum(month_vals[6:9]), sum(month_vals[9:12])
            ],
            "indicators": unit_indicators
        })

    # Project Totals with indicator names
    project_totals_chart = {}
    project_totals_summary = []
    for project, units_dict in proj_unit_data.items():
        items = []
        project_indicators_map = {}
        for u, total in units_dict.items():
            if total > 0:
                # collect unique indicator names for this unit
                indicators = []
                for m in month_numbers:
                    indicators.extend([i["name"] for i in unit_indicator_map[u][m]])
                indicators = sorted(list(set(indicators)))
                items.append({"unit": u, "value": total, "indicators": indicators})
                project_indicators_map[u] = indicators
        if items:
            project_totals_chart[project] = items
            project_totals_summary.append({
                "indicator__project__name": project,
                "total": sum(i["value"] for i in items),
                "indicators": project_indicators_map
            })

    project_totals_labels = [p["indicator__project__name"] for p in project_totals_summary]
    project_totals_data = [p["total"] for p in project_totals_summary]

    # Project Trends (unchanged)
    project_trends = {}
    for project in all_projects:
        trend_data = []
        for ind in indicators_qs.filter(project=project):
            vals = [ind_month_data[ind.id].get(m, 0) for m in month_numbers]
            if any(vals):
                trend_data.append({
                    "indicator": ind.name,
                    "unit": ind.unit or "Other",
                    "months": month_numbers,
                    "values": vals,
                })
        if trend_data:
            project_trends[project.name] = trend_data

    # Context
    ctx = {
        "year": year,
        "years": sorted(list(MonthlyEntry.objects.values_list("year", flat=True).distinct()) + [current_year], reverse=True),
        "projects": all_projects,
        "indicators": indicators_qs,
        "units": units,
        "selected_project": int(selected_project) if selected_project and selected_project.isdigit() else None,
        "selected_unit": selected_unit,
        "selected_indicators": selected_indicator_ids,
        "selected_indicators_data": selected_indicators_data,
        "overall_total": overall_total,
        "ytd_labels": month_names,
        "ytd_datasets": ytd_datasets,
        "ytd_units": ytd_units,
        "monthly_data": monthly_data,
        "monthly_labels": month_numbers,
        "quarterly_labels": ["Q1","Q2","Q3","Q4"],
        "quarterly_data": quarterly_data,
        "project_totals_chart": project_totals_chart,
        "project_totals_labels": project_totals_labels,
        "project_totals_data": project_totals_data,
        "project_trends": project_trends,
    }

    return render(request, "core/reports.html", ctx)




# -----------------------------
# EXPORT PROJECT KPIs TO CSV
# -----------------------------
@login_required
def export_project_kpis(request, pk):
    """
    Export KPI monthly data for a given project to CSV.
    Only active indicators and active project are considered.
    """
    # Get project and ensure it is active
    project = Project.objects.filter(pk=pk, is_active=True).first()
    if not project:
        return HttpResponse("Project not found or inactive.", status=404)

    year = int(request.GET.get("year", datetime.date.today().year))  # fallback to current year

    # Prepare HTTP response for CSV
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="{project.name}_kpis_{year}.csv"'

    writer = csv.writer(response)
    months = range(1, 13)
    header = ["Indicator", "Unit"] + [f"{m:02d}" for m in months] + ["Total"]
    writer.writerow(header)

    # Only active indicators
    indicators = project.indicators.filter(is_active=True)
    for ind in indicators:
        row = [ind.name, ind.unit]
        total = 0
        for m in months:
            entry = MonthlyEntry.objects.filter(
                indicator=ind,
                year=year
            ).filter(indicator__is_active=True, indicator__project__is_active=True).first()
            val = entry.value if entry else 0
            row.append(val)
            total += val
        row.append(total)
        writer.writerow(row)

    return response



# -----------------------------
# EXPORT PROJECT KPIs TO EXCEL (ACTIVE ONLY)
# -----------------------------
@cache_page(60 * 5)  # cache this view for 5 minutes
@login_required
def export_project_kpis_excel(request, pk):
    """
    Export KPI monthly data for a given project to Excel.
    Only active project and active indicators are included.
    """

    # Ensure project is active
    project = Project.objects.filter(pk=pk, is_active=True).first()
    if not project:
        return HttpResponse("Project not found or inactive.", status=404)

    year = int(request.GET.get("year", datetime.date.today().year))
    months = list(range(1, 13))
    month_headers = [calendar.month_abbr[m] for m in months]

    # Only active indicators
    indicators = project.indicators.filter(is_active=True)

    # Prepare target dictionary for active indicators
    target_dict = {
        ind.id: ind.targets.filter(year=year).first().value if ind.targets.filter(year=year).exists() else 0
        for ind in indicators
    }

    # Create Excel Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = f"{project.name} KPIs"

    # --- Title row ---
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=3 + len(months))
    ws["A1"] = f"{project.name} - KPI Report {year}"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A1"].alignment = Alignment(horizontal="center")

    # --- Header row ---
    headers = ["Annual Target", "Indicator", "Unit"] + month_headers + ["Total"]
    ws.append(headers)
    header_row = ws[ws.max_row]

    thick_border = Side(border_style="medium", color="000000")
    for cell in header_row:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center")
        cell.border = Border(top=thick_border, bottom=thick_border, left=thick_border, right=thick_border)

    # --- Data rows ---
    for ind in indicators:
        target = target_dict.get(ind.id, 0)
        row_values = []
        total = 0
        for m in months:
            # Filter by indicator, year, and month
            entry = MonthlyEntry.objects.filter(
                indicator=ind,
                year=year,
                month=m
            ).first()
            val = entry.value if entry else 0
            row_values.append(val)
            total += val

        excel_row = [target, ind.name, ind.unit] + row_values + [total]
        ws.append(excel_row)

    # --- Totals row ---
    monthly_totals = []
    for m in months:
        month_sum = sum(
            MonthlyEntry.objects.filter(
                indicator__in=indicators,
                year=year,
                month=m
            ).values_list('value', flat=True) or [0]
        )
        monthly_totals.append(month_sum)
    grand_total = sum(monthly_totals)
    totals_row = ["", "Total", ""] + monthly_totals + [grand_total]
    ws.append(totals_row)
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center")

    # --- Footer note ---
    ws.merge_cells(start_row=ws.max_row + 2, start_column=1, end_row=ws.max_row + 2, end_column=len(headers))
    ws.cell(row=ws.max_row, column=1).value = f"Exported from Life Concern Data Management System - {datetime.date.today():%Y-%m-%d}"
    ws.cell(row=ws.max_row, column=1).alignment = Alignment(horizontal="center")
    ws.cell(row=ws.max_row, column=1).font = Font(italic=True, size=10)

    # --- Borders and column widths ---
    thin = Side(border_style="thin", color="000000")
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row - 2):
        for cell in row:
            if cell.row == 2:
                continue
            cell.border = Border(top=thin, left=thin, right=thin, bottom=thin)
            if isinstance(cell.value, int):
                cell.alignment = Alignment(horizontal="center")

    for col in ws.columns:
        max_length = max(len(str(cell.value)) if cell.value else 0 for cell in col)
        ws.column_dimensions[get_column_letter(col[0].column)].width = max_length + 3

    # --- Serve Excel file ---
    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = f'attachment; filename="{project.name}_kpis_{year}.xlsx"'
    wb.save(response)
    return response



from .models import Indicator, MonthlyEntry, Project
@cache_page(60 * 5)  # cache this view for 5 minutes
@login_required
def monthly_trend_report(request):
    """
    AJAX view to return Monthly Trend data as JSON for chart rendering.
    Only includes active projects and active indicators.
    """
    current_year = datetime.date.today().year

    # --- Get filters from request ---
    try:
        selected_year = int(request.GET.get("year", current_year))
    except ValueError:
        selected_year = current_year

    selected_unit = request.GET.get("unit") or None
    selected_project = request.GET.get("project")
    selected_project = int(selected_project) if selected_project and selected_project.isdigit() else None
    selected_indicator = request.GET.get("indicator")
    selected_indicator = int(selected_indicator) if selected_indicator and selected_indicator.isdigit() else None

    # --- Filter indicators (only active) ---
    indicators = Indicator.objects.filter(is_active=True, project__is_active=True)
    if selected_unit:
        indicators = indicators.filter(unit=selected_unit)
    if selected_project:
        indicators = indicators.filter(project_id=selected_project)
    if selected_indicator:
        indicators = indicators.filter(id=selected_indicator)

    months = list(range(1, 13))
    month_labels = [datetime.date(1900, m, 1).strftime('%b') for m in months]

    # --- Prepare Monthly Trend data ---
    monthly_trends_data = []
    for ind in indicators:
        values = [
            int(
                MonthlyEntry.objects.filter(
                    year=selected_year,
                    month=m,
                    indicator=ind
                ).aggregate(total=Sum("value"))["total"] or 0
            )
            for m in months
        ]
        if any(values):
            monthly_trends_data.append({
                "indicator": ind.name,
                "project": ind.project.name,
                "values": values
            })

    return JsonResponse({
        "month_headers": month_labels,
        "monthly_trends_data": monthly_trends_data
    })


# -----------------------------
# Optimized More Reports View
# -----------------------------
@cache_page(60 * 5)  # cache this view for 5 minutes
@login_required
def more_reports(request):
    """
    Full HTML view that renders More Reports page with pivot table and charts.
    Optimized to minimize database hits.
    Only includes active projects, indicators, districts, and facilities.
    """

    current_year = datetime.date.today().year

    # --- Selected filters from GET ---
    selected_year = request.GET.get("year")
    try:
        selected_year = int(selected_year)
    except (TypeError, ValueError):
        selected_year = current_year

    selected_unit = request.GET.get("unit") or None

    selected_project = request.GET.get("project")
    selected_project = int(selected_project) if selected_project and selected_project.isdigit() else None

    selected_indicator = request.GET.get("indicator")
    selected_indicator = int(selected_indicator) if selected_indicator and selected_indicator.isdigit() else None

    selected_district = request.GET.get("district") or None
    selected_facility = request.GET.get("facility") or None

    # --- Cache/filter active base querysets ---
    projects_qs = Project.objects.filter(is_active=True).only("id", "name").order_by("name")
    indicators_qs = Indicator.objects.filter(is_active=True, project__is_active=True).only("id", "name", "project_id").order_by("name")
    districts_qs = District.objects.filter(is_active=True).only("id", "name").order_by("name")
    facilities_qs = Facility.objects.filter(is_active=True).only("id", "name").order_by("name")

    # --- Selected objects (use cached querysets to avoid extra hits) ---
    selected_project_obj = next((p for p in projects_qs if p.id == selected_project), None)
    selected_indicator_obj = next((i for i in indicators_qs if i.id == selected_indicator), None)
    selected_district_obj = next((d for d in districts_qs if d.name == selected_district), None)
    selected_facility_obj = next((f for f in facilities_qs if f.name == selected_facility), None)

    # --- Lighter distinct queries ---
    # Use `values_list(..., flat=True)` + list() once; ordering only if small
    years = list(
        MonthlyEntry.objects.order_by()
        .values_list("year", flat=True)
        .distinct()
    )
    units = list(
        Indicator.objects.filter(is_active=True, project__is_active=True)
        .values_list("unit", flat=True)
        .distinct()
    )

    # --- Prepare IDs for template fast access ---
    project_ids = [p.id for p in projects_qs]
    indicator_ids = [i.id for i in indicators_qs]

    # --- Optimized call for heavy data ---
    # (You can optimize `_get_report_data` similarly with prefetch/select)
    context = _get_report_data(
        selected_year=selected_year,
        selected_unit=selected_unit,
        selected_project=selected_project,
        selected_indicator=selected_indicator,
        selected_district=selected_district,
        selected_facility=selected_facility,
    )

    # --- Merge filter data into context ---
    context.update({
        "selected_year": selected_year,
        "selected_unit": selected_unit,
        "selected_project": selected_project,
        "selected_indicator": selected_indicator,
        "selected_district": selected_district,
        "selected_facility": selected_facility,
        "selected_project_obj": selected_project_obj,
        "selected_indicator_obj": selected_indicator_obj,
        "selected_district_obj": selected_district_obj,
        "selected_facility_obj": selected_facility_obj,
        "years": years,
        "units": units,
        "projects": projects_qs,
        "indicators": indicators_qs,
        "districts": districts_qs,
        "facilities": facilities_qs,
        "project_ids": project_ids,
        "indicator_ids": indicator_ids,
    })

    return render(request, "core/more_reports.html", context)





# -----------------------------
# Pivot Filter Data JSON (AJAX)
# -----------------------------
@login_required
def pivot_filter_data_json(request):
    """
    AJAX endpoint: returns filtered chart & heatmap data as JSON.
    Only includes active projects and active indicators.
    Respects district and facility filters.
    """
    import datetime

    current_year = datetime.date.today().year

    # --- Selected filters ---
    selected_year = request.GET.get("year")
    try:
        selected_year = int(selected_year)
    except (TypeError, ValueError):
        selected_year = current_year

    selected_unit = request.GET.get("unit") or None

    selected_project = request.GET.get("project")
    selected_project = int(selected_project) if selected_project and selected_project.isdigit() else None

    selected_indicator = request.GET.get("indicator")
    selected_indicator = int(selected_indicator) if selected_indicator and selected_indicator.isdigit() else None

    selected_district = request.GET.get("district") or None
    selected_facility = request.GET.get("facility") or None

    # --- Ensure selected objects are active ---
    selected_project_obj = Project.objects.filter(id=selected_project, is_active=True).first() if selected_project else None
    selected_indicator_obj = Indicator.objects.filter(
        id=selected_indicator,
        is_active=True,
        project__is_active=True
    ).first() if selected_indicator else None

    # --- Generate report data (active filtered + district/facility) ---
    context = _get_report_data(
        selected_year=selected_year,
        selected_unit=selected_unit,
        selected_project=selected_project_obj.id if selected_project_obj else None,
        selected_indicator=selected_indicator_obj.id if selected_indicator_obj else None,
        selected_district=selected_district,
        selected_facility=selected_facility
    )

    # --- Prepare JSON response ---
    data = {
        "indicator_distribution_labels": json.loads(context["indicator_distribution_labels"]),
        "indicator_distribution_data": json.loads(context["indicator_distribution_data"]),
        "indicator_progress_labels": json.loads(context["indicator_progress_labels"]),
        "indicator_progress_data": json.loads(context["indicator_progress_data"]),
        "cumulative_performance": json.loads(context["cumulative_performance"]),
        "top_indicators_labels": json.loads(context["top_indicators_labels"]),
        "top_indicators_data": json.loads(context["top_indicators_data"]),
        "facilities_json": json.loads(context["facilities_json"]),
        "correlation_data": json.loads(context["correlation_data"]),
        "yoy_labels": json.loads(context["yoy_labels"]),
        "yoy_data_values": json.loads(context["yoy_data_values"]),
        "month_headers": context["month_headers"],
    }

    return JsonResponse(data)

# -----------------------------
# Optimized _get_report_data
# -----------------------------
def _get_report_data(selected_year, selected_unit=None, selected_project=None, selected_indicator=None,
                     selected_district=None, selected_facility=None):
    """
    Optimized: computes all data for charts, heatmap, pivot table.
    Minimizes DB hits by pre-aggregating values.
    """

    import calendar
    import json
    from collections import defaultdict
    from django.db.models import Sum

    months = list(range(1, 13))
    month_headers = [calendar.month_abbr[m] for m in months]

    # --- Base queryset filtered by year and active status ---
    base_qs = MonthlyEntry.objects.filter(
        year=selected_year,
        indicator__is_active=True,
        indicator__project__is_active=True,
    )

    # --- Apply filters ---
    if selected_unit:
        base_qs = base_qs.filter(indicator__unit=selected_unit)
    if selected_project:
        base_qs = base_qs.filter(indicator__project_id=selected_project)
    if selected_indicator:
        base_qs = base_qs.filter(indicator_id=selected_indicator)

    # --- Preload project/district/facility IDs for filters ---
    project_ids = None
    if selected_district or selected_facility:
        projects_qs = Project.objects.filter(is_active=True)
        if selected_district:
            projects_qs = projects_qs.filter(facilities__district__name=selected_district)
        if selected_facility:
            projects_qs = projects_qs.filter(facilities__name=selected_facility)
        project_ids = list(projects_qs.values_list("id", flat=True))
        base_qs = base_qs.filter(indicator__project_id__in=project_ids)

    # --- Pre-aggregate all values in memory ---
    entries = base_qs.values(
        "indicator__id",
        "indicator__name",
        "indicator__unit",
        "indicator__project__id",
        "indicator__project__name",
        "month"
    ).annotate(total=Sum("value"))

    # --- Maps for fast lookups ---
    ind_month_data = defaultdict(lambda: defaultdict(int))
    ind_project_map = {}
    ind_unit_map = {}
    for e in entries:
        ind_id = e["indicator__id"]
        month = e["month"]
        val = e["total"] or 0
        ind_month_data[ind_id][month] += val
        ind_project_map[ind_id] = e["indicator__project__name"]
        ind_unit_map[ind_id] = e["indicator__unit"]

    # --- Get list of indicators only once ---
    indicators_qs = Indicator.objects.filter(
        is_active=True,
        project__is_active=True
    )
    if selected_unit:
        indicators_qs = indicators_qs.filter(unit=selected_unit)
    if selected_project:
        indicators_qs = indicators_qs.filter(project_id=selected_project)
    if selected_indicator:
        indicators_qs = indicators_qs.filter(id=selected_indicator)
    if project_ids:
        indicators_qs = indicators_qs.filter(project_id__in=project_ids)

    indicators = list(indicators_qs)

    # --- Pivot Table ---
    pivot_data = []
    column_totals = {m: 0 for m in months}
    grand_total = 0

    # Preload all targets in memory
    targets_map = {t.indicator_id: t.value for t in IndicatorTarget.objects.filter(indicator_id__in=[i.id for i in indicators], year=selected_year)}

    for ind in indicators:
        row_values = [ind_month_data[ind.id].get(m, 0) for m in months]
        row_total = sum(row_values)
        grand_total += row_total
        for m, val in enumerate(row_values, start=1):
            column_totals[m] += val

        target_value = targets_map.get(ind.id, 1)
        if target_value <= 0:
            target_value = 1
        progress = row_total * 100 // target_value

        pivot_data.append({
            "year": selected_year,
            "project": ind.project.name if ind.project else "-",
            "indicator": ind.name,
            "unit": ind.unit,
            "values": row_values,
            "total": row_total,
            "target": target_value,
            "progress": progress,
        })

    pivot_data = sorted(pivot_data, key=lambda x: (x["project"], x["indicator"]))

    # --- Analytics ---
    # Indicator distribution & progress
    indicator_distribution_labels = [ind.name for ind in indicators]
    indicator_distribution_data = [sum(ind_month_data[ind.id].values()) for ind in indicators]
    indicator_progress_labels = indicator_distribution_labels
    indicator_progress_data = [
        sum(ind_month_data[ind.id].values()) * 100 // max(targets_map.get(ind.id,1),1) for ind in indicators
    ]

    # --- Cumulative performance ---
    cumulative_performance = []
    for ind in indicators:
        series = [ind_month_data[ind.id].get(m,0) for m in months]
        running_total = 0
        cumulative_series = []
        for val in series:
            running_total += val
            cumulative_series.append(running_total)
        if any(series):
            cumulative_performance.append({"indicator": ind.name, "values": cumulative_series})

    # --- Top indicators ---
    top_indicators = sorted(
        zip(indicator_distribution_labels, indicator_distribution_data),
        key=lambda x: x[1],
        reverse=True
    )[:5]
    top_indicators_labels = [i[0] for i in top_indicators]
    top_indicators_data = [i[1] for i in top_indicators]

    # --- Facilities / Heatmap ---
    facilities_data = []
    facilities_qs = Facility.objects.prefetch_related("projects").filter(is_active=True)
    if selected_district:
        facilities_qs = facilities_qs.filter(district__name=selected_district)
    if selected_facility:
        facilities_qs = facilities_qs.filter(name=selected_facility)
    facilities = list(facilities_qs)

    for fac in facilities:
        projects_list = [p.id for p in fac.projects.all() if p.is_active and (not selected_project or p.id==selected_project) and (not project_ids or p.id in project_ids)]
        if not projects_list:
            continue
        total_value = base_qs.filter(indicator__project_id__in=projects_list).aggregate(total=Sum("value"))["total"] or 0
        if total_value==0:
            continue
        facilities_data.append({
            "id": fac.id,
            "name": fac.name,
            "latitude": float(fac.latitude) if fac.latitude else None,
            "longitude": float(fac.longitude) if fac.longitude else None,
            "projects": [{"id": pid, "name": Project.objects.get(id=pid).name} for pid in projects_list],
            "total": total_value
        })

    # --- Correlation data (first two indicators) ---
    correlation_data = []
    if len(indicators)>=2:
        x_values = [sum([ind_month_data[indicators[0].id].get(m,0) for m in months])]
        y_values = [sum([ind_month_data[indicators[1].id].get(m,0) for m in months])]
        correlation_data = [{"x": x, "y": y} for x, y in zip(x_values, y_values)]

    # --- Year-over-Year ---
    available_years = list(MonthlyEntry.objects.order_by().values_list("year", flat=True).distinct())
    yoy_data_values = []
    yoy_labels = []
    for y in available_years:
        qs = MonthlyEntry.objects.filter(year=y, indicator__is_active=True, indicator__project__is_active=True)
        if selected_unit:
            qs = qs.filter(indicator__unit=selected_unit)
        if selected_project:
            qs = qs.filter(indicator__project_id=selected_project)
        if selected_indicator:
            qs = qs.filter(indicator_id=selected_indicator)
        if project_ids:
            qs = qs.filter(indicator__project_id__in=project_ids)
        total = qs.aggregate(total=Sum("value"))["total"] or 0
        yoy_data_values.append(total)
        yoy_labels.append(y)

    return {
        "month_headers": month_headers,
        "indicator_distribution_labels": json.dumps(indicator_distribution_labels),
        "indicator_distribution_data": json.dumps(indicator_distribution_data),
        "indicator_progress_labels": json.dumps(indicator_progress_labels),
        "indicator_progress_data": json.dumps(indicator_progress_data),
        "cumulative_performance": json.dumps(cumulative_performance),
        "top_indicators_labels": json.dumps(top_indicators_labels),
        "top_indicators_data": json.dumps(top_indicators_data),
        "facilities_json": json.dumps(facilities_data),
        "correlation_data": json.dumps(correlation_data),
        "yoy_labels": json.dumps(yoy_labels),
        "yoy_data_values": json.dumps(yoy_data_values),
        "pivot_data": pivot_data,
        "column_totals": column_totals,
        "grand_total": grand_total,
    }




# ------------------------
# Helper: get short month name
# ------------------------
def get_month_name(month_number):
    return calendar.month_abbr[month_number] if 1 <= month_number <= 12 else ""

# ------------------------
# CSV export view
# ------------------------

def get_month_name(m):
    import calendar
    return calendar.month_abbr[m]
@cache_page(60 * 5)  # cache this view for 5 minutes
@login_required
def more_reports_export_csv(request):
    # ------------------------
    # Filters from GET
    # ------------------------
    selected_year = request.GET.get("year")
    selected_unit = request.GET.get("unit")
    selected_project = request.GET.get("project")
    selected_indicator = request.GET.get("indicator")

    # Cast numeric filters
    try:
        selected_year = int(selected_year)
    except (TypeError, ValueError):
        selected_year = None

    try:
        selected_project = int(selected_project)
    except (TypeError, ValueError):
        selected_project = None

    try:
        selected_indicator = int(selected_indicator)
    except (TypeError, ValueError):
        selected_indicator = None

    if selected_unit:
        selected_unit = selected_unit.strip()

    # ------------------------
    # Queryset of active indicators
    # ------------------------
    indicators = Indicator.objects.filter(
        is_active=True,
        project__is_active=True
    )

    if selected_project:
        indicators = indicators.filter(project_id=selected_project)
    if selected_unit:
        indicators = indicators.filter(unit=selected_unit)
    if selected_indicator:
        indicators = indicators.filter(id=selected_indicator)

    indicators = indicators.select_related("project").order_by("project__name", "name")

    # ------------------------
    # Get month headers
    # ------------------------
    months = list(range(1, 13))
    month_headers = [get_month_name(m) for m in months]

    # ------------------------
    # CSV response setup
    # ------------------------
    filename_parts = ["pivot"]
    if selected_year:
        filename_parts.append(str(selected_year))
    if selected_project:
        project_obj = Project.objects.filter(id=selected_project, is_active=True).first()
        if project_obj:
            filename_parts.append(project_obj.name.replace(" ", "_"))
    if selected_unit:
        filename_parts.append(selected_unit)
    filename = "_".join(filename_parts) + ".csv"

    response = HttpResponse(content_type="text/csv")
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    writer = csv.writer(response)

    # ------------------------
    # Write header row
    # ------------------------
    headers = ["Year", "Project", "Indicator", "Unit"] + month_headers + ["Total", "Target", "Progress (%)"]
    writer.writerow(headers)

    # ------------------------
    # Totals tracking
    # ------------------------
    column_totals = {m: 0 for m in months}
    grand_total = 0

    # ------------------------
    # Write each indicator row
    # ------------------------
    for ind in indicators:
        row_values = []
        row_total = 0

        for m in months:
            qs = MonthlyEntry.objects.filter(
                indicator=ind,
                month=m,
                indicator__is_active=True,
                indicator__project__is_active=True
            )
            if selected_year:
                qs = qs.filter(year=selected_year)
            total_val = qs.aggregate(total=Sum("value"))["total"] or 0
            total_val = int(total_val)
            row_values.append(total_val)
            row_total += total_val
            column_totals[m] += total_val

        grand_total += row_total

        # Target and progress
        target_obj = IndicatorTarget.objects.filter(indicator=ind, year=selected_year).first() if selected_year else None
        target_value = int(target_obj.value) if target_obj and target_obj.value else getattr(ind, "target", 0) or 0
        progress = round((row_total / target_value * 100), 1) if target_value else 0

        writer.writerow([
            selected_year or "-",
            ind.project.name if ind.project else "-",
            ind.name,
            ind.unit,
            *row_values,
            row_total,
            target_value,
            f"{progress}%"
        ])

    # ------------------------
    # Write totals row
    # ------------------------
    totals_row = ["Column Totals", "", "", ""] + [column_totals[m] for m in months] + [grand_total, "-", "-"]
    writer.writerow(totals_row)

    return response





# -----------------------------
# Edit Indicator Targets View
# -----------------------------
@login_required
@staff_required
def edit_indicator_targets(request, indicator_id):
    indicator = get_object_or_404(Indicator, id=indicator_id)
    queryset = IndicatorTarget.objects.filter(indicator=indicator)

    # Create a modelformset with at least 1 extra blank form for new targets
    IndicatorTargetFormSetClass = modelformset_factory(
        IndicatorTarget,
        form=IndicatorTargetForm,
        extra=1,        # at least one blank form for adding
        can_delete=True # allows deletion
    )

    formset = IndicatorTargetFormSetClass(request.POST or None, queryset=queryset)
    numeric_errors = []

    if request.method == "POST" and formset.is_valid():
        try:
            with transaction.atomic():  # ensures atomic DB operations

                # 1️⃣ Delete targets marked for deletion
                for form in formset.deleted_forms:
                    if form.instance.pk:
                        form.instance.delete()

                # 2️⃣ Save or update remaining targets
                for form in formset:
                    if form.cleaned_data.get('DELETE'):
                        continue  # skip deleted forms

                    year = form.cleaned_data.get('year')
                    raw_value = form.cleaned_data.get('value')

                    if year is None or raw_value in [None, ""]:
                        continue  # skip incomplete forms

                    # Ensure value is a whole number
                    try:
                        value = safe_int(raw_value)
                    except (ValueError, TypeError):
                        numeric_errors.append(f"Year {year}: '{raw_value}' is not a whole number.")
                        continue

                    # Update existing target or create new one
                    IndicatorTarget.objects.update_or_create(
                        indicator=indicator,
                        year=year,
                        defaults={'value': value}
                    )

        except IntegrityError:
            formset.add_error(None, "Error: Duplicate target for the same year.")

        if numeric_errors:
            messages.warning(
                request,
                "Some targets were not saved due to invalid values: " + ", ".join(numeric_errors)
            )
        else:
            messages.success(request, "Indicator targets saved successfully.")

        return redirect('project_kpis', pk=indicator.project.id)

    # Prepare context with current year and year range
    current_year = datetime.date.today().year
    year_range = range(current_year - 5, current_year + 6)

    context = {
        "indicator": indicator,
        "formset": formset,
        "current_year": current_year,
        "year_range": year_range,
    }

    return render(request, "core/edit_indicator_targets.html", context)


@cache_page(60 * 5)  # cache this view for 5 minutes
@login_required
def data_story(request):
    today = date.today()
    current_year = today.year

    # -------------------------
    # Year Filter: last 5 years, default to current year
    # -------------------------
    all_years = MonthlyEntry.objects.dates("created_at", "year", order="DESC")
    available_years = sorted({y.year for y in all_years}, reverse=True)
    year_list = list(range(current_year, current_year - 5, -1))
    for y in available_years:
        if y not in year_list:
            year_list.append(y)
    try:
        selected_year = int(request.GET.get("year")) if request.GET.get("year") else current_year
    except (ValueError, TypeError):
        selected_year = current_year

    # -------------------------
    # Last completed month
    # -------------------------
    latest_month = today.month - 1 if today.month > 1 else 12
    latest_month_year = selected_year if today.month > 1 else selected_year - 1

    # -------------------------
    # Select active projects
    # -------------------------
    all_projects = Project.objects.filter(is_active=True).order_by("name")
    selected_projects = all_projects

    # -------------------------
    # Summary Counters
    # -------------------------
    total_kpis = 0
    improving_count = declining_count = stable_count = new_count = 0
    performance_score_sum = 0
    performance_score_items = 0
    project_insights = []
    missing_kpis = []

    # -------------------------
    # Iterate Projects + Indicators
    # -------------------------
    for project in selected_projects:
        indicators = Indicator.objects.filter(is_active=True, project=project).order_by("name")
        insights = []

        for indicator in indicators:
            entries = list(MonthlyEntry.objects.filter(indicator=indicator, year=selected_year).order_by("month"))
            month_labels = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"]
            monthly_actuals = [0.0] * 12
            for e in entries:
                monthly_actuals[e.month - 1] = float(e.value or 0)

            # -------------------------
            # Target
            # -------------------------
            target_obj = IndicatorTarget.objects.filter(indicator=indicator, year=selected_year).first()
            try:
                annual_target = float(target_obj.value) if target_obj else 0.0
            except (InvalidOperation, ValueError, TypeError):
                annual_target = 0.0
            monthly_target_value = round(annual_target / 12, 2) if annual_target else 0
            monthly_targets = [monthly_target_value] * 12

            # -------------------------
            # Latest entry = last completed month
            # -------------------------
            latest_entry = MonthlyEntry.objects.filter(
                indicator=indicator,
                year=selected_year,
                month=latest_month
            ).first()

            # Previous entry before latest month
            prev_entry = MonthlyEntry.objects.filter(
                indicator=indicator,
                created_at__lt=latest_entry.created_at if latest_entry else None
            ).order_by("-created_at").first() if latest_entry else None

            current_month_actual = float(latest_entry.value) if latest_entry else 0.0
            cumulative_actual = sum([float(e.value or 0) for e in entries])
            cumulative_target = monthly_target_value * (latest_entry.month if latest_entry else 12)

            # -------------------------
            # Accurate cumulative percentage (no cap at 100%)
            # -------------------------
            cumulative_pct = (cumulative_actual / cumulative_target * 100) if cumulative_target else 0
            cumulative_pct = round(cumulative_pct, 1)

            # -------------------------
            # Determine interpretation (target insight)
            # -------------------------
            if annual_target:
                if cumulative_pct < 50:
                    target_note = "far below target"
                elif 50 <= cumulative_pct < 90:
                    target_note = "progressing but below target"
                elif 90 <= cumulative_pct < 100:
                    target_note = "close to target"
                elif 100 <= cumulative_pct <= 110:
                    target_note = "target reached"
                else:
                    target_note = "exceeded target"
            else:
                target_note = "target unavailable"

            # -------------------------
            # Trend calculation
            # -------------------------
            change = ((current_month_actual - float(prev_entry.value)) / float(prev_entry.value) * 100
                      if prev_entry and prev_entry.value != 0 else 0.0)

            last_3_entries = entries[-3:] if len(entries) >= 3 else entries
            trend_vals = []
            for i in range(1, len(last_3_entries)):
                prev_val = float(last_3_entries[i-1].value or 0)
                curr_val = float(last_3_entries[i].value or 0)
                if curr_val > prev_val: trend_vals.append("up")
                elif curr_val < prev_val: trend_vals.append("down")
                else: trend_vals.append("stable")

            trend_summary = "stable"
            if all(t == "up" for t in trend_vals) and trend_vals:
                trend_summary = "upward"
            elif all(t == "down" for t in trend_vals) and trend_vals:
                trend_summary = "downward"

            # -------------------------
            # Insight story (more accurate + meaningful)
            # -------------------------
            if not entries:
                story = (f"No data recorded yet for this year. "
                         f"Cumulative target is {annual_target:.1f}, monthly target {monthly_target_value:.1f}. "
                         f"Trend cannot be determined yet.")
                tag = "New"
                new_count += 1
                missing_kpis.append(indicator.name)

            elif current_month_actual > 0 and not prev_entry:
                story = (f"Current month actual is {current_month_actual:.1f}, cumulative actual {cumulative_actual:.1f} "
                         f"({cumulative_pct:.1f}% of {annual_target:.1f} target). Data entry has just begun this period.")
                tag = "New"
                new_count += 1

            else:
                if change > 0:
                    tag = "Improving"; improving_count += 1
                    story = (
                        f"Current month actual {current_month_actual:.1f}, cumulative {cumulative_actual:.1f} "
                        f"({cumulative_pct:.1f}% of {annual_target:.1f}). "
                        f"Increased by {change:.1f}% from last month, showing a {trend_summary} trend — {target_note}."
                    )
                elif change < 0:
                    tag = "Declining"; declining_count += 1
                    story = (
                        f"Current month actual {current_month_actual:.1f}, cumulative {cumulative_actual:.1f} "
                        f"({cumulative_pct:.1f}% of {annual_target:.1f}). "
                        f"Decreased by {abs(change):.1f}% from last month, {trend_summary} trend — {target_note}."
                    )
                else:
                    tag = "Stable"; stable_count += 1
                    story = (
                        f"Actual {current_month_actual:.1f}, cumulative {cumulative_actual:.1f} "
                        f"({cumulative_pct:.1f}% of {annual_target:.1f}). "
                        f"Stable performance with {trend_summary} pattern — {target_note}."
                    )

            # -------------------------
            # Chart Data
            # -------------------------
            chart_data = json.dumps({
                "labels": month_labels,
                "actual": monthly_actuals,
                "target": monthly_targets,
            })

            # -------------------------
            # Performance aggregation
            # -------------------------
            if cumulative_target > 0:
                progress_percent = (cumulative_actual / cumulative_target * 100)
                performance_score_sum += min(progress_percent, 120)  # allow >100 for realism
                performance_score_items += 1

            total_kpis += 1

            insights.append({
                "indicator_id": indicator.id,
                "title": indicator.name,
                "chart_data": chart_data,
                "story": story,
                "tag": tag,
                "change": change,
                "actual": current_month_actual,
                "target": annual_target,
            })

        if insights:
            sorted_insights = sorted(insights, key=lambda x: x.get("change", 0), reverse=True)
            project_insights.append({
                "project": project,
                "best": sorted_insights[:2],
                "others": sorted_insights[2:-2] if len(sorted_insights) > 4 else sorted_insights[2:-2],
                "worst": sorted_insights[-2:] if len(sorted_insights) >= 2 else insights,
            })

    # -------------------------
    # Summary Percentages
    # -------------------------
    improving_pct = (improving_count / total_kpis * 100) if total_kpis else 0
    declining_pct = (declining_count / total_kpis * 100) if total_kpis else 0
    performance_score = (performance_score_sum / performance_score_items) if performance_score_items else 0

    # -------------------------
    # Dynamic overall narrative
    # -------------------------
    no_data_count = len(missing_kpis)
    perf = performance_score
    overall_story = (
        f"The organization is tracking {total_kpis} key performance indicators across active projects. "
        f"Overall performance stands at {perf:.1f}%, indicating a "
        f"{'strong' if perf > 85 else 'steady' if perf > 60 else 'moderate' if perf > 40 else 'weak'} achievement rate. "
        f"A total of {improving_pct:.1f}% of indicators are improving, while {declining_pct:.1f}% are declining, "
        f"showing that performance momentum is {'positive' if improving_pct > declining_pct else 'mixed' if abs(improving_pct - declining_pct) < 10 else 'concerning'}. "
        f"{'Some indicators have surpassed their targets, showing outstanding progress. ' if perf > 100 else ''}"
        f"Indicators without recent data ({no_data_count}) such as {', '.join(missing_kpis[:5]) if missing_kpis else 'none'} "
        f"limit accurate tracking and may underestimate performance. "
        f"Efforts should focus on data completeness and underperforming areas to maintain gains. "
        f"The trend reflects {'steady improvement' if improving_pct > 50 else 'areas needing renewed focus'}, "
        f"with targets {'mostly met' if perf > 85 else 'partially achieved' if perf > 60 else 'largely unmet'}. "
        f"Maintaining consistent reporting will ensure an accurate reflection of progress."
    )

    # -------------------------
    # Context
    # -------------------------
    context = {
        "project_insights": project_insights,
        "selected_year": selected_year,
        "year_list": year_list,
        "total_kpis": total_kpis,
        "percent_improving": f"{improving_pct:.1f}%",
        "percent_declining": f"{declining_pct:.1f}%",
        "performance_score": f"{performance_score:.1f}%",
        "overall_story": overall_story,
    }

    return render(request, "core/data_story.html", context)


# -------------------------
# EXPORT CSV - Dynamic with Numeric Totals
# -------------------------

@login_required
def reports_export_csv(request):
    # Fetch all indicators
    indicators = Indicator.objects.all()

    # Dynamically determine fields to export (exclude ID if desired)
    exclude_fields = ['id']
    fields = [f.name for f in Indicator._meta.get_fields() if f.concrete and f.name not in exclude_fields]

    # Identify numeric fields for totals
    numeric_fields = [f.name for f in Indicator._meta.get_fields()
                      if f.concrete and isinstance(f, FloatField)]

    # Initialize totals dictionary
    totals = {f: 0 for f in numeric_fields}

    # Prepare CSV response
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="report.csv"'

    writer = csv.writer(response)

    # Write header
    writer.writerow(fields)

    # Write data rows and accumulate totals
    for ind in indicators:
        row = []
        for f in fields:
            val = getattr(ind, f, "")
            row.append(val)
            # accumulate total if numeric
            if f in numeric_fields and isinstance(val, (int, float)):
                totals[f] += val
        writer.writerow(row)

    # Write totals row
    totals_row = []
    for f in fields:
        if f in numeric_fields:
            totals_row.append(totals[f])
        else:
            totals_row.append("Total" if f == fields[0] else "")
    writer.writerow(totals_row)

    return response


@cache_page(60 * 5)  # cache this view for 5 minutes
@login_required
def more_reports_export_excel(request):
    # --- Selected filters ---
    selected_year = request.GET.get("year")
    try:
        selected_year = int(selected_year)
    except (TypeError, ValueError):
        selected_year = datetime.date.today().year

    selected_unit = request.GET.get("unit") or None
    selected_project = request.GET.get("project")
    selected_project = int(selected_project) if selected_project and selected_project.isdigit() else None
    selected_indicator = request.GET.get("indicator")
    selected_indicator = int(selected_indicator) if selected_indicator and selected_indicator.isdigit() else None

    # --- Base queryset ---
    base_qs = MonthlyEntry.objects.filter(year=selected_year)
    if selected_unit:
        base_qs = base_qs.filter(indicator__unit=selected_unit)
    if selected_project:
        base_qs = base_qs.filter(indicator__project_id=selected_project)
    if selected_indicator:
        base_qs = base_qs.filter(indicator_id=selected_indicator)

    # --- Indicators (active only) ---
    indicators = Indicator.objects.filter(is_active=True)
    if selected_unit:
        indicators = indicators.filter(unit=selected_unit)
    if selected_project:
        indicators = indicators.filter(project_id=selected_project)
    if selected_indicator:
        indicators = indicators.filter(id=selected_indicator)

    # --- Pivot Table Data ---
    months = list(range(1, 13))
    month_headers = [calendar.month_abbr[m] for m in months]
    pivot_data = []
    column_totals = {m: 0 for m in months}
    grand_total = 0

    for ind in indicators:
        row_values, row_total = [], 0
        for m in months:
            val = base_qs.filter(indicator=ind, month=m).aggregate(total=Sum("value"))["total"] or 0
            val = int(val)
            row_values.append(val)
            row_total += val
            column_totals[m] += val
        grand_total += row_total

        target_obj = IndicatorTarget.objects.filter(indicator=ind, year=selected_year).first()
        target_value = int(target_obj.value) if target_obj and target_obj.value > 0 else 1
        progress = row_total / target_value  # decimal for % formatting

        pivot_data.append({
            "year": selected_year,
            "project": ind.project.name if ind.project else "-",
            "indicator": ind.name,
            "unit": ind.unit,
            "values": row_values,
            "total": row_total,
            "target": target_value,
            "progress": progress,
        })

    # Sort pivot_data
    pivot_data = sorted(pivot_data, key=lambda x: (x["project"], x["indicator"]))

    # --- Create Excel ---
    wb = Workbook()
    ws = wb.active
    ws.title = "Pivot Table"

    # Title row
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=4 + len(months) + 3)
    ws["A1"] = "Life Concern - Pivot Table showing Projects, Indicators and Progress"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A1"].alignment = Alignment(horizontal="center")

    # Headers
    headers = ["Year", "Project", "Indicator", "Unit"] + month_headers + ["Total", "Target", "Progress (%)"]
    ws.append(headers)
    header_row = ws[ws.max_row]

    # Header borders
    thick_border = Side(border_style="medium", color="000000")
    for cell in header_row:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center")
        cell.border = Border(top=thick_border, bottom=thick_border)

    # Data rows
    for row in pivot_data:
        excel_row = [
            row["year"], row["project"], row["indicator"], row["unit"],
            *row["values"], row["total"], row["target"], row["progress"]
        ]
        ws.append(excel_row)

        # Format progress
        progress_cell = ws.cell(row=ws.max_row, column=len(excel_row))
        progress_cell.number_format = "0%"
        progress_val = row["progress"] * 100

        if progress_val >= 75:
            progress_cell.font = Font(bold=True, color="006100")  # dark green
        elif progress_val >= 50:
            progress_cell.font = Font(bold=True, color="9C6500")  # dark amber
        else:
            progress_cell.font = Font(bold=True, color="9C0006")  # dark red
        progress_cell.alignment = Alignment(horizontal="center")

    # Totals row
    totals_row = ["", "", "", "Column Totals"] + [column_totals[m] for m in months] + [grand_total, "-", "-"]
    ws.append(totals_row)
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)

    # Footer note
    ws.merge_cells(start_row=ws.max_row + 2, start_column=1, end_row=ws.max_row + 2, end_column=len(headers))
    ws.cell(row=ws.max_row, column=1).value = f"Exported from Life Concern Data Management System - {datetime.date.today():%Y-%m-%d}"
    ws.cell(row=ws.max_row, column=1).alignment = Alignment(horizontal="center")
    ws.cell(row=ws.max_row, column=1).font = Font(italic=True, size=10)

    # Apply subtle borders
    thin = Side(border_style="thin", color="000000")
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row):
        for cell in row:
            if cell.row == 2:
                continue
            cell.border = Border(top=thin, left=thin, right=thin, bottom=thin)

    # Auto column widths
    for col in ws.columns:
        max_length = max(len(str(cell.value)) if cell.value else 0 for cell in col)
        ws.column_dimensions[get_column_letter(col[0].column)].width = max_length + 3

    # Response
    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = f'attachment; filename="Pivot_Report_{selected_year}.xlsx"'
    wb.save(response)
    return response

@cache_page(60 * 5)  # cache this view for 5 minutes
@login_required
def monthly_performance_report(request):
    import datetime, calendar
    from django.db.models import Sum

    # --- Year filter ---
    current_year = datetime.date.today().year
    selected_year = request.GET.get("year")
    try:
        selected_year = int(selected_year)
    except (TypeError, ValueError):
        selected_year = current_year

    # --- Unit & Indicator filters ---
    selected_unit = request.GET.get("unit") or None
    selected_indicator = request.GET.get("indicator")
    selected_indicator = int(selected_indicator) if selected_indicator and selected_indicator.isdigit() else None

    # --- Month range filter ---
    month_from = request.GET.get("month_from")
    month_to = request.GET.get("month_to")
    try:
        month_from = int(month_from) if month_from else 1
        month_to = int(month_to) if month_to else 12
    except ValueError:
        month_from = 1
        month_to = 12

    # Ensure valid range
    if month_from < 1 or month_from > 12:
        month_from = 1
    if month_to < 1 or month_to > 12:
        month_to = 12
    if month_from > month_to:
        month_from, month_to = month_to, month_from

    # --- Base queryset for monthly entries ---
    base_qs = MonthlyEntry.objects.filter(year=selected_year)
    if selected_unit:
        base_qs = base_qs.filter(indicator__unit=selected_unit)
    if selected_indicator:
        base_qs = base_qs.filter(indicator_id=selected_indicator)

    # --- Months and headers based on selected range ---
    months = list(range(month_from, month_to + 1))
    month_headers = [calendar.month_abbr[m] for m in months]

    # --- Projects (only active) ---
    projects = Project.objects.filter(is_active=True).order_by("name")

    # --- Monthly trends per project ---
    monthly_trends = []
    for proj in projects:
        proj_qs = base_qs.filter(indicator__project=proj)
        series = [
            int(proj_qs.filter(month=m).aggregate(total=Sum("value"))["total"] or 0)
            for m in months
        ]

        # --- Prepare indicators & units ---
        indicators_list = sorted(proj_qs.values_list("indicator__name", flat=True).distinct())
        units_list = sorted(proj_qs.values_list("indicator__unit", flat=True).distinct())

        monthly_trends.append({
            "project_id": proj.id,
            "project_name": proj.name,
            "indicator_summary": ", ".join(indicators_list) if indicators_list else "No indicators",
            "filtered_units": units_list if units_list else ["No units"],
            "values": series,
        })

    # --- Units & indicators for filter dropdowns ---
    units = sorted(Indicator.objects.values_list("unit", flat=True).distinct())
    indicators = Indicator.objects.all().order_by("name")

    # --- Years for filter dropdowns ---
    years = (
        list(MonthlyEntry.objects.values_list("year", flat=True).distinct().order_by("-year"))
        or [current_year]
    )

    # --- Month choices for dropdowns ---
    month_choices = [(i, calendar.month_abbr[i]) for i in range(1, 13)]

    context = {
        "selected_year": selected_year,
        "years": years,
        "selected_unit": selected_unit,
        "selected_indicator": selected_indicator,
        "units": units,
        "indicators": indicators,
        "months": months,
        "month_headers": month_headers,
        "monthly_trends": monthly_trends,
        "month_from": month_from,
        "month_to": month_to,
        "month_choices": month_choices,
    }

    return render(request, "core/monthly_performance_report.html", context)




from django import forms
from django.conf import settings
from .models import Facility, Project, District
import json, os


# -----------------------------
# Facility Form
# -----------------------------
class FacilityForm(forms.ModelForm):
    class Meta:
        model = Facility
        fields = ['name', 'latitude', 'longitude']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'latitude': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.000001'}),
            'longitude': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.000001'}),
        }


# -----------------------------
# Detect district from lat/lon
# -----------------------------
def get_district_for_location(lat, lon):
    districts = District.objects.all()
    # Try bounding box first
    district = District.objects.filter(
        min_latitude__lte=lat,
        max_latitude__gte=lat,
        min_longitude__lte=lon,
        max_longitude__gte=lon
    ).first()
    if district:
        return district

    # Fallback: nearest by center coordinates
    def distance(d):
        if d.latitude is None or d.longitude is None:
            return float('inf')
        return (float(d.latitude) - lat) ** 2 + (float(d.longitude) - lon) ** 2

    return min(districts, key=distance) if districts.exists() else None


# -----------------------------
# Facilities Map View
# -----------------------------
def facilities_map(request):
    # Only active projects
    active_projects = Project.objects.filter(is_active=True)
    current_year = date.today().year
    year = int(request.GET.get("year", current_year))
    year_options = list(range(current_year - 5, current_year + 6))

    # Handle POST (Add/Edit)
    if request.method == "POST":
        facility_id = request.POST.get("facility_id")
        project_ids = request.POST.getlist("projects")

        if facility_id:
            facility = get_object_or_404(Facility, id=facility_id)
            form = FacilityForm(request.POST, instance=facility)
        else:
            form = FacilityForm(request.POST)

        if form.is_valid():
            facility = form.save(commit=False)
            district = get_district_for_location(float(facility.latitude), float(facility.longitude))
            facility.district = district
            facility.save()

            # Assign only active projects
            if project_ids:
                facility_projects = Project.objects.filter(id__in=project_ids, is_active=True)
                facility.projects.set(facility_projects)
            else:
                facility.projects.clear()

            return _map_data_response(active_projects, year)

        return JsonResponse({"success": False, "errors": form.errors})

    # -------------------------
    # GET request
    # -------------------------
    facilities_list = _get_facilities_list(active_projects, year)
    active_districts = _get_active_districts(active_projects)

    # Load GeoJSON (locally cached)
    geojson_path = os.path.join(settings.BASE_DIR, "static", "geojson", "geojsonmalawi_districts.geojson")
    if os.path.exists(geojson_path):
        with open(geojson_path, "r", encoding="utf-8") as f:
            districts_geojson = json.load(f)
    else:
        districts_geojson = {}

    return render(request, "core/facilities_map.html", {
        "form": FacilityForm(),
        "facilities_json": json.dumps(facilities_list),
        "active_projects": active_projects,
        "year_options": year_options,
        "selected_year": year,
        "districts_geojson": json.dumps(districts_geojson),
        "active_districts": json.dumps(active_districts),
    })


# -----------------------------
# Helper: Facility + Districts (only active)
# -----------------------------
def _get_facilities_list(active_projects, year):
    # Only active facilities with at least one active project
    facilities_qs = (
        Facility.objects.filter(is_active=True, projects__in=active_projects)
        .distinct()
        .select_related('district')
        .prefetch_related('projects')
    )

    facilities_list = []
    for f in facilities_qs:
        projects_data = []
        for p in f.projects.filter(is_active=True):
            people_reached = sum(
                ind.entries.filter(year=year).aggregate(total=models.Sum('value'))['total'] or 0
                for ind in p.indicators.filter(unit__iexact='people reached')
            )
            projects_data.append({
                "id": p.id,
                "name": p.name,
                "people_reached": people_reached,
            })

        # Only include facilities that have at least one active project
        if projects_data and f.is_active:
            facilities_list.append({
                "id": f.id,
                "name": f.name,
                "latitude": float(f.latitude),
                "longitude": float(f.longitude),
                "district": f.district.name if f.district and f.district.is_active else None,
                "projects": projects_data,
            })

    return facilities_list


def _get_active_districts(active_projects):
    # Only districts that are active and have active facilities with active projects
    return list(
        District.objects.filter(
            is_active=True,
            facilities__is_active=True,
            facilities__projects__in=active_projects
        ).distinct().values_list('name', flat=True)
    )


def _map_data_response(active_projects, year):
    facilities_list = _get_facilities_list(active_projects, year)
    active_districts = _get_active_districts(active_projects)
    return JsonResponse({
        "success": True,
        "facilities": facilities_list,
        "active_districts": active_districts,
    })


# -----------------------------
# Delete Facility
# -----------------------------
def facility_delete(request, pk):
    facility = get_object_or_404(Facility, pk=pk)
    facility.delete()
    return JsonResponse({"success": True})




from weasyprint import HTML
@cache_page(60 * 5)  # cache this view for 5 minutes
@login_required
def more_reports_pdf(request):
    current_year = datetime.date.today().year

    # --- Selected filters ---
    selected_year = request.GET.get("year")
    try:
        selected_year = int(selected_year)
    except (TypeError, ValueError):
        selected_year = current_year

    selected_unit = request.GET.get("unit") or None
    selected_project = request.GET.get("project")
    selected_project = int(selected_project) if selected_project and selected_project.isdigit() else None
    selected_indicator = request.GET.get("indicator")
    selected_indicator = int(selected_indicator) if selected_indicator and selected_indicator.isdigit() else None

    # ✅ New: Active/Inactive filter
    selected_status = request.GET.get("status")  # expected values: "active", "inactive", or None

    # --- Base queryset ---
    base_qs = MonthlyEntry.objects.filter(year=selected_year)
    if selected_unit:
        base_qs = base_qs.filter(indicator__unit=selected_unit)
    if selected_project:
        base_qs = base_qs.filter(indicator__project_id=selected_project)
    if selected_indicator:
        base_qs = base_qs.filter(indicator_id=selected_indicator)
    if selected_status == "active":
        base_qs = base_qs.filter(indicator__is_active=True)
    elif selected_status == "inactive":
        base_qs = base_qs.filter(indicator__is_active=False)

    # --- Indicators ---
    indicators = Indicator.objects.all()
    if selected_unit:
        indicators = indicators.filter(unit=selected_unit)
    if selected_project:
        indicators = indicators.filter(project_id=selected_project)
    if selected_indicator:
        indicators = indicators.filter(id=selected_indicator)
    if selected_status == "active":
        indicators = indicators.filter(is_active=True)
    elif selected_status == "inactive":
        indicators = indicators.filter(is_active=False)

    # Sort indicators by project and name
    indicators = indicators.order_by('project__name', 'name')

    # --- Pivot Table Data ---
    months = list(range(1, 13))
    month_headers = [calendar.month_abbr[m] for m in months]
    pivot_data = []
    column_totals = {m: 0 for m in months}
    grand_total = 0

    for ind in indicators:
        row_values, row_total = [], 0
        for m in months:
            val = base_qs.filter(indicator=ind, month=m).aggregate(total=Sum("value"))["total"] or 0
            val = int(val)
            row_values.append(val)
            row_total += val
            column_totals[m] += val
        grand_total += row_total

        target_obj = IndicatorTarget.objects.filter(indicator=ind, year=selected_year).first()
        target_value = int(target_obj.value) if target_obj and target_obj.value > 0 else 1
        progress = (row_total / target_value) * 100  # percentage

        # Determine CSS class for progress
        if progress >= 75:
            progress_class = "progress-high"
        elif progress >= 50:
            progress_class = "progress-medium"
        else:
            progress_class = "progress-low"

        pivot_data.append({
            "year": selected_year,
            "project": ind.project.name if ind.project else "-",
            "indicator": ind.name,
            "unit": ind.unit,
            "status": "Active" if getattr(ind, "is_active", True) else "Inactive",  # ✅ Added status field
            "values": row_values,
            "total": row_total,
            "target": target_value,
            "progress": f"{progress:.1f}%",
            "progress_class": progress_class
        })

    # --- Render HTML ---
    html_string = render_to_string('core/more_reports_pdf.html', {
        "month_headers": month_headers,
        "pivot_data": pivot_data,
        "column_totals": column_totals,
        "grand_total": grand_total,
        "now": datetime.date.today(),
        "selected_status": selected_status,  # ✅ Pass to template if needed
    })

    # --- Generate PDF ---
    pdf_file = HTML(string=html_string).write_pdf()

    # --- Return PDF response ---
    response = HttpResponse(pdf_file, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="Pivot_Report_{selected_year}.pdf"'
    return response



from io import BytesIO
from weasyprint import HTML
from openpyxl.styles import Font, Alignment, Border, Side
from .models import MonthlyEntry, Project, Indicator


def actual_vs_variance_report(request):
    today = datetime.date.today()
    current_year = today.year

    # --- Filters ---
    year = int(request.GET.get('year', current_year))
    month_from = int(request.GET.get('month_from', 1))
    month_to = int(request.GET.get('month_to', 12))
    indicator_id = request.GET.get('indicator')
    unit = request.GET.get('unit')
    project_id = request.GET.get('project')
    status = request.GET.get('status')  # active / inactive / None

    # --- Month choices ---
    month_choices = [(i, calendar.month_abbr[i]) for i in range(1, 13)]

    # --- Determine default active filtering ---
    if status not in ("active", "inactive"):
        status = "active"

    # --- Projects queryset ---
    projects_qs = Project.objects.all()
    if status == "active":
        projects_qs = projects_qs.filter(is_active=True)
    elif status == "inactive":
        projects_qs = projects_qs.filter(is_active=False)

    # --- Indicators queryset ---
    indicators_qs = Indicator.objects.all()
    if status == "active":
        indicators_qs = indicators_qs.filter(is_active=True, project__is_active=True)
    elif status == "inactive":
        indicators_qs = indicators_qs.filter(is_active=False, project__is_active=False)

    if indicator_id:
        indicators_qs = indicators_qs.filter(id=indicator_id)
    if project_id:
        indicators_qs = indicators_qs.filter(project_id=project_id)
    if unit:
        indicators_qs = indicators_qs.filter(unit=unit)

    # --- Entries queryset ---
    entries = MonthlyEntry.objects.filter(year=year, month__gte=month_from, month__lte=month_to)
    entries = entries.filter(indicator__in=indicators_qs)

    # --- Build table rows ---
    table_rows = []
    for indicator in indicators_qs:
        target_obj = indicator.targets.filter(year=year).first()
        annual_target = target_obj.value if target_obj else 0
        monthly_target = round(annual_target / 12, 2) if annual_target else 0

        indicator_entries = entries.filter(indicator=indicator)
        actuals_list = [0] * 12
        for entry in indicator_entries:
            actuals_list[entry.month - 1] = entry.value or 0

        cumulative_actuals = sum(actuals_list[month_from - 1:month_to])
        current_actual = actuals_list[month_to - 1] if month_to <= 12 else 0
        total_actual = cumulative_actuals
        progress = (total_actual / annual_target * 100) if annual_target > 0 else 0
        variance = total_actual - annual_target

        table_rows.append({
            'year': year,
            'project': indicator.project.name if indicator.project else "-",
            'indicator': indicator.name,
            'unit': indicator.unit,
            'status': "Active" if indicator.is_active else "Inactive",
            'cumulative': cumulative_actuals,
            'actual': current_actual,
            'total_actual': total_actual,
            'target': annual_target,
            'progress': progress,
            'variance': variance,
        })

    table_rows = sorted(table_rows, key=lambda x: (x['project'], x['indicator']))

    # --- Export Excel ---
    if request.GET.get('export') == 'excel':
        wb = Workbook()
        ws = wb.active
        ws.title = f"Actual vs Variance {year}"

        headers = ['Year', 'Project', 'Indicator', 'Unit', 'Status', 'Cumulative Actual',
                   'Current Month Actual', 'Total Actual', 'Target (Annual)', 'Variance', 'Progress (%)']
        ws.append(headers)

        header_font = Font(bold=True)
        border_style = Border(left=Side(style='thin'), right=Side(style='thin'),
                              top=Side(style='thin'), bottom=Side(style='thin'))

        for col in ws.iter_cols(min_row=1, max_row=1, min_col=1, max_col=len(headers)):
            cell = col[0]
            cell.font = header_font
            cell.alignment = Alignment(horizontal="left", vertical="center")
            cell.border = border_style
            ws.column_dimensions[cell.column_letter].width = 20

        for row in table_rows:
            variance_val = f"✅ {row['variance']}" if row['variance'] >= 0 else f"❌ {row['variance']}"
            progress_val = f"{round(row['progress'],1)}%"
            row_data = [
                row['year'], row['project'], row['indicator'], row['unit'], row['status'],
                row['cumulative'], row['actual'], row['total_actual'],
                row['target'], variance_val, progress_val
            ]
            ws.append(row_data)

        for r_idx, row_cells in enumerate(ws.iter_rows(min_row=2, max_row=ws.max_row), start=2):
            for c_idx, cell in enumerate(row_cells, start=1):
                cell.alignment = Alignment(horizontal="left")
                cell.border = border_style
                if c_idx == 10:
                    cell.font = Font(color="008000" if table_rows[r_idx - 2]['variance'] >= 0 else "FF0000")

        footer_row = ws.max_row + 2
        ws.merge_cells(start_row=footer_row, start_column=1, end_row=footer_row, end_column=11)
        footer_cell = ws.cell(row=footer_row, column=1)
        footer_cell.value = f"Actual vs Variance Report generated for year {year}"
        footer_cell.alignment = Alignment(horizontal="center")
        footer_cell.font = Font(italic=True, color="555555")

        response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = f'attachment; filename=Actual_vs_Variance_{year}.xlsx'
        wb.save(response)
        return response

    # --- Export PDF ---
    if request.GET.get('export') == 'pdf':
        context = {'table_rows': table_rows, 'page_title': f"Actual vs Variance Report {year}"}
        html_string = render(request, 'core/actual_vs_variance_pdf.html', context).content.decode('utf-8')
        pdf_file = BytesIO()
        HTML(string=html_string).write_pdf(pdf_file)
        response = HttpResponse(pdf_file.getvalue(), content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename=Actual_vs_Variance_{year}.pdf'
        return response

    # --- Chart data ---
    grouped_data = {}
    for indicator in indicators_qs:
        key = (indicator.project.name if indicator.project else "-", indicator.unit)
        target_obj = indicator.targets.filter(year=year).first()
        annual_target = target_obj.value if target_obj else 0
        monthly_target = round(annual_target / 12, 2) if annual_target else 0

        if key not in grouped_data:
            grouped_data[key] = {'project': key[0], 'unit': key[1], 'actuals': [0]*12, 'chart_targets': [0]*12}

        ind_entries = entries.filter(indicator=indicator)
        for entry in ind_entries:
            grouped_data[key]['actuals'][entry.month-1] += entry.value or 0
            grouped_data[key]['chart_targets'][entry.month-1] += monthly_target

    month_labels = [calendar.month_abbr[m] for m in range(month_from, month_to+1)]
    chart_data = []
    for data in grouped_data.values():
        actuals_slice = data['actuals'][month_from-1:month_to]
        targets_slice = data['chart_targets'][month_from-1:month_to]

        chart_data.append({
            'label': f"{data['project']} ({data['unit']}) - Actual",
            'data': actuals_slice,
            'type': 'bar',
            'backgroundColor': 'rgba(54, 162, 235, 0.7)',
        })
        chart_data.append({
            'label': f"{data['project']} ({data['unit']}) - Target",
            'data': targets_slice,
            'type': 'line',
            'borderColor': 'rgba(255, 99, 132, 1)',
            'borderWidth': 2,
            'fill': False,
        })

    context = {
        'year': year,
        'month_from': month_from,
        'month_to': month_to,
        'month_choices': month_choices,
        'indicators': indicators_qs,
        'projects': projects_qs,
        'units': list(entries.values_list('indicator__unit', flat=True).distinct()),
        'selected_indicator': int(indicator_id) if indicator_id else None,
        'selected_unit': unit if unit else None,
        'selected_project': int(project_id) if project_id else None,
        'selected_status': status,
        'categories': json.dumps(month_labels),
        'chart_data': json.dumps(chart_data),
        'table_rows': table_rows,
        'page_title': "📊 Actual vs Variance Report",
    }

    return render(request, 'core/actual_vs_variance.html', context)


from .models import Donor, Project, Facility, Indicator, MonthlyEntry
from django.db.models import Q
# -------------------------
# Donor Detail View
# -------------------------
def donor_detail(request, donor_id):
    donor = get_object_or_404(Donor, id=donor_id)

    # Fetch all projects linked to this donor (main or additional)
    projects = Project.objects.filter(
        Q(main_donor=donor) | Q(donors=donor)
    ).distinct().order_by('start_date')

    # Determine overall start and end dates from linked projects
    if projects.exists():
        start_date = projects.first().start_date
        end_date = projects.last().end_date
    else:
        start_date = None
        end_date = None

    # Initialize donor-level summary counters
    donor_total_kpis = 0
    donor_active_kpis = 0

    # Calculate status and KPI details for each project
    today = date.today()
    projects_with_status = []
    for proj in projects:
        # Determine project status
        if proj.end_date:
            if proj.end_date < today:
                status_text = "Completed"
            elif (proj.end_date - today).days <= 30:
                status_text = "Ending Soon"
            else:
                status_text = "Active"
        else:
            status_text = "Active"

        if proj.end_date and proj.end_date < today and not proj.is_active:
            status_text = "Overdue"

        # Include project facilities for display
        project_facilities = proj.facilities.all()

        # Calculate KPIs
        indicators = Indicator.objects.filter(project=proj)
        total_kpis = indicators.count()

        # Determine active KPIs based on project status and individual KPI status
        if not proj.is_active or status_text in ["Completed", "Overdue"]:
            active_indicators = indicators.none()  # all KPIs inactive
        else:
            active_indicators = indicators.filter(is_active=True)

        active_count = active_indicators.count()
        kpi_url = f"/projects/{proj.id}/kpis/" if total_kpis > 0 else "#"

        # Update donor-level summary
        donor_total_kpis += total_kpis
        donor_active_kpis += active_count

        projects_with_status.append({
            "project": proj,
            "status_text": status_text,
            "facilities": project_facilities,
            "total_kpis": total_kpis,
            "active_count": active_count,
            "kpi_url": kpi_url,
        })

    # Calculate inactive KPIs at donor level
    donor_inactive_kpis = donor_total_kpis - donor_active_kpis

    # Fetch donor's directly linked facilities
    donor_facilities = donor.facilities.all()

    # Include all facilities for map, cast Decimal to float
    all_facilities = Facility.objects.all()
    facilities_json = json.dumps([
        {
            "name": f.name,
            "lat": float(f.latitude),
            "lng": float(f.longitude),
        } for f in all_facilities
    ])

    # -------------------------
    # KPI Trend Data (last 10 months)
    # -------------------------
    trend_labels = []
    trend_total = []
    trend_active = []
    trend_inactive = []

    for i in range(9, -1, -1):
        # Calculate target month and year
        target_month = (today.month - i - 1) % 12 + 1
        target_year = today.year - ((today.month - i - 1) // 12)

        # Get all MonthlyEntry objects for linked projects for this month
        month_entries = MonthlyEntry.objects.filter(
            indicator__project__in=projects,
            year=target_year,
            month=target_month
        )

        month_active = month_entries.filter(indicator__is_active=True)
        month_inactive = month_entries.filter(indicator__is_active=False)

        trend_labels.append(datetime.date(target_year, target_month, 1).strftime("%b"))
        trend_total.append(month_entries.count())
        trend_active.append(month_active.count())
        trend_inactive.append(month_inactive.count())

    # -------------------------
    # Context
    # -------------------------
    context = {
        "donor": donor,
        "projects_with_status": projects_with_status,
        "start_date": start_date,
        "end_date": end_date,
        "today": today,
        "donor_facilities": donor_facilities,
        "facilities_json": facilities_json,
        "donor_total_kpis": donor_total_kpis,
        "donor_active_kpis": donor_active_kpis,
        "donor_inactive_kpis": donor_inactive_kpis,
        "kpi_trend_labels": trend_labels,
        "kpi_trend_total": trend_total,
        "kpi_trend_active": trend_active,
        "kpi_trend_inactive": trend_inactive,
    }

    return render(request, "core/donor_detail.html", context)

# -------------------------
# Donors List View
# -------------------------
from datetime import date
from .models import Donor, Project

def donors_list(request):
    """
    Display all donors, including those with no projects.
    Each donor includes their linked projects and project status.
    """
    today = date.today()
    donors = Donor.objects.all().order_by('name')

    donors_data = []

    for donor in donors:
        # Use the form M2M field for consistency
        projects = donor.projects_from_form.all().order_by('start_date')

        projects_with_status = []
        for proj in projects:
            # Determine project status
            if proj.end_date:
                if proj.end_date < today:
                    status = "Completed"
                elif (proj.end_date - today).days <= 30:
                    status = "Ending Soon"
                else:
                    status = "Active"
            else:
                status = "Active"

            # Overwrite if project marked inactive but past end date
            if proj.end_date and proj.end_date < today and not proj.is_active:
                status = "Overdue"

            projects_with_status.append({
                "project": proj,
                "status": status
            })

        donors_data.append({
            "donor": donor,
            "projects_with_status": projects_with_status  # can be empty
        })

    context = {
        "donors_data": donors_data,
        "today": today,
    }

    return render(request, "core/donors_list.html", context)



from .models import Donor, Project
from .forms import DonorForm

# -------------------------
# Donor Edit View
# -------------------------
@staff_required
def donor_edit(request, donor_id):
    donor = get_object_or_404(Donor, id=donor_id)

    if request.method == "POST":
        form = DonorForm(request.POST, instance=donor)
        if form.is_valid():
            donor = form.save(commit=False)
            donor.save()

            # Update linked projects via the form field
            projects_selected = form.cleaned_data.get('projects_from_form')
            if projects_selected is not None:
                # Ensure both sides of M2M are synced
                donor.projects_from_form.set(projects_selected)
                for project in projects_selected:
                    if donor not in project.donors.all():
                        project.donors.add(donor)

            # Remove donor from projects no longer selected
            for project in Project.objects.filter(donors=donor).exclude(id__in=[p.id for p in projects_selected]):
                project.donors.remove(donor)

            # Update linked facilities
            facilities_selected = form.cleaned_data.get('facilities')
            if facilities_selected is not None:
                donor.facilities.set(facilities_selected)

            messages.success(request, f"Donor '{donor.name}' has been updated successfully.")
            return redirect("donor_detail", donor_id=donor.id)
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        form = DonorForm(instance=donor)

    # For template dropdowns or references
    all_projects = Project.objects.all().order_by('name')
    all_facilities = Facility.objects.all().order_by('name')

    context = {
        "form": form,
        "donor": donor,
        "all_projects": all_projects,
        "all_facilities": all_facilities,
        "title": "Edit Donor",
    }
    return render(request, "core/donor_form.html", context)



from .models import Donor, Project
from .forms import DonorForm

# -------------------------
# Donor Add View
# -------------------------
@staff_required
def donor_add(request):
    """
    Display a form to create a new donor.
    On POST, validates and saves the donor with optional linked projects and facilities.
    """
    if request.method == "POST":
        form = DonorForm(request.POST)
        if form.is_valid():
            donor = form.save()

            # Link selected projects via the M2M field
            projects_selected = form.cleaned_data.get('projects_from_form')
            if projects_selected is not None:
                donor.projects_from_form.set(projects_selected)

            # Link selected facilities via the new M2M field
            facilities_selected = form.cleaned_data.get('facilities')
            if facilities_selected is not None:
                donor.facilities.set(facilities_selected)

            messages.success(request, f"Donor '{donor.name}' was added successfully!")
            return redirect('donor_detail', donor_id=donor.id)
        else:
            messages.error(request, "Please fix the errors below.")
    else:
        form = DonorForm()

    all_projects = Project.objects.all().order_by('name')
    all_facilities = donor.facilities.all() if 'donor' in locals() and donor else []

    context = {
        "form": form,
        "all_projects": all_projects,
        "all_facilities": all_facilities,
        "donor": None,
        "title": "Add",
    }
    return render(request, "core/donor_form.html", context)


# -------------------------
# Donor Delete View
# -------------------------
@staff_required
def donor_delete(request, donor_id):
    """
    Safely delete a donor after confirmation.
    """
    donor = get_object_or_404(Donor, id=donor_id)

    if request.method == "POST":
        donor_name = donor.name
        donor.delete()
        messages.success(request, f"Donor '{donor_name}' has been deleted successfully.")
        return redirect('donors_list')

    # Render a confirmation page
    return render(request, "core/donor_confirm_delete.html", {"donor": donor})




# Bulk actions in KPIs delete

def project_bulk_action(request, project_id):
    """
    Handles bulk actions on project KPIs: approve, delete, submit.
    Expects POST request with 'action' and 'ids' (list of indicator IDs).
    """
    if request.method != "POST":
        messages.error(request, "Invalid request method.")
        return redirect("project_kpis", pk=project_id)

    project = get_object_or_404(Project, id=project_id)
    action = request.POST.get("action")
    ids = request.POST.getlist("ids")

    if not action or not ids:
        messages.error(request, "No bulk action or rows selected.")
        return redirect("project_kpis", pk=project_id)

    # Fetch only indicators belonging to this project
    indicators = Indicator.objects.filter(id__in=ids, project=project)
    if not indicators.exists():
        messages.error(request, "Selected KPIs do not exist or do not belong to this project.")
        return redirect("project_kpis", pk=project_id)

    try:
        with transaction.atomic():
            if action == "approve":
                updated_count = indicators.update(is_approved=True)
                messages.success(request, f"{updated_count} KPI(s) approved successfully.")
            elif action == "delete":
                deleted_count = indicators.count()
                indicators.delete()
                messages.success(request, f"{deleted_count} KPI(s) deleted successfully.")
            elif action == "submit":
                updated_count = indicators.update(is_submitted=True)
                messages.success(request, f"{updated_count} KPI(s) submitted successfully.")
            else:
                messages.error(request, "Invalid bulk action selected.")
    except Exception as e:
        messages.error(request, f"An error occurred during bulk action: {str(e)}")

    return redirect("project_kpis", pk=project_id)



@cache_page(60 * 5)  # cache this view for 5 minutes
@login_required
def gender_insights(request):
    import datetime, json, re
    from django.db.models import Sum, Q
    from django.core.cache import cache
    from .utils import safe_int

    today_year = datetime.date.today().year

    # ---------- Request params ----------
    selected_year = safe_int(request.GET.get("year"), default=today_year)
    selected_project_id = safe_int(request.GET.get("project"), default=0)
    selected_unit = request.GET.get("unit") or ""
    selected_district = request.GET.get("district") or ""
    selected_facility = request.GET.get("facility") or ""
    selected_indicator_id = safe_int(request.GET.get("indicator"), default=0)
    month_from = max(1, min(12, safe_int(request.GET.get("month_from"), default=1)))
    month_to = max(1, min(12, safe_int(request.GET.get("month_to"), default=12)))
    if month_from > month_to:
        month_from, month_to = month_to, month_from

    # ---------- Gender keyword matching ----------
    male_terms = ["male", "males", "man", "men", "boy", "boys"]
    female_terms = ["female", "females", "woman", "women", "girl", "girls", "agyw", "agyws"]
    male_regex = r'\b(' + r'|'.join(re.escape(t) for t in male_terms) + r')\b'
    female_regex = r'\b(' + r'|'.join(re.escape(t) for t in female_terms) + r')\b'

    # ---------- Gender-related indicators ----------
    indicators = Indicator.objects.filter(project__is_active=True, is_active=True)
    gender_indicators = indicators.filter(Q(name__iregex=male_regex) | Q(name__iregex=female_regex))

    # ---------- Apply filters ----------
    filtered_indicators = gender_indicators
    if selected_project_id:
        filtered_indicators = filtered_indicators.filter(project__id=selected_project_id)
    if selected_unit:
        filtered_indicators = filtered_indicators.filter(unit__iexact=selected_unit)
    if selected_indicator_id:
        filtered_indicators = filtered_indicators.filter(id=selected_indicator_id)

    all_indicators = filtered_indicators.select_related("project").order_by("project__name", "name")

    # ---------- Filters: full lists ----------
    all_projects = Project.objects.filter(
        is_active=True,
        id__in=gender_indicators.values_list('project_id', flat=True)
    ).distinct()
    all_units = sorted(set(gender_indicators.values_list('unit', flat=True)))
    all_indicators_list = gender_indicators.select_related("project").order_by("name")
    all_districts = sorted(set(District.objects.values_list('name', flat=True)))
    all_facilities = sorted(set(Facility.objects.values_list('name', flat=True)))

    # ---------- Monthly entries ----------
    base_entries = MonthlyEntry.objects.filter(
        year=selected_year,
        indicator__in=all_indicators,
        month__gte=month_from,
        month__lte=month_to
    )

    # Apply filters
    if selected_facility:
        entries = (
            base_entries.filter(indicator__project__facilities__name=selected_facility)
            .values("indicator_id", "year", "month")
            .annotate(value=Sum("value"))
        )
    elif selected_district:
        indicator_ids = (
            Indicator.objects.filter(
                project__facilities__district__name=selected_district,
                project__is_active=True,
                is_active=True,
            )
            .values_list("id", flat=True)
            .distinct()
        )
        entries = (
            MonthlyEntry.objects.filter(
                year=selected_year,
                month__gte=month_from,
                month__lte=month_to,
                indicator_id__in=indicator_ids,
            )
            .values("indicator_id", "year", "month")
            .annotate(value=Sum("value"))
        )
    else:
        entries = base_entries.values("indicator_id", "year", "month").annotate(value=Sum("value"))

    # ---------- Targets ----------
    targets = IndicatorTarget.objects.filter(year=selected_year, indicator__in=all_indicators)
    if selected_facility:
        targets = targets.filter(indicator__project__facilities__name=selected_facility)
    elif selected_district:
        targets = targets.filter(indicator__project__facilities__district__name=selected_district)

    # ---------- Pivot & indicator totals ----------
    pivot_rows = []
    months_range = list(range(month_from, month_to + 1))
    month_labels = [datetime.date(1900, m, 1).strftime("%b") for m in months_range]

    total_male = total_female = 0
    per_indicator_data = []

    entries_dict = {}
    for e in entries:
        key = (e["indicator_id"], e["month"])
        entries_dict[key] = entries_dict.get(key, 0) + e["value"]

    for ind in all_indicators:
        row = {
            "year": selected_year,
            "project": ind.project.name if ind.project else "—",
            "indicator": ind.name,
            "unit": ind.unit or "",
            "months": [],
            "actual_total": 0,
            "target_total": 0,
            "percent": 0,
        }
        male_val = female_val = 0
        for m in months_range:
            month_total = entries_dict.get((ind.id, m), 0)
            row["months"].append(month_total)
            row["actual_total"] += month_total
            if re.search(male_regex, ind.name, re.IGNORECASE):
                male_val += month_total
            elif re.search(female_regex, ind.name, re.IGNORECASE):
                female_val += month_total
        target_total = sum(t.value for t in targets.filter(indicator=ind))
        row["target_total"] = target_total
        row["percent"] = round((row["actual_total"] / target_total * 100) if target_total else 0, 1)
        pivot_rows.append(row)

        per_indicator_data.append({
            "name": ind.name,
            "male_value": male_val,
            "female_value": female_val,
            "districts": list(ind.project.facilities.values_list("district__name", flat=True))
        })
        total_male += male_val
        total_female += female_val

    total_actual = total_male + total_female

    # ---------- Summary metrics ----------
    gender_summary = {
        "male_value": total_male,
        "female_value": total_female,
        "male_percent": round((total_male / total_actual * 100), 1) if total_actual else 0,
        "female_percent": round((total_female / total_actual * 100), 1) if total_actual else 0,
    }
    gender_gap = abs(gender_summary["male_percent"] - gender_summary["female_percent"])
    dominant_gender = (
        "Male" if total_male > total_female else
        "Female" if total_female > total_male else
        "Equal"
    )

    # ---------- Monthly chart data ----------
    male_monthly, female_monthly = [], []
    for m in months_range:
        male_val = sum(
            entries_dict.get((ind.id, m), 0)
            for ind in all_indicators if re.search(male_regex, ind.name, re.IGNORECASE)
        )
        female_val = sum(
            entries_dict.get((ind.id, m), 0)
            for ind in all_indicators if re.search(female_regex, ind.name, re.IGNORECASE)
        )
        male_monthly.append(male_val)
        female_monthly.append(female_val)

    # ---------- Facility Map Data ----------
    facility_data = []
    active_facility_names = []
    facilities_qs = Facility.objects.exclude(latitude__isnull=True).exclude(longitude__isnull=True)
    if selected_facility:
        facilities_qs = facilities_qs.filter(name=selected_facility)
    elif selected_district:
        facilities_qs = facilities_qs.filter(district__name=selected_district)

    for f in facilities_qs:
        male_val = sum(d["male_value"] for d in per_indicator_data if f.district.name in d["districts"])
        female_val = sum(d["female_value"] for d in per_indicator_data if f.district.name in d["districts"])
        total = male_val + female_val
        if total == 0:
            continue
        female_percent = round((female_val / total * 100), 1)
        facility_data.append({
            "facility": f.name,
            "district": f.district.name if f.district else "—",
            "male_value": male_val,
            "female_value": female_val,
            "total": total,
            "female_percent": female_percent,
            "lat": float(f.latitude),
            "lng": float(f.longitude),
            "icon": "/static/images/marker-icon.png",
        })
        active_facility_names.append(f.name)

    # ---------- District map totals using pivot data ----------
    district_map_data = {}
    district_totals = {}
    for d in per_indicator_data:
        for dist in d["districts"]:
            if dist not in district_map_data:
                district_map_data[dist] = {"male": 0, "female": 0}
            district_map_data[dist]["male"] += d["male_value"]
            district_map_data[dist]["female"] += d["female_value"]

    final_district_map_data = []
    for name, data in district_map_data.items():
        male_val = data["male"]
        female_val = data["female"]
        total = male_val + female_val
        if total == 0:
            continue
        female_percent = round((female_val / total * 100), 1)
        final_district_map_data.append({
            "district": name,
            "female": female_val,
            "male": male_val,
            "total": total,
            "female_percent": female_percent,
        })
        district_totals[name] = female_val

    # ---------- Bubble Chart Data ----------
    bubble_data = []
    for d in per_indicator_data:
        x_val, y_val = d["male_value"], d["female_value"]
        if x_val == 0 and y_val == 0:
            continue
        r_val = max(5, (x_val + y_val) / 10)
        bubble_data.append({
            "indicator": d["name"],
            "male": x_val,
            "female": y_val,
            "size": r_val
        })

    # ---------- Chart Data JSON ----------
    chart_data_json = json.dumps({
        "month_labels": month_labels,
        "male_monthly": male_monthly,
        "female_monthly": female_monthly,
        "gender_summary": gender_summary,
        "facility_data": facility_data,
        "bubble_data": bubble_data,
        "district_map_data": final_district_map_data,
        "active_facility_names": active_facility_names,
    })

    # ---------- Filters ----------
    years_set = set(
        list(MonthlyEntry.objects.values_list("year", flat=True).distinct()) +
        list(IndicatorTarget.objects.values_list("year", flat=True).distinct()) +
        [today_year]
    )
    years = sorted(years_set, reverse=True)
    months_full = list(range(1, 13))

    # ---------- Determine top district ----------
    top_district = max(district_totals.items(), key=lambda x: x[1])[0] if district_totals else "All Districts"

    context = {
        "title": "Gender Insights",
        "years": years,
        "selected_year": selected_year,
        "projects": all_projects,
        "selected_project_id": selected_project_id,
        "units": all_units,
        "selected_unit": selected_unit,
        "districts": all_districts,
        "selected_district": selected_district,
        "facilities": all_facilities,
        "selected_facility": selected_facility,
        "indicators": all_indicators_list,
        "selected_indicator_id": selected_indicator_id,
        "months": months_full,
        "month_from": month_from,
        "month_to": month_to,
        "month_labels": month_labels,
        "pivot_rows": pivot_rows,
        "chart_data_json": chart_data_json,
        "gender_summary": gender_summary,
        "gender_gap": gender_gap,
        "dominant_gender": dominant_gender,
        "top_district": top_district,
        "geojson_path": "/static/geojson/geojsonmalawi_districts.geojson",
    }

    return render(request, "core/gender_insights.html", context)



@login_required
def download_gender_excel(request):
    """
    Download Excel pivot table for Gender Insights
    """
    import io
    from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
    from django.db.models import Q, Sum
    import datetime, re

    today_year = datetime.date.today().year
    selected_year = int(request.GET.get("year", today_year))
    selected_project_id = int(request.GET.get("project", 0))
    selected_unit = request.GET.get("unit", "")
    selected_indicator_id = int(request.GET.get("indicator", 0))

    # Gender regex
    male_terms = ["male", "males", "man", "men", "boy", "boys"]
    female_terms = ["female", "females", "woman", "women", "girl", "girls", "agyw", "agyws"]
    male_regex = r'\b(' + r'|'.join(re.escape(t) for t in male_terms) + r')\b'
    female_regex = r'\b(' + r'|'.join(re.escape(t) for t in female_terms) + r')\b'

    # Filter indicators
    indicators = Indicator.objects.filter(project__is_active=True, is_active=True)
    gender_indicators = indicators.filter(Q(name__iregex=male_regex) | Q(name__iregex=female_regex))
    if selected_project_id:
        gender_indicators = gender_indicators.filter(project__id=selected_project_id)
    if selected_unit:
        gender_indicators = gender_indicators.filter(unit__iexact=selected_unit)
    if selected_indicator_id:
        gender_indicators = gender_indicators.filter(id=selected_indicator_id)
    all_indicators = gender_indicators.select_related("project").order_by("project__name", "name")

    months = list(range(1, 13))
    month_labels = [datetime.date(1900, m, 1).strftime("%b") for m in months]

    # Create workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Gender Pivot Table"

    # Styles
    bold = Font(bold=True)
    center = Alignment(horizontal="center", vertical="center")
    left = Alignment(horizontal="left")
    thin = Side(border_style="thin", color="000000")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    header_fill = PatternFill(start_color="4F81BD", end_color="4F81BD", fill_type="solid")

    # --- Title ---
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=4 + len(months) + 3)
    ws.cell(row=1, column=1, value="Life Concern Data Management System - Gender Insights").font = Font(bold=True, size=14)
    ws.cell(row=1, column=1).alignment = center

    # --- Filters info ---
    ws.cell(row=2, column=1, value=f"Year: {selected_year}").alignment = left
    ws.cell(row=2, column=2, value=f"Project: {selected_project_id or 'All'}").alignment = left
    ws.cell(row=2, column=3, value=f"Unit: {selected_unit or 'All'}").alignment = left
    ws.cell(row=2, column=4, value=f"Indicator: {selected_indicator_id or 'All'}").alignment = left

    # --- Headers ---
    headers = ["Year", "Project", "Indicator", "Unit"] + month_labels + ["Actual Total", "Target Total", "% Achieved"]
    header_row = 4
    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=header)
        cell.font = bold
        cell.alignment = center
        cell.border = border
        cell.fill = header_fill

    # --- Data rows ---
    row_idx = header_row + 1
    for ind in all_indicators:
        ws.cell(row=row_idx, column=1, value=selected_year).alignment = left
        ws.cell(row=row_idx, column=2, value=ind.project.name if ind.project else "—").alignment = left
        ws.cell(row=row_idx, column=3, value=ind.name).alignment = left
        ws.cell(row=row_idx, column=4, value=ind.unit or "").alignment = left

        actual_total = 0
        col = 5
        for m in months:
            val = MonthlyEntry.objects.filter(year=selected_year, indicator=ind, month=m).aggregate(total=Sum("value"))["total"] or 0
            ws.cell(row=row_idx, column=col, value=int(val)).alignment = center
            ws.cell(row=row_idx, column=col).border = border
            actual_total += int(val)
            col += 1

        target_total = IndicatorTarget.objects.filter(year=selected_year, indicator=ind).aggregate(total=Sum("value"))["total"] or 0
        percent = round((actual_total / target_total * 100) if target_total else 0, 1)

        ws.cell(row=row_idx, column=col, value=actual_total).alignment = center
        ws.cell(row=row_idx, column=col).border = border
        ws.cell(row=row_idx, column=col+1, value=target_total).alignment = center
        ws.cell(row=row_idx, column=col+1).border = border
        ws.cell(row=row_idx, column=col+2, value=percent).alignment = center
        ws.cell(row=row_idx, column=col+2).border = border

        row_idx += 1

    # --- Footer ---
    footer_row = row_idx + 1
    ws.merge_cells(start_row=footer_row, start_column=1, end_row=footer_row, end_column=4 + len(months) + 3)
    ws.cell(row=footer_row, column=1, value="Life Concern Data Management System").alignment = center
    ws.cell(footer_row, 1).font = Font(italic=True, color="888888")

    # --- Auto column width ---
    for i in range(1, len(headers) + 1):
        ws.column_dimensions[get_column_letter(i)].width = 15

    # --- Save workbook to response ---
    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    response = HttpResponse(
        output.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response['Content-Disposition'] = 'attachment; filename="Gender_Pivot_Table.xlsx"'
    return response

from django.shortcuts import render, get_object_or_404
from django.utils import timezone
from django.db.models import Sum, Avg
from django.http import JsonResponse
from core.utils import get_month_name


from .utils import get_month_name
@cache_page(60 * 5)  # cache this view for 5 minutes
@login_required
def compare_reports_view(request):
    """
    Compare KPI/indicator performance between two projects for selected months and year.
    Tabs include:
      - top, lowest, variance, actual_vs_target, mom, ytd, custom1 (historical trend), custom2 (contribution)
    """
    projects = Project.objects.filter(is_active=True).order_by("name")
    now = timezone.now()

    # -------------------
    # GET parameters
    # -------------------
    selected_a = request.GET.get("project_a")
    selected_b = request.GET.get("project_b")
    month_from = int(request.GET.get("month_from", now.month))
    month_to = int(request.GET.get("month_to", now.month))
    year = int(request.GET.get("year", now.year))
    tab = request.GET.get("tab", "top")
    num_indicators = int(request.GET.get("num_indicators", 8))

    months = [(i, get_month_name(i)) for i in range(1, 13)]
    years = list(range(now.year - 5, now.year + 1))

    project_a = project_b = None
    indicators_a = indicators_b = []
    chart_data_a = chart_data_b = None

    if selected_a and selected_b and selected_a.isdigit() and selected_b.isdigit():
        project_a = get_object_or_404(Project, id=int(selected_a), is_active=True)
        project_b = get_object_or_404(Project, id=int(selected_b), is_active=True)

        # Determine months range
        if month_to >= month_from:
            months_range = range(month_from, month_to + 1)
        else:
            months_range = list(range(month_from, 13)) + list(range(1, month_to + 1))

        # Get entries
        entries_a = MonthlyEntry.objects.filter(
            indicator__project=project_a, indicator__is_active=True,
            month__in=months_range, year=year
        ).select_related("indicator")

        entries_b = MonthlyEntry.objects.filter(
            indicator__project=project_b, indicator__is_active=True,
            month__in=months_range, year=year
        ).select_related("indicator")

        # Previous month for trend
        prev_month = month_from - 1 if month_from > 1 else 12
        entries_a_prev = MonthlyEntry.objects.filter(
            indicator__project=project_a, indicator__is_active=True,
            month=prev_month, year=year
        )
        entries_b_prev = MonthlyEntry.objects.filter(
            indicator__project=project_b, indicator__is_active=True,
            month=prev_month, year=year
        )
        prev_map_a = {e.indicator_id: e.value for e in entries_a_prev}
        prev_map_b = {e.indicator_id: e.value for e in entries_b_prev}

        # -------------------
        # Helper: aggregate entries by indicator
        # -------------------
        def aggregate_entries(entries, prev_map=None):
            agg = {}
            for e in entries:
                if e.indicator_id not in agg:
                    agg[e.indicator_id] = {"indicator": e.indicator, "value": 0, "trend": None}
                agg[e.indicator_id]["value"] += e.value

            for item in agg.values():
                target_obj = IndicatorTarget.objects.filter(indicator=item["indicator"], year=year).first()
                annual_target = target_obj.value if target_obj else 100

                item["target"] = annual_target
                item["performance"] = round(item["value"] / annual_target * 100, 1) if annual_target else 0
                item["display"] = f"{item['value']} / {annual_target} ({item['performance']}%)"

                if prev_map and item["indicator"].id in prev_map:
                    diff = item["value"] - prev_map[item["indicator"].id]
                    item["trend"] = "up" if diff > 0 else "down" if diff < 0 else "neutral"

            return list(agg.values())

        # -------------------
        # TAB LOGIC
        # -------------------
        if tab in ["top", "lowest", "variance", "actual_vs_target"]:
            indicators_a = aggregate_entries(entries_a, prev_map_a)
            indicators_b = aggregate_entries(entries_b, prev_map_b)

            key = "performance" if tab in ["variance", "actual_vs_target"] else "value"
            reverse = tab in ["top", "variance", "actual_vs_target"]
            indicators_a = sorted(indicators_a, key=lambda x: x[key], reverse=reverse)
            indicators_b = sorted(indicators_b, key=lambda x: x[key], reverse=reverse)

            # Chart shows raw values, target separate
            chart_data_a = {
                "labels": [e["indicator"].name for e in indicators_a[:num_indicators]],
                "data": [e["value"] for e in indicators_a[:num_indicators]],
                "target": [e["target"] for e in indicators_a[:num_indicators]],
                "tab": tab,
            }
            chart_data_b = {
                "labels": [e["indicator"].name for e in indicators_b[:num_indicators]],
                "data": [e["value"] for e in indicators_b[:num_indicators]],
                "target": [e["target"] for e in indicators_b[:num_indicators]],
                "tab": tab,
            }

        elif tab == "mom":
            def compute_mom(entries, prev_entries):
                agg = {}
                prev_map = {e.indicator_id: e.value for e in prev_entries}
                for e in entries:
                    if e.indicator_id not in agg:
                        agg[e.indicator_id] = {"indicator": e.indicator, "value": 0, "trend": None}
                    agg[e.indicator_id]["value"] += e.value

                for item in agg.values():
                    target_obj = IndicatorTarget.objects.filter(indicator=item["indicator"], year=year).first()
                    target = target_obj.value if target_obj else 100
                    item["target"] = target
                    item["value_raw"] = item["value"]
                    item["value"] = round(item["value"] / target * 100, 1)
                    if item["indicator"].id in prev_map:
                        prev_value = round(prev_map[item["indicator"].id] / target * 100, 1)
                        diff = item["value"] - prev_value
                        item["trend"] = "up" if diff > 0 else "down" if diff < 0 else "neutral"
                return list(agg.values())

            indicators_a = compute_mom(entries_a, entries_a_prev)
            indicators_b = compute_mom(entries_b, entries_b_prev)

            chart_data_a = {
                "labels": [e["indicator"].name for e in indicators_a[:num_indicators]],
                "data": [e["value_raw"] for e in indicators_a[:num_indicators]],
                "target": [e["target"] for e in indicators_a[:num_indicators]],
                "tab": tab,
            }
            chart_data_b = {
                "labels": [e["indicator"].name for e in indicators_b[:num_indicators]],
                "data": [e["value_raw"] for e in indicators_b[:num_indicators]],
                "target": [e["target"] for e in indicators_b[:num_indicators]],
                "tab": tab,
            }

        elif tab == "ytd":
            def aggregate_ytd(project):
                qs = MonthlyEntry.objects.filter(indicator__project=project, indicator__is_active=True, year=year)
                agg = {}
                for e in qs:
                    if e.indicator_id not in agg:
                        agg[e.indicator_id] = {"indicator": e.indicator, "value": 0}
                    agg[e.indicator_id]["value"] += e.value
                for item in agg.values():
                    target_obj = IndicatorTarget.objects.filter(indicator=item["indicator"], year=year).first()
                    target = target_obj.value if target_obj else 100
                    item["target"] = target
                    item["performance"] = round(item["value"] / target * 100, 1) if target else 0
                    item["trend"] = None
                return list(agg.values())

            indicators_a = aggregate_ytd(project_a)
            indicators_b = aggregate_ytd(project_b)

            chart_data_a = {
                "labels": [e["indicator"].name for e in indicators_a[:num_indicators]],
                "data": [e["value"] for e in indicators_a[:num_indicators]],
                "target": [e["target"] for e in indicators_a[:num_indicators]],
                "tab": tab,
            }
            chart_data_b = {
                "labels": [e["indicator"].name for e in indicators_b[:num_indicators]],
                "data": [e["value"] for e in indicators_b[:num_indicators]],
                "target": [e["target"] for e in indicators_b[:num_indicators]],
                "tab": tab,
            }

        elif tab == "custom1":
            labels = [get_month_name(m) for m in months_range]
            data_a, data_b = [], []
            for m in months_range:
                avg_a = MonthlyEntry.objects.filter(
                    indicator__project=project_a, indicator__is_active=True, month=m, year=year
                ).aggregate(avg_val=Avg("value"))["avg_val"] or 0
                avg_b = MonthlyEntry.objects.filter(
                    indicator__project=project_b, indicator__is_active=True, month=m, year=year
                ).aggregate(avg_val=Avg("value"))["avg_val"] or 0
                data_a.append(round(avg_a, 1))
                data_b.append(round(avg_b, 1))
            chart_data_a = {"labels": labels, "data": data_a, "tab": tab}
            chart_data_b = {"labels": labels, "data": data_b, "tab": tab}

        elif tab == "custom2":
            def aggregate_custom2(entries):
                agg = {}
                for e in entries:
                    name = e.indicator.name
                    if name not in agg:
                        agg[name] = {"indicator": e.indicator, "value": e.value}
                    else:
                        agg[name]["value"] += e.value
                total = sum(i["value"] for i in agg.values()) or 1
                return [{"indicator": v["indicator"], "value": round(v["value"] / total * 100, 2), "trend": None} for v in agg.values()]

            indicators_a = aggregate_custom2(entries_a)
            indicators_b = aggregate_custom2(entries_b)

            chart_data_a = {"labels": [e["indicator"].name for e in indicators_a], "data": [e["value"] for e in indicators_a], "tab": tab}
            chart_data_b = {"labels": [e["indicator"].name for e in indicators_b], "data": [e["value"] for e in indicators_b], "tab": tab}

# ------------------------------------------------
# Tab descriptions (~300 words each)
# ------------------------------------------------
    tab_descriptions = {
        "top": """
    The “Top Indicators” tab highlights the highest-performing indicators across the selected projects, showcasing where results have exceeded expectations or shown remarkable progress. This view provides an immediate snapshot of success stories within the reporting period, revealing which program areas or interventions have delivered the greatest impact. Analysts and project managers can use this section to identify best practices, effective strategies, and high-performing teams or locations that may serve as benchmarks for others. By examining these leading indicators, the dashboard also provides clues about resource utilization efficiency and community engagement strength. In multi-project comparisons, strong performance alignment between projects may suggest shared operational strengths or conducive external conditions. Conversely, sharp contrasts between similar indicators across projects can reveal context-specific success factors worth exploring further. Overall, this tab offers a data-driven foundation for recognition, replication, and continuous improvement, helping leadership understand where progress is most tangible and what factors are driving it.
    """,
        "lowest": """
    The “Lowest Indicators” tab focuses on underperforming indicators to spotlight areas requiring attention or corrective action. It presents a candid view of programmatic gaps, structural challenges, or operational inefficiencies that may be hindering overall progress. By analyzing these indicators, teams can identify root causes of stagnation—whether related to delayed activity implementation, resource constraints, data collection issues, or external barriers such as policy or community resistance. Comparing two projects side by side allows managers to discern whether low performance is project-specific or systemic across programs. Trends over time can reveal whether challenges are persistent or emerging, guiding the prioritization of interventions. Moreover, understanding low performance is not merely diagnostic—it supports strategic redirection and informed decision-making. This tab therefore functions as an accountability and learning tool, empowering managers to take timely action to improve delivery and align field operations with organizational targets and strategic objectives.
    """,
        "variance": """
    The “Variance” tab provides an analytical comparison between actual performance and corresponding targets for each indicator. Variance analysis helps determine how closely project achievements align with planned expectations, shedding light on both over-performance and shortfalls. Positive variances indicate areas of efficiency, innovation, or community responsiveness, while negative variances may point to planning gaps, data quality concerns, or delayed implementation. This section is especially valuable for understanding the reliability of annual target-setting processes, as consistent variance patterns can expose unrealistic targets or external disruptions. When comparing two projects, managers can evaluate which interventions demonstrate better predictability and control over outcomes. The tab promotes performance-based learning by linking data interpretation to planning accuracy and execution consistency. Ultimately, variance insights form the backbone of evidence-based performance management—helping leadership recalibrate targets, allocate resources effectively, and strengthen future implementation frameworks.
    """,
        "actual_vs_target": """
    The “Actual vs Target” tab presents a clear and quantitative comparison between what was achieved and what was planned. Each indicator is evaluated against its corresponding target, illustrating the degree of goal attainment across both projects. This visualization supports accountability by showing not only how much progress was made but also whether interventions are on track relative to organizational expectations. Analysts can identify which activities consistently meet or surpass targets and which ones lag behind. The side-by-side display allows teams to contrast performance dynamics across projects, fostering cross-learning and operational benchmarking. Persistent deviations may highlight gaps in planning realism, implementation timing, or external dependencies. On the other hand, close alignment between actuals and targets often reflects robust data quality, well-calibrated planning, and effective management oversight. This tab ultimately bridges planning and execution, enabling decision-makers to translate performance results into actionable management insights.
    """,
        "mom": """
    The “Month-on-Month” tab tracks sequential progress, comparing one month’s performance to the previous period. It offers an invaluable view of short-term trends and the consistency of implementation efforts. This perspective is particularly useful for detecting early warning signs of performance decline or identifying momentum gains resulting from intensified field activity or seasonal influence. Managers can observe whether progress is steady, accelerating, or fluctuating—information crucial for mid-term adjustments and adaptive management. When comparing projects, this view uncovers how operational pace and responsiveness differ between teams. Month-on-month analysis also helps evaluate the effects of external events such as funding cycles, community outreach drives, or climatic variations. By providing an immediate pulse of project rhythm, this tab supports agile decision-making and timely interventions, ensuring that corrective actions or reinforcements are implemented before gaps widen.
    """,
        "ytd": """
    The “Year-to-Date (YTD)” tab provides a cumulative perspective of performance across all months within the selected year. Unlike monthly comparisons, this view consolidates all progress achieved to date, offering a comprehensive measure of annual advancement. It is particularly suited for mid-year and end-of-year reviews, where cumulative totals give a realistic picture of strategic goal attainment. By aggregating data from every month, the YTD analysis smooths out short-term fluctuations and emphasizes sustained performance. Comparing two projects allows managers to see which has maintained consistent delivery throughout the year and which may have encountered interruptions. It also provides valuable insight into long-term program stability, capacity, and scalability. This perspective helps ensure that leadership decisions are grounded in complete yearly evidence rather than isolated monthly variations. Overall, the YTD tab strengthens transparency, accountability, and data-driven planning within performance management.
    """,
        "custom1": """
    The “Historical Trend” tab visualizes performance evolution over time, showing the average monthly progress of each project across the selected months. This longitudinal view enables stakeholders to assess consistency, growth patterns, and the sustainability of results. Unlike single-month snapshots, historical trends reveal how project performance responds to cycles, interventions, or changing operational environments. A steady upward trajectory may indicate strong institutional capacity and adaptive learning, while erratic fluctuations could suggest instability or external dependency. For management teams, this tab supports evidence-based reflection on program resilience and strategic pacing. It also allows comparison between projects to understand which demonstrates more stable momentum or effective scaling of interventions. By turning raw data into a dynamic timeline, the historical trend tab transforms performance monitoring from static reporting into a continuous learning and improvement process.
    """,
        "custom2": """
    The “Project Contribution” tab breaks down each indicator’s relative share of the project’s total performance, expressed in percentage terms. It highlights which indicators contribute most significantly to overall achievements, offering insight into the drivers of impact. By comparing contributions across projects, managers can identify areas of strategic emphasis, over-dependence, or underrepresented performance segments. For instance, if one indicator accounts for a large portion of total output, it may suggest specialization or concentration of effort, while balanced contributions indicate diversified success. This analysis is vital for resource allocation and program optimization, as it clarifies which indicators produce the greatest value per effort or budget invested. Moreover, the contribution analysis encourages reflective management—prompting questions about sustainability, scaling potential, and balance across thematic areas. Ultimately, this tab transforms complex data into a strategic composition view, helping leaders prioritize interventions and optimize future planning.
    """
    }

    context = {
        "projects": projects,
        "selected_a": int(selected_a) if selected_a and selected_a.isdigit() else None,
        "selected_b": int(selected_b) if selected_b and selected_b.isdigit() else None,
        "project_a": project_a,
        "project_b": project_b,
        "indicators_a": indicators_a,
        "indicators_b": indicators_b,
        "chart_data_a": chart_data_a,
        "chart_data_b": chart_data_b,
        "month_from": month_from,
        "month_to": month_to,
        "year": year,
        "months": months,
        "years": years,
        "tab": tab,
        "tab_options": ["top", "lowest", "variance", "actual_vs_target", "mom", "ytd", "custom1", "custom2"],
        "num_indicators": num_indicators,
        "tab_description": tab_descriptions.get(tab, ""),
    }

    return render(request, "core/compare_reports.html", context)


# views.py
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from weasyprint import HTML, CSS
from django.templatetags.static import static

@cache_page(60 * 5)  # cache this view for 5 minutes
@login_required
def monthly_data_tools_view(request):
    """
    Page to list all active projects with links to download
    monthly data collection tools (Excel/PDF).
    """
    current_year = datetime.datetime.now().year
    projects = Project.objects.filter(is_active=True).order_by("name")

    return render(request, "core/monthly_data_tools.html", {
        "projects": projects,
        "current_year": current_year
    })

@cache_page(60 * 5)  # cache this view for 5 minutes
@login_required
def generate_data_tool(request, project_id, export_type="excel"):
    """
    Generates a downloadable Excel or PDF template for monthly data collection.
    Automatically handles logo for both local and PythonAnywhere environments.
    """
    # --- Fetch project & indicators ---
    project = Project.objects.filter(id=project_id, is_active=True).first()
    if not project:
        return HttpResponse("Project not found or inactive.", status=404)

    indicators = list(Indicator.objects.filter(project=project, is_active=True).order_by("name"))
    current_year = datetime.datetime.now().year
    months = range(1, 13)

    # --- Determine logo URL ---
    # Prefer file:// path for PythonAnywhere (no HTTP access for WeasyPrint)
    logo_path = Path(settings.STATIC_ROOT) / "logo/logo.png"
    if logo_path.exists():
        logo_url = f"file://{logo_path}"  # works in sandbox
    else:
        # fallback for local development
        logo_url = request.build_absolute_uri(static("logo/logo.png"))

    # -------------------------------------------------------------------------
    # EXCEL EXPORT
    # -------------------------------------------------------------------------
    if export_type.lower() == "excel":
        wb = Workbook()
        ws = wb.active
        ws.title = "Monthly Data Tool"

        header_font = Font(bold=True, size=14)
        subheader_font = Font(bold=True, size=12)
        desc_font = Font(size=9, italic=True)
        bold_font = Font(bold=True)
        center_alignment = Alignment(horizontal="center", vertical="center")
        fill_gray = PatternFill("solid", fgColor="DDDDDD")
        thin_border = Border(
            left=Side(style='thin'), right=Side(style='thin'),
            top=Side(style='thin'), bottom=Side(style='thin')
        )

        # Project Name
        ws.merge_cells("A1:E1")
        ws["A1"] = f"Project: {project.name}"
        ws["A1"].font = header_font
        ws["A1"].alignment = center_alignment

        # Project Description
        ws.merge_cells("A2:E2")
        ws["A2"] = project.description if project.description else "-"
        ws["A2"].font = desc_font
        ws["A2"].alignment = center_alignment

        # Monthly Tool Header
        ws.merge_cells("A3:E3")
        ws["A3"] = f"Monthly Data Collection Tool - {current_year}"
        ws["A3"].font = subheader_font
        ws["A3"].alignment = center_alignment

        # Metadata
        metadata_labels = ["Date:", "Data Collector Name:", "Location:"]
        row_start = 5
        for i, label in enumerate(metadata_labels, start=row_start):
            ws[f"A{i}"] = label
            ws[f"A{i}"].font = bold_font
            ws[f"B{i}"] = ""
            ws.merge_cells(start_row=i, start_column=2, end_row=i, end_column=5)

        ws.append([])

        # Table header
        table_header = ["S/N", "Indicator", "Unit", "Month", "Comments"]
        ws.append(table_header)
        for col_num, _ in enumerate(table_header, start=1):
            cell = ws.cell(row=ws.max_row, column=col_num)
            cell.font = bold_font
            cell.fill = fill_gray
            cell.alignment = center_alignment
            cell.border = thin_border

        # Indicator rows
        for idx, ind in enumerate(indicators, start=1):
            row = [idx, ind.name, ind.unit, "", ""]
            ws.append(row)
            for col_num in range(1, len(row) + 1):
                cell = ws.cell(row=ws.max_row, column=col_num)
                cell.border = thin_border
                if col_num > 3:
                    cell.alignment = center_alignment

        # Column widths
        col_widths = [5, 40, 15, 15, 35]
        for i, width in enumerate(col_widths, start=1):
            ws.column_dimensions[chr(64 + i)].width = width

        # Signing section
        footer_row = ws.max_row + 2
        ws.merge_cells(start_row=footer_row, start_column=1, end_row=footer_row, end_column=5)
        ws[f"A{footer_row}"] = (
            "Verification of this form must be conducted by M&E staff, "
            "Programs Manager, or senior management before posting to the system."
        )
        ws[f"A{footer_row}"].alignment = center_alignment

        ws.append(["Checked by (Name & Signature):", "", "", "", ""])
        ws.append(["Date:", "", "", "", ""])

        # Response
        response = HttpResponse(
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        filename = f"{project.name.replace(' ','_')}_Data_Tool_{current_year}.xlsx"
        response["Content-Disposition"] = f'attachment; filename={filename}'
        wb.save(response)
        return response

    # -------------------------------------------------------------------------
    # PDF EXPORT
    # -------------------------------------------------------------------------
    elif export_type.lower() == "pdf":
        html_string = render_to_string("core/data_tool_pdf.html", {
            "project": project,
            "project_description": project.description,
            "indicator_chunks": [indicators],
            "months": months,
            "current_year": current_year,
            "logo_url": logo_url,
        })

        css = CSS(string="""
            @page { size: A4; margin: 30px;
                @bottom-center { content: "LICO Data Management System - " counter(page) " / " counter(pages); }
            }
            body { font-family: Arial, sans-serif; font-size: 10pt; }
            table { border-collapse: collapse; width: 100%; page-break-inside: auto; }
            th, td { border: 1px solid #000; padding: 4px; }
            th { background-color: #DDDDDD; font-weight: bold; text-align: center; }
            tr:nth-child(even) { background-color: #F9F9F9; }
            tr:nth-child(odd) { background-color: #FFFFFF; }
            h1, h2 { text-align: center; margin: 5px 0; }
            .metadata td { border: none; padding: 3px; }
            .project-description { font-size: 8pt; font-style: italic; text-align: center; margin: 2px 0; }
        """)

        pdf_file = HTML(string=html_string, base_url=settings.STATIC_ROOT).write_pdf(stylesheets=[css])
        response = HttpResponse(pdf_file, content_type="application/pdf")
        filename = f"{project.name.replace(' ','_')}_Data_Tool_{current_year}.pdf"
        response["Content-Disposition"] = f'attachment; filename={filename}'
        return response

    # -------------------------------------------------------------------------
    # Invalid export type
    # -------------------------------------------------------------------------
    return HttpResponse("Invalid export type. Use 'excel' or 'pdf'.", status=400)


from django.urls import reverse
from datetime import date
from django.views.decorators.cache import cache_page
from django.contrib.auth.decorators import login_required



@login_required
def submission_status_view(request):
    """
    Display submission performance for all active projects.
    Shows project-level and indicator-level submissions:
      - On time, late, missing, no_data
    Deadline: 6th of the following month.
    Includes download/export links for all charts as PNG.
    """
    today = timezone.now()
    current_year = today.year
    current_month = today.month

    # --- Filters ---
    selected_month = int(request.GET.get("month", current_month))
    selected_year = int(request.GET.get("year", current_year))

    projects = Project.objects.filter(is_active=True).order_by("name")
    total_projects = projects.count()

    # --- Helper: deadline is 6th of following month ---
    def get_deadline(year, month):
        if month == 12:
            return date(year + 1, 1, 6)
        return date(year, month + 1, 6)

    deadline = get_deadline(selected_year, selected_month)

    # --- Helper: generate 6-month labels ---
    def get_6_month_labels(year, month):
        labels = []
        for i in range(5, -1, -1):
            y = year
            m = month - i
            while m <= 0:
                m += 12
                y -= 1
            labels.append(f"{date(y, m, 1).strftime('%b')} {y}")
        return labels

    # --- Helper: prepare trend data including 'Missing' and 'No Data' ---
    def prepare_trend_data(entries_dict, labels):
        trend_on_time, trend_late, trend_missing, trend_no_data = [], [], [], []
        for label in labels:
            data = entries_dict.get(label, {"on_time": 0, "late": 0, "missing": 0, "no_data": 0})
            trend_on_time.append(data["on_time"])
            trend_late.append(data["late"])
            trend_missing.append(data["missing"])
            trend_no_data.append(data["no_data"])
        return trend_on_time, trend_late, trend_missing, trend_no_data

    # --- Project-level counters ---
    status_list = []
    on_time_count = late_count = missing_count = no_data_count = 0
    project_indicator_analysis = []

    trend_labels = get_6_month_labels(selected_year, selected_month)

    for project in projects:
        indicators = project.indicators.all()
        entries = MonthlyEntry.objects.filter(
            indicator__in=indicators,
            month=selected_month,
            year=selected_year
        )

        # --- Project-level status ---
        if not entries.exists():
            status = "missing"
            missing_count += 1
        else:
            # Only consider entries with real value
            real_entries = [e for e in entries if e.value not in [0, None, ""]]
            if not real_entries:
                status = "no_data"
                no_data_count += 1
            elif any(e.created_at.date() <= deadline for e in real_entries):
                status = "on_time"
                on_time_count += 1
            else:
                status = "late"
                late_count += 1

        status_list.append({"project": project.name, "status": status})

        # --- Indicator-level summary ---
        total_indicators = indicators.count()
        ind_on_time = ind_late = ind_missing = ind_no_data = 0
        indicator_trend_dict = {label: {"on_time": 0, "late": 0, "missing": 0, "no_data": 0} for label in trend_labels}

        for indicator in indicators:
            ind_entries = MonthlyEntry.objects.filter(
                indicator=indicator,
                month=selected_month,
                year=selected_year
            )
            if not ind_entries.exists():
                ind_missing += 1
            else:
                real_entries = [e for e in ind_entries if e.value not in [0, None, ""]]
                if not real_entries:
                    ind_no_data += 1
                elif any(e.created_at.date() <= deadline for e in real_entries):
                    ind_on_time += 1
                else:
                    ind_late += 1

            # Populate 6-month trend dict for indicators
            for i in range(5, -1, -1):
                y, m = selected_year, selected_month - i
                while m <= 0:
                    m += 12
                    y -= 1
                label = f"{date(y, m, 1).strftime('%b')} {y}"
                month_entries = MonthlyEntry.objects.filter(indicator=indicator, month=m, year=y)
                if not month_entries.exists():
                    indicator_trend_dict[label]["missing"] += 1
                else:
                    real_month_entries = [e for e in month_entries if e.value not in [0, None, ""]]
                    if not real_month_entries:
                        indicator_trend_dict[label]["no_data"] += 1
                    elif any(e.created_at.date() <= get_deadline(y, m) for e in real_month_entries):
                        indicator_trend_dict[label]["on_time"] += 1
                    else:
                        indicator_trend_dict[label]["late"] += 1

        trend_on_time, trend_late, trend_missing, trend_no_data = prepare_trend_data(indicator_trend_dict, trend_labels)

        # --- Percentages based on total indicators ---
        if total_indicators > 0:
            ind_on_time_pct = round((ind_on_time / total_indicators) * 100, 1)
            ind_late_pct = round((ind_late / total_indicators) * 100, 1)
            ind_missing_pct = round((ind_missing / total_indicators) * 100, 1)
            ind_no_data_pct = round((ind_no_data / total_indicators) * 100, 1)
        else:
            ind_on_time_pct = ind_late_pct = ind_missing_pct = ind_no_data_pct = 0

        project_indicator_analysis.append({
            "project": project.name,
            "project_status": status,
            "total_indicators": total_indicators,
            "on_time": ind_on_time,
            "late": ind_late,
            "missing": ind_missing,
            "no_data": ind_no_data,
            "on_time_pct": ind_on_time_pct,
            "late_pct": ind_late_pct,
            "missing_pct": ind_missing_pct,
            "no_data_pct": ind_no_data_pct,
            "trend_labels": trend_labels,
            "trend_on_time": trend_on_time,
            "trend_late": trend_late,
            "trend_missing": trend_missing,
            "trend_no_data": trend_no_data,
        })

    # --- Project-level trend (AGGREGATE all indicators) ---
    project_trend_dict = {label: {"on_time": 0, "late": 0, "missing": 0, "no_data": 0} for label in trend_labels}
    for project in projects:
        indicators = project.indicators.all()
        for i in range(5, -1, -1):
            y, m = selected_year, selected_month - i
            while m <= 0:
                m += 12
                y -= 1
            label = f"{date(y, m, 1).strftime('%b')} {y}"
            month_entries = MonthlyEntry.objects.filter(indicator__in=indicators, month=m, year=y)
            if not month_entries.exists():
                project_trend_dict[label]["missing"] += indicators.count()
            else:
                for ind in indicators:
                    ind_entries = month_entries.filter(indicator=ind)
                    real_entries = [e for e in ind_entries if e.value not in [0, None, ""]]
                    if not real_entries:
                        project_trend_dict[label]["no_data"] += 1
                    elif any(e.created_at.date() <= get_deadline(y, m) for e in real_entries):
                        project_trend_dict[label]["on_time"] += 1
                    else:
                        project_trend_dict[label]["late"] += 1

    trend_on_time, trend_late, trend_missing, trend_no_data = prepare_trend_data(project_trend_dict, trend_labels)

    # --- Project-level percentages ---
    if total_projects > 0:
        on_time_pct = round((on_time_count / total_projects) * 100, 1)
        late_pct = round((late_count / total_projects) * 100, 1)
        missing_pct = round((missing_count / total_projects) * 100, 1)
        no_data_pct = round((no_data_count / total_projects) * 100, 1)
    else:
        on_time_pct = late_pct = missing_pct = no_data_pct = 0

    # --- Motivational message ---
    if on_time_pct == 100:
        message = "🎉 Excellent! All active projects submitted on time."
        message_class = "success"
    elif on_time_pct >= 75:
        message = "👏 Most projects submitted on time, aim for 100% next month."
        message_class = "info"
    elif missing_pct >= 30:
        message = "⚠️ Warning: Several projects missed submissions."
        message_class = "warning"
    else:
        message = "💪 Some projects delayed or missed submission."
        message_class = "secondary"

    # --- Month & Year dropdowns ---
    months = [(i, date(1900, i, 1).strftime("%B")) for i in range(1, 13)]
    years = list(range(current_year - 3, current_year + 1))

    # --- Safe reverse URLs for downloads ---
    def safe_reverse(name):
        try:
            return reverse(name)
        except Exception:
            return "#"

    context = {
        "status_list": status_list,
        "project_indicator_analysis": project_indicator_analysis,
        "selected_month": selected_month,
        "selected_year": selected_year,
        "months": months,
        "years": years,
        "on_time_count": on_time_count,
        "late_count": late_count,
        "missing_count": missing_count,
        "no_data_count": no_data_count,
        "on_time_pct": on_time_pct,
        "late_pct": late_pct,
        "missing_pct": missing_pct,
        "no_data_pct": no_data_pct,
        "message": message,
        "message_class": message_class,
        "total_projects": total_projects,
        "trend_labels": trend_labels,
        "trend_on_time": trend_on_time,
        "trend_late": trend_late,
        "trend_missing": trend_missing,
        "trend_no_data": trend_no_data,
        "download_projects_chart_png": safe_reverse("download_projects_chart_png"),
        "download_projects_table_png": safe_reverse("download_projects_table_png"),
        "download_indicator_chart_png": safe_reverse("download_indicator_chart_png"),
        "download_indicator_table_png": safe_reverse("download_indicator_table_png"),
    }

    return render(request, "core/submission_status.html", context)






import datetime as dt
from django.db.models import Count, Sum, Q
from django.db.models.functions import ExtractMonth
from .models import Proposal


# -------------------------
# Proposal Tracker View
# -------------------------
# -------------------------
# Proposal Tracker View (Create + List)
# -------------------------
@login_required
def proposal_tracker_view(request):
    """Main view for tracking all proposals."""
    STATUS_OPTIONS = [
        "Not started", "In Progress", "Submitted Application",
        "Skipped", "Awarded", "Rejected", "In Review",
    ]
    TYPE_OPTIONS = [
        "Grant", "Fellowship", "Consultancy",
        "Conference/Meeting", "Investment", "Award", "Donation in Kind",
    ]
    NEXT_YEAR_OPTIONS = ["Yes", "No", "Not Sure"]

    users = User.objects.all().order_by("first_name", "last_name")

    status_emojis = {
        "Not started": "⏺️",
        "In Progress": "🟢",
        "Submitted Application": "🙏",
        "Skipped": "⏭️",
        "Awarded": "🏆",
        "Rejected": "❌",
        "In Review": "🔍",
    }

    # Filter by year
    filter_year = request.GET.get("year")
    if filter_year and filter_year.isdigit():
        proposals = Proposal.objects.filter(
            start_date__year=int(filter_year)
        ).order_by("-due_on", "-start_date")
    else:
        proposals = Proposal.objects.all().order_by("-due_on", "-start_date")

    # Handle new proposal submission
    if request.method == "POST" and not request.POST.get("edit_id"):
        data = request.POST
        status = data.get("status")
        team_lead_id = data.get("team_lead")
        type_of_application = data.get("type_of_application")
        thematic_focus = data.get("thematic_focus")
        project_title = data.get("project_title")
        link_to_call = data.get("link_to_call")
        link_to_google_drive = data.get("link_to_google_drive")
        amount_raw = data.get("amount", "").strip()
        funder = data.get("funder")
        start_date_raw = data.get("start_date")
        due_on_raw = data.get("due_on")
        available_next_year = data.get("available_next_year")
        feedback = data.get("feedback")
        feedback_date_raw = data.get("feedback_date")

        # --- Amount Validation ---
        amount = None
        if amount_raw:
            amount_clean = amount_raw.replace(",", "").replace(".", "").replace(" ", "")
            if not amount_clean.isdigit():
                messages.error(
                    request,
                    f"Invalid amount '{amount_raw}'. Use digits only (e.g., 10000).",
                )
                return redirect("proposal_tracker")
            amount = int(amount_clean)

        # --- Date Parsing ---
        def parse_valid_date(date_str, label):
            try:
                return dt.datetime.strptime(date_str, "%d/%m/%Y").date()
            except Exception:
                if date_str:
                    messages.error(
                        request, f"Invalid {label} format. Use DD/MM/YYYY."
                    )
                return None

        start_date = parse_valid_date(start_date_raw, "Start Date")
        due_on = parse_valid_date(due_on_raw, "Due Date")
        feedback_date = parse_valid_date(feedback_date_raw, "Feedback Date")

        # --- Logic Validation ---
        if start_date and due_on and due_on <= start_date:
            messages.error(
                request, "Due Date must be at least one day after Start Date."
            )
            return redirect("proposal_tracker")

        team_lead = (
            User.objects.filter(id=team_lead_id).first() if team_lead_id else None
        )

        # --- Create Proposal ---
        Proposal.objects.create(
            status=status,
            team_lead=team_lead,
            type_of_application=type_of_application,
            thematic_focus=thematic_focus,
            project_title=project_title,
            link_to_call=link_to_call,
            link_to_google_drive=link_to_google_drive,
            amount=amount,
            funder=funder,
            start_date=start_date,
            due_on=due_on,
            available_next_year=available_next_year,
            feedback=feedback,
            feedback_date=feedback_date,
        )

        messages.success(request, "Proposal saved successfully.")
        return redirect("proposal_tracker")

    context = {
        "proposals": proposals,
        "status_options": STATUS_OPTIONS,
        "type_options": TYPE_OPTIONS,
        "next_year_options": NEXT_YEAR_OPTIONS,
        "users": users,
        "status_emojis": status_emojis,
        "filter_year": filter_year,
        "today": dt.date.today(),
    }
    return render(request, "core/proposal_tracker.html", context)


# -------------------------
# Proposal Edit View
# -------------------------
@staff_required
@login_required
def proposal_edit(request, pk):
    """Handles editing an existing proposal."""
    proposal = get_object_or_404(Proposal, pk=pk)
    STATUS_OPTIONS = [
        "Not started", "In Progress", "Submitted Application",
        "Skipped", "Awarded", "Rejected", "In Review",
    ]
    TYPE_OPTIONS = [
        "Grant", "Fellowship", "Consultancy",
        "Conference/Meeting", "Investment", "Award", "Donation in Kind",
    ]
    NEXT_YEAR_OPTIONS = ["Yes", "No", "Not Sure"]

    users = User.objects.all().order_by("first_name", "last_name")

    status_emojis = {
        "Not started": "⏺️",
        "In Progress": "🟢",
        "Submitted Application": "🙏",
        "Skipped": "⏭️",
        "Awarded": "🏆",
        "Rejected": "❌",
        "In Review": "🔍",
    }

    if request.method == "POST":
        data = request.POST

        proposal.status = data.get("status", proposal.status)

        team_lead_id = data.get("team_lead")
        proposal.team_lead = (
            User.objects.filter(id=team_lead_id).first() if team_lead_id else None
        )

        proposal.type_of_application = data.get(
            "type_of_application", proposal.type_of_application
        )
        proposal.thematic_focus = data.get("thematic_focus", proposal.thematic_focus)
        proposal.project_title = data.get("project_title", proposal.project_title)
        proposal.link_to_call = data.get("link_to_call", proposal.link_to_call)
        proposal.link_to_google_drive = data.get(
            "link_to_google_drive", proposal.link_to_google_drive
        )

        # --- Amount Validation ---
        amount_raw = data.get("amount", "").strip()
        if amount_raw:
            amount_clean = amount_raw.replace(",", "").replace(".", "").replace(" ", "")
            if not amount_clean.isdigit():
                messages.error(
                    request,
                    f"Invalid amount '{amount_raw}'. Use digits only (e.g., 10000).",
                )
                return redirect("proposal_tracker")
            proposal.amount = int(amount_clean)
        else:
            proposal.amount = None

        # --- Date Parsing ---
        def parse_date_safe(date_str):
            try:
                return dt.datetime.strptime(date_str, "%d/%m/%Y").date()
            except Exception:
                return None

        start_date = parse_date_safe(data.get("start_date"))
        due_on = parse_date_safe(data.get("due_on"))
        feedback_date = parse_date_safe(data.get("feedback_date"))

        if start_date:
            proposal.start_date = start_date
        if due_on:
            proposal.due_on = due_on
        if feedback_date:
            proposal.feedback_date = feedback_date

        proposal.available_next_year = data.get(
            "available_next_year", proposal.available_next_year
        )
        proposal.feedback = data.get("feedback", proposal.feedback)

        if (
            proposal.start_date
            and proposal.due_on
            and proposal.due_on <= proposal.start_date
        ):
            messages.error(
                request, "Due Date must be at least one day after Start Date."
            )
            return redirect("proposal_tracker")

        proposal.save()
        messages.success(request, "Proposal updated successfully.")
        return redirect("proposal_tracker")

    context = {
        "proposal": proposal,
        "status_options": STATUS_OPTIONS,
        "type_options": TYPE_OPTIONS,
        "next_year_options": NEXT_YEAR_OPTIONS,
        "users": users,
        "status_emojis": status_emojis,
        "today": dt.date.today(),
    }
    return render(request, "core/proposal_edit_modal.html", context)




# -------------------------
# Proposal Delete View
# -------------------------
@staff_required
@login_required
def proposal_delete(request, pk):
    proposal = get_object_or_404(Proposal, pk=pk)
    if request.method == "POST":
        proposal.delete()
        messages.success(request, "Proposal deleted successfully.")
    return redirect("proposal_tracker")


# -------------------------
# Proposal Reports View
# -------------------------
@login_required
def proposal_reports_view(request):
    """
    View to generate visual reports for Proposal Tracker using Chart.js
    Includes:
        1. Proposal Status Overview
        2. Proposals by Team Lead
        3. Proposal Amount Distribution
        4. Proposals by Funder
        5. Proposal Submission Trend (cumulative)
        6. Proposal Submission Timeline (monthly)
        7. Summary Cards (Total, Awarded Count, Total Awarded Value, Total Proposal Value)
        8. Pass proposals for table rendering
    """

    # -----------------------------
    # Filters
    # -----------------------------
    # Get year from GET, otherwise use latest proposal year
    filter_year = request.GET.get("year")
    if filter_year and filter_year.isdigit():
        filter_year_int = int(filter_year)
    else:
        latest_proposal = Proposal.objects.order_by("-start_date").first()
        filter_year_int = latest_proposal.start_date.year if latest_proposal else dt.date.today().year

    # Get proposals for the selected year
    proposals = Proposal.objects.filter(start_date__year=filter_year_int)

    # -----------------------------
    # 1. Proposal Status Overview
    # -----------------------------
    status_data_qs = proposals.values("status").annotate(count=Count("id")).order_by("status")
    status_labels = [item["status"] for item in status_data_qs]
    status_data = [item["count"] for item in status_data_qs]

    # -----------------------------
    # Summary Cards
    # -----------------------------
    total_proposals = sum(status_data) if status_data else 0
    awarded_data = proposals.filter(status__iexact="Awarded").count()
    total_awarded_value = proposals.filter(status__iexact="Awarded").aggregate(total=Sum("amount"))["total"] or 0
    total_value = proposals.aggregate(total=Sum("amount"))["total"] or 0

    # -----------------------------
    # 2. Proposals by Team Lead
    # -----------------------------
    team_data_qs = proposals.values("team_lead__first_name", "team_lead__last_name").annotate(count=Count("id"))
    team_labels = [
        f"{item['team_lead__first_name']} {item['team_lead__last_name']}".strip() if item['team_lead__first_name'] or item['team_lead__last_name'] else "Unassigned"
        for item in team_data_qs
    ]
    team_data = [item["count"] for item in team_data_qs]

    # -----------------------------
    # 3. Proposal Amount Distribution
    # -----------------------------
    amount_data_qs = proposals.exclude(amount__isnull=True).order_by("amount").values_list("project_title", "amount")
    amount_labels = [item[0] for item in amount_data_qs]
    amount_data = [item[1] for item in amount_data_qs]

    # -----------------------------
    # 4. Proposals by Funder
    # -----------------------------
    funder_data_qs = proposals.values("funder").annotate(count=Count("id")).order_by("-count")
    funder_labels = [item["funder"] or "Unknown" for item in funder_data_qs]
    funder_data = [item["count"] for item in funder_data_qs]

    # -----------------------------
    # 5. Proposal Submission Trend (cumulative)
    # -----------------------------
    monthly_qs = proposals.annotate(month=ExtractMonth("start_date")) \
                          .values("month").annotate(count=Count("id")).order_by("month")
    timeline_labels = [dt.date(1900, item["month"], 1).strftime("%b") for item in monthly_qs if item["month"]]
    monthly_counts = [item["count"] for item in monthly_qs]

    cumulative_data = []
    running_total = 0
    for c in monthly_counts:
        running_total += c
        cumulative_data.append(running_total)

    # -----------------------------
    # 6. Proposal Submission Timeline (monthly)
    # -----------------------------
    timeline_data = monthly_counts

    # -----------------------------
    # Year range for dropdown (last 6 years)
    # -----------------------------
    current_year = dt.date.today().year
    year_range = [current_year - i for i in range(6)]

    context = {
        "filter_year": filter_year_int,
        "year_range": year_range,
        "status_labels": status_labels,
        "status_data": status_data,
        "total_proposals": total_proposals,
        "awarded_data": awarded_data,
        "total_awarded_value": total_awarded_value,
        "total_value": total_value,
        "team_labels": team_labels,
        "team_data": team_data,
        "amount_labels": amount_labels,
        "amount_data": amount_data,
        "funder_labels": funder_labels,
        "funder_data": funder_data,
        "timeline_labels": timeline_labels,
        "timeline_data": timeline_data,
        "cumulative_data": cumulative_data,
        "proposals": proposals,  # important: pass proposals for table rendering
    }

    return render(request, "core/proposal_reports.html", context)




# core/urls.py or core/views.py
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

@csrf_exempt
@never_cache
@require_http_methods(["GET", "POST"])  # ✅ allow both GET and POST
def custom_logout(request):
    """
    Robust logout view:
    - Supports repeated GET and POST requests
    - Clears session immediately
    - Prevents cached responses
    - Redirects directly to login page
    """
    if request.user.is_authenticated:
        logout(request)
    return redirect('login')  # ensure 'login' matches your login URL name


# reports/views.py
from calendar import monthrange
from collections import defaultdict, OrderedDict
from django.http import JsonResponse, HttpResponse, HttpResponseBadRequest



# Optional PDF export
try:
    from weasyprint import HTML
    WEASYPRINT_AVAILABLE = True
except ImportError:
    WEASYPRINT_AVAILABLE = False

# Models
from core.models import Project, Indicator, MonthlyEntry

# Utils
from .utils import indicator_value_in_range, indicator_target_sum_in_range
from core.utils import parse_period_params, get_active_projects_qs


# -------------------------------
# Helper functions
# -------------------------------
def determine_status(value_sum, target_sum):
    """Determine traffic-light style status based on progress."""
    if not target_sum:
        return "no_target"
    pct = (value_sum / target_sum) * 100
    if pct >= 100:
        return "achieved"
    elif pct >= 75:
        return "on_track"
    elif pct >= 50:
        return "progressing"
    elif pct > 0:
        return "off_track"
    else:
        return "no_progress"


def months_between(start_date, end_date):
    """Return list of (year, month) tuples between two dates inclusive."""
    months = []
    current = date(start_date.year, start_date.month, 1)
    end = date(end_date.year, end_date.month, 1)
    while current <= end:
        months.append((current.year, current.month))
        # next month
        if current.month == 12:
            current = date(current.year + 1, 1, 1)
        else:
            current = date(current.year, current.month + 1, 1)
    return months

# -------------------------------
# Views
# -------------------------------
@cache_page(60 * 5)
@login_required
def organisational_report(request):
    """
    Unified view: returns HTML or JSON for AJAX.
    Data is structured for:
    - Tab 1: full report table
    - Tab 2: summary tables & cards
    - Tab 3: organisational charts (unit/project monthly trends, pie)
    - Tab 4: project status tab (ADDED) - summary cards per project + combined bar chart
    """
    today = timezone.now().date()

    # ------------------ Handle period shortcuts & filters ------------------
    period_key = request.GET.get("period")
    quarter_param = request.GET.get("quarter", "").strip()
    year_param = int(request.GET.get("year", today.year))

    try:
        # Determine from_date/to_date
        if quarter_param:
            q = quarter_param.upper()
            if q in ("1", "Q1"):
                from_date, to_date = date(year_param,1,1), date(year_param,3,31); q="Q1"
            elif q in ("2", "Q2"):
                from_date, to_date = date(year_param,4,1), date(year_param,6,30); q="Q2"
            elif q in ("3", "Q3"):
                from_date, to_date = date(year_param,7,1), date(year_param,9,30); q="Q3"
            elif q in ("4", "Q4"):
                from_date, to_date = date(year_param,10,1), date(year_param,12,31); q="Q4"
            else:
                raise ValueError(f"Invalid quarter: {quarter_param}")
            period_label = f"{q} {year_param}"; period_type="quarter"
        elif period_key=="month":
            from_date=today.replace(day=1); next_month=(from_date+timedelta(days=32)).replace(day=1)
            to_date=next_month-timedelta(days=1); period_label=today.strftime('%B %Y'); period_type="month"
        elif period_key=="quarter":
            quarter=(today.month-1)//3+1; start_month=3*(quarter-1)+1
            from_date=date(today.year,start_month,1)
            end_month=start_month+2; last_day=monthrange(today.year,end_month)[1]
            to_date=date(today.year,end_month,last_day)
            period_label=f"Q{quarter} {today.year}"; period_type="quarter"
        elif period_key=="year":
            from_date=date(today.year,1,1); to_date=date(today.year,12,31)
            period_label=str(today.year); period_type="year"
        else:
            from_param=request.GET.get("from"); to_param=request.GET.get("to")
            if from_param and to_param:
                fy,fm=map(int,from_param.split("-")); ty,tm=map(int,to_param.split("-"))
                from_date=date(fy,fm,1); last_day=monthrange(ty,tm)[1]; to_date=date(ty,tm,last_day)
                period_label=f"{from_date.strftime('%b %Y')} - {to_date.strftime('%b %Y')}"; period_type="custom"
            else:
                from_date=date(year_param,1,1); to_date=date(year_param,12,31)
                period_label=str(year_param); period_type="year"
    except ValueError as e:
        return HttpResponseBadRequest(str(e))

    # ------------------ Filters ------------------
    include_inactive = request.GET.get('include_inactive','false').lower() in ('1','true','yes')
    project_ids_raw = request.GET.get('project_ids')
    project_ids = [int(x) for x in project_ids_raw.split(',') if x.strip()] if project_ids_raw else None
    group_by = request.GET.get('group_by')

    # ------------------ Prefetch projects & indicators ------------------
    projects_qs = get_active_projects_qs(
        from_date,to_date, include_inactive=include_inactive, project_ids=project_ids
    ).prefetch_related("indicators","indicators__targets").order_by("name")
    project_ids = [p.id for p in projects_qs] or [-1]

    # ------------------ Load all entries ------------------
    all_entries = MonthlyEntry.objects.filter(indicator__project_id__in=project_ids)\
        .filter(
            (Q(year__gt=from_date.year)|Q(year=from_date.year,month__gte=from_date.month)) &
            (Q(year__lt=to_date.year)|Q(year=to_date.year,month__lte=to_date.month))
        ).order_by("indicator_id","year","month")
    
    entries_by_indicator=defaultdict(list)
    for e in all_entries:
        entries_by_indicator[e.indicator_id].append(e)

    # ------------------ Build data structures ------------------
    projects_list=[]; total_indicators_reporting=0; total_entries=0
    units_trend=defaultdict(lambda: {"value":0,"trend":[],"total_kpis":0,"achieved_kpis":0,"projects":[]})

    # For project status aggregation
    status_counter = {"On Track": 0, "Risky": 0, "Off Track": 0}

    for p in projects_qs:
        lead=f"{getattr(p.coordinator,'first_name','')} {getattr(p.coordinator,'last_name','')}".strip() if getattr(p,'coordinator',None) else "-"
        project_total_value=0
        project_target_total=0  # sum of targets across indicators in the period
        unit_groups=defaultdict(list)
        indicator_count_for_project = 0
        indicator_progress_sum = 0

        for ind in p.indicators.all():
            ind_entries=entries_by_indicator.get(ind.id,[])
            if not ind_entries:
                # still count the indicator if it has targets in the period (so project progress isn't biased)
                target_sum = ind.targets.filter(year__gte=from_date.year,year__lte=to_date.year).aggregate(total=Sum("value"))["total"] or 0
                if target_sum:
                    project_target_total += target_sum
                    indicator_count_for_project += 1
                continue

            value_sum=sum(e.value or 0 for e in ind_entries)
            target_sum=ind.targets.filter(year__gte=from_date.year,year__lte=to_date.year).aggregate(total=Sum("value"))["total"] or 0
            progress=int(round((value_sum/target_sum)*100)) if target_sum else 0
            status=determine_status(value_sum,target_sum)
            trend=[{"year":e.year,"month":e.month,"value":e.value or 0} for e in ind_entries]
            unit_name=getattr(ind.unit,"name",None) or str(ind.unit) or "Unknown"

            indicator_data={'id':ind.id,'name':ind.name,'value':value_sum,'target':target_sum,
                            'progress':progress,'status':status,'trend':trend}

            unit_groups[unit_name].append(indicator_data)

            units_trend[unit_name]["value"]+=value_sum
            units_trend[unit_name]["trend"].extend(trend)
            units_trend[unit_name]["total_kpis"]+=1
            if progress>=100: units_trend[unit_name]["achieved_kpis"]+=1
            if p.name not in units_trend[unit_name]["projects"]: units_trend[unit_name]["projects"].append(p.name)

            project_total_value+=value_sum
            project_target_total+=target_sum
            total_indicators_reporting+=1
            indicator_count_for_project += 1
            indicator_progress_sum += progress
            total_entries+=sum(1 for t in trend if t.get('value') not in (None,0))

        units_data=[{'unit_name':u,'indicators':inds} for u,inds in unit_groups.items()]

        # ------------------ Project-level progress & timeline integration ------------------
        # Overall project progress (% of achieved vs total target) for the selected period
        project_progress = int(round((project_total_value / project_target_total) * 100)) if project_target_total else (int(round(indicator_progress_sum / indicator_count_for_project)) if indicator_count_for_project else 0)

        # Time elapsed percentage based on project start/end dates (time consideration)
        time_elapsed_pct = 0
        project_start = getattr(p, "start_date", None)
        project_end = getattr(p, "end_date", None)
        if project_start and project_end:
            try:
                total_days = max((project_end - project_start).days, 1)
                if today < project_start:
                    time_elapsed_pct = 0
                elif today >= project_end:
                    time_elapsed_pct = 100
                else:
                    elapsed_days = (today - project_start).days
                    time_elapsed_pct = int(round((elapsed_days / total_days) * 100))
            except Exception:
                time_elapsed_pct = 0
        else:
            # If no timeline, we fall back to indicator-based logic only
            time_elapsed_pct = None  # indicate unknown

        # Determine project status using combined rules
        # Rules (configurable thresholds):
        # - If project_progress >= 100% => On Track (Completed/Met targets)
        # - If project_end passed and project_progress < 100% => Off Track
        # - If time_elapsed_pct is None (no dates): compare project_progress to a simple threshold:
        #       >=75% => On Track, 40-74 => Risky, <40 => Off Track
        # - Otherwise compare progress vs time elapsed:
        #       If time_elapsed_pct < 10% and project_progress < 20% => On Track (just started)
        #       If project_progress >= time_elapsed_pct => On Track
        #       If project_progress >= time_elapsed_pct - 20 => Risky
        #       Else => Off Track

        project_status_label = "Risky"
        project_status_class = "yellow"  # convenience for frontend (green/yellow/red)
        if project_progress >= 100:
            project_status_label = "On Track"
            project_status_class = "green"
        elif project_end and today > project_end and project_progress < 100:
            project_status_label = "Off Track"
            project_status_class = "red"
        elif time_elapsed_pct is None:
            # no time info - use absolute thresholds
            if project_progress >= 75:
                project_status_label = "On Track"; project_status_class = "green"
            elif project_progress >= 40:
                project_status_label = "Risky"; project_status_class = "yellow"
            else:
                project_status_label = "Off Track"; project_status_class = "red"
        else:
            # both progress and time available
            if time_elapsed_pct < 10 and project_progress < 20:
                project_status_label = "On Track"; project_status_class = "green"
            else:
                diff = project_progress - time_elapsed_pct
                if diff >= 0:
                    project_status_label = "On Track"; project_status_class = "green"
                elif diff >= -20:
                    project_status_label = "Risky"; project_status_class = "yellow"
                else:
                    project_status_label = "Off Track"; project_status_class = "red"

        # Count for overview
        status_counter[project_status_label] = status_counter.get(project_status_label, 0) + 1

        projects_list.append({
            'project_id':p.id,
            'project_name':p.name or "Unnamed Project",
            'lead':lead,
            'status':p.status() if hasattr(p,'status') else ('Active' if p.is_active else 'Inactive'),
            'summary':getattr(p,'summary',{}),
            'total_value':project_total_value,
            'units':units_data,
            # NEW FIELDS for project status tab
            'project_progress':project_progress,
            'project_target_total':project_target_total,
            'time_elapsed_pct':time_elapsed_pct,
            'project_status_label':project_status_label,
            'project_status_class':project_status_class,
            'project_start':project_start,
            'project_end':project_end,
        })

    # ------------------ Optional grouping ------------------
    grouped=None
    if group_by:
        grouping=OrderedDict()
        for proj in projects_list:
            proj_obj=Project.objects.filter(id=proj['project_id']).first()
            attr_val=getattr(proj_obj,group_by,None)
            key=str(attr_val) if attr_val else "Other"
            grouping.setdefault(key,[]).append(proj)
        grouped=[{'group':g,'projects':plist} for g,plist in grouping.items()]

    # ------------------ Build summary for cards ------------------
    summary_units=[{
        "name":name,
        "value":data["value"],
        "trend":sorted(data["trend"],key=lambda x:(x["year"],x["month"])),
        "total_kpis":data["total_kpis"],
        "achieved_kpis":data["achieved_kpis"],
        "projects":data["projects"],
        "progress":int(round((data["achieved_kpis"]/data["total_kpis"]*100))) if data["total_kpis"] else 0
    } for name,data in units_trend.items()]

    summary={
        'total_active_projects':projects_qs.count(),
        'total_indicators_reporting':total_indicators_reporting,
        'total_entries':total_entries,
        'units':summary_units
    }

    # ------------------ Organisational chart data ------------------
    chart_data=[]
    for unit in summary_units:
        monthly_totals=defaultdict(int)
        for t in unit['trend']:
            key=f"{t['year']}-{t['month']:02d}"; monthly_totals[key]+=t['value']
        chart_data.append({'unit':unit['name'],'projects':unit['projects'],'monthly':dict(monthly_totals),'total':unit['value']})

    # ------------------ Project status overview (for new tab) ------------------
    total_projects = max(projects_qs.count(), 1)  # avoid division by zero
    on_track_count = status_counter.get("On Track", 0)
    risky_count = status_counter.get("Risky", 0)
    off_track_count = status_counter.get("Off Track", 0)

    project_status_overview = {
        "counts": {
            "on_track": on_track_count,
            "risky": risky_count,
            "off_track": off_track_count,
            "total": projects_qs.count()
        },
        "percentages": {
            "on_track": int(round(on_track_count / total_projects * 100)),
            "risky": int(round(risky_count / total_projects * 100)),
            "off_track": int(round(off_track_count / total_projects * 100)),
        },
        # data shaped for a combined bar chart in the frontend
        "bar_chart": {
            "labels": ["On Track", "Risky", "Off Track"],
            "data": [on_track_count, risky_count, off_track_count]
        },
        # individual project cards (lightweight) useful for summary tab/listing
        "projects": [
            {
                "id": p['project_id'],
                "name": p['project_name'],
                "lead": p['lead'],
                "progress": p['project_progress'],
                "time_elapsed_pct": p['time_elapsed_pct'],
                "status_label": p['project_status_label'],
                "status_class": p['project_status_class'],
                "start_date": p['project_start'].isoformat() if p['project_start'] else None,
                "end_date": p['project_end'].isoformat() if p['project_end'] else None,
            } for p in projects_list
        ]
    }

    payload={
        'meta':{'from':from_date.isoformat(),'to':to_date.isoformat(),'period_label':period_label,'period_type':period_type},
        'summary':summary,
        'projects':projects_list,
        'charts':chart_data,
        'project_status_overview': project_status_overview,  # NEW
    }
    if grouped: payload['groups']=grouped

    # ------------------ Render HTML if not JSON ------------------
    if request.GET.get("format")!="json":
        context={
            "period_label":period_label,
            "generated":timezone.now(),
            "summary":summary,
            "projects":projects_list,
            "project_status_overview": project_status_overview,  # provide to template for new tab
            "filter_year":request.GET.get('year',today.year),
            "filter_quarter":request.GET.get('quarter'),
            "filter_from":request.GET.get('from'),
            "filter_to":request.GET.get('to'),
            "include_inactive":include_inactive,
        }
        return render(request,"core/organisational_report.html",context)

    return JsonResponse(payload,json_dumps_params={'indent':2})




@cache_page(60 * 5)
@login_required
def export_report(request):
    """Export PDF of organisational report, including trends and unit summary."""
    if not WEASYPRINT_AVAILABLE:
        return HttpResponse("WeasyPrint not available.", status=500)

    fmt = request.GET.get('format', 'pdf').lower()
    if fmt != 'pdf':
        return HttpResponseBadRequest("Only PDF export is supported.")

    try:
        from_date, to_date, period_label, period_type = parse_period_params(request)
    except ValueError as e:
        return HttpResponseBadRequest(str(e))

    projects_qs = get_active_projects_qs(from_date, to_date, include_inactive=False)

    rows = []
    units_trend = defaultdict(lambda: {"value": 0, "trend": []})

    for p in projects_qs.order_by('name'):
        lead = f"{getattr(p.coordinator, 'first_name', '')} {getattr(p.coordinator, 'last_name', '')}".strip() if getattr(p, 'coordinator', None) else ""
        indicators_qs = p.indicators.filter(
            (Q(entries__year__gt=from_date.year) | (Q(entries__year=from_date.year) & Q(entries__month__gte=from_date.month))) &
            (Q(entries__year__lt=to_date.year) | (Q(entries__year=to_date.year) & Q(entries__month__lte=to_date.month)))
        ).distinct()

        for ind in indicators_qs:
            value_sum, trend = indicator_value_in_range(ind, from_date, to_date)
            target_sum = indicator_target_sum_in_range(ind, from_date, to_date)
            progress = int(round((value_sum / target_sum) * 100)) if target_sum else 0
            status = determine_status(value_sum, target_sum)

            rows.append({
                'project': p.name,
                'lead': lead,
                'project_status': p.status() if hasattr(p, 'status') else ('Active' if p.is_active else 'Inactive'),
                'indicator': ind.name,
                'unit': getattr(ind.unit, "name", "") if hasattr(ind, "unit") else "",
                'value': value_sum,
                'target': target_sum,
                'progress': progress,
                'status': status
            })

            # Collect trend per unit
            if hasattr(ind, "unit") and ind.unit:
                units_trend[ind.unit.name]["value"] += value_sum
                units_trend[ind.unit.name]["trend"].extend(trend)

    # Render PDF
    html_string = render_to_string('core/export_pdf.html', {
        'rows': rows,
        'units': units_trend,
        'period_label': period_label,
        'generated': timezone.now(),
    })
    pdf = HTML(string=html_string).write_pdf()
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="organisational_report_{from_date}_{to_date}.pdf"'
    return response


# ------------------------------------------------------------------
# Multi-Year KPI Report (comprehensive, fixed)
# ------------------------------------------------------------------
@login_required
def multi_year_kpi_report(request):
    """
    Multi-Year KPI Report with:
      - filtering (projects, indicators/kpis, units)
      - quarterly aggregation option
      - robust timeline creation (fills missing months/quarters with zeros)
      - monthly/quarterly target calculation (from annual target; rounded up)
      - deterministic color mapping
      - progress % per project
      - archived project handling (project.is_active == False => archived)
    """
    import datetime
    import json
    import math
    from collections import OrderedDict

    # -------------------
    # Defaults & GET params
    # -------------------
    today = datetime.datetime.now().date()
    current_year = today.year

    year_from = int(request.GET.get('year_from', current_year - 2))
    year_to = int(request.GET.get('year_to', current_year))
    month_from = int(request.GET.get('month_from', 1))
    month_to = int(request.GET.get('month_to', 12))

    raw_kpis = request.GET.getlist('kpis')
    raw_projects = request.GET.getlist('projects')
    raw_units = request.GET.getlist('units')
    aggregate_quarterly = request.GET.get('aggregate_quarterly', '0') in ['1', 'true', 'True', 'on']

    selected_kpis = [s for s in raw_kpis if s and s.lower() != 'all']
    selected_projects = [s for s in raw_projects if s and s.lower() != 'all']
    selected_units = [s for s in raw_units if s and s.lower() != 'all']

    show_all_kpis = (len(selected_kpis) == 0)
    show_all_projects = (len(selected_projects) == 0)
    show_all_units = (len(selected_units) == 0)

    # -------------------
    # Query sets
    # -------------------
    projects_qs = Project.objects.all()
    if not show_all_projects:
        projects_qs = projects_qs.filter(id__in=selected_projects)
    projects_qs = projects_qs.order_by('name')

    kpis_qs = Indicator.objects.all()
    if not show_all_kpis:
        kpis_qs = kpis_qs.filter(id__in=selected_kpis)
    if not show_all_units:
        kpis_qs = kpis_qs.filter(unit__in=selected_units)
    kpis_qs = kpis_qs.select_related('project').order_by('project__name', 'name')

    # -------------------
    # Timeline labels
    # -------------------
    def build_monthly_labels(y_from, m_from, y_to, m_to):
        labels = []
        cur = datetime.date(y_from, m_from, 1)
        end = datetime.date(y_to, m_to, 1)
        while cur <= end:
            labels.append(cur.strftime('%b %Y'))
            cur = datetime.date(cur.year + (cur.month // 12), (cur.month % 12) + 1, 1)
        return labels

    def build_quarterly_labels(y_from, y_to):
        labels = []
        for y in range(y_from, y_to + 1):
            for q in range(1, 5):
                labels.append(f'Q{q} {y}')
        return labels

    labels = build_quarterly_labels(year_from, year_to) if aggregate_quarterly else build_monthly_labels(year_from, month_from, year_to, month_to)

    # -------------------
    # Fetch entries
    # -------------------
    entries_qs = MonthlyEntry.objects.filter(
        indicator__in=kpis_qs,
        indicator__project__in=projects_qs,
        year__gte=year_from,
        year__lte=year_to,
        month__gte=1,
        month__lte=12
    ).select_related('indicator', 'indicator__project')

    def entry_to_label(entry):
        if aggregate_quarterly:
            q = (entry.month - 1) // 3 + 1
            return f'Q{q} {entry.year}'
        else:
            try:
                return datetime.date(entry.year, entry.month, 1).strftime('%b %Y')
            except Exception:
                return f'{entry.year}-M{entry.month}'

    # -------------------
    # Prepare containers
    # -------------------
    report_data = {}
    targets_data = {}
    unit_map = {}
    project_archived = {}
    kpi_pairs = []

    for k in kpis_qs:
        p_name, k_name = k.project.name, k.name
        kpi_pairs.append((p_name, k_name))
        unit_map[(p_name, k_name)] = getattr(k, 'unit', 'Other') or 'Other'
        project_archived[p_name] = (not k.project.is_active)

    for p_name, k_name in kpi_pairs:
        report_data.setdefault(p_name, {}).setdefault(k_name, OrderedDict())
        targets_data.setdefault(p_name, {}).setdefault(k_name, OrderedDict())
        for lbl in labels:
            report_data[p_name][k_name][lbl] = 0
            targets_data[p_name][k_name][lbl] = 0

    # -------------------
    # Map entries
    # -------------------
    for entry in entries_qs:
        lbl = entry_to_label(entry)
        if lbl not in labels:
            continue
        p_name, k_name = entry.indicator.project.name, entry.indicator.name
        if (p_name, k_name) not in kpi_pairs:
            continue
        report_data[p_name][k_name][lbl] += entry.value or 0

    # -------------------
    # Compute targets safely (nested loop fix)
    # -------------------
    indicators_by_name = {(ind.project.name, ind.name): ind for ind in kpis_qs}

    for p_name, kpis_dict in targets_data.items():
        for k_name, lbls_dict in kpis_dict.items():
            ind = indicators_by_name.get((p_name, k_name))
            if not ind:
                continue
            indicator_targets = {t.year: t.value for t in ind.targets.filter(year__gte=year_from, year__lte=year_to)}
            for lbl in labels:
                if aggregate_quarterly:
                    try:
                        _, yr = lbl.split()
                        yr = int(yr)
                    except Exception:
                        yr = year_from
                    annual_target = indicator_targets.get(yr, 0)
                    targets_data[p_name][k_name][lbl] = math.ceil(annual_target / 4) if annual_target else 0
                else:
                    try:
                        yr = int(lbl.split()[-1])
                    except Exception:
                        yr = year_from
                    annual_target = indicator_targets.get(yr, 0)
                    targets_data[p_name][k_name][lbl] = math.ceil(annual_target / 12) if annual_target else 0

    # -------------------
    # Optional top-N slicing
    # -------------------
    MAX_ITEMS = 5
    if show_all_projects:
        proj_sums = [(p, sum(sum(report_data[p][k].values()) for k in report_data[p])) for p in report_data]
        if len(proj_sums) > MAX_ITEMS:
            proj_sums.sort(key=lambda x: x[1], reverse=True)
            top_projects = set([p for p, _ in proj_sums[:MAX_ITEMS]])
            report_data = {p: report_data[p] for p in top_projects}
            targets_data = {p: targets_data[p] for p in top_projects}
            kpi_pairs = [(p, k) for (p, k) in kpi_pairs if p in top_projects]
            unit_map = {k: v for k, v in unit_map.items() if k[0] in top_projects}
            project_archived = {p: project_archived[p] for p in top_projects}

    if show_all_kpis:
        for p_name in list(report_data.keys()):
            kpi_list = [(k, sum(report_data[p_name][k].values())) for k in report_data[p_name]]
            if len(kpi_list) > MAX_ITEMS:
                kpi_list.sort(key=lambda x: x[1], reverse=True)
                top_kpis = set([k for k, _ in kpi_list[:MAX_ITEMS]])
                report_data[p_name] = {k: report_data[p_name][k] for k in top_kpis}
                targets_data[p_name] = {k: targets_data[p_name][k] for k in top_kpis}

    # -------------------
    # Build chart_data
    # -------------------
    chart_data = []
    unit_list = sorted(set(unit_map.values()))
    unit_color_map = {u: "#" + ("%06x" % ((idx * 99991) % 0xFFFFFF)) for idx, u in enumerate(unit_list)}

    for p_name in sorted(report_data.keys()):
        for k_name in sorted(report_data[p_name].keys()):
            data_series = OrderedDict(report_data[p_name][k_name])
            target_series = OrderedDict(targets_data[p_name][k_name])
            actual_total = sum(data_series.values())
            target_total = sum(target_series.values())
            progress_pct = round((actual_total / target_total * 100), 1) if target_total else 0.0
            unit = unit_map.get((p_name, k_name), 'Other')
            color = unit_color_map.get(unit, "#888888")
            archived_flag = project_archived.get(p_name, False)
            chart_data.append({
                'project': p_name,
                'kpi': k_name,
                'unit': unit,
                'archived': bool(archived_flag),
                'data': data_series,
                'target': target_series,
                'color': color,
                'progress': progress_pct
            })

    # -------------------
    # Project-level summary
    # -------------------
    project_status = []
    for p_name in sorted(set([c['project'] for c in chart_data])):
        items = [c for c in chart_data if c['project'] == p_name and not c['archived']]
        proj_actual = sum(sum(v for v in item['data'].values()) for item in items) if items else 0
        proj_target = sum(sum(v for v in item['target'].values()) for item in items) if items else 0
        proj_progress = round((proj_actual / proj_target * 100), 1) if proj_target else 0.0
        project_status.append({
            'project': p_name,
            'actual': proj_actual,
            'target': proj_target,
            'progress': proj_progress,
            'archived': any(item['archived'] for item in chart_data if item['project'] == p_name)
        })

    archived_projects_data = [{'project': ap['project'], 'value': ap['actual']} for ap in project_status if ap['archived']]
    color_map = {f"{it['project']} - {it['unit']}": it['color'] for it in chart_data}

    # -------------------
    # Build context
    # -------------------
    context = {
        'report_data': report_data,
        'chart_data_json': json.dumps(chart_data, default=list),
        'labels': labels,
        'year_from': year_from,
        'year_to': year_to,
        'month_from': month_from,
        'month_to': month_to,
        'year_choices': list(range(current_year - 5, current_year + 1)),
        'month_choices': [(i, datetime.date(2000, i, 1).strftime('%B')) for i in range(1, 13)],
        'projects': projects_qs,
        'kpis': kpis_qs,
        'units': list(unit_list) if unit_list else list(kpis_qs.values_list('unit', flat=True).distinct()),
        'selected_projects': selected_projects,
        'selected_kpis': selected_kpis,
        'selected_units': selected_units,
        'show_all_kpis': show_all_kpis,
        'show_all_projects': show_all_projects,
        'show_all_units': show_all_units,
        'aggregate_quarterly': aggregate_quarterly,
        'tabs': ['KPI Trends', 'KPI vs Target', 'Project Status', 'Archived Projects'],
        'report_title': "Multi-Year KPI Report",
        'report_description': "View KPI trends over multiple years with optional quarterly aggregation.",
        'color_map': color_map,
        'project_status': project_status,
        'archived_projects': archived_projects_data
    }

    return render(request, 'core/multi_year_kpi_report.html', context)


from .models import Project, Story
from .forms import StoryForm
# ----------------------------------------------------------
# 1. LIST VIEW — Main page
# ----------------------------------------------------------
@login_required
def beneficiary_stories_view(request):
    """Display all beneficiary stories grouped by active projects + year filter."""

    # --- Year Filter ---
    current_year = date.today().year
    years_qs = Story.objects.filter(project__is_active=True).dates('created_at', 'year', order='DESC')
    years = years_qs

    selected_year = request.GET.get('year', current_year)
    try:
        if selected_year != "all":
            selected_year = int(selected_year)
    except:
        selected_year = current_year

    # --- Active Projects ---
    active_projects = Project.objects.filter(is_active=True).order_by('name')

    # --- Precompute colors for mini-cards ---
    color_palette = [15, 45, 75, 105, 135, 165, 195, 225, 255, 285]
    for i, project in enumerate(active_projects):
        project.color = color_palette[i % len(color_palette)]

    # Coordinator mapping for autofill
    project_coordinators = {p.id: (p.coordinator.id if p.coordinator else '') for p in active_projects}

    # --- Story Query ---
    stories = Story.objects.filter(project__is_active=True)
    if selected_year != "all":
        stories = stories.filter(created_at__year=selected_year)

    # --- Project Story Counts ---
    counts_qs = active_projects.annotate(
        story_count=Count(
            'stories',
            filter=Q(stories__created_at__year=selected_year) if selected_year != "all" else Q()
        )
    )
    project_story_counts = {p.id: p.story_count for p in counts_qs}

    total_stories = stories.count()

    # --- Organize stories per project ---
    project_stories = {}
    for proj in active_projects:
        qs = proj.stories.filter(project__is_active=True)
        if selected_year != "all":
            qs = qs.filter(created_at__year=selected_year)
        qs = qs.select_related('coordinator', 'donor', 'facility', 'district').order_by('-created_at')
        project_stories[proj.id] = qs

    context = {
        'active_projects': active_projects,
        'project_stories': project_stories,
        'project_story_counts': project_story_counts,
        'total_stories': total_stories,
        'years': years,
        'selected_year': selected_year,
        'project_coordinators': project_coordinators,
    }

    return render(request, 'core/beneficiary_stories.html', context)


# ----------------------------------------------------------
# 2. ADD STORY VIEW
# ----------------------------------------------------------
@login_required
def beneficiary_stories_add(request):
    """Add a new beneficiary story."""

    active_projects = Project.objects.filter(is_active=True).order_by('name')
    project_coordinators = {p.id: (p.coordinator.id if p.coordinator else '') for p in active_projects}

    if request.method == "POST":
        form = StoryForm(request.POST, request.FILES)
        if form.is_valid():
            story = form.save(commit=False)
            story.created_by = request.user
            story.save()
            return redirect('beneficiary_stories')
    else:
        form = StoryForm()

    context = {
        'form': form,
        'mode': "add",
        'project_coordinators': project_coordinators,
    }

    return render(request, 'core/beneficiary_story_form.html', context)


# ----------------------------------------------------------
# 3. EDIT STORY VIEW
# ----------------------------------------------------------
@login_required
def beneficiary_stories_edit(request, story_id):
    """Edit an existing story."""
    story = get_object_or_404(Story, pk=story_id)
    active_projects = Project.objects.filter(is_active=True).order_by('name')
    project_coordinators = {p.id: (p.coordinator.id if p.coordinator else '') for p in active_projects}

    if request.method == "POST":
        form = StoryForm(request.POST, request.FILES, instance=story)
        if form.is_valid():
            editing = form.save(commit=False)
            editing.updated_by = request.user
            editing.save()
            return redirect('beneficiary_stories')
    else:
        form = StoryForm(instance=story)

    context = {
        'form': form,
        'mode': "edit",
        'story': story,
        'project_coordinators': project_coordinators,
    }

    return render(request, 'core/beneficiary_story_form.html', context)


# ----------------------------------------------------------
# 4. DELETE STORY VIEW
# ----------------------------------------------------------
@login_required
def beneficiary_stories_delete(request, story_id):
    """Delete a story and return to list."""
    story = get_object_or_404(Story, pk=story_id)
    story.delete()
    return redirect('beneficiary_stories')


import statistics
def anomaly_report_view(request):
    """
    Enhanced Anomaly Detection Report Page with:
    - Project tabs
    - Per-project anomalies table (all anomalies)
    - Per-project heatmap
    - Summary cards with descriptions
    - Dynamic project-specific interpretation
    """

    # -------------------------
    # Filters
    # -------------------------
    current_year = timezone.now().year
    year = int(request.GET.get('year', current_year))
    month_from = int(request.GET.get('month_from', 1))
    month_to = int(request.GET.get('month_to', 12))
    district_id = request.GET.get('district', None)
    facility_id = request.GET.get('facility', None)

    # Dropdown querysets
    projects = Project.active_objects.all()
    districts = District.objects.filter(is_active=True)
    facilities = Facility.objects.filter(is_active=True)

    # -------------------------
    # Monthly Entries Query
    # -------------------------
    entries = MonthlyEntry.objects.filter(year=year, month__gte=month_from, month__lte=month_to)
    if district_id:
        entries = entries.filter(indicator__project__districts__id=district_id)
    if facility_id:
        entries = entries.filter(indicator__project__facilities__id=facility_id)
    entries = entries.select_related('indicator', 'indicator__project')

    # -------------------------
    # Compute anomalies per project
    # -------------------------
    project_anomalies = {}   # { project_id: [anomaly_data] }
    project_heatmap = {}     # { project_id: {labels: [], high_counts: [], low_counts: []} }

    for project in projects:
        project_entries = entries.filter(indicator__project=project)
        anomaly_data = []
        heatmap_counts = {}

        for indicator in Indicator.active_objects.filter(project=project):
            indicator_entries = project_entries.filter(indicator=indicator).order_by('year', 'month')
            values = [e.value for e in indicator_entries]
            months = [f"{e.month}/{e.year}" for e in indicator_entries]

            if len(values) < 2:
                continue

            mean = statistics.mean(values)
            std_dev = statistics.stdev(values)

            for e in indicator_entries:
                z_score = (e.value - mean)/std_dev if std_dev > 0 else 0
                anomaly_type = None
                if z_score > 2:
                    anomaly_type = "High"
                elif z_score < -2:
                    anomaly_type = "Low"

                line_color = "red" if anomaly_type=="High" else "green" if anomaly_type=="Low" else "blue"

                anomaly_entry = {
                    "monthly_entry": e,
                    "indicator": indicator,
                    "project": project,
                    "facility": e.indicator.project.facilities.first() if e.indicator.project.facilities.exists() else None,
                    "district": e.indicator.project.districts.first() if e.indicator.project.districts.exists() else None,
                    "value": e.value,
                    "mean": mean,
                    "std_dev": std_dev,
                    "z_score": round(z_score, 2),
                    "anomaly_type": anomaly_type,
                    "sparkline": values,
                    "months": months,
                    "line_color": line_color,
                }
                anomaly_data.append(anomaly_entry)

                # Heatmap counting
                if anomaly_type:
                    label = e.indicator.project.facilities.first().name if e.indicator.project.facilities.exists() else (
                            e.indicator.project.districts.first().name if e.indicator.project.districts.exists() else project.name
                    )
                    if label not in heatmap_counts:
                        heatmap_counts[label] = {"High":0, "Low":0}
                    heatmap_counts[label][anomaly_type] += 1

        # Compute anomaly summary for dynamic interpretation
        high_count = len([a for a in anomaly_data if a['anomaly_type']=="High"])
        low_count = len([a for a in anomaly_data if a['anomaly_type']=="Low"])
        total_count = len([a for a in anomaly_data if a['anomaly_type']])

        project.anomalies = anomaly_data
        project.heatmap = {
            "labels": list(heatmap_counts.keys()),
            "high_counts": [heatmap_counts[k]["High"] for k in heatmap_counts.keys()],
            "low_counts": [heatmap_counts[k]["Low"] for k in heatmap_counts.keys()],
        }
        project.anomaly_summary = {
            "total": total_count,
            "high": high_count,
            "low": low_count
        }

        project_anomalies[project.id] = anomaly_data
        project_heatmap[project.id] = project.heatmap

    # -------------------------
    # Summary Cards
    # -------------------------
    total_indicators = Indicator.active_objects.count()
    total_anomalies = sum(len([a for a in p.anomalies if a['anomaly_type']]) for p in projects)
    high_anomalies = sum(len([a for a in p.anomalies if a['anomaly_type']=="High"]) for p in projects)
    low_anomalies = sum(len([a for a in p.anomalies if a['anomaly_type']=="Low"]) for p in projects)

    summary_cards = [
        {"title": "Total KPIs", "value": total_indicators, "color": "blue", "desc": "Number of indicators monitored"},
        {"title": "Total Anomalies", "value": total_anomalies, "color": "red", "desc": "All high and low anomalies detected"},
        {"title": "High Anomalies", "value": high_anomalies, "color": "orange", "desc": "Indicators exceeding expected range"},
        {"title": "Low Anomalies", "value": low_anomalies, "color": "green", "desc": "Indicators below expected range"},
    ]

    context = {
        "title": "Anomaly Detection Report",
        "description": "This report identifies KPIs whose values deviate significantly from historical trends, highlighting anomalies visually with sparklines and heatmaps.",
        "summary_cards": summary_cards,
        "projects": projects,
        "districts": districts,
        "facilities": facilities,
        "selected_year": year,
        "selected_month_from": month_from,
        "selected_month_to": month_to,
        "selected_district": district_id,
        "selected_facility": facility_id,
        "project_anomalies": project_anomalies,  # optional
        "project_heatmap": project_heatmap,      # optional
    }

    return render(request, "core/anomaly_report.html", context)





















