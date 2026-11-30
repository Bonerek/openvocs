"""Frozen initial schema. Do not edit after release; add a new revision instead."""
import sqlalchemy as sa

metadata = sa.MetaData()

sa.Table('adm_accounts', metadata,
    sa.Column('id', sa.String(length=36), primary_key=True, nullable=False),
    sa.Column('username', sa.String(length=128), primary_key=False, nullable=False),
    sa.Column('name', sa.String(length=256), primary_key=False, nullable=True),
    sa.Column('role', sa.String(length=20), primary_key=False, nullable=False),
    sa.Column('disabled', sa.Boolean(), primary_key=False, nullable=False),
    sa.Column('password', sa.JSON(), primary_key=False, nullable=False),
    sa.UniqueConstraint('username', name='uq_adm_accounts_username'),
)

sa.Table('adm_alarm_events', metadata,
    sa.Column('id', sa.String(length=36), primary_key=True, nullable=False),
    sa.Column('alarm_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('time', sa.Integer(), primary_key=False, nullable=True),
    sa.Column('action', sa.String(length=20), primary_key=False, nullable=True),
    sa.Column('actor', sa.String(length=128), primary_key=False, nullable=True),
)
sa.Index('ix_adm_alarm_events_time', metadata.tables['adm_alarm_events'].c['time'], unique=False)

sa.Table('adm_alarms', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('node_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('rule_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('name', sa.String(length=256), primary_key=False, nullable=True),
    sa.Column('active', sa.Boolean(), primary_key=False, nullable=True),
    sa.Column('acknowledged', sa.Boolean(), primary_key=False, nullable=True),
    sa.Column('first_seen', sa.Integer(), primary_key=False, nullable=True),
    sa.Column('last_seen', sa.Integer(), primary_key=False, nullable=True),
    sa.Column('value', sa.JSON(), primary_key=False, nullable=True),
)

sa.Table('adm_audit', metadata,
    sa.Column('id', sa.String(length=36), primary_key=True, nullable=False),
    sa.Column('time', sa.String(length=40), primary_key=False, nullable=True),
    sa.Column('action', sa.String(length=30), primary_key=False, nullable=True),
    sa.Column('entity', sa.String(length=80), primary_key=False, nullable=True),
    sa.Column('entity_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('details', sa.JSON(), primary_key=False, nullable=True),
)

sa.Table('adm_deployments', metadata,
    sa.Column('id', sa.String(length=36), primary_key=True, nullable=False),
    sa.Column('node_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('created_at', sa.Integer(), primary_key=False, nullable=True),
    sa.Column('state', sa.String(length=40), primary_key=False, nullable=True),
    sa.Column('actor', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('plan', sa.JSON(), primary_key=False, nullable=True),
    sa.Column('events', sa.JSON(), primary_key=False, nullable=True),
)

sa.Table('adm_domains', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('name', sa.String(length=512), primary_key=False, nullable=True),
)

sa.Table('adm_monitor_samples', metadata,
    sa.Column('id', sa.String(length=36), primary_key=True, nullable=False),
    sa.Column('node_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('sampled_at', sa.Integer(), primary_key=False, nullable=True),
    sa.Column('payload', sa.JSON(), primary_key=False, nullable=True),
)
sa.Index('ix_adm_monitor_samples_node_id', metadata.tables['adm_monitor_samples'].c['node_id'], unique=False)
sa.Index('ix_adm_monitor_samples_sampled_at', metadata.tables['adm_monitor_samples'].c['sampled_at'], unique=False)

sa.Table('adm_nodes', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('name', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('address', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('websocket_url', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('agent_url', sa.String(length=512), primary_key=False, nullable=True),
)

sa.Table('adm_revisions', metadata,
    sa.Column('id', sa.String(length=36), primary_key=True, nullable=False),
    sa.Column('time', sa.String(length=40), primary_key=False, nullable=True),
    sa.Column('snapshot', sa.JSON(), primary_key=False, nullable=True),
)

sa.Table('adm_source_documents', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('path', sa.String(length=512), primary_key=False, nullable=False),
    sa.Column('imported_at', sa.String(length=40), primary_key=False, nullable=True),
    sa.Column('digest', sa.String(length=64), primary_key=False, nullable=True),
    sa.Column('document', sa.JSON(), primary_key=False, nullable=True),
    sa.Column('bindings', sa.JSON(), primary_key=False, nullable=True),
)

sa.Table('adm_alarm_rules', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('name', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('node_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('metric', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('comparison', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('threshold', sa.Integer(), primary_key=False, nullable=True),
    sa.Column('enabled', sa.Boolean(), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['node_id'], ['adm_nodes.id'], name='fk_adm_alarm_rules_node_id', ondelete='RESTRICT'),
)

sa.Table('adm_domain_layouts', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('name', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('domain_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('settings', sa.JSON(), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['domain_id'], ['adm_domains.id'], name='fk_adm_domain_layouts_domain_id', ondelete='RESTRICT'),
)

sa.Table('adm_interfaces', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('node_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('name', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('address', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('purpose', sa.String(length=512), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['node_id'], ['adm_nodes.id'], name='fk_adm_interfaces_node_id', ondelete='RESTRICT'),
)

sa.Table('adm_projects', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('name', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('domain_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['domain_id'], ['adm_domains.id'], name='fk_adm_projects_domain_id', ondelete='RESTRICT'),
)

sa.Table('adm_services', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('node_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('name', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('kind', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('enabled', sa.Boolean(), primary_key=False, nullable=True),
    sa.Column('desired_instances', sa.Integer(), primary_key=False, nullable=True),
    sa.Column('settings', sa.JSON(), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['node_id'], ['adm_nodes.id'], name='fk_adm_services_node_id', ondelete='RESTRICT'),
)

sa.Table('adm_sessions', metadata,
    sa.Column('digest', sa.String(length=64), primary_key=True, nullable=False),
    sa.Column('account_id', sa.String(length=36), primary_key=False, nullable=True),
    sa.Column('expires', sa.Integer(), primary_key=False, nullable=False),
    sa.ForeignKeyConstraint(['account_id'], ['adm_accounts.id'], name='fk_adm_sessions_account_id', ondelete='CASCADE'),
)

sa.Table('adm_sip_gateways', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('name', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('node_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('backend_host', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('backend_port', sa.Integer(), primary_key=False, nullable=True),
    sa.Column('sip_host', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('sip_port', sa.Integer(), primary_key=False, nullable=True),
    sa.Column('media_host', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('media_source_host', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('multicast_interface', sa.String(length=512), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['node_id'], ['adm_nodes.id'], name='fk_adm_sip_gateways_node_id', ondelete='RESTRICT'),
)

sa.Table('adm_loops', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('name', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('domain_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('project_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('multicast_ip', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('multicast_port', sa.Integer(), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['domain_id'], ['adm_domains.id'], name='fk_adm_loops_domain_id', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['project_id'], ['adm_projects.id'], name='fk_adm_loops_project_id', ondelete='RESTRICT'),
)

sa.Table('adm_roles', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('name', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('domain_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('project_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['domain_id'], ['adm_domains.id'], name='fk_adm_roles_domain_id', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['project_id'], ['adm_projects.id'], name='fk_adm_roles_project_id', ondelete='RESTRICT'),
)

sa.Table('adm_spacecraft', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('name', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('project_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['project_id'], ['adm_projects.id'], name='fk_adm_spacecraft_project_id', ondelete='RESTRICT'),
)

sa.Table('adm_users', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('name', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('domain_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['domain_id'], ['adm_domains.id'], name='fk_adm_users_domain_id', ondelete='RESTRICT'),
)

sa.Table('adm_permissions', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('role_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('loop_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('listen', sa.Boolean(), primary_key=False, nullable=True),
    sa.Column('talk', sa.Boolean(), primary_key=False, nullable=True),
    sa.Column('sip_call', sa.Boolean(), primary_key=False, nullable=True),
    sa.Column('sip_answer', sa.Boolean(), primary_key=False, nullable=True),
    sa.Column('sip_end', sa.Boolean(), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['loop_id'], ['adm_loops.id'], name='fk_adm_permissions_loop_id', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['role_id'], ['adm_roles.id'], name='fk_adm_permissions_role_id', ondelete='RESTRICT'),
)

sa.Table('adm_profiles', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('name', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('project_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('spacecraft_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['spacecraft_id'], ['adm_spacecraft.id'], name='fk_adm_profiles_spacecraft_id', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['project_id'], ['adm_projects.id'], name='fk_adm_profiles_project_id', ondelete='RESTRICT'),
)

sa.Table('adm_role_layouts', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('name', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('role_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('positions', sa.JSON(), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['role_id'], ['adm_roles.id'], name='fk_adm_role_layouts_role_id', ondelete='RESTRICT'),
)

sa.Table('adm_sip_lines', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('name', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('gateway_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('loop_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('mode', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('enabled', sa.Boolean(), primary_key=False, nullable=True),
    sa.Column('extension', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('target_uri', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('media_port', sa.Integer(), primary_key=False, nullable=True),
    sa.Column('rtp_port', sa.Integer(), primary_key=False, nullable=True),
    sa.Column('dial_timeout_seconds', sa.Integer(), primary_key=False, nullable=True),
    sa.Column('answer_timeout_seconds', sa.Integer(), primary_key=False, nullable=True),
    sa.Column('retry_delay_seconds', sa.Integer(), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['gateway_id'], ['adm_sip_gateways.id'], name='fk_adm_sip_lines_gateway_id', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['loop_id'], ['adm_loops.id'], name='fk_adm_sip_lines_loop_id', ondelete='RESTRICT'),
)

sa.Table('adm_user_credentials', metadata,
    sa.Column('user_id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('password', sa.JSON(), primary_key=False, nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['adm_users.id'], name='fk_adm_user_credentials_user_id', ondelete='CASCADE'),
)

sa.Table('adm_user_roles', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('user_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('role_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['role_id'], ['adm_roles.id'], name='fk_adm_user_roles_role_id', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['user_id'], ['adm_users.id'], name='fk_adm_user_roles_user_id', ondelete='RESTRICT'),
)

sa.Table('adm_layouts', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('name', sa.String(length=512), primary_key=False, nullable=True),
    sa.Column('profile_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('rows', sa.Integer(), primary_key=False, nullable=True),
    sa.Column('columns', sa.Integer(), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['profile_id'], ['adm_profiles.id'], name='fk_adm_layouts_profile_id', ondelete='RESTRICT'),
)

sa.Table('adm_profile_loops', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('profile_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('loop_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['loop_id'], ['adm_loops.id'], name='fk_adm_profile_loops_loop_id', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['profile_id'], ['adm_profiles.id'], name='fk_adm_profile_loops_profile_id', ondelete='RESTRICT'),
)

sa.Table('adm_role_profiles', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('role_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('profile_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['role_id'], ['adm_roles.id'], name='fk_adm_role_profiles_role_id', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['profile_id'], ['adm_profiles.id'], name='fk_adm_role_profiles_profile_id', ondelete='RESTRICT'),
)

sa.Table('adm_user_profiles', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('user_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('profile_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['user_id'], ['adm_users.id'], name='fk_adm_user_profiles_user_id', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['profile_id'], ['adm_profiles.id'], name='fk_adm_user_profiles_profile_id', ondelete='RESTRICT'),
)

sa.Table('adm_layout_items', metadata,
    sa.Column('id', sa.String(length=128), primary_key=True, nullable=False),
    sa.Column('version', sa.Integer(), primary_key=False, nullable=False),
    sa.Column('layout_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('loop_id', sa.String(length=128), primary_key=False, nullable=True),
    sa.Column('page', sa.Integer(), primary_key=False, nullable=True),
    sa.Column('row', sa.Integer(), primary_key=False, nullable=True),
    sa.Column('column', sa.Integer(), primary_key=False, nullable=True),
    sa.ForeignKeyConstraint(['loop_id'], ['adm_loops.id'], name='fk_adm_layout_items_loop_id', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['layout_id'], ['adm_layouts.id'], name='fk_adm_layout_items_layout_id', ondelete='RESTRICT'),
)
