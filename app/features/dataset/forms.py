from flask_wtf import FlaskForm
from wtforms import (
    FieldList,
    FormField,
    MultipleFileField,
    SelectField,
    SelectMultipleField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import URL, DataRequired, Optional
from wtforms.widgets import CheckboxInput, ListWidget

from app.features.dataset.models import PublicationType


class AuthorForm(FlaskForm):
    name = StringField("Name", validators=[DataRequired()])
    affiliation = StringField("Affiliation")
    orcid = StringField("ORCID")
    gnd = StringField("GND")

    class Meta:
        csrf = False

    def get_author(self):
        return {
            "name": self.name.data,
            "affiliation": self.affiliation.data,
            "orcid": self.orcid.data,
        }


class BaseDatasetForm(FlaskForm):
    title = StringField("Title", validators=[DataRequired()])
    desc = TextAreaField("Description", validators=[DataRequired()])
    publication_type = SelectField(
        "Publication type",
        choices=[(pt.value, pt.name.replace("_", " ").title()) for pt in PublicationType],
        validators=[DataRequired()],
    )
    publication_doi = StringField("Publication DOI", validators=[Optional(), URL()])
    dataset_doi = StringField("Dataset DOI", validators=[Optional(), URL()])
    tags = StringField("Tags (separated by commas)")
    authors = FieldList(FormField(AuthorForm))

    submit = SubmitField("Submit")

    def get_dsmetadata(self):
        publication_type_converted = self.convert_publication_type(self.publication_type.data)

        return {
            "title": self.title.data,
            "description": self.desc.data,
            "publication_type": publication_type_converted,
            "publication_doi": self.publication_doi.data,
            "dataset_doi": self.dataset_doi.data,
            "tags": self.tags.data,
        }

    def convert_publication_type(self, value):
        for pt in PublicationType:
            if pt.value == value:
                return pt.name
        return "NONE"

    def get_authors(self):
        return [author.get_author() for author in self.authors]


class FeatureModelForm(FlaskForm):
    uvl_filename = StringField("UVL Filename", validators=[DataRequired()])
    title = StringField("Title", validators=[Optional()])
    desc = TextAreaField("Description", validators=[Optional()])
    publication_type = SelectField(
        "Publication type",
        choices=[(pt.value, pt.name.replace("_", " ").title()) for pt in PublicationType],
        validators=[Optional()],
    )
    publication_doi = StringField("Publication DOI", validators=[Optional(), URL()])
    tags = StringField("Tags (separated by commas)")
    version = StringField("UVL Version")
    authors = FieldList(FormField(AuthorForm))

    class Meta:
        csrf = False

    def get_authors(self):
        return [author.get_author() for author in self.authors]

    def get_fmmetadata(self):
        return {
            "uvl_filename": self.uvl_filename.data,
            "title": self.title.data,
            "description": self.desc.data,
            "publication_type": self.publication_type.data,
            "publication_doi": self.publication_doi.data,
            "tags": self.tags.data,
            "uvl_version": self.version.data,
        }


class DataSetForm(BaseDatasetForm):
    feature_models = FieldList(FormField(FeatureModelForm), min_entries=1)

    def get_feature_models(self):
        return [fm.get_feature_model() for fm in self.feature_models]


UVLDatasetForm = DataSetForm


class DataSetEditForm(BaseDatasetForm):
    """Edits a published dataset of any type: its metadata, and which files it holds.

    The dataset DOI is Zenodo's to give, and authors cannot be edited yet, so
    both fields of the upload form are left out.
    """

    dataset_doi = None
    authors = None

    remove_files = SelectMultipleField(
        "Remove",
        coerce=int,
        choices=[],
        widget=ListWidget(prefix_label=False),
        option_widget=CheckboxInput(),
    )
    new_files = MultipleFileField("Add files")
    submit = SubmitField("Save changes")

    @classmethod
    def for_dataset(cls, dataset):
        """The form, filled with the dataset's current metadata and offering its files for removal."""
        meta = dataset.ds_meta_data
        form = cls(
            data={
                "title": meta.title,
                "desc": meta.description,
                "publication_type": meta.publication_type.value,
                "publication_doi": meta.publication_doi,
                "tags": meta.tags,
            }
        )
        form.remove_files.choices = [(hubfile.id, hubfile.name) for hubfile in dataset.files()]
        form.new_files.label.text = f"Add {dataset.get_dataset_type_label()} files"
        return form

    def get_dsmetadata(self):
        return {
            "title": self.title.data,
            "description": self.desc.data,
            "publication_type": PublicationType[self.convert_publication_type(self.publication_type.data)],
            "publication_doi": self.publication_doi.data or None,
            "tags": self.tags.data or None,
        }

    def get_new_files(self):
        # A file input left empty still sends one part, with no filename.
        return [upload for upload in (self.new_files.data or []) if upload and upload.filename]


class DataSetBuildForm(BaseDatasetForm):
    """The metadata of a dataset built from the files the user selected in published datasets.

    As in an edit, the dataset DOI is Zenodo's to give, and the only author is
    the user who builds it.
    """

    dataset_doi = None
    authors = None

    submit = SubmitField("Create dataset")

    def get_dsmetadata(self):
        return {
            "title": self.title.data,
            "description": self.desc.data,
            "publication_type": PublicationType[self.convert_publication_type(self.publication_type.data)],
            "publication_doi": self.publication_doi.data or None,
            "tags": self.tags.data or None,
        }
