from django.db import models
from django.contrib.auth.models import User
from django.db.models.signals import m2m_changed, post_save
from django.dispatch import receiver
from django.db.models import Sum
from django.core.exceptions import ValidationError
from django.contrib.auth.signals import user_logged_in, user_logged_out
import datetime
from django.utils import timezone
from .utils import send_email_alert
from simple_history.models import HistoricalRecords

# -------------------------
# Extend User model to track online status
# -------------------------
class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    is_online = models.BooleanField(default=False)
    last_seen = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"{self.user.username} Profile"

@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.create(user=instance)

@receiver(user_logged_in)
def set_user_online(sender, request, user, **kwargs):
    if hasattr(user, 'profile'):
        user.profile.is_online = True
        user.profile.last_seen = timezone.now()
        user.profile.save(update_fields=['is_online', 'last_seen'])

@receiver(user_logged_out)
def set_user_offline(sender, request, user, **kwargs):
    if hasattr(user, 'profile'):
        user.profile.is_online = False
        user.profile.save(update_fields=['is_online'])

# -------------------------
# District Model
# -------------------------
class District(models.Model):
    name = models.CharField(max_length=100, unique=True)
    region = models.CharField(max_length=100, blank=True, null=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, blank=True, null=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, blank=True, null=True)
    min_latitude = models.DecimalField(max_digits=9, decimal_places=6, blank=True, null=True)
    max_latitude = models.DecimalField(max_digits=9, decimal_places=6, blank=True, null=True)
    min_longitude = models.DecimalField(max_digits=9, decimal_places=6, blank=True, null=True)
    max_longitude = models.DecimalField(max_digits=9, decimal_places=6, blank=True, null=True)
    is_active = models.BooleanField(default=True)

    history = HistoricalRecords()

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def total_facilities(self):
        return self.facilities.filter(is_active=True).count()

    def total_projects(self):
        return self.projects.count()

# -------------------------
# Facility Model
# -------------------------
class Facility(models.Model):
    name = models.CharField(max_length=255, unique=True)
    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name="facilities", null=True, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    is_active = models.BooleanField(default=True)

    history = HistoricalRecords()

    def __str__(self):
        return f"{self.name} ({self.district.name if self.district else 'No District'})"

    def location_tuple(self):
        return (float(self.latitude), float(self.longitude))

    def detect_district(self):
        return District.objects.filter(
            min_latitude__lte=self.latitude,
            max_latitude__gte=self.latitude,
            min_longitude__lte=self.longitude,
            max_longitude__gte=self.longitude
        ).first()

    def save(self, *args, **kwargs):
        detected_district = self.detect_district()
        if detected_district and self.district != detected_district:
            self.district = detected_district
        super().save(*args, **kwargs)

# -------------------------
# Donor Model
# -------------------------
class Donor(models.Model):
    name = models.CharField(max_length=255, unique=True)
    contact_email = models.EmailField(blank=True, null=True)
    phone = models.CharField(max_length=50, blank=True, null=True)
    facilities = models.ManyToManyField(Facility, blank=True, related_name='donors')

    history = HistoricalRecords()

    def __str__(self):
        return self.name

    def funded_projects(self):
        return self.projects_from_form.all() if hasattr(self, 'projects_from_form') else []

# -------------------------
# Project Model + Manager
# -------------------------
class ProjectManager(models.Manager):
    def active(self):
        return self.filter(is_active=True)

class Project(models.Model):
    name = models.CharField(max_length=200, unique=True)
    description = models.TextField(blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    main_donor = models.ForeignKey(Donor, on_delete=models.SET_NULL, null=True, blank=True, related_name="main_projects")
    donors = models.ManyToManyField(Donor, related_name="projects", blank=True)
    facilities = models.ManyToManyField(Facility, related_name="projects", blank=True)
    districts = models.ManyToManyField(District, related_name="projects", blank=True, editable=False)
    coordinator = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='coordinated_projects')
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='created_projects')

    objects = models.Manager()
    active_objects = ProjectManager()
    history = HistoricalRecords()

    def __str__(self):
        return self.name

    def coordinator_first_name(self):
        return self.coordinator.first_name if self.coordinator else "No coordinator assigned"

    def status(self):
        today = datetime.date.today()
        if self.end_date and self.end_date < today:
            return "Completed"
        elif self.start_date and self.start_date > today:
            return "Upcoming"
        elif self.end_date and (self.end_date - today).days <= 30:
            return "Ending Soon"
        return "Active"

    def total_facilities(self):
        return self.facilities.filter(is_active=True).count()

    def total_districts(self):
        return self.districts.filter(is_active=True).count()

    @property
    def districts_list(self):
        return District.objects.filter(facilities__projects=self, is_active=True).distinct()

    def display_districts(self):
        names = [d.name for d in self.districts_list if d.name]
        return ", ".join(names) if names else "—"
    display_districts.short_description = "Linked Districts"

