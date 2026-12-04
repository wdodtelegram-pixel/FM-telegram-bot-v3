"""operations calendar, building aliases and schedule proposals

Revision ID: 0013
Revises: 0012

* operational_events: what WDOD itself is doing (events, closures). Maintenance is checked against it.
* building_aliases: other names for a building, to match calendar locations to buildings.
* schedule_proposals: a recommended new date for a maintenance item, awaiting WDOD's review.
"""
from alembic import op
import sqlalchemy as sa

revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None


def upgrade():
    insp = sa.inspect(op.get_bind())
    if not insp.has_table('building_aliases'):
        op.create_table(
            'building_aliases',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('building_id', sa.Integer(), sa.ForeignKey('buildings.id', ondelete='CASCADE'), nullable=False),
            sa.Column('alias', sa.String(), nullable=False),
        )
        op.create_index('uq_building_alias_lower', 'building_aliases', [sa.text('lower(alias)')], unique=True)
    if not insp.has_table('operational_events'):
        op.create_table(
            'operational_events',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('source', sa.String(16), nullable=False, server_default='manual'),
            sa.Column('external_id', sa.String(), nullable=True),
            sa.Column('title', sa.String(), nullable=False),
            sa.Column('starts_at', sa.DateTime(), nullable=False),
            sa.Column('ends_at', sa.DateTime(), nullable=False),
            sa.Column('location_text', sa.String(), nullable=True),
            sa.Column('building_id', sa.Integer(), sa.ForeignKey('buildings.id'), nullable=True),
            sa.Column('notes', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint('source', 'external_id', name='uq_operational_event_external'),
        )
        op.create_index('ix_operational_events_starts_at', 'operational_events', ['starts_at'])
    if not insp.has_table('schedule_proposals'):
        op.create_table(
            'schedule_proposals',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('job_id', sa.Integer(), sa.ForeignKey('maintenance_jobs.id', ondelete='CASCADE'), nullable=False),
            sa.Column('current_start', sa.DateTime(), nullable=True),
            sa.Column('current_end', sa.DateTime(), nullable=True),
            sa.Column('alternatives', sa.JSON(), nullable=False),
            sa.Column('clashes', sa.JSON(), nullable=False),
            sa.Column('state', sa.String(16), nullable=False, server_default='pending'),
            sa.Column('created_by_member_id', sa.Integer(), sa.ForeignKey('bot_members.id'), nullable=True),
            sa.Column('decided_by_member_id', sa.Integer(), sa.ForeignKey('bot_members.id'), nullable=True),
            sa.Column('decided_at', sa.DateTime(), nullable=True),
            sa.Column('chosen_start', sa.DateTime(), nullable=True),
            sa.Column('chosen_end', sa.DateTime(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint("state IN ('pending', 'accepted', 'rejected', 'superseded')", name='ck_schedule_proposal_state'),
        )
        op.create_index('ix_schedule_proposals_job_id', 'schedule_proposals', ['job_id'])
        op.create_index('ix_schedule_proposals_state', 'schedule_proposals', ['state'])


def downgrade():
    op.drop_table('schedule_proposals')
    op.drop_table('operational_events')
    op.drop_table('building_aliases')
