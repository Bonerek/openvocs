// Shared, local English help for configuration and operational form controls.
const common = {
 id: 'Unique, stable identifier used by references and native configuration. Leave it empty when creating an item to generate an ID. An existing ID cannot be changed.',
 name: 'Human-readable name shown in the administration and, where supported, in the operator application.',
 domain_id: 'Domain that owns this item. A domain is an OPENVOCS authorization scope containing users, roles and projects; it is not a DNS hostname.',
 project_id: 'Project that owns or groups this item within a domain, such as ESOC or a mission.',
 spacecraft_id: 'Spacecraft associated with this mission profile. This is organizational metadata.',
 user_id: 'User receiving this assignment. Select an existing OPENVOCS user.',
 role_id: 'Role receiving this assignment or permission. Role permissions control which loops and SIP actions a user can access.',
 loop_id: 'Voice loop associated with this item. A loop is a shared audio channel with its own multicast destination and permissions.',
 profile_id: 'Mission profile receiving this assignment. Profiles group loops and layouts for a mission, project or spacecraft.',
 layout_id: 'Layout containing these cells. Its row and column limits define the available positions.',
 node_id: 'Voice server associated with this item. Select a configured server; this does not change the management application host.',
 gateway_id: 'SIP gateway process that owns this line. Lines within one gateway share its SIP listening address and port.',
 multicast_ip: 'Multicast destination for this loop. Choose an unused address from 239.2.0.1–239.2.0.100. Availability is checked again when saving.',
 multicast_port: 'UDP destination port for loop audio. The usual value is 3000. Different multicast groups can share this port.',
 listen: 'Allow this role to receive audio from the selected loop. Talk permission also requires listen permission.',
 talk: 'Allow this role to transmit into the selected loop. Enable listen permission as well.',
 sip_call: 'Allow this role to start the configured outgoing call on a manual SIP line. Automatic lines have no operator call controls.',
 sip_answer: 'Allow this role to answer or decline an incoming call on a manual SIP line. Answering connects the call to the shared loop.',
 sip_end: 'Allow this role to end a call on a manual SIP line. Automatic lines do not expose an operator hangup action.',
 positions: 'Native role layout positions as a JSON array or object. Keep the existing native structure when editing. Mission profile layouts can instead be arranged in Layout editor.',
 rows: 'Number of rows available on each layout page. Use a positive integer.',
 columns: 'Number of columns available on each layout page. Use a positive integer.',
 page: 'Layout page number, starting at 1. A profile can have more than one page of loops.',
 row: 'Row position of this loop, starting at 1. It must fit within the selected layout.',
 column: 'Column position of this loop, starting at 1. It must fit within the selected layout.',
 address: 'Hostname or IP address identifying this server or network interface. Enter an address reachable from the systems that use it.',
 websocket_url: 'OPENVOCS control connection, for example wss://voice.example.int/api. This is the WebSocket endpoint, not the operator webpage URL.',
 agent_url: 'Base URL of the host agent used for server metrics, service control and deployment. Agent access also requires the matching management-side credentials.',
 purpose: 'Description of how this network interface is used, such as management, SIP or multicast audio.',
 kind: 'Service type, such as vocs, ice, mixer, vad or sip. The native JSON and deployment mapping must match the service type.',
 enabled: 'Enable this configuration item. Saving changes the database draft; publish a deployment to activate voice service configuration.',
 desired_instances: 'Desired number of processes for this service. This is a configuration value; use Servers & services to change the running mixer process count.',
 settings: 'Service or domain settings as a JSON object. Preserve the native structure and unknown keys. Saving updates the draft; deployment is a separate step.',
 backend_host: 'IPv4 address of the OPENVOCS SIP manager reached by this gateway. Use 127.0.0.1 only when it runs on the same host.',
 backend_port: 'TCP port of the OPENVOCS SIP manager, normally 10001. This carries gateway control messages, not SIP signaling or audio.',
 sip_host: 'Local IPv4 address where this gateway listens for SIP and advertises its media address. The address must belong to the gateway host.',
 sip_port: 'Shared SIP UDP listening port for all lines in this gateway, normally 5060. RTP and RTCP use separate media ports.',
 ptime_ms: 'SIP transmit packet duration in milliseconds, shared by all gateway lines. Default 20; allowed 10–120 in steps of 10. OPENVOCS internal Opus frames remain 20 ms.',
 media_host: 'Local IPv4 address where the SIP gateway receives mixed audio returned by OPENVOCS. It is also advertised to the mixer. Use a reachable gateway address for a remote gateway.',
 media_source_host: 'Trusted source IPv4 address of the mixer returning audio to the gateway. Packets from other source addresses are rejected. Default 127.0.0.1 is suitable only on the same host.',
 multicast_interface: 'Local network interface IPv4 address used to send audio into OPENVOCS multicast groups. Enter the interface address, not a multicast group address.',
 mode: 'incoming_auto: answer automatically; incoming_manual: operator answers or declines; outgoing_auto: call the configured target and retry; outgoing_manual: operator starts and ends the configured call.',
 extension: 'Local SIP extension used to route incoming INVITEs to this line, for example 801103. Incoming extensions must be unique within the gateway.',
 target_uri: 'Fixed outgoing SIP destination, for example sip:801101@10.80.128.82:5060. Operators call this configured destination; there is no arbitrary-number dialer.',
 media_port: 'Unique local UDP port where this line receives mixed OPENVOCS audio. This is the mixer return socket, not the SIP RTP port. It must not overlap SIP or RTP/RTCP ports.',
 rtp_port: 'Explicit even UDP port for this line’s SIP RTP, for example 8000. It is required and is never allocated automatically. RTP + 1 is reserved for fallback RTCP; both ports must be free.',
 rtcp_mux: 'no (default): separate RTP/RTCP ports. auto: negotiate one-port RTP/RTCP and fall back to two ports if unsupported. yes: require multiplexing, otherwise reject or end the call. PJSIP still reserves the fallback socket at RTP + 1 even when mux is used.',
 dial_timeout_seconds: 'Maximum outgoing call setup time in seconds, from 1 to 86400. Default 30. Automatic lines retry after the retry delay if the call fails.',
 answer_timeout_seconds: 'Maximum time an incoming manual call waits for an operator, in seconds from 1 to 86400. Default 60.',
 retry_delay_seconds: 'Delay in seconds before an automatic outgoing line calls again after failure or disconnect. Default 5; allowed 1–86400. Automatic lines do not have pause or hangup controls.',
 metric: 'Measurement used by this alarm rule. Choose CPU, memory, disk free space, free mixers, or agent/voice availability. Availability is 1 for available and 0 for unavailable.',
 comparison: 'Comparison with the threshold: gt means greater than, lt means less than, and eq means equal to.',
 threshold: 'Integer threshold for the selected metric. CPU, memory and disk metrics use percentages; free mixers use a count; availability uses 0 or 1.'
};
const contexts = {
 accounts: {
  username: 'Unique login name for this administration application. An existing username cannot be changed. This is separate from OPENVOCS operator users.',
  name: 'Display name for this administration account.',
  role: 'viewer: read-only access. operator: monitoring, alarm acknowledgement and SIP operation. admin: configuration, account management and server control.',
  password: 'Password for this administration account, at least 12 characters. When editing, leave it empty to retain the current password.',
  disabled: 'Block this account from signing in. The account and its audit history remain stored.'
 },
 login: {
  username: 'Login name of your administration account. It is separate from the voice operator login.',
  password: 'Password of your administration account.',
  bootstrap: 'Recovery access key configured for this administration instance. Use an individual administrator account for normal work.'
 },
 user_password: {
  password: 'New OPENVOCS operator password, at least 8 characters. It is stored as a salted hash. Deploy the configuration to activate it on the voice server.',
  confirm: 'Enter the same new password again to check for typing mistakes.'
 },
 monitoring: {
  server: 'Server whose monitoring history you want to inspect.',
  hours: 'History window in hours, from 1 to 168. Only available samples are displayed; missing samples are not treated as zero.',
  metric: 'Measurement to plot: CPU percentage, memory used percentage, disk free percentage, or number of free mixers.',
  count: 'Number of mixer processes to run, from 1 to 128. Applying this starts or stops processes immediately. Reducing the count can interrupt active audio.'
 },
 deployment: {
  server: 'Voice server receiving this deployment. Preparing a plan stages a reviewable diff; applying it activates the listed changes.',
  confirm: 'Confirm that you reviewed the displayed configuration changes and service restarts or stops before applying the plan or restoring its backup.'
 },
 layout_editor: {
  layout: 'Mission profile layout to arrange. Add loops to the profile first.',
  loop: 'Loop to place when you click a cell. Empty cell removes its current assignment. You can also drag a loop between cells.',
  page: 'Page to edit, starting at 1. Save arrangement stores the draft in MariaDB; deploy it to update operator clients.'
 },
 alarm_rules: {enabled: 'Evaluate this alarm rule during monitoring collection. Disable it to stop generating new active alarms for this rule.'},
 interfaces: {name: 'Network interface name on this server, such as eth0 or ens192.', address: 'Local IPv4 address assigned to this server’s network interface.'},
 sip_lines: {enabled: 'Enable this SIP line. Disabled lines still require a valid explicit RTP port. Deploy the configuration to activate this change.'},
 role_layouts: {name: 'Name of this role-specific operator loop arrangement.'},
 domain_layouts: {name: 'Name of this domain-level layout setting.'}
};

