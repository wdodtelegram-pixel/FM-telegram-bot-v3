"""
The bot's view of the database.

Two groups:

* **Bot-owned** (created and migrated by Bot/migrations): bot_members,
  bot_notification_log.
* **Shared** (owned by the web API's migrations; the bot only maps them): users,
  buildings, defects, defect_comments, maintenance_jobs. Only the columns the
  bot touches are declared. tests/test_schema_contract.py checks them against
  the live database so a drifting API migration fails loudly, not at 2am.

The Postgres enum names must match the API's exactly (create_type=False: the
API created them, the bot must never try to).
"""

import datetime

from sqlalchemy import (
    BigInteger, Boolean, Column, Date, DateTime, Enum, Float, ForeignKey, Integer, JSON, LargeBinary,
    String, Text, UniqueConstraint, cast, func, text,
)
from sqlalchemy.orm import relationship

from core.db import Base

ROLES = ('admin', 'csr', 'building_executive', 'technician')


def _enum(*values, name):
    return Enum(*values, name=name, create_type=False)


# ---------------------------------------------------------------------------
# Shared tables (owned by the API)
# ---------------------------------------------------------------------------
class User(Base):
    __tablename__ = 'users'
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, nullable=False)
    password_hash = Column(String, nullable=False)
    role = Column(_enum(*ROLES, name='user_roles'), nullable=False)


class Building(Base):
    __tablename__ = 'buildings'
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    address = Column(String, nullable=False)


class EquipmentType(Base):
    """
    An equipment type / category: ACMV, Lift, ..., Event. Editable by master
    control (website or CLI); the bot reads it live. `key` is the short handle
    used in commands and callbacks, `name` is what jobs store in their
    `category` column.
    """
    __tablename__ = 'equipment_types'
    id = Column(Integer, primary_key=True)
    key = Column(String(32), unique=True, nullable=False)
    name = Column(String(64), unique=True, nullable=False)
    blurb = Column(String, nullable=True)
    emoji = Column(String(8), nullable=True)
    sort_order = Column(Integer, default=0, nullable=False)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class Defect(Base):
    __tablename__ = 'defects'
    id = Column(Integer, primary_key=True)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=False)
    status = Column(
        _enum('Open', 'Reviewed', 'Ongoing', 'Done', 'Completed', name='defect_statuses'),
        default='Open', nullable=False)
    priority = Column(_enum('low', 'medium', 'high', name='defect_priorities'), nullable=False)
    initial_report_image = Column(Text, nullable=True)
    building_id = Column(Integer, ForeignKey('buildings.id'), nullable=True)
    # Exactly one of the next two is set (CHECK in the API's migration f6a7b8c9d0e1).
    reporter_id = Column(Integer, ForeignKey('users.id'), nullable=True)
    bot_reporter_id = Column(Integer, nullable=True)   # bot_members.id, deliberately no FK
    reporter_label = Column(String, nullable=True)     # display name captured at report time
    assigned_technician_id = Column(Integer, ForeignKey('users.id'), nullable=True)
    # Who it is assigned to: any approved bot member (end user or master control).
    assigned_member_id = Column(Integer, ForeignKey('bot_members.id'), nullable=True)
    deleted_at = Column(DateTime, nullable=True)
    # Reports store. A defect is 'scheduled' when it was matched to a scheduled
    # item (maintenance_job_id set) and 'unscheduled' otherwise. It has ONE
    # occurrence time, no start-to-end span. merged_into_id marks a report that
    # was added to an existing one instead of standing alone.
    kind = Column(String(16), default='unscheduled', nullable=False)
    occurred_at = Column(DateTime, nullable=True)
    equipment_type_id = Column(Integer, ForeignKey('equipment_types.id'), nullable=True)
    location = Column(String, nullable=True)
    specific_equipment = Column(String, nullable=True)
    maintenance_job_id = Column(Integer, ForeignKey('maintenance_jobs.id'), nullable=True)
    merged_into_id = Column(Integer, ForeignKey('defects.id'), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow,
                        onupdate=datetime.datetime.utcnow)

    technician = relationship('User', foreign_keys=[assigned_technician_id])
    assignee = relationship('BotMember', foreign_keys=[assigned_member_id])
    building = relationship('Building', backref='defects')


