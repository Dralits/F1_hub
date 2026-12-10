"""file provenance

Revision ID: 004
Revises: 003
Create Date: 2026-12-10 12:00:00.000000

Adds the provenance of the files of a dataset built from files of other
published datasets: the source file, and the source dataset with its title and
DOI at the time it was built.

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "file_provenance",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("file_id", sa.Integer(), nullable=False),
        sa.Column("source_file_id", sa.Integer(), nullable=True),
        sa.Column("source_file_name", sa.String(length=120), nullable=False),
        sa.Column("source_dataset_id", sa.Integer(), nullable=True),
        sa.Column("source_dataset_title", sa.String(length=120), nullable=False),
        sa.Column("source_dataset_doi", sa.String(length=120), nullable=False),
        sa.ForeignKeyConstraint(["file_id"], ["file.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_file_id"], ["file.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["source_dataset_id"], ["data_set.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("file_id"),
    )


def downgrade():
    op.drop_table("file_provenance")
