from django.urls import path
from django.http import HttpResponse
from django.contrib.auth.decorators import login_required
from django.views.decorators.cache import never_cache
from . import views

urlpatterns = [
    # -------------------- Dashboard --------------------
    path('', login_required(never_cache(views.dashboard)), name='dashboard'),

    # -------------------- Projects --------------------
    path('projects/', login_required(views.projects), name='projects'),
    path('projects/add/', login_required(views.project_add), name='project_add'),
    path('projects/<int:pk>/', login_required(views.project_detail), name='project_detail'),
    path('projects/<int:pk>/edit/', login_required(views.project_edit), name='project_edit'),
    path('projects/<int:pk>/delete/', login_required(views.project_delete), name='project_delete'),
    path('projects/<int:pk>/kpis/', login_required(views.project_kpis), name='project_kpis'),
    path('projects/<int:pk>/bulk-save/', login_required(views.bulk_save_entries), name='bulk_save_entries'),
    path('projects/<int:project_id>/bulk-action/', login_required(views.project_bulk_action), name='project_bulk_action'),

    # -------------------- Indicators --------------------
    path('projects/<int:project_pk>/indicators/add/', login_required(views.indicator_add), name='indicator_add'),
    path('projects/<int:project_pk>/indicators/<int:pk>/edit/', login_required(views.indicator_edit), name='indicator_edit'),
    path('projects/<int:project_pk>/indicators/<int:pk>/delete/', login_required(views.indicator_delete), name='indicator_delete'),
    path('indicators/<int:indicator_id>/targets/edit/', login_required(views.edit_indicator_targets), name='edit_indicator_targets'),

    # -------------------- Project Exports --------------------
    path('projects/<int:pk>/export/csv/', login_required(views.export_project_kpis), name='export_project_kpis'),
    path('projects/<int:pk>/export/excel/', login_required(views.export_project_kpis_excel), name='export_project_kpis_excel'),

    # -------------------- Reports --------------------
    path('reports/', login_required(views.reports), name='reports'),
    path('reports/export/', login_required(views.reports_export_csv), name='reports_export_csv'),
    path('actual-vs-variance/', login_required(views.actual_vs_variance_report), name='actual_vs_variance'),
    path('reports/more/', login_required(views.more_reports), name='more_reports'),
    path('reports/more/export/csv/', login_required(views.more_reports_export_csv), name='more_reports_export_csv'),
    path('reports/more/export/excel/', login_required(views.more_reports_export_excel), name='more_reports_export_excel'),
    path('reports/more/export/pdf/', login_required(views.more_reports_pdf), name='more_reports_pdf'),
    path('reports/more/filter/data/', login_required(views.pivot_filter_data_json), name='pivot_filter_data_json'),
    path('reports/more/monthly-trend/', login_required(views.monthly_trend_report), name='monthly_trend_report'),
    path('reports/monthly-performance/', login_required(views.monthly_performance_report), name='monthly_performance_report'),
    path('reports/compare/', login_required(views.compare_reports_view), name='compare_reports'),

    # -------------------- Multi-Year Reports --------------------
    path('reports/multi-year/', login_required(views.multi_year_kpi_report), name='multi_year_report'),

    # -------------------- Organisational Reports --------------------
    path('reports/organisational/', login_required(views.organisational_report), name='organisational_report'),
    path('reports/organisational/export/pdf/', login_required(views.export_report), name='organisational_report_export_pdf'),

    # -------------------- Submission Status --------------------
    path('reports/submission-status/', login_required(views.submission_status_view), name='submission_status'),

    # -------------------- Proposal Tracker --------------------
    path('proposals/', login_required(views.proposal_tracker_view), name='proposal_tracker'),
    path('proposals/<int:pk>/edit/', login_required(views.proposal_edit), name='proposal_edit'),
    path('proposals/<int:pk>/delete/', login_required(views.proposal_delete), name='proposal_delete'),
    path('proposals/reports/', login_required(views.proposal_reports_view), name='proposal_reports'),

    # -------------------- Profile --------------------
    path('profile/', login_required(views.profile), name='profile'),

    # -------------------- Data Story Dashboard --------------------
    path('data-story/', login_required(views.data_story), name='data_story'),
    path('data-story/gender-insights/', login_required(views.gender_insights), name='gender_insights'),
    path('data-story/gender-insights/download-excel/', login_required(views.download_gender_excel), name='download_gender_excel'),

    # -------------------- Facilities Map & CRUD --------------------
    path('facilities/map/', login_required(views.facilities_map), name='facilities_map'),
    path('facilities/<int:pk>/delete/', login_required(views.facility_delete), name='facility_delete'),

    # -------------------- Donors --------------------
    path('donors/', login_required(views.donors_list), name='donors_list'),
    path('donors/add/', login_required(views.donor_add), name='donor_add'),
    path('donors/<int:donor_id>/', login_required(views.donor_detail), name='donor_detail'),
    path('donors/<int:donor_id>/edit/', login_required(views.donor_edit), name='donor_edit'),
    path('donors/<int:donor_id>/delete/', login_required(views.donor_delete), name='donor_delete'),

    # -------------------- Monthly Data Tools --------------------
    path('monthly-data-tools/', login_required(views.monthly_data_tools_view), name='monthly_data_tools'),
    path('generate-data-tool/<int:project_id>/<str:export_type>/', login_required(views.generate_data_tool), name='generate_data_tool'),

    # -------------------- Anomaly Detection Report --------------------
    path('reports/anomaly/', login_required(views.anomaly_report_view), name='anomaly_report'),
    
# -------------------- Beneficiary Stories --------------------
path(
    'beneficiary-stories/',
    login_required(views.beneficiary_stories_view),
    name='beneficiary_stories'
),

# Add Story
path(
    'beneficiary-stories/add/',
    login_required(views.beneficiary_stories_add),
    name='beneficiary_stories_add'
),

# Edit Story
path(
    'beneficiary-stories/<int:story_id>/edit/',
    login_required(views.beneficiary_stories_edit),
    name='beneficiary_stories_edit'
),

# Delete Story
path(
    'beneficiary-stories/<int:story_id>/delete/',
    login_required(views.beneficiary_stories_delete),
    name='beneficiary_stories_delete'
),
]

# -------------------- Service Worker (Public) --------------------
def service_worker(request):
    """
    Handles requests for /service-worker.js to prevent 404 errors in console.
    """
    return HttpResponse(
        "// Placeholder Service Worker — no caching active\n",
        content_type="application/javascript"
    )

urlpatterns += [
    path("service-worker.js", service_worker, name="service-worker"),
]
