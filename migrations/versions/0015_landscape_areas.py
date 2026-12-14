"""Landscaping areas and their monthly visits

Revision ID: 0015
Revises: 0014

* landscape_areas: the areas of the landscaping contract (zone, name, tasks, which week of the month).
* maintenance_jobs.landscape_area_id: the area a monthly visit belongs to.
"""
from alembic import op
import sqlalchemy as sa

revision = '0015'
down_revision = '0014'
branch_labels = None
depends_on = None


def upgrade():
    insp = sa.inspect(op.get_bind())
    if not insp.has_table('landscape_areas'):
        op.create_table(
            'landscape_areas',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('zone', sa.Integer(), nullable=False),
            sa.Column('name', sa.String(120), nullable=False),
            sa.Column('tasks', sa.String(), nullable=True),
            sa.Column('week', sa.Integer(), nullable=False, server_default='1'),
            sa.Column('sort_order', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint('zone', 'name', name='uq_landscape_area_zone_name'),
            sa.CheckConstraint('zone BETWEEN 1 AND 4', name='ck_landscape_area_zone'),
            sa.CheckConstraint('week BETWEEN 1 AND 5', name='ck_landscape_area_week'),
        )
    if 'landscape_area_id' not in {c['name'] for c in insp.get_columns('maintenance_jobs')}:
        op.add_column('maintenance_jobs', sa.Column('landscape_area_id', sa.Integer(), nullable=True))
        op.create_foreign_key('fk_jobs_landscape_area', 'maintenance_jobs', 'landscape_areas',
                              ['landscape_area_id'], ['id'], ondelete='SET NULL')


def downgrade():
    insp = sa.inspect(op.get_bind())
    if 'landscape_area_id' in {c['name'] for c in insp.get_columns('maintenance_jobs')}:
        op.drop_constraint('fk_jobs_landscape_area', 'maintenance_jobs', type_='foreignkey')
        op.drop_column('maintenance_jobs', 'landscape_area_id')
    if insp.has_table('landscape_areas'):
        op.drop_table('landscape_areas')
