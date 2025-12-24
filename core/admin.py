# core/admin.py
from django.db import models
from django.contrib import admin, messages
from django.contrib.auth.models import User
from django.contrib.auth.admin import UserAdmin
from simple_history.admin import SimpleHistoryAdmin
from django import forms
from django.utils import timezone
from django.utils.safestring import mark_safe
from django.template import TemplateDoesNotExist
from django.template.loader import render_to_string
from .forms import ManagementReportForm
from .models import ManagementReportProxy
from django.contrib import admin, messages
from django.utils.safestring import mark_safe
from core.utils import generate_summary_data, send_summary_report, generate_summary_report_preview
from .models import (
    Project, Indicator, MonthlyEntry, IndicatorTarget,
    Facility, Donor, Report, District, ManagementReportProxy
)
from .utils import send_summary_report, generate_summary_report_preview

# ------------------------------------------------------------------
# User Admin Customization
# ------------------------------------------------------------------
class CustomUserAdmin(UserAdmin):
    list_display = ("username", "email", "first_name", "last_name", "is_staff", "is_active")
    list_filter = ("is_staff", "is_active")
    list_editable = ("email", "first_name", "last_name", "is_staff", "is_active")
    search_fields = ("username", "email", "first_name", "last_name")

admin.site.unregister(User)
admin.site.register(User, CustomUserAdmin)

# ------------------------------------------------------------------
# Facility Admin
# ------------------------------------------------------------------
@admin.register(Facility)
class FacilityAdmin(SimpleHistoryAdmin):
    list_display = ("name", "district", "latitude", "longitude", "is_active")
    list_filter = ("district", "is_active")
    search_fields = ("name", "district__name")
    ordering = ("name",)
    list_editable = ("district", "latitude", "longitude", "is_active")

    class Media:
        css = {'all': ("https://unpkg.com/leaflet@1.9.4/dist/leaflet.css",)}
        js = ("https://unpkg.com/leaflet@1.9.4/dist/leaflet.js",)

# ------------------------------------------------------------------
# District Admin
# ------------------------------------------------------------------
@admin.register(District)
class DistrictAdmin(SimpleHistoryAdmin):
    list_display = ("name", "region", "total_facilities", "total_projects", "is_active")
    list_filter = ("region", "is_active")
    search_fields = ("name", "region")
    list_editable = ("is_active",)

# ------------------------------------------------------------------
# Donor Admin
# ------------------------------------------------------------------
@admin.register(Donor)
class DonorAdmin(SimpleHistoryAdmin):
    list_display = ("name", "contact_email", "phone", "total_projects")
    search_fields = ("name", "contact_email", "phone")

    def total_projects(self, obj):
        return obj.funded_projects().count()
    total_projects.short_description = "Projects Funded"

# ------------------------------------------------------------------
# Inline for Districts in Project
# ------------------------------------------------------------------
class DistrictInline(admin.TabularInline):
    model = Project.districts.through
    extra = 0
    verbose_name = "Linked District"
    verbose_name_plural = "Linked Districts"
    can_delete = False
    readonly_fields = ("district",)

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def district(self, obj):
        return obj.district.name if obj.district else "-"
    district.short_description = "District"

# ------------------------------------------------------------------
# Project Admin
# ------------------------------------------------------------------
@admin.register(Project)
class ProjectAdmin(SimpleHistoryAdmin):
    list_display = (
        "name", "coordinator_full_name", "start_year", "end_year",
        "is_active", "main_donor", "display_districts"
    )
    list_editable = ("is_active",)
    list_filter = ("is_active", "start_date", "end_date", "coordinator")
    search_fields = (
        "name", "coordinator__first_name",
        "coordinator__last_name", "main_donor__name"
    )

    # ❗ districts removed — cannot be edited
    filter_horizontal = ("facilities", "donors")

    # 🛈 district is read-only so admin can still display it
    readonly_fields = ("districts",)

    inlines = [DistrictInline]

    fieldsets = (
        (None, {
            'fields': ('name', 'description', 'start_date', 'end_date', 'is_active')
        }),
        ('Relationships', {
            # ❗ districts removed from editable fields
            'fields': ('coordinator', 'created_by', 'main_donor', 'donors', 'facilities')
        }),
        ('Auto-Assigned Districts', {
            # 💡 show districts but not editable
            'fields': ('districts',),
        }),
    )

    def coordinator_full_name(self, obj):
        if obj.coordinator:
            return f"{obj.coordinator.first_name or ''} {obj.coordinator.last_name or ''}".strip()
        return "Not assigned"
    coordinator_full_name.short_description = 'Coordinator'

    def start_year(self, obj):
        return obj.start_date.year if obj.start_date else "-"
    start_year.admin_order_field = "start_date"

    def end_year(self, obj):
        return obj.end_date.year if obj.end_date else "-"
    end_year.admin_order_field = "end_date"

    def display_districts(self, obj):
        district_names = [d.name for d in obj.districts.filter(is_active=True) if d.name]
        return ", ".join(district_names) if district_names else "-"
    display_districts.short_description = "Districts"

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)

        # Auto-assign districts based on active facility districts
        if not obj.districts.exists() and obj.facilities.exists():
            facility_districts = District.objects.filter(
                facilities__in=obj.facilities.all(),
                is_active=True
            ).distinct()
            obj.districts.set(facility_districts)


