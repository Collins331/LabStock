from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.db.models import Q

from .models import (
    ContactInquiry,
    Item,
    Location,
    Lot,
    Membership,
    OpenedContainer,
    Organization,
    StaffInvitation,
    StockCount,
    StockCountLine,
    Supplier,
)


class ContactInquiryForm(forms.ModelForm):
    website = forms.CharField(required=False)

    class Meta:
        model = ContactInquiry
        fields = ["name", "email", "lab_name", "message"]
        labels = {"lab_name": "Lab or organization"}
        widgets = {
            "name": forms.TextInput(attrs={"autocomplete": "name"}),
            "email": forms.EmailInput(attrs={"autocomplete": "email"}),
            "lab_name": forms.TextInput(attrs={"autocomplete": "organization"}),
            "message": forms.Textarea(attrs={"rows": 4}),
        }


class StyledFieldsMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field.widget, forms.Textarea):
                field.widget.attrs.update({"class": "textarea", "rows": 3})
            elif not isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs.setdefault("class", "input")


class StyledAuthenticationForm(StyledFieldsMixin, AuthenticationForm):
    pass


class WorkspaceSettingsForm(StyledFieldsMixin, forms.Form):
    name = forms.CharField(max_length=200, label="Workspace name")
    theme = forms.ChoiceField(choices=Organization.Theme.choices)
    expiry_warning_days = forms.IntegerField(min_value=1, max_value=3650)

    def __init__(self, organization, can_administer, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not can_administer:
            del self.fields["name"], self.fields["theme"]
        self.initial = {name: getattr(organization, name) for name in self.fields}


class StaffInvitationForm(StyledFieldsMixin, forms.ModelForm):
    class Meta:
        model = StaffInvitation
        fields = ["email", "role"]


class InvitedAccountForm(StyledFieldsMixin, UserCreationForm):
    pass


class MembershipForm(StyledFieldsMixin, forms.ModelForm):
    class Meta:
        model = Membership
        fields = ["role", "is_active"]
        labels = {"is_active": "Workspace access is active"}


class CatalogForm(StyledFieldsMixin, forms.ModelForm):
    def __init__(self, organization, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.organization = organization

    def clean_name(self):
        name = self.cleaned_data["name"]
        duplicates = self.Meta.model.objects.filter(
            organization=self.instance.organization, name=name
        ).exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise forms.ValidationError("This name already exists in this workspace.")
        return name


class ItemForm(CatalogForm):
    class Meta:
        model = Item
        fields = [
            "name", "sku", "category", "unit", "minimum_level", "default_location",
            "preferred_supplier", "open_expiry_days", "open_expiry_rule_source",
            "notes", "is_active",
        ]
        labels = {"open_expiry_days": "Days until expiry after opening"}

    def __init__(self, organization, *args, **kwargs):
        super().__init__(organization, *args, **kwargs)
        self.fields["default_location"].queryset = organization.locations.filter(
            Q(is_active=True) | Q(pk=self.instance.default_location_id)
        )
        self.fields["preferred_supplier"].queryset = organization.suppliers.all()
        if self.instance.pk:
            self.fields["unit"].disabled = True
            self.fields["unit"].help_text = "Stock quantities are recorded in this unit."

    def clean_minimum_level(self):
        value = self.cleaned_data["minimum_level"]
        if "minimum_level" in self.changed_data and value < 0:
            raise forms.ValidationError("Enter a minimum level of zero or higher.")
        return value

    def clean_open_expiry_days(self):
        days = self.cleaned_data["open_expiry_days"]
        if "open_expiry_days" in self.changed_data and days is not None and not 1 <= days <= 3650:
            raise forms.ValidationError("Enter between 1 and 3650 days.")
        return days


class LocationForm(CatalogForm):
    class Meta:
        model = Location
        fields = ["name", "code", "description", "is_active"]


class SupplierForm(CatalogForm):
    class Meta:
        model = Supplier
        fields = ["name", "contact_name", "phone", "email", "lead_time_days", "notes"]


class ReceiveForm(forms.Form):
    item = forms.ModelChoiceField(queryset=Item.objects.none())
    lot_number = forms.CharField(max_length=80)
    location = forms.ModelChoiceField(queryset=Location.objects.none())
    supplier = forms.ModelChoiceField(queryset=Supplier.objects.none(), required=False)
    quantity = forms.DecimalField(min_value=0.01, decimal_places=2, max_digits=12)
    manufacturer_expiry = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    reason = forms.CharField(max_length=255, initial="Goods received")
    reference = forms.CharField(max_length=80, required=False)
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, organization, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["item"].queryset = Item.objects.filter(
            organization=organization, is_active=True
        )
        self.fields["location"].queryset = Location.objects.filter(
            organization=organization, is_active=True
        )
        self.fields["supplier"].queryset = organization.suppliers.all()
        for name, field in self.fields.items():
            if name != "notes":
                field.widget.attrs.setdefault("class", "input")
            else:
                field.widget.attrs.setdefault("class", "textarea")


class IssueForm(forms.Form):
    SOURCE_LOT = "lot"
    SOURCE_OPENED = "opened"

    source_type = forms.ChoiceField(
        choices=[(SOURCE_LOT, "Sealed lot"), (SOURCE_OPENED, "Opened container")],
        widget=forms.RadioSelect,
        initial=SOURCE_LOT,
    )
    lot = forms.ModelChoiceField(queryset=Lot.objects.none(), required=False)
    opened_container = forms.ModelChoiceField(
        queryset=OpenedContainer.objects.none(), required=False
    )
    quantity = forms.DecimalField(min_value=0.01, decimal_places=2, max_digits=12)
    reason = forms.CharField(max_length=255, initial="Issued to bench")
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, organization, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["lot"].queryset = Lot.objects.filter(
            organization=organization, is_active=True, quantity_on_hand__gt=0
        ).select_related("item", "location")
        self.fields["opened_container"].queryset = OpenedContainer.objects.filter(
            organization=organization, is_active=True, quantity_remaining__gt=0
        ).select_related("item", "lot", "location")
        for name, field in self.fields.items():
            if name in {"notes"}:
                field.widget.attrs.setdefault("class", "textarea")
            elif name != "source_type":
                field.widget.attrs.setdefault("class", "input")

    def clean(self):
        cleaned = super().clean()
        source = cleaned.get("source_type")
        if source == self.SOURCE_LOT and not cleaned.get("lot"):
            self.add_error("lot", "Select a sealed lot.")
        if source == self.SOURCE_OPENED and not cleaned.get("opened_container"):
            self.add_error("opened_container", "Select an opened container.")
        return cleaned


class OpenContainerForm(forms.Form):
    lot = forms.ModelChoiceField(queryset=Lot.objects.none())
    quantity = forms.DecimalField(min_value=0.01, decimal_places=2, max_digits=12)
    container_label = forms.CharField(max_length=80)
    opened_on = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    expiry_rule_days = forms.IntegerField(
        required=False,
        min_value=1,
        help_text="Leave blank to use the item default.",
    )
    expiry_rule_source = forms.CharField(
        max_length=255,
        required=False,
        help_text="Leave blank to use the item default.",
    )
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, organization, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["lot"].queryset = Lot.objects.filter(
            organization=organization, is_active=True, quantity_on_hand__gt=0
        ).select_related("item", "location")
        for name, field in self.fields.items():
            if name == "notes":
                field.widget.attrs.setdefault("class", "textarea")
            else:
                field.widget.attrs.setdefault("class", "input")


class AdjustmentForm(forms.Form):
    SOURCE_LOT = "lot"
    SOURCE_OPENED = "opened"

    source_type = forms.ChoiceField(
        choices=[(SOURCE_LOT, "Sealed lot"), (SOURCE_OPENED, "Opened container")],
        widget=forms.RadioSelect,
        initial=SOURCE_LOT,
    )
    lot = forms.ModelChoiceField(queryset=Lot.objects.none(), required=False)
    opened_container = forms.ModelChoiceField(
        queryset=OpenedContainer.objects.none(), required=False
    )
    quantity_delta = forms.DecimalField(
        decimal_places=2,
        max_digits=12,
        help_text="Positive to increase, negative to decrease.",
    )
    reason = forms.CharField(max_length=255)
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, organization, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["lot"].queryset = Lot.objects.filter(
            organization=organization
        ).select_related("item", "location")
        self.fields["opened_container"].queryset = OpenedContainer.objects.filter(
            organization=organization
        ).select_related("item", "lot")
        for name, field in self.fields.items():
            if name == "notes":
                field.widget.attrs.setdefault("class", "textarea")
            elif name != "source_type":
                field.widget.attrs.setdefault("class", "input")

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("quantity_delta") == 0:
            self.add_error("quantity_delta", "Cannot be zero.")
        source = cleaned.get("source_type")
        if source == self.SOURCE_LOT and not cleaned.get("lot"):
            self.add_error("lot", "Select a sealed lot.")
        if source == self.SOURCE_OPENED and not cleaned.get("opened_container"):
            self.add_error("opened_container", "Select an opened container.")
        return cleaned


class StockCountForm(forms.ModelForm):
    class Meta:
        model = StockCount
        fields = ["location", "counted_on", "notes"]
        widgets = {
            "counted_on": forms.DateInput(attrs={"type": "date", "class": "input"}),
            "notes": forms.Textarea(attrs={"rows": 2, "class": "textarea"}),
            "location": forms.Select(attrs={"class": "input"}),
        }

    def __init__(self, organization, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["location"].queryset = Location.objects.filter(
            organization=organization, is_active=True
        )


class StockCountLineForm(forms.ModelForm):
    class Meta:
        model = StockCountLine
        fields = ["counted_quantity", "variance_reason"]
        widgets = {
            "counted_quantity": forms.NumberInput(attrs={"class": "input", "step": "0.01"}),
            "variance_reason": forms.TextInput(attrs={"class": "input"}),
        }