export function explanation(context, key) {
 return contexts[context]?.[key] || common[key];
}

let nextId = 0;
export function helpField(container, input, title, context, key) {
 const text = explanation(context, key);
 if (!text) throw Error('Missing field help: '+context+'.'+key);
 container.classList.add('form-field');
 if (!input.id) input.id = 'form-control-'+(++nextId);
 const heading = document.createElement('div'); heading.className = 'field-heading';
 const label = document.createElement('label'); label.htmlFor = input.id; label.textContent = title;
 const button = document.createElement('button'); button.type = 'button'; button.className = 'help-toggle'; button.textContent = '?';
 button.setAttribute('aria-label', 'Help for '+title); button.setAttribute('aria-expanded', 'false'); button.title = text;
 const body = document.createElement('div'); body.id = 'field-explanation-'+(++nextId); body.className = 'field-explanation';
 body.lang = 'en'; body.hidden = true; body.textContent = text; body.setAttribute('role','note');
 button.setAttribute('aria-controls', body.id);
 input.setAttribute('aria-describedby', [input.getAttribute('aria-describedby'),body.id].filter(Boolean).join(' '));
 const close = () => {body.hidden=true; button.setAttribute('aria-expanded','false');};
 button.onclick = event => {event.preventDefault(); body.hidden=!body.hidden; button.setAttribute('aria-expanded',String(!body.hidden));};
 container.addEventListener('keydown', event => {if(event.key==='Escape'&&!body.hidden){event.preventDefault();event.stopPropagation();close();button.focus();}});
 heading.append(label,button); container.append(heading,input,body);
 return container;
}

export function helpControl(input, title, context, key) {
 const container=document.createElement('div'), old=input.closest('label');
 if (old && old.contains(input)) old.replaceWith(container);
 else input.before(container);
 return helpField(container,input,title,context,key);
}
