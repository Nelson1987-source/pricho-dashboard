from django import forms
from django.utils import timezone
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from datetime import date
from .models import Project, Indicator, IndicatorTarget, Donor, Facility, District, Story
from django.db.models import Q



# -----------------------------
# Project Form (FINAL + Auto-fill & Validation)
# -----------------------------
class ProjectForm(forms.ModelForm):
    donors = forms.ModelMultipleChoiceField(
        queryset=Donor.objects.all().order_by('name'),
        required=False,
        widget=forms.SelectMultiple(attrs={'class': 'form-control', 'size': 6}),
        help_text='Select one or more donors for this project (use Ctrl/Cmd to select multiple).'
    )

    coordinator = forms.ModelChoiceField(
        queryset=User.objects.filter(is_active=True).order_by('username'),
        required=False,
        empty_label="Select Coordinator",
        widget=forms.Select(attrs={'class': 'form-control'}),
        help_text="Assign a project coordinator."
    )

    class Meta:
        model = Project
        fields = [
            "name", "description", "start_date", "end_date",
            "main_donor", "donors", "is_active", "facilities", "coordinator"
        ]
        widgets = {
            "name": forms.TextInput(attrs={
                "class": "form-control", "placeholder": "Enter project name"
            }),
            "description": forms.Textarea(attrs={
                "class": "form-control", "rows": 3, "placeholder": "Enter project description"
            }),
            "start_date": forms.DateInput(
                attrs={"class": "form-control", "type": "date"},
                format='%Y-%m-%d'
            ),
            "end_date": forms.DateInput(
                attrs={"class": "form-control", "type": "date"},
                format='%Y-%m-%d'
            ),
            "main_donor": forms.Select(attrs={"class": "form-control"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "facilities": forms.SelectMultiple(attrs={"class": "form-control", "size": 6}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Querysets for dropdowns
        self.fields['main_donor'].queryset = Donor.objects.all().order_by('name')
        self.fields['facilities'].queryset = Facility.objects.all().order_by('name')

        # Coordinator queryset includes current coordinator even if inactive
        if self.instance and self.instance.pk:
            current_coordinator = self.instance.coordinator
            if current_coordinator:
                self.fields['coordinator'].queryset = User.objects.filter(
                    Q(is_active=True) | Q(pk=current_coordinator.pk)
                ).order_by('username')
            else:
                self.fields['coordinator'].queryset = User.objects.filter(is_active=True).order_by('username')

            # Format dates for display
            if self.instance.start_date:
                self.initial['start_date'] = self.instance.start_date.strftime('%Y-%m-%d')
            if self.instance.end_date:
                self.initial['end_date'] = self.instance.end_date.strftime('%Y-%m-%d')

            # Initial values for M2M fields
            self.fields['donors'].initial = self.instance.donors.all()
            self.fields['coordinator'].initial = current_coordinator
        else:
            # New project: auto-fill start_date with today
            self.initial.setdefault('start_date', date.today().strftime('%Y-%m-%d'))

    def clean(self):
        cleaned_data = super().clean()
        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")

        if start_date and end_date and end_date < start_date:
            raise ValidationError("End date cannot be before start date.")

        return cleaned_data






# -----------------------------
# Indicator Form (with Target + Year selection)
# -----------------------------
class IndicatorForm(forms.ModelForm):
    target = forms.IntegerField(
        required=False,
        min_value=0,
        label="Annual Target",
        widget=forms.NumberInput(attrs={"class": "form-control", "step": "1"}),
        error_messages={"invalid": "Target value must be a whole number."},
    )

    year = forms.ChoiceField(
        label="Year",
        choices=[(y, y) for y in range(timezone.now().year, timezone.now().year + 6)],
        widget=forms.Select(attrs={"class": "form-control"}),
    )

    class Meta:
        model = Indicator
        fields = ["name", "unit", "is_kpi", "is_active", "target", "year"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "unit": forms.TextInput(attrs={"class": "form-control"}),
            "is_kpi": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current_year = timezone.now().year
        self.fields["year"].initial = current_year
        if self.instance and self.instance.pk:
            selected_year = self.initial.get("year", current_year)
            target_obj = self.instance.targets.filter(year=selected_year).first()
            if target_obj:
                self.fields["target"].initial = target_obj.value

    def clean_target(self):
        value = self.cleaned_data.get("target")
        if value is not None and not isinstance(value, int):
            raise forms.ValidationError("Target value must be a whole number.")
        return value

    def save(self, commit=True):
        indicator = super().save(commit=False)
        if commit:
            indicator.save()
        target_val = self.cleaned_data.get("target")
        selected_year = int(self.cleaned_data.get("year"))
        if target_val is not None and indicator.pk:
            IndicatorTarget.objects.update_or_create(
                indicator=indicator,
                year=selected_year,
                defaults={"value": target_val},
            )
        return indicator

# -----------------------------
# Indicator Target Form
# -----------------------------
class IndicatorTargetForm(forms.ModelForm):
    class Meta:
        model = IndicatorTarget
        fields = ["indicator", "year", "value"]
        widgets = {
            "indicator": forms.Select(attrs={"class": "form-control"}),
            "year": forms.NumberInput(attrs={"class": "form-control", "step": "1"}),
            "value": forms.NumberInput(attrs={"class": "form-control", "step": "1"}),
        }

    def clean_value(self):
        value = self.cleaned_data.get("value")
        if value is None:
            raise forms.ValidationError("Value cannot be empty.")
        if not isinstance(value, int):
            raise forms.ValidationError("Value must be a whole number.")
        return value

# -----------------------------
# Donor Form (Updated)
# -----------------------------
class DonorForm(forms.ModelForm):
    projects_from_form = forms.ModelMultipleChoiceField(
        queryset=Project.objects.all().order_by('name'),  # include all projects
        required=False,
        widget=forms.SelectMultiple(attrs={'class': 'form-select', 'size': 6}),
        label="Projects Funded",
        help_text="Select the projects funded by this donor (use Ctrl/Cmd to select multiple)."
    )

    facilities = forms.ModelMultipleChoiceField(
        queryset=Facility.objects.all().order_by('name'),
        required=False,
        widget=forms.SelectMultiple(attrs={'class': 'form-select', 'size': 6}),
        label="Linked Facilities",
        help_text="Select the facilities linked to this donor (use Ctrl/Cmd to select multiple)."
    )

    class Meta:
        model = Donor
        fields = ['name', 'contact_email', 'phone', 'projects_from_form', 'facilities']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Donor Name', 'required': True}),
            'contact_email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'Email'}),
            'phone': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Phone'}),
        }

    def clean_name(self):
        name = self.cleaned_data.get('name')
        if Donor.objects.filter(name=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("A donor with this name already exists.")
        return name

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if self.instance and self.instance.pk:
            # Pre-select projects the donor already supports
            self.fields['projects_from_form'].initial = self.instance.projects_from_form.all()
            self.fields['facilities'].initial = self.instance.facilities.all()


# -----------------------------
# Facility Form (for Facilities Map)
# -----------------------------
class FacilityForm(forms.ModelForm):
    projects = forms.ModelMultipleChoiceField(
        queryset=Project.objects.filter(is_active=True),
        required=False,
        widget=forms.SelectMultiple(attrs={'class': 'form-control', 'size': 6}),
        help_text='Select one or more projects linked to this facility.'
    )

    class Meta:
        model = Facility
        fields = ['name', 'latitude', 'longitude', 'projects']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Facility Name'}),
            'latitude': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.000001', 'placeholder': 'Latitude'}),
            'longitude': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.000001', 'placeholder': 'Longitude'}),
        }

# -----------------------------
# Management Report Form (Fully Updated)
# -----------------------------
class ManagementReportForm(forms.Form):
    month_choices = [(i, timezone.datetime(2000, i, 1).strftime("%B")) for i in range(1, 13)]
    current_year = timezone.now().year
    year_choices = [(y, y) for y in range(current_year - 5, current_year + 2)]

    month = forms.ChoiceField(
        choices=month_choices,
        label="Month",
        required=True,
        initial=timezone.now().month,
        widget=forms.Select(attrs={"class": "form-select"})
    )

    year = forms.ChoiceField(
        choices=year_choices,
        label="Year",
        required=True,
        initial=timezone.now().year,
        widget=forms.Select(attrs={"class": "form-select"})
    )

    recipients = forms.ModelMultipleChoiceField(
        queryset=User.objects.filter(is_active=True).order_by('username'),
        required=False,
        label="Select Users from System",
        widget=forms.SelectMultiple(attrs={"class": "form-select", "size": 6}),
        help_text="Hold Ctrl/Cmd to select multiple users."
    )

    extra_emails = forms.CharField(
        required=False,
        label="Additional Emails",
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "Type comma-separated emails (e.g. ceo@org.com, cfo@org.com)"
        }),
        help_text="Optional: Type additional email addresses separated by commas."
    )

    subject = forms.CharField(
        max_length=255,
        initial="System Performance Summary",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Email Subject"})
    )

    message = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 6,
                                     "placeholder": "Write the summary message or leave blank for auto-generated content."}),
        help_text="You can leave this blank if you want the system to generate a performance summary."
    )

