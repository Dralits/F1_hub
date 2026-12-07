"""f1 dataset

Revision ID: 003
Revises: 002
Create Date: 2026-12-07 13:00:00.000000

Adds the joined child table of BaseDataset for Formula 1 datasets
(``dataset_type = 'f1'``), with the metrics computed from their CSV files.

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "f1_dataset",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("seasons", sa.JSON(), nullable=False),
        sa.Column("circuits", sa.JSON(), nullable=False),
        sa.Column("countries", sa.JSON(), nullable=False),
        sa.Column("drivers", sa.JSON(), nullable=False),
        sa.Column("teams", sa.JSON(), nullable=False),
        sa.Column("winners", sa.JSON(), nullable=False),
        sa.Column("grand_prix_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_laps", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("has_rain", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("has_night_race", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("has_safety_car", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("has_red_flag", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("race_summaries", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["id"], ["data_set.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade():
    # Without this table, data_set rows of type 'f1' would map to no class and
    # break every query on datasets. Refuse rather than delete user data.
    f1_datasets = op.get_bind().execute(sa.text("SELECT COUNT(*) FROM data_set WHERE dataset_type = 'f1'")).scalar()
    if f1_datasets:
        raise RuntimeError(f"Cannot downgrade: delete the {f1_datasets} F1 dataset(s) first.")
    op.drop_table("f1_dataset")
