"""Translate the console's logical operations to an OPENVOCS wire protocol."""

RC_EVENTS = {
    'admin_domains': 'db_get_admin_domains',
    'admin_projects': 'db_get_admin_projects',
    **{name: 'db_' + name for name in (
        'get', 'create', 'update', 'delete', 'save', 'load', 'get_key',
        'update_key', 'delete_key', 'update_password')},
    'user_roles': 'db_get_user_roles', 'role_loops': 'db_get_role_loops',
    'get_clients': 'db_get_clients',
    **{name: 'monitor_' + name for name in (
        'state_mixer', 'state_connections', 'state_session')},
    'call': 'sip_call', 'hangup': 'sip_hangup',
    'list_sip_status': 'sip_get_status', 'list_calls': 'sip_get_calls',
    'list_call_permissions': 'sip_get_call_permissions',
    'permit_call': 'sip_permit_call', 'revoke_call': 'sip_revoke_call',
    **{name: 'client_' + name for name in (
        'switch_loop_state', 'switch_loop_volume', 'talking')},
}


def event_name(event, protocol):
    if protocol not in ('legacy', 'rc'):
        raise ValueError('Unsupported OPENVOCS protocol: ' + str(protocol))
    return RC_EVENTS.get(event, event) if protocol == 'rc' else event


def response_data(event, response, protocol):
    if protocol == 'rc' and event == 'get' and 'data' in response:
        return {**response, 'result': response['data']}
    return response