Project.add_to_class(
    "projects_from_form",
    models.ManyToManyField(Donor, related_name="projects_from_form", blank=True)
)

# -------------------------
# Indicator Model + Manager
# -------------------------
class IndicatorManager(models.Manager):
    def active(self):
        return self.filter(is_active=True, project__is_active=True)

class Indicator(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='indicators')
    name = models.CharField(max_length=200)
    unit = models.CharField(max_length=50, default='count')
    is_kpi = models.BooleanField(default=False)
    current_value = models.IntegerField(default=0)
    progress = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True)

    objects = models.Manager()
    active_objects = IndicatorManager()
    history = HistoricalRecords()

    class Meta:
        unique_together = ('project', 'name')

    def __str__(self):
        return f"{self.project.name} - {self.name}"

    def update_progress(self):
        if not self.is_active or not self.project.is_active:
            return
        current_year = datetime.date.today().year
        target_obj = self.targets.filter(year=current_year).first()
        target_value = target_obj.value if target_obj else 0
        actual_total = self.entries.filter(year=current_year).aggregate(total=Sum("value"))["total"] or 0
        self.current_value = actual_total
        self.progress = int(round((actual_total / target_value) * 100)) if target_value > 0 else 0
        self.save(update_fields=["current_value", "progress"])

# -------------------------
# Indicator Target
# -------------------------
class IndicatorTarget(models.Model):
    indicator = models.ForeignKey(Indicator, on_delete=models.CASCADE, related_name='targets')
    year = models.IntegerField()
    value = models.IntegerField()

    class Meta:
        unique_together = ('indicator', 'year')
        ordering = ['year']

    def __str__(self):
        return f"{self.indicator.name} - {self.year}: {self.value}"

    def clean(self):
        if self.value is None:
            raise ValidationError({'value': "Target value cannot be empty."})
        if not isinstance(self.value, int):
            raise ValidationError({'value': "Target value must be a whole number."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

# -------------------------
# Monthly Entry
# -------------------------
class MonthlyEntry(models.Model):
    indicator = models.ForeignKey(Indicator, on_delete=models.CASCADE, related_name='entries')
    year = models.IntegerField()
    month = models.IntegerField()
    value = models.IntegerField(default=0)
    notes = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        if self.value is None:
            raise ValidationError({'value': "KPI value cannot be empty."})
        if not isinstance(self.value, int):
            raise ValidationError({'value': "KPI value must be a whole number."})
        if not (1 <= self.month <= 12):
            raise ValidationError({'month': "Month must be between 1 and 12."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

# -------------------------
# Report
# -------------------------
class Report(models.Model):
    title = models.CharField(max_length=255)
    description = models.TextField()
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.title} by {self.user.username}"

# -------------------------
# Signals for auto-updating districts on facility/project changes
# -------------------------
@receiver(m2m_changed, sender=Project.facilities.through)
def update_project_districts(sender, instance, action, **kwargs):
    if action in ['post_add', 'post_remove', 'post_clear']:
        districts = District.objects.filter(facilities__projects=instance, is_active=True).distinct()
        instance.districts.set(districts)

@receiver(post_save, sender=Facility)
def update_related_projects_on_facility_save(sender, instance, **kwargs):
    related_projects = instance.projects.all()
    for project in related_projects:
        districts = District.objects.filter(facilities__projects=project, is_active=True).distinct()
        project.districts.set(districts)

@receiver(post_save, sender=MonthlyEntry)
def handle_monthly_entry_save(sender, instance, created, **kwargs):
    if instance.indicator.is_active and instance.indicator.project.is_active:
        instance.indicator.update_progress()
    if created and instance.indicator.is_active and instance.indicator.project.is_active:
        users = User.objects.all()
        recipient_list = [user.email for user in users if user.email]
        subject = f"New Data Entry Saved for {instance.indicator.project.name}"
        message = (
            f"Hello,\n\nA new data entry has been saved by "
            f"{instance.created_by.username if instance.created_by else 'a user'} "
            f"for the project '{instance.indicator.project.name}' and indicator '{instance.indicator.name}'.\n\n"
            f"Value: {instance.value}\nMonth: {instance.month}/{instance.year}\nNotes: {instance.notes}"
        )
        try:
            send_email_alert(subject, message, recipient_list)
        except Exception as e:
            print(f"[Warning] Failed to send email alert: {e}")

# -------------------------
# Utility: Pre-populate existing facilities
# -------------------------
def assign_existing_facilities_to_districts():
    for facility in Facility.objects.filter(district__isnull=True):
        district = facility.detect_district()
        if district:
            facility.district = district
            facility.save()

# Proxy Model for Management Report Admin
class ManagementReportProxy(Report):
    """
    Proxy model to display Management Report page in admin.
    No database table created.
    """
    class Meta:
        proxy = True
        verbose_name = "Management Report"
        verbose_name_plural = "Management Reports"

# core/models.py
class IndicatorUnitProxy(Indicator):
    class Meta:
        proxy = True
        verbose_name = "Unit"
        verbose_name_plural = "Units"


class Proposal(models.Model):
    # -------------------------
    # Choices
    # -------------------------
    STATUS_CHOICES = [
        ("Not started", "Not started"),
        ("In Progress", "In Progress"),
        ("Submitted Application", "Submitted Application"),
        ("Skipped", "Skipped"),
        ("Awarded", "Awarded"),
        ("Rejected", "Rejected"),
        ("In Review", "In Review"),
    ]

    TYPE_CHOICES = [
        ("Grant", "Grant"),
        ("Fellowship", "Fellowship"),
        ("Consultancy", "Consultancy"),
        ("Conference/Meeting", "Conference/Meeting"),
        ("Investment", "Investment"),
        ("Award", "Award"),
        ("Donation in Kind", "Donation in Kind"),
    ]

    NEXT_YEAR_CHOICES = [
        ("Yes", "Yes"),
        ("No", "No"),
        ("Not Sure", "Not Sure"),
    ]

    # -------------------------
    # Fields
    # -------------------------
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default="Not started")
    team_lead = models.ForeignKey(
        User, on_delete=models.SET_NULL, blank=True, null=True, related_name="proposals"
    )
    team_lead_name_str = models.CharField(max_length=100, blank=True)  # For backward-compatible templates
    type_of_application = models.CharField(max_length=50, choices=TYPE_CHOICES, blank=True, null=True)
    thematic_focus = models.CharField(max_length=200, blank=True, null=True)
    project_title = models.CharField(max_length=200)
    link_to_call = models.URLField(blank=True, null=True)
    link_to_google_drive = models.URLField(blank=True, null=True)
    amount = models.PositiveIntegerField(blank=True, null=True)
    funder = models.CharField(max_length=200, blank=True, null=True)
    start_date = models.DateField(blank=True, null=True)
    due_on = models.DateField(blank=True, null=True)
    available_next_year = models.CharField(max_length=20, choices=NEXT_YEAR_CHOICES, blank=True, null=True)
    feedback = models.CharField(max_length=300, blank=True, null=True)
    feedback_date = models.DateField(blank=True, null=True)

    # -------------------------
    # Timestamps
    # -------------------------
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # -------------------------
    # Meta
    # -------------------------
    class Meta:
        ordering = ["-due_on", "-start_date"]

    # -------------------------
    # Save override
    # -------------------------
    def save(self, *args, **kwargs):
        """
        Automatically store the full name for backward compatibility with templates.
        """
        if self.team_lead:
            self.team_lead_name_str = f"{self.team_lead.first_name} {self.team_lead.last_name}"
        else:
            self.team_lead_name_str = ""
        super().save(*args, **kwargs)

    # -------------------------
    # String representation
    # -------------------------
    def __str__(self):
        return f"{self.project_title} ({self.status})"

class Story(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="stories")
    coordinator = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    donor = models.ForeignKey(Donor, on_delete=models.SET_NULL, null=True, blank=True)
    facility = models.ForeignKey(Facility, on_delete=models.SET_NULL, null=True, blank=True)
    district = models.ForeignKey(District, on_delete=models.SET_NULL, null=True, blank=True)
    title = models.CharField(max_length=200)
    quote = models.CharField(max_length=300, blank=True)
    full_story = models.TextField()
    photo = models.ImageField(upload_to="story_photos/", blank=True, null=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="stories_created")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="stories_updated")
    updated_at = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True)  # Optional: to filter outdated stories

    def __str__(self):
        return self.title

    @property
    def created_by_full_name(self):
        if self.created_by:
            return f"{self.created_by.first_name} {self.created_by.last_name}"
        return "Unknown"

    @property
    def updated_by_full_name(self):
        if self.updated_by:
            return f"{self.updated_by.first_name} {self.updated_by.last_name}"
        return "N/A"