# -----------------------------
# Beneficiary Story Form
# -----------------------------

class StoryForm(forms.ModelForm):
    project = forms.ModelChoiceField(
        queryset=Project.objects.filter(is_active=True).order_by('name'),
        label="Project",
        widget=forms.Select(attrs={'class': 'form-control'}),
        required=True
    )

    coordinator = forms.ModelChoiceField(
        queryset=User.objects.filter(is_active=True).order_by('first_name', 'last_name'),
        label="Coordinator",
        widget=forms.Select(attrs={'class': 'form-control'}),
        required=False,
        help_text="Optional: Assign a coordinator for this story."
    )

    donor = forms.ModelChoiceField(
        queryset=Donor.objects.all().order_by('name'),
        label="Donor",
        widget=forms.Select(attrs={'class': 'form-control'}),
        required=False
    )

    facility = forms.ModelChoiceField(
        queryset=Facility.objects.all().order_by('name'),
        label="Facility",
        widget=forms.Select(attrs={'class': 'form-control'}),
        required=False
    )

    district = forms.ModelChoiceField(
        queryset=District.objects.filter(is_active=True).order_by('name'),
        label="District",
        widget=forms.Select(attrs={'class': 'form-control'}),
        required=False
    )

    title = forms.CharField(
        label="Story Title",
        max_length=255,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter a short, descriptive title'})
    )

    full_story = forms.CharField(
        label="Story Content",
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 6,
            'placeholder': 'Write the full story here in paragraphs...'
        }),
        help_text="Include key details: what happened, who benefited, and the impact."
    )

    class Meta:
        model = Story
        fields = ['project', 'coordinator', 'donor', 'facility', 'district', 'title', 'full_story']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Display full name in coordinator dropdown
        self.fields['coordinator'].label_from_instance = lambda obj: f"{obj.first_name} {obj.last_name}"

        # Pre-fill coordinator if instance has a project with a coordinator
        if getattr(self.instance, 'project', None) and getattr(self.instance.project, 'coordinator', None):
            self.fields['coordinator'].initial = self.instance.project.coordinator


