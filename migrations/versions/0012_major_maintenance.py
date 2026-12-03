"""major maintenance projects

Revision ID: 0012
Revises: 0011

A separate table for major maintenance (overhauls, replacements, refurbishments), kept apart from
routine preventive maintenance. No status and no budget: the dates decide the phase.
"""
from alembic import op
import sqlalchemy as sa

revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade():
    if sa.inspect(op.get_bind()).has_table('major_maintenance'):
        return
    op.create_table(
        'major_maintenance',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('ref', sa.String(32), nullable=False, unique=True),
        sa.Column('title', sa.String(), nullable=False),
        sa.Column('scope', sa.Text(), nullable=True),
        sa.Column('contractor', sa.String(), nullable=True),
        sa.Column('building_id', sa.Integer(), sa.ForeignKey('buildings.id'), nullable=True),
        sa.Column('starts_at', sa.DateTime(), nullable=False),
        sa.Column('ends_at', sa.DateTime(), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('assigned_member_id', sa.Integer(), sa.ForeignKey('bot_members.id'), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_major_maintenance_starts_at', 'major_maintenance', ['starts_at'])
    op.create_index('ix_major_maintenance_assigned_member_id', 'major_maintenance', ['assigned_member_id'])


def downgrade():
    op.drop_table('major_maintenance')
