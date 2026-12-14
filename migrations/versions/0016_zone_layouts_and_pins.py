"""Zone layout images and pins

Revision ID: 0016
Revises: 0015

* zone_layouts: one layout image per landscaping zone (1-4), stored in the database.
* landscape_pins: pins dropped on a layout (x, y as fractions of the image), optionally tied to an area and a scheduled item.
"""
from alembic import op
import sqlalchemy as sa

revision = '0016'
down_revision = '0015'
branch_labels = None
depends_on = None


def upgrade():
    insp = sa.inspect(op.get_bind())
    if not insp.has_table('zone_layouts'):
        op.create_table(
            'zone_layouts',
            sa.Column('zone', sa.Integer(), primary_key=True),
            sa.Column('image', sa.LargeBinary(), nullable=False),
            sa.Column('mime', sa.String(32), nullable=False),
            sa.Column('filename', sa.String(200), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint('zone BETWEEN 1 AND 4', name='ck_zone_layout_zone'),
        )
    if not insp.has_table('landscape_pins'):
        op.create_table(
            'landscape_pins',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('zone', sa.Integer(), nullable=False),
            sa.Column('x', sa.Float(), nullable=False),
            sa.Column('y', sa.Float(), nullable=False),
            sa.Column('label', sa.String(120), nullable=False),
            sa.Column('note', sa.String(), nullable=True),
            sa.Column('area_id', sa.Integer(), sa.ForeignKey('landscape_areas.id', ondelete='SET NULL'), nullable=True),
            sa.Column('job_id', sa.Integer(), sa.ForeignKey('maintenance_jobs.id', ondelete='SET NULL'), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint('zone BETWEEN 1 AND 4', name='ck_pin_zone'),
            sa.CheckConstraint('x BETWEEN 0 AND 1 AND y BETWEEN 0 AND 1', name='ck_pin_position'),
        )
        op.create_index('ix_landscape_pins_zone', 'landscape_pins', ['zone'])


def downgrade():
    insp = sa.inspect(op.get_bind())
    for table in ('landscape_pins', 'zone_layouts'):
        if insp.has_table(table):
            op.drop_table(table)
