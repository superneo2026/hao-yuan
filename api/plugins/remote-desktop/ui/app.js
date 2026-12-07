import Guacamole from './vendor/guacamole-common.js?v=20261203a'

(() => {
  const API = '/api/remote-desktop'
  const params = new URLSearchParams(location.search)
  let token = params.get('token') || ''
  const $ = (id) => document.getElementById(id)

  const state = {
    hosts: [],
    sessions: new Map(),
    activeId: '',
    focus: false,
    node: null,
    nodeDirty: false,
    remotes: [],
    viewingRemote: ''
  }

  function status(message) {
    $('statusText').textContent = message
  }

  function setBadge(text, cls) {
    const el = $('activeState')
    el.textContent = text
    el.className = `badge ${cls || ''}`
  }

  async function api(path, options = {}) {
    const headers = { ...(options.headers || {}) }
    if (options.body && !(options.body instanceof FormData)) headers['Content-Type'] = 'application/json'
    if (token) headers.Authorization = `Bearer ${token}`
    const response = await fetch(`${API}${path}`, { ...options, headers })
    let payload = null
    try { payload = await response.json() } catch { payload = null }
    if (!response.ok) {
      const error = new Error((payload && (payload.message || payload.detail)) || `HTTP ${response.status}`)
      error.status = response.status
      throw error
    }
    if (payload && typeof payload.code === 'number' && payload.code !== 200) {
      const error = new Error(payload.message || '请求失败')
      error.code = payload.code
      error.data = payload.data
      throw error
    }
    return payload && payload.data !== undefined ? payload.data : payload
  }

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
  }

  function active() {
    return state.sessions.get(state.activeId) || null
  }

  function sessionForDevice(deviceId, remoteId = '') {
    for (const session of state.sessions.values()) {
      if ((session.remoteId || '') !== (remoteId || '')) continue
      if (session.deviceId === deviceId || session.id === deviceId || session.hostId === deviceId) return session
    }
    return null
  }

  function hostSynthetic(host) {
    if (!host) return false
    if (host.caps && host.caps.synthetic) return true
    if (host.desktop && host.desktop.mode === 'demo') return true
    return (host.monitors || []).some((monitor) => String((monitor && monitor.name) || '').startsWith('虚拟显示器'))
  }

  function hostMode(host) {
    if (!host) return 'desktop'
    if (host.desktop && host.desktop.mode) return host.desktop.mode
    if (host.caps && host.caps.screen === false) return 'headless'
    if (hostSynthetic(host)) return 'demo'
    if (host.kind && host.kind !== 'agent') return 'guac'
    if (host.kind === 'agent' && (!host.caps || Object.keys(host.caps).length === 0)) return 'unknown'
    return 'desktop'
  }

  function modeText(mode) {
    return {
      demo: '演示画面',
      desktop: '真实画面',
      headless: '无图形桌面',
      locked: '会话未登录',
      'no-permission': '无抓屏权限',
      'wayland-unsupported': 'Wayland 不支持',
      guac: 'RDP/VNC 画面',
      unknown: '待连接'
    }[mode] || '真实画面'
  }

  function sessionMode(s) {
    if (!s) return 'desktop'
    if (s.mode === 'guac') return 'guac'
    return s.desktop && s.desktop.mode ? s.desktop.mode : 'unknown'
  }

  function hasScreen(s) {
    const mode = sessionMode(s)
    return mode === 'desktop' || mode === 'demo' || mode === 'guac'
  }

  function makeSession({ id, deviceId, hostId, name, password, reconnectMode, remoteId }) {
    return {
      id,
      deviceId: deviceId || id,
      hostId: hostId || '',
      remoteId: remoteId || '',
      name: name || deviceId || id,
      mode: 'agent',
      ws: null,
      guac: null,
      guacHost: null,
      term: null,
      termFit: null,
      termOpened: false,
      terminalHost: null,
      terminalId: 'main',
      connected: false,
      connecting: false,
      everConnected: false,
      closedByUser: false,
      reconnectMode: reconnectMode || '',
      password: password || '',
      reconnectTimer: null,
      reconnectAttempts: 0,
      desktop: {},
      caps: {},
      monitors: [],
      frameW: 0,
      frameH: 0,
      pendingFrame: null,
      latestFrame: null,
      decoding: false,
      frames: 0,
      lastFpsAt: performance.now(),
      recording: false,
      audio: false,
      audioCtx: null,
      nextAudio: 0,
      download: null,
      view: 'screen',
      filePath: '',
      fileParent: '',
      fileItems: [],
      fileReqId: '',
      fileBusy: false,
      sysinfo: null
    }
  }

  function renderSessionTabs() {
    const bar = $('sessionTabs')
    bar.innerHTML = ''
    if (!state.sessions.size) return
    for (const session of state.sessions.values()) {
      const tab = document.createElement('button')
      tab.type = 'button'
      tab.className = `session-tab${session.id === state.activeId ? ' active' : ''}`
      const dotClass = session.connected ? 'online' : session.connecting ? 'connecting' : ''
      tab.innerHTML = `
        <span class="dot ${dotClass}"></span>
        <span>${escapeHtml(session.name || session.deviceId)}</span>
        <span class="session-close" data-close="${escapeHtml(session.id)}">×</span>`
      tab.addEventListener('click', (event) => {
        const closeId = event.target && event.target.dataset ? event.target.dataset.close : ''
        if (closeId) closeSession(closeId)
        else activateSession(session.id)
      })
      bar.appendChild(tab)
    }
    const add = document.createElement('button')
    add.type = 'button'
    add.className = 'session-add'
    add.textContent = '+ 新连接'
    add.addEventListener('click', () => $('deviceId').focus())
    bar.appendChild(add)
  }

  function applyModeBadge(mode) {
    const badge = $('modeBadge')
    badge.textContent = modeText(mode)
    badge.classList.toggle('warn', mode !== 'desktop' && mode !== 'guac')
    badge.classList.remove('hidden')
  }

  function setTabsForMode(mode) {
    const screenTab = document.querySelector('.view-tab[data-view="screen"]')
    const terminalTab = document.querySelector('.view-tab[data-view="terminal"]')
    const filesTab = document.querySelector('.view-tab[data-view="files"]')
    const monitorTab = document.querySelector('.view-tab[data-view="monitor"]')
    const guac = mode === 'guac'
    const screen = mode === 'desktop' || mode === 'demo' || guac
    screenTab.classList.toggle('hidden', !screen)
    terminalTab.classList.toggle('hidden', guac)
    filesTab.classList.toggle('hidden', guac)
    monitorTab.classList.toggle('hidden', guac)
  }

  function applyDesktopMode(session, forceDefault = false) {
    if (!session) return
    const mode = sessionMode(session)
    const screen = hasScreen(session)
    applyModeBadge(mode)
    setTabsForMode(mode)
    const desktopControls = mode === 'desktop' || mode === 'demo'
    document.querySelectorAll('[data-desktop-only]').forEach((el) => el.classList.toggle('hidden', !desktopControls))
    const banner = $('modeBanner')
    if (screen) {
      banner.classList.add('hidden')
    } else {
      const reason = (session.desktop && session.desktop.reason) || ''
      const hints = {
        headless: '此主机没有图形桌面，已切换到服务器模式：终端 / 文件 / 监控。',
        'no-permission': '检测到图形会话，但无法捕获屏幕（缺少权限）。可继续使用终端与文件。',
        'wayland-unsupported': '当前为 Wayland 会话，抓屏不受支持。可改用终端，或切换到 X11 / 配置 portal。',
        locked: '图形会话未登录或已锁屏，无法显示桌面。可先用终端操作。',
        unknown: '正在获取设备状态…'
      }
      banner.textContent = `${hints[mode] || '当前无法显示图形桌面。'}${reason ? `（${reason}）` : ''}`
      banner.classList.remove('hidden')
    }
    if (forceDefault) session.view = screen ? 'screen' : 'terminal'
    else if (session.view === 'screen' && !screen) session.view = 'terminal'
  }

  function activateSession(id) {
    const session = state.sessions.get(id)
    if (!session) return
    state.activeId = id
    $('activeName').textContent = session.name || session.deviceId
    setBadge(session.connected ? '已连接' : session.connecting ? '连接中' : '已断开', session.connected ? 'streaming' : '')
    $('connectBtn').disabled = false
    $('connectBtn').textContent = session.connected ? '断开' : '连接'
    document.querySelectorAll('.guac-host').forEach((el) => el.classList.remove('active'))
    if (session.guacHost) session.guacHost.classList.add('active')
    $('screen').style.display = session.mode === 'guac' ? 'none' : 'block'
    $('placeholder').classList.toggle('hidden', session.connected || session.mode === 'guac')
    applyDesktopMode(session, false)
    renderMonitors(session)
    renderCaps(session)
    renderSessionTabs()
    let view = session.view || (hasScreen(session) ? 'screen' : 'terminal')
    if (view === 'screen' && !hasScreen(session)) view = 'terminal'
    if (session.mode === 'guac') view = 'screen'
    setView(view)
    if (view === 'screen') drawLatest(session)
    if (view === 'files') renderFiles(session)
    if (view === 'monitor') renderMonitor(session)
    updateOverlay(session)
  }

  function setView(name) {
    const session = active()
    if (!session) return
    if (name === 'screen' && !hasScreen(session)) name = 'terminal'
    if (session.mode === 'guac') name = 'screen'
    session.view = name
    document.querySelectorAll('.view-tab').forEach((tab) => tab.classList.toggle('active', tab.dataset.view === name))
    document.querySelectorAll('.view').forEach((view) => view.classList.add('hidden'))
    const view = $(`view-${name}`)
    if (view) view.classList.remove('hidden')
    if (name === 'terminal') {
      ensureTerminal(session)
      showTerminalHost(session)
      if (session.connected && !session.termOpened) openTerminal(session)
      setTimeout(() => fitTerminal(session), 50)
    } else if (name === 'files') {
      renderFiles(session)
      if (session.connected && !session.fileItems.length) loadFiles(session, session.filePath || '')
    } else if (name === 'monitor') {
      renderMonitor(session)
    } else if (name === 'screen') {
      drawLatest(session)
      setTimeout(() => $('screen').focus(), 30)
    }
    updateOverlay(session)
  }

  function renderHosts() {
    const list = $('hostList')
    list.innerHTML = ''
    if (!state.hosts.length) {
      list.innerHTML = state.viewingRemote
        ? '<div class="hint">该远程控制端暂无主机。可在被控机器启用“本机被控”并填写该控制端地址。</div>'
        : '<div class="hint">还没有设备。可在被控机器打开“本机被控”，填写本控制端地址并启用。</div>'
      return
    }
    for (const host of state.hosts) {
      const remoteId = host._remote || ''
      const card = document.createElement('div')
      const session = sessionForDevice(host.device_id || host.id, remoteId)
      card.className = `host-card${state.activeId && session && state.activeId === session.id ? ' active' : ''}`
      const mode = session ? sessionMode(session) : hostMode(host)
      const pending = host.kind === 'agent' && !host.approved
      const paused = !!host.paused
      const deviceId = host.device_id || host.id
      const isRemote = !!remoteId
      card.innerHTML = `
        <div class="host-head">
          <span class="dot ${host.online ? 'online' : ''}"></span>
          <span class="host-name">${escapeHtml(host.name || deviceId)}</span>
        </div>
        <div class="host-sub">
          ${isRemote ? `<span>远端·${escapeHtml(host._remoteName || '')}</span>` : ''}
          <span>${escapeHtml(deviceId)}</span>
          <span>${escapeHtml(host.platform || host.kind || 'agent')}</span>
          <span>${modeText(mode)}</span>
          <span>${host.online ? '在线' : '离线'}</span>
          ${pending ? '<span>未信任</span>' : ''}
          ${paused ? '<span>已暂停</span>' : ''}
          ${session ? '<span>已打开</span>' : ''}
        </div>
        <div class="host-actions">
          <button data-act="connect" ${paused ? 'disabled' : ''}>${session && session.connected ? '切换' : '连接'}</button>
          ${isRemote ? '' : pending ? '<button data-act="approve" class="ghost">信任</button>' : ''}
          ${!isRemote && host.kind === 'agent' ? `<button data-act="${paused ? 'resume' : 'pause'}" class="ghost">${paused ? '恢复被控' : '暂停被控'}</button>` : ''}
          ${isRemote ? '' : '<button data-act="delete" class="ghost">删除</button>'}
        </div>`
      card.addEventListener('click', (event) => {
        const act = event.target && event.target.dataset ? event.target.dataset.act : ''
        if (act) {
          event.stopPropagation()
          if (act === 'connect') connectHost(host)
          if (act === 'approve') approveHost(host)
          if (act === 'pause' || act === 'resume') togglePausedHost(host)
          if (act === 'delete') removeHost(host)
          return
        }
        connectHost(host)
      })
      list.appendChild(card)
    }
  }

  async function loadHosts() {
    if (state.viewingRemote) {
      await refreshRemotes(true)
      return
    }
    try {
      const data = await api('/overview')
      state.hosts = data.hosts || []
      $('serverInfo').textContent = `控制器 ${data.instance.hostname} · guacd ${data.instance.guacd ? '可用' : '未安装'} · v${data.instance.version}`
      for (const session of state.sessions.values()) {
        if (session.remoteId) continue
        const host = state.hosts.find((item) => item.id === session.hostId || (item.device_id || item.id) === session.deviceId)
        if (host) {
          session.name = host.name || session.name
          session.hostId = host.id || session.hostId
        }
      }
      renderHosts()
      renderSessionTabs()
      const session = active()
      if (session) {
        $('activeName').textContent = session.name || session.deviceId
        renderSessionTabs()
      }
    } catch (error) {
      status(`加载设备失败：${error.message}`)
    }
  }

  async function refreshRemotes(silent = false) {
    try {
      const data = await api('/remotes')
      state.remotes = data || []
      renderRemotes()
      if (state.viewingRemote) {
        const remote = state.remotes.find((item) => item.id === state.viewingRemote)
        state.hosts = remote ? (remote.hosts || []).map((host) => ({ ...host, _remote: remote.id, _remoteName: remote.name })) : []
        for (const session of state.sessions.values()) {
          if (!session.remoteId) continue
          const host = state.hosts.find((item) => item.id === session.hostId || (item.device_id || item.id) === session.deviceId)
          if (host && host.name) session.name = `${host._remoteName || session.remoteId} / ${host.name}`
        }
        if (!remote && state.viewingRemote) {
          state.viewingRemote = ''
          updateScopeUi()
        }
        renderHosts()
        renderSessionTabs()
        updateScopeUi()
      }
    } catch (error) {
      if (!silent) status(`加载远程控制端失败：${error.message}`)
    }
  }

  async function addHost() {
    const name = $('hostName').value.trim()
    const kind = $('hostKind').value
    const target = {
      hostname: $('targetHost').value.trim(),
      port: $('targetPort').value.trim(),
      username: $('targetUser').value.trim(),
      password: $('targetPass').value
    }
    if (!target.hostname) {
      status('请填写目标地址')
      return
    }
    try {
      const host = await api('/hosts', { method: 'POST', body: JSON.stringify({ name, kind, target }) })
      $('hostName').value = ''
      $('targetHost').value = ''
      $('targetPort').value = ''
      $('targetUser').value = ''
      $('targetPass').value = ''
      state.hosts.push(host)
      renderHosts()
      status(`已添加远程主机 ${host.name}`)
    } catch (error) {
      status(`创建失败：${error.message}`)
    }
  }

  function syncTargetFields() {
    $('targetFields').classList.remove('hidden')
  }

  async function removeHost(host) {
    if (!confirm(`删除设备「${host.name || host.device_id || host.id}」？`)) return
    try {
      const session = sessionForDevice(host.device_id || host.id)
      if (session) closeSession(session.id)
      await api(`/hosts/${host.id}`, { method: 'DELETE' })
      state.hosts = state.hosts.filter((item) => item.id !== host.id)
      renderHosts()
    } catch (error) {
      status(`删除失败：${error.message}`)
    }
  }

  async function approveHost(host) {
    try {
      const deviceId = host.device_id || host.id
      await api(`/devices/${encodeURIComponent(deviceId)}/approve`, { method: 'POST' })
      await loadHosts()
      status('设备已信任，可直接免密连接')
    } catch (error) {
      status(`信任失败：${error.message}`)
    }
  }

  async function togglePausedHost(host) {
    const deviceId = host.device_id || host.id
    const action = host.paused ? 'resume' : 'pause'
    try {
      await api(`/devices/${encodeURIComponent(deviceId)}/${action}`, { method: 'POST' })
      await loadHosts()
      status(action === 'pause' ? '设备已暂停接受控制' : '设备已恢复接受控制')
    } catch (error) {
      status(`${action === 'pause' ? '暂停' : '恢复'}失败：${error.message}`)
    }
  }

  function wsUrl(path, ticket) {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:'
    return `${proto}//${location.host}${path}?ticket=${encodeURIComponent(ticket)}`
  }

  async function connectByKey() {
    const deviceId = $('deviceId').value.trim()
    const password = $('sessionPassword').value
    if (!deviceId) {
      status('请输入设备 ID')
      return
    }
    const remoteId = state.viewingRemote || ''
    const host = state.hosts.find((item) => (item.device_id || item.id) === deviceId || item.id === deviceId)
    const mode = password ? 'adhoc' : host && host.approved ? 'unattended' : ''
    if (remoteId) {
      await connectRemoteByKey(deviceId, password, mode, remoteId)
      return
    }
    await connectDevice(deviceId, password, mode)
  }

  function connectHost(host) {
    if (host.paused) {
      status('该设备已暂停接受控制，请先点击“恢复被控”')
      return
    }
    const deviceId = host.device_id || host.id
    const remoteId = host._remote || state.viewingRemote || ''
    const existing = sessionForDevice(deviceId, remoteId)
    if (existing) {
      activateSession(existing.id)
      if (!existing.connected && !existing.connecting) requestConnection(existing, true)
      return
    }
    if (remoteId) {
      if (host.approved) {
        connectRemoteByKey(deviceId, '', 'unattended', remoteId)
        return
      }
      $('deviceId').value = deviceId
      $('sessionPassword').focus()
      status('该远程主机需要会话密码：填写后点击“连接”')
      return
    }
    if (host.kind !== 'agent') {
      connectDevice(deviceId, '', '')
      return
    }
    if (host.approved) {
      connectDevice(deviceId, '', 'unattended')
      return
    }
    $('deviceId').value = deviceId
    $('sessionPassword').focus()
    status('请输入被控端显示的会话密码；或点击“信任”后免密连接')
  }

  async function connectDevice(deviceId, password, mode) {
    const existing = sessionForDevice(deviceId, '')
    if (existing) {
      if (existing.connected) {
        activateSession(existing.id)
        return
      }
      existing.reconnectMode = mode || existing.reconnectMode
      if (password) existing.password = password
      activateSession(existing.id)
      await requestConnection(existing, true)
      return
    }
    const host = state.hosts.find((item) => (item.device_id || item.id) === deviceId || item.id === deviceId)
    const session = makeSession({
      id: deviceId,
      deviceId: host ? host.device_id || host.id : deviceId,
      hostId: host ? host.id : '',
      name: host ? host.name : deviceId,
      password,
      reconnectMode: mode
    })
    state.sessions.set(session.id, session)
    activateSession(session.id)
    await requestConnection(session, false)
  }

  async function connectRemoteByKey(deviceId, password, mode, remoteId) {
    const sessionId = `${remoteId}::${deviceId}`
    const existing = state.sessions.get(sessionId)
    if (existing) {
      if (existing.connected) {
        activateSession(sessionId)
        return
      }
      existing.reconnectMode = mode || existing.reconnectMode
      if (password) existing.password = password
      activateSession(sessionId)
      await requestConnection(existing, true)
      return
    }
    const remote = state.remotes.find((item) => item.id === remoteId)
    const host = state.hosts.find((item) => (item.device_id || item.id) === deviceId || item.id === deviceId)
    const session = makeSession({
      id: sessionId,
      deviceId: host ? host.device_id || host.id : deviceId,
      hostId: host ? host.id : '',
      name: `${remote ? remote.name || remote.url : remoteId} / ${host ? host.name || deviceId : deviceId}`,
      password,
      reconnectMode: mode,
      remoteId
    })
    state.sessions.set(session.id, session)
    activateSession(session.id)
    await requestConnection(session, false)
  }

  async function requestConnection(session, isReconnect) {
    session.connecting = true
    session.closedByUser = false
    if (session.reconnectTimer) {
      clearTimeout(session.reconnectTimer)
      session.reconnectTimer = null
    }
    renderSessionTabs()
    if (active() === session) {
      setBadge('连接中', 'streaming')
      updateOverlay(session)
    }
    const host = state.hosts.find((item) => item.id === session.hostId || (item.device_id || item.id) === session.deviceId)
    let mode = session.reconnectMode || ''
    if (isReconnect) {
      if (host && host.approved) mode = 'unattended'
      else if (!mode) mode = session.password ? 'adhoc' : ''
    }
    try {
      const body = { device_id: session.deviceId, password: session.password || '' }
      if (mode) body.mode = mode
      const info = session.remoteId
        ? await api(`/remotes/${encodeURIComponent(session.remoteId)}/connect`, { method: 'POST', body: JSON.stringify(body) })
        : await api('/connect', { method: 'POST', body: JSON.stringify(body) })
      session.hostId = info.host_id || session.hostId
      session.reconnectMode = info.mode || mode || session.reconnectMode
      session.connecting = false
      session.everConnected = true
      session.reconnectAttempts = 0
      if (info.kind && info.kind !== 'agent') {
        connectGuac(session, info)
        return
      }
      openAgentSocket(session, info)
    } catch (error) {
      session.connecting = false
      renderSessionTabs()
      if (isReconnect && session.everConnected && session.reconnectAttempts < 5) {
        scheduleReconnect(session, error.message)
      } else {
        status(`连接失败：${error.message}`)
        if (!session.everConnected) {
          state.sessions.delete(session.id)
          if (state.activeId === session.id) {
            const next = state.sessions.values().next().value
            if (next) activateSession(next.id)
            else clearUi()
          }
          renderSessionTabs()
        } else {
          showOverlay(session, `连接失败：${error.message}`)
        }
      }
    }
  }

  function scheduleReconnect(session, reason) {
    if (session.closedByUser) return
    session.reconnectAttempts += 1
    const delay = Math.min(15, 2 * session.reconnectAttempts)
    showOverlay(session, `连接已断开：${reason}，${delay}s 后重试（${session.reconnectAttempts}/5）`)
    session.reconnectTimer = setTimeout(() => {
      session.reconnectTimer = null
      requestConnection(session, true)
    }, delay * 1000)
    renderSessionTabs()
  }

  function openAgentSocket(session, info) {
    if (session.ws) {
      try { session.ws.close() } catch { /* ignore */ }
    }
    const socket = new WebSocket(wsUrl(info.ws, info.ticket))
    socket.binaryType = 'arraybuffer'
    session.ws = socket
    socket.onopen = () => {
      session.connected = true
      session.connecting = false
      session.everConnected = true
      session.reconnectAttempts = 0
      renderSessionTabs()
      if (active() === session) {
        setBadge('已连接', 'streaming')
        $('connectBtn').textContent = '断开'
        hideOverlay()
      }
    }
    socket.onclose = () => {
      if (session.ws === socket) {
        session.ws = null
        onSessionClosed(session, '网络连接已断开')
      }
    }
    socket.onerror = () => {
      if (active() === session) status('WebSocket 错误')
    }
    socket.onmessage = (event) => {
      if (typeof event.data === 'string') handleText(event.data, session)
      else handleBinary(event.data, session)
    }
  }

  function connectGuac(session, info) {
    session.mode = 'guac'
    session.connected = false
    session.connecting = true
    const host = document.createElement('div')
    host.className = 'guac-host'
    $('guacHosts').appendChild(host)
    session.guacHost = host
    const tunnel = new Guacamole.WebSocketTunnel('/remote-desktop/guac')
    const client = new Guacamole.Client(tunnel)
    const display = client.getDisplay()
    const element = display.getElement()
    element.className = 'guac-display'
    element.tabIndex = 0
    element.addEventListener('mousedown', () => element.focus())
    host.appendChild(element)
    const mouse = new Guacamole.Mouse(element)
    mouse.onmousedown = mouse.onmouseup = mouse.onmousemove = (mouseState) => client.sendMouseState(mouseState, true)
    const keyboard = new Guacamole.Keyboard(element)
    keyboard.onkeydown = (keysym) => { if (session.connected) client.sendKeyEvent(1, keysym) }
    keyboard.onkeyup = (keysym) => { if (session.connected) client.sendKeyEvent(0, keysym) }
    session.guac = { client, tunnel, display, keyboard, mouse }
    client.onstatechange = (clientState) => {
      if (clientState === Guacamole.Client.State.CONNECTED) {
        session.connected = true
        session.connecting = false
        session.everConnected = true
        renderSessionTabs()
        if (active() === session) {
          setBadge('已连接', 'streaming')
          $('connectBtn').textContent = '断开'
          hideOverlay()
        }
      } else if (clientState === Guacamole.Client.State.DISCONNECTED) {
        session.connected = false
        session.connecting = false
        renderSessionTabs()
        if (active() === session) {
          setBadge('已断开', '')
          $('connectBtn').textContent = '连接'
          showOverlay(session, 'RDP/VNC 会话已断开')
        }
      }
    }
    client.onerror = (guacError) => {
      if (active() === session) status(`RDP/VNC 错误：${guacError && guacError.message ? guacError.message : guacError}`)
    }
    setBadge('连接中', 'streaming')
    status('正在通过 guacd 建立 RDP/VNC 会话…')
    applyModeBadge('guac')
    $('modeBanner').classList.add('hidden')
    activateSession(session.id)
    client.connect(`ticket=${encodeURIComponent(info.ticket)}`)
  }

  function onSessionClosed(session, reason) {
    session.connected = false
    session.connecting = false
    session.recording = false
    session.termOpened = false
    if (session.ws) {
      try { session.ws.close() } catch { /* ignore */ }
      session.ws = null
    }
    if (session.guac) {
      try { session.guac.client.disconnect() } catch { /* ignore */ }
      session.guac = null
    }
    if (session.term) {
      try { session.term.write('\r\n[连接已断开]\r\n') } catch { /* ignore */ }
    }
    renderSessionTabs()
    if (active() === session) {
      setBadge('已断开', '')
      $('connectBtn').textContent = '连接'
      const paused = /暂停/.test(reason || '')
      if (!paused && session.everConnected && !session.closedByUser) {
        const host = state.hosts.find((item) => item.id === session.hostId || (item.device_id || item.id) === session.deviceId)
        if (host && host.approved) session.reconnectMode = 'unattended'
        if (session.reconnectMode || session.password) scheduleReconnect(session, reason)
        else showOverlay(session, reason)
      } else {
        showOverlay(session, reason)
      }
    }
  }

  function closeSession(id) {
    const session = state.sessions.get(id)
    if (!session) return
    session.closedByUser = true
    if (session.reconnectTimer) {
      clearTimeout(session.reconnectTimer)
      session.reconnectTimer = null
    }
    if (session.ws) {
      try { session.ws.close() } catch { /* ignore */ }
      session.ws = null
    }
    if (session.guac) {
      try { session.guac.client.disconnect() } catch { /* ignore */ }
      session.guac = null
    }
    if (session.term) {
      try { session.term.dispose() } catch { /* ignore */ }
      session.term = null
      session.termFit = null
    }
    if (session.terminalHost) session.terminalHost.remove()
    if (session.guacHost) session.guacHost.remove()
    state.sessions.delete(id)
    if (state.activeId === id) {
      const next = state.sessions.values().next().value
      if (next) activateSession(next.id)
      else clearUi()
    } else {
      renderSessionTabs()
    }
  }

  function updateOverlay(session) {
    if (!session || state.activeId !== session.id) {
      hideOverlay()
      return
    }
    if (session.connecting) {
      showOverlay(session, session.everConnected ? '正在重新连接…' : '正在连接…')
    } else if (!session.connected && session.everConnected) {
      if (!session.reconnectTimer) showOverlay(session, '连接已断开')
    } else {
      hideOverlay()
    }
  }

  function showOverlay(session, text) {
    if (!session || state.activeId !== session.id) return
    $('connOverlayText').textContent = text || '连接已断开'
    $('connOverlay').classList.remove('hidden')
  }

  function hideOverlay() {
    $('connOverlay').classList.add('hidden')
  }

  function sendTo(session, payload) {
    if (session && session.ws && session.ws.readyState === WebSocket.OPEN) session.ws.send(JSON.stringify(payload))
  }

  function send(payload) {
    sendTo(active(), payload)
  }

  function handleText(raw, session) {
    let msg
    try { msg = JSON.parse(raw) } catch { return }
    const isActive = active() === session
    switch (msg.t) {
      case 'hello':
        session.monitors = msg.monitors || []
        session.caps = msg.caps || {}
        session.desktop = msg.desktop || {}
        if (msg.host) {
          session.name = msg.host.name || session.name
          session.hostId = msg.host.id || session.hostId
        }
        session.everConnected = true
        session.connected = true
        session.connecting = false
        if (isActive) {
          $('activeName').textContent = session.name || session.deviceId
          renderMonitors(session)
          renderCaps(session)
          applyDesktopMode(session, true)
          setView(session.view)
          hideOverlay()
          setBadge('已连接', 'streaming')
        }
        renderSessionTabs()
        break
      case 'host':
        if (msg.name) session.name = msg.name
        if (msg.desktop) session.desktop = msg.desktop
        if (msg.caps) session.caps = msg.caps
        if (msg.monitors) session.monitors = msg.monitors
        if (isActive) {
          $('activeName').textContent = session.name || session.deviceId
          applyDesktopMode(session, false)
          renderMonitors(session)
          renderCaps(session)
        }
        renderSessionTabs()
        break
      case 'error':
        if (isActive) status(`远端错误：${msg.message || ''}`)
        onSessionClosed(session, msg.message || '连接被拒绝')
        break
      case 'offline':
        onSessionClosed(session, '被控端已离线')
        break
      case 'clipboard':
        if (typeof msg.text === 'string') {
          if (isActive) {
            $('clipboardText').value = msg.text
            if (session.caps.clipboard) navigator.clipboard?.writeText(msg.text).catch(() => {})
            status('收到远端剪贴板')
          }
        }
        break
      case 'recording':
        session.recording = !!msg.active
        if (isActive) {
          $('recordBtn').classList.toggle('active', session.recording)
          $('recordBtn').textContent = session.recording ? '停止录像' : '录像'
          status(session.recording ? `录像中：${msg.id || ''}` : '录像已保存')
        }
        break
      case 'input-ack':
        break
      case 'file-upload-ready':
        if (isActive) status(`上传开始：${msg.path || msg.name}`)
        break
      case 'file-saved':
        session.fileBusy = false
        if (isActive) {
          status(`文件已保存：${msg.path}`)
          if (session.view === 'files') loadFiles(session, session.filePath)
        }
        break
      case 'file-download-begin':
        session.download = { name: msg.name, size: msg.size, chunks: [] }
        if (isActive) status(`下载开始：${msg.name}`)
        break
      case 'file-chunk':
        if (session.download) session.download.chunks.push(base64ToBytes(msg.data))
        break
      case 'file-download-end':
        finishDownload(session)
        break
      case 'file-error':
        session.fileBusy = false
        if (isActive) status(`文件错误：${msg.message}`)
        break
      case 'fs-list':
        if (msg.id === session.fileReqId) {
          session.filePath = msg.path || ''
          session.fileParent = msg.parent || ''
          session.fileItems = msg.items || []
          if (isActive) {
            $('filePath').value = session.filePath
            renderFiles(session)
          }
        }
        break
      case 'fs-ok':
        if (isActive) {
          if (msg.op === 'mkdir') status(`已创建目录 ${msg.path}`)
          if (msg.op === 'delete') status(`已删除 ${msg.path}`)
        }
        loadFiles(session, session.filePath)
        break
      case 'fs-error':
        if (isActive) status(`文件操作失败：${msg.message}`)
        break
      case 'term-opened':
        session.termOpened = true
        if (isActive) status('终端已连接')
        break
      case 'term-data':
        if (session.term) session.term.write(base64ToBytes(msg.data))
        break
      case 'term-exit':
        session.termOpened = false
        if (isActive) status('终端进程已退出')
        break
      case 'term-error':
        if (isActive) status(`终端错误：${msg.message}`)
        break
      case 'sysinfo':
        session.sysinfo = msg.data || {}
        if (isActive) renderMonitor(session)
        break
      default:
        break
    }
  }

  function handleBinary(buffer, session) {
    const view = new DataView(buffer)
    if (buffer.byteLength < 4) return
    const magic = String.fromCharCode(view.getUint8(0), view.getUint8(1), view.getUint8(2), view.getUint8(3))
    if (magic === 'HYA1') {
      if (active() === session) playAudio(session, buffer, view)
      return
    }
    if (magic !== 'HYF1' || buffer.byteLength < 10) return
    const width = view.getUint16(6)
    const height = view.getUint16(8)
    const jpeg = buffer.slice(10)
    session.latestFrame = { jpeg, width, height }
    if (active() !== session) return
    session.frames += 1
    session.pendingFrame = { jpeg, width, height }
    if (!session.decoding) decodeFrame(session)
  }

  async function decodeFrame(session) {
    if (!session.pendingFrame) return
    if (active() !== session) {
      session.decoding = false
      return
    }
    session.decoding = true
    const { jpeg, width, height } = session.pendingFrame
    session.pendingFrame = null
    try {
      const bitmap = await createImageBitmap(new Blob([jpeg], { type: 'image/jpeg' }))
      if (active() === session) {
        const canvas = $('screen')
        if (canvas.width !== width || canvas.height !== height) {
          canvas.width = width
          canvas.height = height
          session.frameW = width
          session.frameH = height
        }
        const ctx = canvas.getContext('2d')
        ctx.drawImage(bitmap, 0, 0, width, height)
        $('placeholder').classList.add('hidden')
      }
      bitmap.close?.()
    } catch {
      /* ignore decode errors */
    } finally {
      session.decoding = false
      if (session.pendingFrame) decodeFrame(session)
    }
  }

  async function drawLatest(session) {
    if (!session || !session.latestFrame || active() !== session) return
    const { jpeg, width, height } = session.latestFrame
    try {
      const bitmap = await createImageBitmap(new Blob([jpeg], { type: 'image/jpeg' }))
      if (active() !== session) { bitmap.close?.(); return }
      const canvas = $('screen')
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width
        canvas.height = height
        session.frameW = width
        session.frameH = height
      }
      canvas.getContext('2d').drawImage(bitmap, 0, 0, width, height)
      bitmap.close?.()
      $('placeholder').classList.add('hidden')
    } catch {
      /* ignore */
    }
  }

  function renderMonitors(session) {
    const select = $('monitorSelect')
    select.innerHTML = ''
    if (!session || !session.monitors.length) {
      select.innerHTML = '<option>无显示器</option>'
      return
    }
    for (const monitor of session.monitors) {
      const option = document.createElement('option')
      option.value = String(monitor.id)
      option.textContent = `${monitor.name || '显示器'} ${monitor.w}x${monitor.h}`
      select.appendChild(option)
    }
    select.value = String(session.monitors[0].id)
    select.onchange = () => sendTo(session, { t: 'monitor', id: Number(select.value) })
  }

  function renderCaps(session) {
    if (!session) return
    const screen = session.mode === 'guac' || session.desktop.mode === 'desktop' || session.desktop.mode === 'demo'
    $('audioBtn').disabled = !session.caps.audio || !screen
    $('audioBtn').classList.toggle('active', session.audio)
    $('recordBtn').disabled = !screen
  }

  function framePoint(event) {
    const session = active()
    const canvas = $('screen')
    const rect = canvas.getBoundingClientRect()
    const fw = session ? session.frameW : canvas.width
    const fh = session ? session.frameH : canvas.height
    const x = (event.clientX - rect.left) / Math.max(1, rect.width) * fw
    const y = (event.clientY - rect.top) / Math.max(1, rect.height) * fh
    return { x: Math.max(0, Math.min(fw, x)), y: Math.max(0, Math.min(fh, y)) }
  }

  function installInput() {
    const canvas = $('screen')
    let lastMove = 0
    canvas.addEventListener('mousemove', (event) => {
      const now = performance.now()
      if (now - lastMove < 30) return
      lastMove = now
      send({ t: 'input', kind: 'mouse', action: 'move', ...framePoint(event) })
    })
    canvas.addEventListener('mousedown', (event) => {
      event.preventDefault()
      send({ t: 'input', kind: 'mouse', action: 'down', button: mouseButton(event.button), ...framePoint(event) })
    })
    canvas.addEventListener('mouseup', (event) => {
      event.preventDefault()
      send({ t: 'input', kind: 'mouse', action: 'up', button: mouseButton(event.button), ...framePoint(event) })
    })
    canvas.addEventListener('contextmenu', (event) => event.preventDefault())
    canvas.addEventListener('wheel', (event) => {
      event.preventDefault()
      send({ t: 'input', kind: 'mouse', action: 'wheel', dx: event.deltaX, dy: event.deltaY })
    }, { passive: false })
    canvas.addEventListener('focus', () => canvas.classList.add('focused'))
    canvas.addEventListener('blur', () => canvas.classList.remove('focused'))
    canvas.addEventListener('keydown', (event) => {
      event.preventDefault()
      send({ t: 'input', kind: 'key', action: 'down', key: event.key, code: event.code })
    })
    canvas.addEventListener('keyup', (event) => {
      event.preventDefault()
      send({ t: 'input', kind: 'key', action: 'up', key: event.key, code: event.code })
    })
  }

  function mouseButton(button) {
    return ['left', 'middle', 'right'][button] || 'left'
  }

  function base64ToBytes(text) {
    const binary = atob(text || '')
    const bytes = new Uint8Array(binary.length)
    for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i)
    return bytes
  }

  function bytesToBase64(bytes) {
    let binary = ''
    const step = 0x8000
    for (let i = 0; i < bytes.length; i += step) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + step))
    }
    return btoa(binary)
  }

  function textToBase64(text) {
    return bytesToBase64(new TextEncoder().encode(text))
  }

  function ensureTerminal(session) {
    if (session.term) return session.term
    const TerminalCtor = window.Terminal
    const FitCtor = window.FitAddon && window.FitAddon.FitAddon
    if (!TerminalCtor) {
      status('终端组件未加载')
      return null
    }
    const host = document.createElement('div')
    host.className = 'terminal-host hidden'
    $('terminalHosts').appendChild(host)
    const term = new TerminalCtor({
      cursorBlink: true,
      fontSize: 13,
      fontFamily: '"JetBrains Mono", "Cascadia Code", Consolas, monospace',
      theme: { background: '#05070c', foreground: '#dfe7f5', cursor: '#5b8cff', selectionBackground: 'rgba(91,140,255,0.3)' },
      scrollback: 5000
    })
    let fit = null
    if (FitCtor) {
      fit = new FitCtor()
      term.loadAddon(fit)
    }
    term.open(host)
    term.onData((data) => sendTo(session, { t: 'term-data', id: session.terminalId, data: textToBase64(data) }))
    term.onResize(({ cols, rows }) => sendTo(session, { t: 'term-resize', id: session.terminalId, cols, rows }))
    session.term = term
    session.termFit = fit
    session.terminalHost = host
    return term
  }

  function showTerminalHost(session) {
    document.querySelectorAll('.terminal-host').forEach((el) => el.classList.add('hidden'))
    if (session.terminalHost) session.terminalHost.classList.remove('hidden')
  }

  function fitTerminal(session) {
    if (!session || !session.termFit) return
    try { session.termFit.fit() } catch { /* ignore */ }
  }

  function openTerminal(session) {
    const term = ensureTerminal(session)
    if (!term) return
    fitTerminal(session)
    session.termOpened = true
    sendTo(session, { t: 'term-open', id: session.terminalId, cols: term.cols || 100, rows: term.rows || 30, cwd: '' })
  }

  function joinPath(dir, name) {
    const clean = (dir || '').replace(/^\/+|\/+$/g, '')
    return clean ? `${clean}/${name}` : name
  }

  async function uploadFile(file, destination) {
    const session = active()
    if (!session) return
    const chunkSize = 256 * 1024
    session.fileBusy = true
    sendTo(session, { t: 'file-upload-begin', name: file.name, size: file.size, path: destination || '' })
    if (active() === session) status(`上传 ${file.name} (${file.size} 字节)`)
    for (let offset = 0; offset < file.size; offset += chunkSize) {
      const buffer = await file.slice(offset, offset + chunkSize).arrayBuffer()
      sendTo(session, { t: 'file-chunk', data: bytesToBase64(new Uint8Array(buffer)) })
      await new Promise((resolve) => setTimeout(resolve, 0))
    }
    sendTo(session, { t: 'file-upload-end' })
  }

  function finishDownload(session) {
    if (!session.download) return
    const total = session.download.chunks.reduce((sum, item) => sum + item.length, 0)
    const merged = new Uint8Array(total)
    let offset = 0
    for (const chunk of session.download.chunks) {
      merged.set(chunk, offset)
      offset += chunk.length
    }
    const blob = new Blob([merged])
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = session.download.name || 'download.bin'
    document.body.appendChild(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 4000)
    if (active() === session) status(`下载完成：${session.download.name} (${total} 字节)`)
    session.download = null
  }

  function loadFiles(session, path) {
    if (!session) return
    session.fileReqId = `fs-${Date.now()}-${Math.random().toString(16).slice(2)}`
    sendTo(session, { t: 'fs-list', id: session.fileReqId, path: path || '' })
  }

  function renderFiles(session) {
    if (!session || active() !== session) return
    const list = $('fileList')
    list.innerHTML = ''
    $('fileInfo').textContent = session.filePath ? `/${session.filePath}` : '根目录'
    $('fileUp').disabled = !session.filePath
    for (const item of session.fileItems) {
      const row = document.createElement('div')
      row.className = `file-row${item.dir ? ' dir' : ''}`
      const size = item.dir ? '' : formatBytes(item.size)
      row.innerHTML = `
        <span class="icon">${item.dir ? '📁' : '📄'}</span>
        <span class="file-name" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</span>
        <span class="file-size">${size}</span>
        <span class="file-actions">
          ${item.dir ? '' : '<button data-act="download">下载</button>'}
          <button data-act="delete" class="ghost">删除</button>
        </span>`
      row.querySelector('.file-name').addEventListener('click', () => {
        if (item.dir) loadFiles(session, item.path)
      })
      const download = row.querySelector('[data-act="download"]')
      if (download) download.addEventListener('click', () => sendTo(session, { t: 'file-download', path: item.path }))
      row.querySelector('[data-act="delete"]').addEventListener('click', () => {
        if (confirm(`删除 ${item.name}？`)) sendTo(session, { t: 'fs-delete', id: `del-${Date.now()}`, path: item.path })
      })
      list.appendChild(row)
    }
    if (!session.fileItems.length) {
      list.innerHTML = '<div class="hint">目录为空</div>'
    }
  }

  function formatBytes(value) {
    const size = Number(value || 0)
    if (size < 1024) return `${size} B`
    if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
    if (size < 1024 * 1024 * 1024) return `${(size / 1024 / 1024).toFixed(1)} MB`
    return `${(size / 1024 / 1024 / 1024).toFixed(2)} GB`
  }

  function formatDuration(seconds) {
    const total = Math.max(0, Math.floor(Number(seconds) || 0))
    const days = Math.floor(total / 86400)
    const hours = Math.floor((total % 86400) / 3600)
    const minutes = Math.floor((total % 3600) / 60)
    if (days) return `${days}天 ${hours}小时`
    if (hours) return `${hours}小时 ${minutes}分`
    return `${minutes}分`
  }

  function renderMonitor(session) {
    if (!session || active() !== session) return
    const info = session.sysinfo
    if (!info) return
    $('mCpu').textContent = `${Number(info.cpu || 0).toFixed(1)}%`
    $('mCores').textContent = `${info.cores || 0} 核`
    const mem = info.mem || {}
    $('mMem').textContent = `${Number(mem.percent || 0).toFixed(1)}%`
    $('mMemSub').textContent = mem.total ? `${formatBytes(mem.used)} / ${formatBytes(mem.total)}` : ''
    const swap = info.swap || {}
    $('mSwap').textContent = `${Number(swap.percent || 0).toFixed(1)}%`
    $('mSwapSub').textContent = swap.total ? `${formatBytes(swap.used)} / ${formatBytes(swap.total)}` : ''
    const disk = info.disk || {}
    $('mDisk').textContent = `${Number(disk.percent || 0).toFixed(1)}%`
    $('mDiskSub').textContent = disk.total ? `${formatBytes(disk.used)} / ${formatBytes(disk.total)}` : ''
    const load = Array.isArray(info.load) ? info.load.map((item) => Number(item).toFixed(2)).join(' / ') : '--'
    $('mLoad').textContent = load
    $('mUptime').textContent = info.uptime ? `运行 ${formatDuration(info.uptime)}` : ''
    const net = info.net || {}
    $('mNet').textContent = net.recv !== undefined ? `↓ ${formatBytes(net.recv)}` : '--'
    $('mNetSub').textContent = net.sent !== undefined ? `↑ ${formatBytes(net.sent)}` : ''
    const body = $('processBody')
    body.innerHTML = ''
    for (const proc of info.processes || []) {
      const tr = document.createElement('tr')
      tr.innerHTML = `<td>${proc.pid}</td><td>${escapeHtml(proc.name || '')}</td><td>${Number(proc.cpu || 0).toFixed(1)}</td><td>${Number(proc.mem || 0).toFixed(1)}</td>`
      body.appendChild(tr)
    }
  }

  function playAudio(session, buffer, view) {
    if (!session.audio || !session.audioCtx) return
    try {
      const rate = view.getUint32(4)
      const channels = view.getUint16(8)
      const pcm = new Int16Array(buffer.slice(12))
      const frames = pcm.length / channels
      const audioBuffer = session.audioCtx.createBuffer(channels, frames, rate)
      for (let ch = 0; ch < channels; ch += 1) {
        const data = audioBuffer.getChannelData(ch)
        for (let i = 0; i < frames; i += 1) data[i] = pcm[i * channels + ch] / 32768
      }
      const source = session.audioCtx.createBufferSource()
      source.buffer = audioBuffer
      source.connect(session.audioCtx.destination)
      const now = session.audioCtx.currentTime
      if (session.nextAudio < now || session.nextAudio > now + 1) session.nextAudio = now + 0.02
      source.start(session.nextAudio)
      session.nextAudio += audioBuffer.duration
    } catch {
      /* ignore */
    }
  }

  function toggleAudio() {
    const session = active()
    if (!session || !session.caps.audio) return
    session.audio = !session.audio
    if (session.audio) {
      session.audioCtx = session.audioCtx || new (window.AudioContext || window.webkitAudioContext)()
      session.audioCtx.resume?.()
      session.nextAudio = session.audioCtx.currentTime
    }
    $('audioBtn').classList.toggle('active', session.audio)
    sendTo(session, { t: 'audio', enabled: session.audio })
  }

  function toggleRecord() {
    const session = active()
    if (!session) return
    sendTo(session, { t: 'record', action: session.recording ? 'stop' : 'start' })
  }

  function togglePanel(id) {
    $(id).classList.toggle('hidden')
  }

  function setFocus(value) {
    state.focus = !!value
    document.querySelector('.app').classList.toggle('focus-mode', state.focus)
    $('fullscreenBtn').textContent = state.focus ? '退出专注' : '专注'
    if (window.parent !== window) {
      window.parent.postMessage({ type: 'haoyuan:plugin-focus', value: state.focus }, '*')
    }
    const session = active()
    if (session) setTimeout(() => fitTerminal(session), 60)
  }

  function toggleFocus() {
    setFocus(!state.focus)
  }

  function clearUi() {
    state.activeId = ''
    $('activeName').textContent = '未连接'
    setBadge('离线', '')
    $('modeBadge').classList.add('hidden')
    $('modeBanner').classList.add('hidden')
    hideOverlay()
    $('placeholder').classList.remove('hidden')
    $('screen').style.display = 'block'
    $('connectBtn').textContent = '连接'
    $('connectBtn').disabled = true
    document.querySelectorAll('.guac-host').forEach((el) => el.classList.remove('active'))
    renderSessionTabs()
  }

  function renderNode(node) {
    if (!node) return
    state.node = node
    const cfg = node.config || {}
    $('nodeDeviceId').textContent = node.device_id || '--'
    $('nodePassword').textContent = node.session_password || '----'
    if (!state.nodeDirty) {
      $('nodeEnabled').checked = !!cfg.enabled
      const controllers = Array.isArray(cfg.controllers) ? cfg.controllers : []
      $('nodeControllers').value = controllers.join('\n')
      $('nodeSelfRegister').checked = !!cfg.self_register
      $('nodeUnattended').checked = cfg.allow_unattended !== false
      $('nodeInsecure').checked = !!cfg.insecure
    }
    const conns = node.connections || []
    const online = conns.filter((item) => item.connected).length
    const stateEl = $('nodeState')
    if (node.error) {
      stateEl.textContent = `错误：${node.error}`
      stateEl.className = 'node-state error'
    } else if (cfg.enabled) {
      stateEl.textContent = conns.length
        ? `已连接 ${online}/${conns.length} 个控制端${cfg.paused ? ' · 已暂停' : ''}`
        : `正在连接${cfg.paused ? ' · 已暂停' : ''}`
      stateEl.className = `node-state${online ? ' online' : ''}`
    } else {
      stateEl.textContent = '未启用'
      stateEl.className = 'node-state'
    }
    $('nodePause').textContent = cfg.paused ? '恢复被控' : '暂停被控'
    $('nodeError').classList.toggle('hidden', !node.error)
    $('nodeError').textContent = node.error || ''
  }

  async function loadNode() {
    try {
      renderNode(await api('/node'))
    } catch (error) {
      status(`加载被控状态失败：${error.message}`)
    }
  }

  async function saveNode() {
    const body = {
      enabled: $('nodeEnabled').checked,
      controllers: $('nodeControllers').value,
      self_register: $('nodeSelfRegister').checked,
      allow_unattended: $('nodeUnattended').checked,
      insecure: $('nodeInsecure').checked
    }
    try {
      const data = await api('/node', { method: 'POST', body: JSON.stringify(body) })
      state.nodeDirty = false
      renderNode(data)
      status('被控节点配置已应用')
      await loadNode()
      await loadHosts()
    } catch (error) {
      status(`保存被控配置失败：${error.message}`)
    }
  }

  async function toggleNodePause() {
    const paused = !!(state.node && state.node.config && state.node.config.paused)
    try {
      renderNode(await api(`/node/${paused ? 'resume' : 'pause'}`, { method: 'POST' }))
      status(paused ? '已恢复接受控制' : '已暂停接受控制')
    } catch (error) {
      status(`操作失败：${error.message}`)
    }
  }

  async function copyNodeInfo() {
    const node = state.node || {}
    const text = `设备 ID: ${node.device_id || ''}\n会话密码: ${node.session_password || ''}`
    try {
      await navigator.clipboard.writeText(text)
      status('已复制被控连接信息')
    } catch {
      status('浏览器拒绝写入剪贴板')
    }
  }

  function renderRemotes() {
    const list = $('remoteList')
    list.innerHTML = ''
    if (!state.remotes.length) {
      list.innerHTML = '<div class="hint">还没有远程控制端。添加公网豪源地址即可中继控制其它机器。</div>'
      return
    }
    for (const remote of state.remotes) {
      const card = document.createElement('div')
      card.className = `remote-card${state.viewingRemote === remote.id ? ' active' : ''}`
      const hosts = remote.hosts || []
      const onlineHosts = hosts.filter((item) => item.online).length
      card.innerHTML = `
        <div class="remote-head">
          <span class="dot ${remote.online ? 'online' : ''}"></span>
          <span class="remote-name">${escapeHtml(remote.name || remote.url)}</span>
        </div>
        <div class="remote-sub">
          <span>${escapeHtml(remote.url)}</span>
          <span>${remote.online ? `在线主机 ${onlineHosts}/${hosts.length}` : '离线'}</span>
        </div>
        ${remote.error ? `<div class="node-error">${escapeHtml(remote.error)}</div>` : ''}
        <div class="remote-actions">
          <button data-act="browse" ${remote.online ? '' : 'disabled'}>${state.viewingRemote === remote.id ? '刷新主机' : '浏览主机'}</button>
          <button data-act="delete" class="ghost">删除</button>
        </div>`
      card.addEventListener('click', (event) => {
        const act = event.target && event.target.dataset ? event.target.dataset.act : ''
        if (!act) return
        event.stopPropagation()
        if (act === 'browse') browseRemote(remote.id)
        if (act === 'delete') removeRemote(remote)
      })
      list.appendChild(card)
    }
  }

  async function addRemote() {
    const name = $('remoteName').value.trim()
    const url = $('remoteUrl').value.trim()
    const token = $('remoteToken').value
    const insecure = $('remoteInsecure').checked
    if (!url) {
      status('请填写远端豪源地址')
      return
    }
    try {
      const remote = await api('/remotes', { method: 'POST', body: JSON.stringify({ name, url, token, insecure }) })
      $('remoteName').value = ''
      $('remoteUrl').value = ''
      $('remoteToken').value = ''
      $('remoteInsecure').checked = false
      state.remotes.push({ ...remote, hosts: [], online: false })
      renderRemotes()
      status(`已添加远程控制端 ${remote.name || remote.url}`)
      await refreshRemotes(true)
    } catch (error) {
      status(`添加远程控制端失败：${error.message}`)
    }
  }

  async function removeRemote(remote) {
    if (!confirm(`删除远程控制端「${remote.name || remote.url}」？`)) return
    try {
      await api(`/remotes/${encodeURIComponent(remote.id)}`, { method: 'DELETE' })
      if (state.viewingRemote === remote.id) {
        state.viewingRemote = ''
        updateScopeUi()
        await loadHosts()
      }
      await refreshRemotes(true)
      status('已删除远程控制端')
    } catch (error) {
      status(`删除远程控制端失败：${error.message}`)
    }
  }

  async function browseRemote(id) {
    state.viewingRemote = id
    updateScopeUi()
    renderRemotes()
    await refreshRemotes(true)
    status('已切换到远程控制端主机列表')
  }

  async function backToLocal() {
    state.viewingRemote = ''
    updateScopeUi()
    renderRemotes()
    await loadHosts()
    status('已返回本机控制端')
  }

  function updateScopeUi() {
    const scope = $('hostScope')
    const back = $('backToLocal')
    if (state.viewingRemote) {
      const remote = state.remotes.find((item) => item.id === state.viewingRemote)
      scope.textContent = remote ? `远端：${remote.name || remote.url}` : '远端'
      scope.classList.remove('hidden')
      back.classList.remove('hidden')
    } else {
      scope.classList.add('hidden')
      back.classList.add('hidden')
    }
  }

  function installUi() {
    $('refreshHosts').onclick = loadHosts
    $('nodeSave').onclick = saveNode
    $('nodePause').onclick = toggleNodePause
    $('nodeCopy').onclick = copyNodeInfo
    for (const id of ['nodeEnabled', 'nodeControllers', 'nodeSelfRegister', 'nodeUnattended', 'nodeInsecure']) {
      const el = $(id)
      if (!el) continue
      el.addEventListener('input', () => { state.nodeDirty = true })
      el.addEventListener('change', () => { state.nodeDirty = true })
    }
    $('remoteRefresh').onclick = () => refreshRemotes(false)
    $('remoteAdd').onclick = addRemote
    $('backToLocal').onclick = backToLocal
    $('remoteUrl').onkeydown = (event) => { if (event.key === 'Enter') addRemote() }
    $('addHost').onclick = addHost
    $('hostKind').onchange = syncTargetFields
    $('hostName').onkeydown = (event) => { if (event.key === 'Enter') addHost() }
    syncTargetFields()
    $('connectBtn').onclick = () => {
      const session = active()
      if (!session) {
        const deviceId = $('deviceId').value.trim()
        if (deviceId) connectByKey()
        else status('请选择设备，或输入设备 ID 后连接')
        return
      }
      if (session.connected) closeSession(session.id)
      else requestConnection(session, true)
    }
    $('connectByKey').onclick = connectByKey
    $('deviceId').onkeydown = (event) => { if (event.key === 'Enter') $('sessionPassword').focus() }
    $('sessionPassword').onkeydown = (event) => { if (event.key === 'Enter') connectByKey() }
    $('audioBtn').onclick = toggleAudio
    $('recordBtn').onclick = toggleRecord
    $('clipboardBtn').onclick = () => togglePanel('clipboardPanel')
    $('filesBtn').onclick = () => setView('files')
    $('sendClipboard').onclick = () => {
      send({ t: 'clipboard', text: $('clipboardText').value })
      status('已发送剪贴板')
    }
    $('readClipboard').onclick = async () => {
      try {
        $('clipboardText').value = await navigator.clipboard.readText()
      } catch {
        status('浏览器拒绝读取本机剪贴板')
      }
    }
    $('fullscreenBtn').onclick = toggleFocus
    $('reconnectBtn').onclick = () => {
      const session = active()
      if (session) requestConnection(session, true)
    }
    $('closeSessionBtn').onclick = () => {
      const session = active()
      if (session) closeSession(session.id)
    }
    document.querySelectorAll('.view-tab').forEach((tab) => {
      tab.onclick = () => setView(tab.dataset.view)
    })
    $('fileUp').onclick = () => {
      const session = active()
      if (session) loadFiles(session, session.fileParent)
    }
    $('fileGo').onclick = () => {
      const session = active()
      if (session) loadFiles(session, $('filePath').value.trim())
    }
    $('fileRefresh').onclick = () => {
      const session = active()
      if (session) loadFiles(session, session.filePath)
    }
    $('filePath').onkeydown = (event) => {
      if (event.key !== 'Enter') return
      const session = active()
      if (session) loadFiles(session, $('filePath').value.trim())
    }
    $('fileMkdir').onclick = () => {
      const session = active()
      if (!session) return
      const name = prompt('新建文件夹名称')
      if (name) sendTo(session, { t: 'fs-mkdir', id: `mkdir-${Date.now()}`, path: joinPath(session.filePath, name) })
    }
    $('fileUpload').onchange = (event) => {
      const session = active()
      const file = event.target.files && event.target.files[0]
      if (file && session) uploadFile(file, joinPath(session.filePath, file.name))
      event.target.value = ''
    }
    document.querySelectorAll('[data-close]').forEach((button) => {
      button.onclick = () => togglePanel(button.dataset.close)
    })
    $('fps').oninput = () => send({ t: 'quality', fps: Number($('fps').value), quality: Number($('quality').value) })
    $('quality').oninput = () => send({ t: 'quality', fps: Number($('fps').value), quality: Number($('quality').value) })
    window.addEventListener('resize', () => {
      const session = active()
      if (session) fitTerminal(session)
    })
    window.addEventListener('message', (event) => {
      if (event.source !== window.parent) return
      const data = event.data || {}
      if (data.type === 'haoyuan:plugin-init') {
        if (typeof data.token === 'string') token = data.token
        loadHosts()
        loadNode()
        refreshRemotes(true)
        return
      }
      if (data.type === 'haoyuan:plugin-focus') setFocus(!!data.value)
    })
    window.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape' || !state.focus) return
      const target = event.target
      if (target && target.closest && target.closest('.xterm')) return
      event.preventDefault()
      setFocus(false)
    })
    installInput()
    setInterval(() => {
      const session = active()
      const now = performance.now()
      if (!session) {
        $('hud').classList.add('hidden')
        return
      }
      const elapsed = (now - session.lastFpsAt) / 1000
      if (elapsed >= 1) {
        const fps = session.frames / elapsed
        session.frames = 0
        session.lastFpsAt = now
        if (session.connected && session.mode === 'agent' && session.view === 'screen' && hasScreen(session)) {
          $('stats').textContent = `${fps.toFixed(1)} fps · ${session.frameW}x${session.frameH}`
          $('hud').textContent = `${fps.toFixed(1)} fps · ${session.frameW}x${session.frameH}`
          $('hud').classList.remove('hidden')
        } else {
          $('hud').classList.add('hidden')
          $('stats').textContent = ''
        }
      }
    }, 1000)
    setInterval(() => {
      if (!token) return
      loadHosts()
      loadNode()
    }, 5000)
    if (token) {
      loadHosts()
      loadNode()
      refreshRemotes(true)
    } else if (window.parent !== window) {
      window.parent.postMessage({ type: 'haoyuan:token-request' }, '*')
    }
  }

  installUi()
})()