class DefectComment(Base):
    __tablename__ = 'defect_comments'
    id = Column(Integer, primary_key=True)
    defect_id = Column(Integer, ForeignKey('defects.id'), nullable=False)
    initial_report = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow,
                        onupdate=datetime.datetime.utcnow)


class MaintenanceJob(Base):
    __tablename__ = 'maintenance_jobs'
    id = Column(Integer, primary_key=True)
    job_ref = Column(String(32), unique=True, nullable=False)
    category = Column(String(64), nullable=False)
    description = Column(Text, nullable=False)
    location = Column(String, nullable=False)
    building_id = Column(Integer, ForeignKey('buildings.id'), nullable=True)
    # Retired (migration 0011): Type and Status are no longer used. The columns stay,
    # optional, so the migration is reversible and the BMS web app's table still matches.
    maintenance_type = Column(_enum('Preventive', 'Corrective', name='maintenance_types'),
                              nullable=True)
    status = Column(_enum('Yet to Start', 'In Progress', 'Completed', name='maintenance_statuses'),
                    nullable=True)
    estimated_completion = Column(Date, nullable=True)
    next_job_date = Column(Date, nullable=True)           # retired: replaced by `frequency`
    schedule_note = Column(String, nullable=True)
    # How often it recurs (core.fm.catalog.FREQUENCIES) and, for Landscaping, the zone 1-4.
    frequency = Column(String(16), nullable=True)
    zone = Column(Integer, nullable=True)
    # Ticked on the website when the work is done. Not a status: a plain tick, with who and when.
    done = Column(Boolean, default=False, nullable=False, server_default=text('false'))
    done_at = Column(DateTime, nullable=True)
    done_by_member_id = Column(Integer, ForeignKey('bot_members.id'), nullable=True)
    # Google Calendar sync: the event this item became, and a hash of it as last pushed.
    google_event_id = Column(String, nullable=True)
    gcal_hash = Column(String(64), nullable=True)
    # The landscaping area this monthly visit belongs to (landscape_areas); NULL for everything else.
    landscape_area_id = Column(Integer, ForeignKey('landscape_areas.id', ondelete='SET NULL'), nullable=True)
    assigned_technician_id = Column(Integer, ForeignKey('users.id'), nullable=True)
    assigned_member_id = Column(Integer, ForeignKey('bot_members.id'), nullable=True)
    # The merged scheduled store (scheduled maintenance + events). A scheduled
    # item has a start-to-end timeline; the older date columns are kept.
    starts_at = Column(DateTime, nullable=True)
    ends_at = Column(DateTime, nullable=True)
    equipment_type_id = Column(Integer, ForeignKey('equipment_types.id'), nullable=True)

    building = relationship('Building', backref='maintenance_jobs')
    technician = relationship('User', foreign_keys=[assigned_technician_id])
    assignee = relationship('BotMember', foreign_keys=[assigned_member_id])

    @property
    def due_date(self):
        """When it is due: the stated due date, else the end, else the start."""
        if self.estimated_completion:
            return self.estimated_completion
        if self.ends_at:
            return self.ends_at.date()
        if self.starts_at:
            return self.starts_at.date()
        return None

    @classmethod
    def due_expr(cls):
        """The same, as a SQL expression (for filters and ordering)."""
        return func.coalesce(cls.estimated_completion, cast(cls.ends_at, Date), cast(cls.starts_at, Date))


class MajorMaintenance(Base):
    """
    A major maintenance project (an overhaul, a replacement, a refurbishment): kept apart from routine
    preventive maintenance. No status and no tick: the dates decide the phase.
    """
    __tablename__ = 'major_maintenance'
    id = Column(Integer, primary_key=True)
    ref = Column(String(32), unique=True, nullable=False)
    title = Column(String, nullable=False)
    scope = Column(Text, nullable=True)
    contractor = Column(String, nullable=True)
    building_id = Column(Integer, ForeignKey('buildings.id'), nullable=True)
    starts_at = Column(DateTime, nullable=False)
    ends_at = Column(DateTime, nullable=True)
    notes = Column(Text, nullable=True)
    assigned_member_id = Column(Integer, ForeignKey('bot_members.id'), nullable=True)
    google_event_id = Column(String, nullable=True)
    gcal_hash = Column(String(64), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow,
                        nullable=False)

    building = relationship('Building')
    assignee = relationship('BotMember', foreign_keys=[assigned_member_id])

    def phase(self, today=None):
        """'upcoming' before it starts, 'ongoing' while it runs, 'finished' once it has ended."""
        today = today or datetime.date.today()
        if self.starts_at.date() > today:
            return 'upcoming'
        if self.ends_at is not None and self.ends_at.date() < today:
            return 'finished'
        return 'ongoing'