# ------------------------------------------------------------------
# Indicator Admin
# ------------------------------------------------------------------
@admin.register(Indicator)
class IndicatorAdmin(SimpleHistoryAdmin):
    list_display = ("name", "project", "unit", "is_kpi", "is_active", "latest_target")
    list_editable = ("unit", "is_kpi", "is_active")  # unit is editable
    list_filter = ("project", "is_kpi", "is_active")
    search_fields = ("name", "project__name")

    def latest_target(self, obj):
        target_obj = IndicatorTarget.objects.filter(indicator=obj).order_by("-year").first()
        return target_obj.value if target_obj else "-"
    latest_target.short_description = "Latest Target"


# ------------------------------------------------------------------
# Indicator Target Admin
# ------------------------------------------------------------------
@admin.register(IndicatorTarget)
class IndicatorTargetAdmin(admin.ModelAdmin):
    list_display = ("indicator", "year", "value")
    list_filter = ("year", "indicator__project")
    search_fields = ("indicator__name",)


# ------------------------------------------------------------------
# Proxy model for Units
# ------------------------------------------------------------------
# In models.py, add:
# class IndicatorUnitProxy(Indicator):
#     class Meta:
#         proxy = True
#         verbose_name = "Unit"
#         verbose_name_plural = "Units"

# ------------------------------------------------------------------
# Unit Admin using Proxy
# ------------------------------------------------------------------
# core/admin.py
from .models import IndicatorUnitProxy
@admin.register(IndicatorUnitProxy)
class UnitAdmin(SimpleHistoryAdmin):
    list_display = ("unit", "project", "is_kpi", "is_active")
    list_editable = ("is_active",)
    list_display_links = ("unit",)
    list_filter = ("project", "is_kpi", "is_active")
    search_fields = ("unit", "project__name")

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        # Just order by unit; don't use DISTINCT ON
        return qs.order_by("unit")

    def unit(self, obj):
        # Optional: ensure the display shows unique units
        return obj.unit
    unit.admin_order_field = "unit"





# ------------------------------------------------------------------
# Monthly Entry Admin
# ------------------------------------------------------------------
@admin.register(MonthlyEntry)
class MonthlyEntryAdmin(SimpleHistoryAdmin):
    list_display = ("indicator", "year", "month", "value", "created_by", "created_at")
    list_filter = ("indicator__project", "year", "month")
    search_fields = ("indicator__name",)

# ------------------------------------------------------------------
# Report Admin
# ------------------------------------------------------------------
@admin.register(Report)
class ReportAdmin(SimpleHistoryAdmin):
    list_display = ("title", "user", "created_at")
    list_filter = ("created_at", "user")
    search_fields = ("title", "user__username")

from django import forms
from django.contrib.auth.models import User
import datetime
import json
MONTH_CHOICES = [(i, datetime.date(2000, i, 1).strftime('%B')) for i in range(1, 13)]
YEAR_CHOICES = [(y, y) for y in range(datetime.datetime.now().year - 5, datetime.datetime.now().year + 1)]

class ManagementReportForm(forms.Form):
    month = forms.ChoiceField(
        choices=MONTH_CHOICES,
        label="Select Month",
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    year = forms.ChoiceField(
        choices=YEAR_CHOICES,
        label="Select Year",
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    recipients = forms.ModelMultipleChoiceField(
        queryset=User.objects.filter(is_active=True).order_by('username'),
        required=False,
        label="Select Users from System",
        widget=forms.SelectMultiple(attrs={'class': 'form-control', 'size': 6}),
        help_text="Hold Ctrl/Cmd to select multiple users."
    )
    extra_emails = forms.CharField(
        required=False,
        label="Additional Emails",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Type comma-separated emails (e.g. ceo@org.com, cfo@org.com)'
        }),
        help_text="Optional: Type additional email addresses separated by commas."
    )
    subject = forms.CharField(
        max_length=255,
        initial="System Performance Summary",
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Email Subject'})
    )
    message = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 6,
            'placeholder': 'Write the summary message or leave blank for auto-generated content.'
        }),
        help_text="You can leave this blank if you want the system to generate a performance summary."
    )

