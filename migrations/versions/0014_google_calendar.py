"""Google Calendar sync state

Revision ID: 0014
Revises: 0013

* maintenance_jobs / major_maintenance: google_event_id and gcal_hash (a hash of the event as last pushed).
* calendar_sync_status: one row, how the sync is doing (written by the bot, read by the website).
* app_settings: key/value (holds the .ics feed key).
"""
from alembic import op
import sqlalchemy as sa

revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None


def _cols(table):
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade():
    for table in ('maintenance_jobs', 'major_maintenance'):
        have = _cols(table)
        if 'google_event_id' not in have:
            op.add_column(table, sa.Column('google_event_id', sa.String(), nullable=True))
        if 'gcal_hash' not in have:
            op.add_column(table, sa.Column('gcal_hash', sa.String(64), nullable=True))
    insp = sa.inspect(op.get_bind())
    if not insp.has_table('calendar_sync_status'):
        op.create_table(
            'calendar_sync_status',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('configured', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('account_email', sa.String(), nullable=True),
            sa.Column('maintenance_calendar', sa.String(), nullable=True),
            sa.Column('operations_calendar', sa.String(), nullable=True),
            sa.Column('last_run_at', sa.DateTime(), nullable=True),
            sa.Column('last_ok_at', sa.DateTime(), nullable=True),
            sa.Column('last_error', sa.Text(), nullable=True),
            sa.Column('created', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('updated', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('deleted', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('failed', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('pending', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('operations_read', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('sync_requested_at', sa.DateTime(), nullable=True),
        )
    if not insp.has_table('app_settings'):
        op.create_table(
            'app_settings',
            sa.Column('key', sa.String(64), primary_key=True),
            sa.Column('value', sa.Text(), nullable=False),
            sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )


def downgrade():
    op.drop_table('app_settings')
    op.drop_table('calendar_sync_status')
    for table in ('major_maintenance', 'maintenance_jobs'):
        op.drop_column(table, 'gcal_hash')
        op.drop_column(table, 'google_event_id')
