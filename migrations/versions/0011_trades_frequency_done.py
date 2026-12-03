"""trades, frequency, zone and a Done tick; Type and Status retired

Revision ID: 0011
Revises: 0010

* maintenance_jobs: new `frequency`, `zone` (1-4), `done` (+ `done_at`, `done_by_member_id`).
  `status` and `maintenance_type` become optional and unused (kept, so this is reversible and the
  BMS web app's table still matches). Items that were 'Completed' become done.
* Equipment types: Electrical, Fire Protection and Plumbing & Sanitary are DISABLED (data kept:
  the website still shows their rows, Telegram hides them). Landscaping is added.
"""
from alembic import op
import sqlalchemy as sa

revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None

DISABLED = ('electrical', 'fire', 'plumbing')


def _cols(table):
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade():
    c = _cols('maintenance_jobs')
    if 'frequency' not in c:
        op.add_column('maintenance_jobs', sa.Column('frequency', sa.String(16), nullable=True))
    if 'zone' not in c:
        op.add_column('maintenance_jobs', sa.Column('zone', sa.Integer(), nullable=True))
        op.create_check_constraint('ck_maintenance_jobs_zone', 'maintenance_jobs',
                                   'zone IS NULL OR (zone >= 1 AND zone <= 4)')
    if 'done' not in c:
        op.add_column('maintenance_jobs', sa.Column('done', sa.Boolean(), nullable=False,
                                                    server_default=sa.false()))
        op.add_column('maintenance_jobs', sa.Column('done_at', sa.DateTime(), nullable=True))
        op.add_column('maintenance_jobs', sa.Column('done_by_member_id', sa.Integer(),
                                                    sa.ForeignKey('bot_members.id'), nullable=True))
        op.execute("UPDATE maintenance_jobs SET done = true, done_at = now() WHERE status = 'Completed'")
    op.alter_column('maintenance_jobs', 'status', nullable=True)
    op.alter_column('maintenance_jobs', 'maintenance_type', nullable=True)

    bind = op.get_bind()
    bind.execute(sa.text("UPDATE equipment_types SET active = false WHERE key IN ('electrical', 'fire', 'plumbing')"))
    bind.execute(sa.text(
        "INSERT INTO equipment_types (key, name, blurb, emoji, sort_order, active, created_at) "
        "SELECT 'landscaping', 'Landscaping', 'Landscaping maintenance by zone (1-4)', :e, "
        "COALESCE((SELECT MAX(sort_order) FROM equipment_types), 0) + 10, true, now() "
        "WHERE NOT EXISTS (SELECT 1 FROM equipment_types WHERE key = 'landscaping' OR name = 'Landscaping')"),
        {'e': '\U0001F333'})
    bind.execute(sa.text("UPDATE equipment_types SET active = true WHERE key = 'landscaping'"))


def downgrade():
    bind = op.get_bind()
    bind.execute(sa.text("UPDATE equipment_types SET active = true WHERE key IN ('electrical', 'fire', 'plumbing')"))
    # Landscaping is only removed if nothing uses it; otherwise it is just disabled.
    used = bind.execute(sa.text(
        "SELECT (SELECT count(*) FROM maintenance_jobs j JOIN equipment_types t ON t.id = j.equipment_type_id "
        "WHERE t.key = 'landscaping') + (SELECT count(*) FROM defects d JOIN equipment_types t "
        "ON t.id = d.equipment_type_id WHERE t.key = 'landscaping')")).scalar()
    if used:
        bind.execute(sa.text("UPDATE equipment_types SET active = false WHERE key = 'landscaping'"))
    else:
        bind.execute(sa.text("DELETE FROM equipment_types WHERE key = 'landscaping'"))

    op.execute("UPDATE maintenance_jobs SET status = CASE WHEN done THEN 'Completed' ELSE 'Yet to Start' END::maintenance_statuses "
               "WHERE status IS NULL")
    op.execute("UPDATE maintenance_jobs SET maintenance_type = 'Preventive'::maintenance_types WHERE maintenance_type IS NULL")
    op.alter_column('maintenance_jobs', 'status', nullable=False)
    op.alter_column('maintenance_jobs', 'maintenance_type', nullable=False)
    op.drop_column('maintenance_jobs', 'done_by_member_id')
    op.drop_column('maintenance_jobs', 'done_at')
    op.drop_column('maintenance_jobs', 'done')
    op.drop_constraint('ck_maintenance_jobs_zone', 'maintenance_jobs', type_='check')
    op.drop_column('maintenance_jobs', 'zone')
    op.drop_column('maintenance_jobs', 'frequency')