from core.models import MonthlyEntry
from core.forms import ManagementReportForm
from core.utils import (
    generate_summary_data,
    generate_summary_report_preview,
    send_summary_report,
)

@admin.register(ManagementReportProxy)
class ManagementReportAdmin(admin.ModelAdmin):
    change_list_template = "admin/management_report.html"

    def has_add_permission(self, request):
        return False

    def changelist_view(self, request, extra_context=None):
        form = ManagementReportForm(request.POST or None)
        report_preview = None
        table_data = []
        unit_names = []
        chart_data_json = "{}"

        # Handle month/year selection
        selected_month = request.GET.get("month") or request.POST.get("month")
        selected_year = request.GET.get("year") or request.POST.get("year")

        if form.is_valid():
            month = int(form.cleaned_data.get("month"))
            year = int(form.cleaned_data.get("year"))

            # -------------------------------
            # Aggregate project-unit data
            # -------------------------------
            entries = MonthlyEntry.objects.filter(
                month=month,
                year=year,
                indicator__is_active=True,
                indicator__project__is_active=True,
            ).select_related("indicator__project")

            project_units = {}
            units_set = set()

            for entry in entries:
                project_name = entry.indicator.project.name
                unit_name = entry.indicator.unit or "N/A"
                units_set.add(unit_name)

                if project_name not in project_units:
                    project_units[project_name] = {}

                project_units[project_name][unit_name] = (
                    project_units[project_name].get(unit_name, 0) + (entry.value or 0)
                )

            unit_names = sorted(units_set)
            for p_name, units in project_units.items():
                table_data.append({"project_name": p_name, "units": units})

            # -------------------------------
            # Prepare chart data
            # -------------------------------
            # KPI Trend: total per month for selected year
            monthly_totals = (
                MonthlyEntry.objects.filter(year=year)
                .values("month")
                .annotate(total=models.Sum("value"))
                .order_by("month")
            )

            month_labels = []
            month_values = []
            for d in monthly_totals:
                month_num = int(d["month"])
                month_labels.append(
                    ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                     "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][month_num - 1]
                )
                month_values.append(d["total"] or 0)

            # Top 5 projects for selected month
            project_totals = [
                (p_name, sum(units.values())) for p_name, units in project_units.items()
            ]
            project_totals.sort(key=lambda x: x[1], reverse=True)
            top_projects = project_totals[:5]

            chart_data = {
                "kpi_trend": {
                    "labels": month_labels,
                    "values": month_values,
                },
                "top_projects": {
                    "labels": [p[0] for p in top_projects],
                    "values": [p[1] for p in top_projects],
                },
            }

            chart_data_json = json.dumps(chart_data)

            # -------------------------------
            # Prepare recipients
            # -------------------------------
            recipients = []
            extra_emails = form.cleaned_data.get("extra_emails")
            if extra_emails:
                recipients += [e.strip() for e in extra_emails.split(",") if e.strip()]

            selected_users = form.cleaned_data.get("recipients")
            if selected_users:
                recipients += [u.email for u in selected_users if u.email]

            recipients = list(set(recipients))

            # -------------------------------
            # Preview report
            # -------------------------------
            if "preview" in request.POST:
                try:
                    context_data = generate_summary_data(month=month, year=year)
                    report_preview = render_to_string(
                        "emails/summary_report.html", context_data
                    )
                except Exception as e:
                    print("⚠️ Preview generation failed:", e)
                    report_preview = generate_summary_report_preview(recipients)

                report_preview = mark_safe(report_preview)

            # -------------------------------
            # Send report
            # -------------------------------
            elif "send" in request.POST:
                if not recipients:
                    self.message_user(
                        request,
                        "Please provide at least one recipient.",
                        level=messages.ERROR,
                    )
                else:
                    subject = form.cleaned_data.get("subject")
                    message = form.cleaned_data.get("message") or None
                    try:
                        success = send_summary_report(
                            recipients,
                            month=month,
                            year=year,
                            subject=subject,
                            message=message,
                        )
                        if success:
                            self.message_user(
                                request,
                                "✅ Management report sent successfully!",
                                level=messages.SUCCESS,
                            )
                        else:
                            self.message_user(
                                request,
                                "⚠️ Failed to send report.",
                                level=messages.ERROR,
                            )
                    except Exception as e:
                        self.message_user(
                            request, f"Error sending report: {e}", level=messages.ERROR
                        )

        # -------------------------------
        # Context for admin template
        # -------------------------------
        context = {
            **self.admin_site.each_context(request),
            "form": form,
            "report_preview": report_preview,
            "title": "Send Management Report",
            "selected_month": selected_month,
            "selected_year": selected_year,
            "table_data": table_data,
            "unit_names": unit_names,
            "chart_data_json": chart_data_json,
        }

        return super().changelist_view(request, extra_context=context)