class BuildingAlias(Base):
    """Another name for a building (as it appears on the operations calendar), used to match events to buildings."""
    __tablename__ = 'building_aliases'
    id = Column(Integer, primary_key=True)
    building_id = Column(Integer, ForeignKey('buildings.id', ondelete='CASCADE'), nullable=False)
    alias = Column(String, nullable=False)

    building = relationship('Building', backref='aliases')


class OperationalEvent(Base):
    """
    Something WDOD itself is doing (an event, a closure, a busy period). Maintenance is checked against
    these: an overlap in the same building (or a site-wide event) is a clash. Filled from a CSV, typed in,
    or (PR 5) read from the operations Google Calendar.
    """
    __tablename__ = 'operational_events'
    __table_args__ = (UniqueConstraint('source', 'external_id', name='uq_operational_event_external'),)
    id = Column(Integer, primary_key=True)
    source = Column(String(16), default='manual', nullable=False)       # manual | csv | google
    external_id = Column(String, nullable=True)
    title = Column(String, nullable=False)
    starts_at = Column(DateTime, nullable=False)
    ends_at = Column(DateTime, nullable=False)
    location_text = Column(String, nullable=True)
    building_id = Column(Integer, ForeignKey('buildings.id'), nullable=True)     # None = site-wide
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow,
                        nullable=False)

    building = relationship('Building')


class ScheduleProposal(Base):
    """A recommended new date for a maintenance item, waiting for WDOD to accept or reject it."""
    __tablename__ = 'schedule_proposals'
    id = Column(Integer, primary_key=True)
    job_id = Column(Integer, ForeignKey('maintenance_jobs.id', ondelete='CASCADE'), nullable=False)
    current_start = Column(DateTime, nullable=True)
    current_end = Column(DateTime, nullable=True)
    alternatives = Column(JSON, nullable=False, default=list)      # [{"start": iso, "end": iso}, ...] up to 3
    clashes = Column(JSON, nullable=False, default=list)           # what the current dates clash with
    state = Column(String(16), default='pending', nullable=False)  # pending | accepted | rejected | superseded
    created_by_member_id = Column(Integer, ForeignKey('bot_members.id'), nullable=True)
    decided_by_member_id = Column(Integer, ForeignKey('bot_members.id'), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    chosen_start = Column(DateTime, nullable=True)
    chosen_end = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)

    job = relationship('MaintenanceJob')
    decided_by = relationship('BotMember', foreign_keys=[decided_by_member_id])


class CalendarSyncStatus(Base):
    """One row: how the Google Calendar sync is doing. Written by the bot, read by the website."""
    __tablename__ = 'calendar_sync_status'
    id = Column(Integer, primary_key=True)
    configured = Column(Boolean, default=False, nullable=False)        # the bot found its credentials and calendar ids
    account_email = Column(String, nullable=True)                      # the service account to share the calendars with
    maintenance_calendar = Column(String, nullable=True)
    operations_calendar = Column(String, nullable=True)
    last_run_at = Column(DateTime, nullable=True)
    last_ok_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)
    created = Column(Integer, default=0, nullable=False)                # counts from the last run
    updated = Column(Integer, default=0, nullable=False)
    deleted = Column(Integer, default=0, nullable=False)
    failed = Column(Integer, default=0, nullable=False)
    pending = Column(Integer, default=0, nullable=False)                # left for the next run (write cap)
    operations_read = Column(Integer, default=0, nullable=False)
    sync_requested_at = Column(DateTime, nullable=True)                 # "Sync now" on the website


class AppSetting(Base):
    """Small key/value settings (the .ics feed key)."""
    __tablename__ = 'app_settings'
    key = Column(String(64), primary_key=True)
    value = Column(Text, nullable=False)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


# ---------------------------------------------------------------------------
# Bot-owned tables
# ---------------------------------------------------------------------------
TIERS = ('master_control', 'end_user')
ACCESS_STATUSES = ('pending', 'approved', 'denied', 'revoked')


class BotMember(Base):
    """
    Access (the "master control" store). One row per Telegram chat that has
    ever asked, so a decision is remembered and nobody asks twice.

    * tier   master_control = full access, Telegram and website (needs `user_id`
             for the website login); end_user = Telegram only.
    * status pending -> approved | denied; an approved member can later be
             revoked, and master control can reconsider a denial.
    `user_id` optionally links to a web `users` row: required for master
    control to sign in to the website, and what makes "assigned to me" work.
    """
    __tablename__ = 'bot_members'
    id = Column(Integer, primary_key=True)
    telegram_chat_id = Column(BigInteger, unique=True, nullable=False)
    telegram_username = Column(String, nullable=True)
    display_name = Column(String, nullable=False)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=True)
    tier = Column(String(16), default='end_user', nullable=False)
    status = Column(String(16), default='pending', nullable=False)
    requested_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=True)
    decided_by = Column(Integer, ForeignKey('bot_members.id'), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    # What the requester was last told, and when master control was told of a pending request.
    notified_status = Column(String(16), nullable=True)
    masters_notified_at = Column(DateTime, nullable=True)
    joined_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)

    @property
    def is_master(self):
        return self.status == 'approved' and self.tier == 'master_control'


class BotNotificationLog(Base):
    """One row per assignment alert already delivered (or given up on)."""
    __tablename__ = 'bot_notification_log'
    __table_args__ = (UniqueConstraint('kind', 'ref_id', 'member_id', name='uq_bot_notification_member'),)
    id = Column(Integer, primary_key=True)
    kind = Column(String(16), nullable=False)       # 'defect' | 'job' (assigned) | 'job_due' (day-before reminder)
    ref_id = Column(Integer, nullable=False)
    member_id = Column(Integer, nullable=True)      # the bot_members.id that was alerted
    user_id = Column(Integer, nullable=True)        # legacy: the users.id at send time (pre-0010 rows)
    attempts = Column(Integer, default=0, nullable=False)
    delivered_at = Column(DateTime, nullable=True)
    last_error = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class SetupClaim(Base):
    """A pending first-run setup: hashes of a one-time code and of the first admin's password."""
    __tablename__ = 'setup_claims'
    id = Column(Integer, primary_key=True)
    code_hash = Column(String(64), nullable=False)
    email = Column(String, nullable=False)
    password_hash = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    attempts = Column(Integer, default=0, nullable=False)
    claimed_at = Column(DateTime, nullable=True)
    claimed_by_member_id = Column(Integer, nullable=True)


class LandscapeArea(Base):
    """
    One area of the landscaping contract (e.g. "Butterfly Garden", zone 1) with what is done there and in which
    week of the month it is visited. Its monthly visits are ordinary scheduled items (maintenance_jobs.landscape_area_id).
    """
    __tablename__ = 'landscape_areas'
    __table_args__ = (UniqueConstraint('zone', 'name', name='uq_landscape_area_zone_name'),)
    id = Column(Integer, primary_key=True)
    zone = Column(Integer, nullable=False)                   # 1-4
    name = Column(String(120), nullable=False)
    tasks = Column(String, nullable=True)                    # "Trimming & Pruning of Shrubs, Weeding"
    week = Column(Integer, nullable=False, default=1)        # which Monday of the month (1-5)
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)

    visits = relationship('MaintenanceJob', backref='landscape_area', foreign_keys='MaintenanceJob.landscape_area_id')


class ZoneLayout(Base):
    """The layout plan image of one landscaping zone (1-4). Stored in the database so it is backed up with everything else."""
    __tablename__ = 'zone_layouts'
    zone = Column(Integer, primary_key=True)
    image = Column(LargeBinary, nullable=False)
    mime = Column(String(32), nullable=False)
    filename = Column(String(200), nullable=True)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)


class LandscapePin(Base):
    """A pin dropped on a zone's layout. x and y are fractions (0-1) of the image, so they survive zooming and resizing."""
    __tablename__ = 'landscape_pins'
    id = Column(Integer, primary_key=True)
    zone = Column(Integer, nullable=False)
    x = Column(Float, nullable=False)
    y = Column(Float, nullable=False)
    label = Column(String(120), nullable=False)
    note = Column(String, nullable=True)
    area_id = Column(Integer, ForeignKey('landscape_areas.id', ondelete='SET NULL'), nullable=True)
    job_id = Column(Integer, ForeignKey('maintenance_jobs.id', ondelete='SET NULL'), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)

    area = relationship('LandscapeArea')
    job = relationship('MaintenanceJob')
