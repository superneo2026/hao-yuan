import { reactive } from 'vue'
import zhCN from './locales/zh-CN.js'

const STORAGE_KEY = 'hy.locale'
export const DEFAULT_LOCALE = 'zh-CN'

export const localeOptions = [
  { id: 'zh-CN', label: '简体中文', short: '中', htmlLang: 'zh-CN' },
  { id: 'zh-TW', label: '繁體中文', short: '繁', htmlLang: 'zh-TW' },
  { id: 'en', label: 'English', short: 'EN', htmlLang: 'en' },
  { id: 'ja', label: '日本語', short: '日', htmlLang: 'ja' },
  { id: 'de', label: 'Deutsch', short: 'DE', htmlLang: 'de' },
  { id: 'ko', label: '한국어', short: '한', htmlLang: 'ko' },
  { id: 'fr', label: 'Français', short: 'FR', htmlLang: 'fr' },
  { id: 'es', label: 'Español', short: 'ES', htmlLang: 'es' },
  { id: 'pt-BR', label: 'Português (Brasil)', short: 'PT', htmlLang: 'pt-BR' },
  { id: 'it', label: 'Italiano', short: 'IT', htmlLang: 'it' },
  { id: 'pl', label: 'Polski', short: 'PL', htmlLang: 'pl' }
]

export const i18n = reactive({
  locale: localStorage.getItem(STORAGE_KEY) || DEFAULT_LOCALE
})

function normalizeLocale(value) {
  return localeOptions.some((item) => item.id === value) ? value : DEFAULT_LOCALE
}

const localeLoaders = {
  'zh-CN': () => Promise.resolve(zhCN),
  'zh-TW': () => import('./locales/zh-TW.js').then((mod) => mod.default),
  en: () => import('./locales/en.js').then((mod) => mod.default),
  ja: () => import('./locales/ja.js').then((mod) => mod.default),
  de: () => import('./locales/de.js').then((mod) => mod.default),
  ko: () => import('./locales/ko.js').then((mod) => mod.default),
  fr: () => import('./locales/fr.js').then((mod) => mod.default),
  es: () => import('./locales/es.js').then((mod) => mod.default),
  'pt-BR': () => import('./locales/pt-BR.js').then((mod) => mod.default),
  it: () => import('./locales/it.js').then((mod) => mod.default),
  pl: () => import('./locales/pl.js').then((mod) => mod.default)
}

const messages = { 'zh-CN': zhCN }
const localePromises = { 'zh-CN': Promise.resolve(zhCN) }

async function ensureMessages(locale) {
  if (messages[locale]) return messages[locale]
  const loader = localeLoaders[locale]
  if (!loader) return messages[DEFAULT_LOCALE]
  if (!localePromises[locale]) {
    localePromises[locale] = loader().catch(() => null)
  }
  const table = await localePromises[locale]
  if (table) messages[locale] = table
  else localePromises[locale] = null
  return messages[locale] || messages[DEFAULT_LOCALE]
}

export async function setLocale(id, persist = true) {
  const locale = normalizeLocale(id)
  // English is the fallback table for partial translations (see t()/te()).
  if (locale !== DEFAULT_LOCALE && locale !== 'en') await ensureMessages('en')
  await ensureMessages(locale)
  i18n.locale = locale
  if (persist) {
    try {
      localStorage.setItem(STORAGE_KEY, locale)
    } catch {
      /* storage is best-effort */
    }
  }
  document.documentElement.lang = locale
  document.title = t('app.title')
}

export function initI18n() {
  return setLocale(i18n.locale, false)
}

const connectorMessages = {
  'zh-CN': {
    'connectors.title': '连接器',
    'connectors.subtitle': '把外部服务安全接入豪源：凭据只保存在本机，智能体通过工具调用，不会看到密钥。',
    'connectors.refresh': '刷新',
    'connectors.addCustom': '自定义连接器',
    'connectors.tabMine': '我的连接器',
    'connectors.tabOfficial': '官方连接器',
    'connectors.tabCustom': '自定义连接器',
    'connectors.search': '搜索连接器',
    'connectors.allCategories': '全部分类',
    'connectors.empty': '暂无连接器。到“官方连接器”里连接一个，或新建自定义连接器。',
    'connectors.connected': '已连接',
    'connectors.disconnected': '未连接',
    'connectors.test': '测试',
    'connectors.delete': '删除',
    'connectors.connect': '连接',
    'connectors.disable': '停用',
    'connectors.enable': '启用',
    'connectors.edit': '编辑',
    'connectors.disconnect': '断开',
    'connectors.goChat': '去对话',
    'connectors.mode': '接入模式',
    'connectors.modeTenant': '企业自建应用',
    'connectors.modeOauth': '用户 OAuth 授权',
    'connectors.oauthHelp': '保存后会自动打开{name}授权页；授权完成后回来点击“测试连接”。',
    'connectors.oauthHint': '已打开授权页面，授权完成后点击“测试连接”',
    'connectors.cancel': '取消',
    'connectors.save': '保存',
    'connectors.saving': '保存中…',
    'connectors.openOauth': '重新打开授权页面',
    'connectors.name': '名称',
    'connectors.displayName': '显示名称',
    'connectors.description': '描述',
    'connectors.category': '分类',
    'connectors.type': '类型',
    'connectors.actionsInvalid': 'actions JSON 格式无效',
    'connectors.mcpInvalid': 'MCP JSON 格式无效',
    'connectors.confirmDelete': '确定删除连接器 {name}？',
    'connectors.customSaved': '自定义连接器已保存',
    'connectors.customDeleted': '自定义连接器已删除',
    'connectors.toggled': '连接器状态已更新',
    'connectors.testOk': '连接成功',
    'connectors.auditTitle': '最近操作',
    'connectors.auditEmpty': '暂无操作记录'
  },
  en: {
    'connectors.title': 'Connectors',
    'connectors.subtitle': 'Connect external services safely. Credentials stay on this machine, and the agent only sees tools, never secrets.',
    'connectors.refresh': 'Refresh',
    'connectors.addCustom': 'Custom connector',
    'connectors.tabMine': 'My connectors',
    'connectors.tabOfficial': 'Official connectors',
    'connectors.tabCustom': 'Custom connectors',
    'connectors.search': 'Search connectors',
    'connectors.allCategories': 'All categories',
    'connectors.empty': 'No connectors yet. Connect one from Official connectors or add a custom connector.',
    'connectors.connected': 'Connected',
    'connectors.disconnected': 'Not connected',
    'connectors.test': 'Test',
    'connectors.delete': 'Delete',
    'connectors.connect': 'Connect',
    'connectors.disable': 'Disable',
    'connectors.enable': 'Enable',
    'connectors.edit': 'Edit',
    'connectors.disconnect': 'Disconnect',
    'connectors.goChat': 'Open chat',
    'connectors.mode': 'Auth mode',
    'connectors.modeTenant': 'Enterprise app',
    'connectors.modeOauth': 'User OAuth',
    'connectors.oauthHelp': 'Saving opens the {name} authorization page. Come back and click Test when done.',
    'connectors.oauthHint': 'Authorization page opened. Click Test when done.',
    'connectors.cancel': 'Cancel',
    'connectors.save': 'Save',
    'connectors.saving': 'Saving…',
    'connectors.openOauth': 'Reopen authorization page',
    'connectors.name': 'Name',
    'connectors.displayName': 'Display name',
    'connectors.description': 'Description',
    'connectors.category': 'Category',
    'connectors.type': 'Type',
    'connectors.actionsInvalid': 'Invalid actions JSON',
    'connectors.mcpInvalid': 'Invalid MCP JSON',
    'connectors.confirmDelete': 'Delete connector {name}?',
    'connectors.customSaved': 'Custom connector saved',
    'connectors.customDeleted': 'Custom connector deleted',
    'connectors.toggled': 'Connector state updated',
    'connectors.testOk': 'Connection succeeded',
    'connectors.auditTitle': 'Recent activity',
    'connectors.auditEmpty': 'No activity yet'
  }
}

// 角色/知识库等新增能力的补充翻译（不在主 messages 大表内，避免逐块改动）
const EXTRA_I18N = {
  'supervisor.clearChat': { 'zh-CN': '清空消息', 'zh-TW': '清空訊息', en: 'Clear messages' },
  'supervisor.clearChatConfirm': {
    'zh-CN': '确定清空当前对话的全部消息？此操作不可恢复。',
    'zh-TW': '確定清空目前對話的全部訊息？此操作不可復原。',
    en: 'Clear all messages in this conversation? This cannot be undone.'
  },
  'supervisor.cleared': { 'zh-CN': '消息已清空', 'zh-TW': '訊息已清空', en: 'Messages cleared' },
  'supervisor.noMessages': { 'zh-CN': '当前没有可清空的消息', 'zh-TW': '目前沒有可清空的訊息', en: 'No messages to clear' },
  'nav.knowledge': { 'zh-CN': '知识库', 'zh-TW': '知識庫', en: 'Knowledge', ja: 'ナレッジ', de: 'Wissen', ko: '지식 베이스', fr: 'Connaissances', es: 'Conocimiento', 'pt-BR': 'Conhecimento', it: 'Conoscenza', pl: 'Wiedza' },
  'nav.data': { 'zh-CN': '数据管理', 'zh-TW': '資料管理', en: 'Data', ja: 'データ管理', de: 'Daten', ko: '데이터 관리', fr: 'Données', es: 'Datos', 'pt-BR': 'Dados', it: 'Dati', pl: 'Dane' },
  'chat.kbLabel': { 'zh-CN': '知识库', 'zh-TW': '知識庫', en: 'Knowledge', ja: 'ナレッジ', de: 'Wissen', ko: '지식 베이스', fr: 'Connaissances', es: 'Conocimiento', 'pt-BR': 'Conhecimento', it: 'Conoscenza', pl: 'Wiedza' },
  'chat.exec': { 'zh-CN': '执行者', 'zh-TW': '執行者', en: 'Executor', ja: '実行者', de: 'Ausführender', ko: '실행자', fr: 'Exécutant', es: 'Ejecutor', 'pt-BR': 'Executor', it: 'Esecutore', pl: 'Wykonawca' },
  'chat.execAuto': { 'zh-CN': '智能选择', 'zh-TW': '智慧選擇', en: 'Smart', ja: 'スマート選択', de: 'Intelligent', ko: '스마트 선택', fr: 'Intelligent', es: 'Inteligente', 'pt-BR': 'Inteligente', it: 'Intelligente', pl: 'Inteligentny' },
  'chat.execAutoSub': { 'zh-CN': '按任务自动匹配', 'zh-TW': '依任務自動匹配', en: 'Auto-match by task', ja: 'タスクに応じて自動選択', de: 'Automatisch nach Aufgabe', ko: '작업에 맞춰 자동 선택', fr: 'Selon la tâche', es: 'Según la tarea', 'pt-BR': 'Conforme a tarefa', it: 'In base al compito', pl: 'Dopasowane do zadania' },
  'chat.execRecommend': { 'zh-CN': '帮我选团队', 'zh-TW': '幫我選團隊', en: 'Pick a team' },
  'chat.execRecommendSub': { 'zh-CN': 'AI 按任务推荐', 'zh-TW': 'AI 依任務推薦', en: 'AI picks by task' },
  'chat.execRole': { 'zh-CN': '角色', 'zh-TW': '角色', en: 'Role', ja: 'ロール', de: 'Rolle', ko: '역할', fr: 'Rôle', es: 'Rol', 'pt-BR': 'Papel', it: 'Ruolo', pl: 'Rola' },
  'chat.execTeam': { 'zh-CN': '专家团', 'zh-TW': '專家團', en: 'Expert team', ja: 'エキスパートチーム', de: 'Expertenteam', ko: '전문가 팀', fr: "Équipe d'experts", es: 'Equipo de expertos', 'pt-BR': 'Equipe de especialistas', it: 'Squadra di esperti', pl: 'Zespół ekspertów' },
  'chat.execDefaultRole': { 'zh-CN': '默认角色', 'zh-TW': '預設角色', en: 'Default role', ja: '既定ロール', de: 'Standardrolle', ko: '기본 역할', fr: 'Rôle par défaut', es: 'Rol por defecto', 'pt-BR': 'Papel padrão', it: 'Ruolo predefinito', pl: 'Domyślna rola' },
  'chat.execTeamPick': { 'zh-CN': '选择专家团', 'zh-TW': '選擇專家團', en: 'Choose expert team', ja: 'エキスパートチームを選択', de: 'Expertenteam wählen', ko: '전문가 팀 선택', fr: "Choisir une équipe d'experts", es: 'Elegir equipo de expertos', 'pt-BR': 'Escolher equipe de especialistas', it: 'Scegli squadra di esperti', pl: 'Wybierz zespół ekspertów' },
  'chat.execSmart': { 'zh-CN': '智能调度', 'zh-TW': '智慧調度', en: 'Smart dispatch', ja: 'スマートディスパッチ', de: 'Intelligente Steuerung', ko: '스마트 디스패치', fr: 'Répartition intelligente', es: 'Despacho inteligente', 'pt-BR': 'Despacho inteligente', it: 'Assegnazione smart', pl: 'Inteligentna koordynacja' },
  'chat.execSmartSub': { 'zh-CN': '按复杂度自动调度', 'zh-TW': '依複雜度自動調度', en: 'Auto by complexity', ja: '複雑度で自動選択', de: 'Automatisch nach Komplexität', ko: '복잡도에 따라 자동 선택', fr: 'Selon la complexité', es: 'Según complejidad', 'pt-BR': 'Conforme a complexidade', it: 'In base alla complessità', pl: 'Według złożoności' },
  'chat.teamStartedNamed': { 'zh-CN': '智能调度「{name}」已开始执行（{n} 位成员）', 'zh-TW': '智慧調度「{name}」已開始執行（{n} 位成員）', en: 'Smart dispatch "{name}" started ({n} members)', ja: 'スマートディスパッチ「{name}」を開始しました（{n} 名）', de: 'Intelligente Steuerung „{name}“ gestartet ({n} Mitglieder)', ko: '스마트 디스패치 "{name}" 실행 시작 ({n}명)', fr: "Répartition intelligente « {name} » démarrée ({n} membres)", es: 'Despacho inteligente «{name}» iniciado ({n} miembros)', 'pt-BR': 'Despacho inteligente "{name}" iniciado ({n} membros)', it: 'Assegnazione smart "{name}" avviata ({n} membri)', pl: 'Inteligentna koordynacja „{name}” uruchomiona ({n} członków)' },
  'chat.teamFallbackRole': { 'zh-CN': '模型判断：{reason}，已改用默认角色执行', 'zh-TW': '模型判斷：{reason}，已改用預設角色執行', en: 'Model decided: {reason}. Running with the default role.', ja: 'モデル判断：{reason}。既定ロールで実行します。', de: 'Modellentscheidung: {reason}. Ausführung mit der Standardrolle.', ko: '모델 판단: {reason}. 기본 역할로 실행합니다.', fr: "Décision du modèle : {reason}. Exécution avec le rôle par défaut.", es: 'Decisión del modelo: {reason}. Se ejecuta con el rol por defecto.', 'pt-BR': 'Decisão do modelo: {reason}. Executando com o papel padrão.', it: 'Decisione del modello: {reason}. Esecuzione con il ruolo predefinito.', pl: 'Decyzja modelu: {reason}. Uruchamiam z domyślną rolą.' },
  'chat.mentionRole': { 'zh-CN': '@ 角色', 'zh-TW': '@ 角色', en: '@ Role' },
  'chat.mentionDoc': { 'zh-CN': '# 文档', 'zh-TW': '# 文件', en: '# Doc' },
  'chat.mentionRef': { 'zh-CN': '@ 引用', 'zh-TW': '@ 引用', en: '@ Reference' },
  'chat.mentionRefHint': { 'zh-CN': '用 @ 引用文档、技能、连接器或角色等', 'zh-TW': '用 @ 引用文件、技能、連接器或角色等', en: 'Use @ to reference docs, skills, connectors, roles, etc.' },
  'mention.title': { 'zh-CN': '引用文档、技能，连接器或角色等', 'zh-TW': '引用文件、技能，連接器或角色等', en: 'Reference docs, skills, connectors, roles, etc.' },
  'mention.search': { 'zh-CN': '搜索文档、技能、连接器、角色、团队…', 'zh-TW': '搜尋文件、技能、連接器、角色、團隊…', en: 'Search docs, skills, connectors, roles, teams…' },
  'mention.catAll': { 'zh-CN': '全部', 'zh-TW': '全部', en: 'All' },
  'mention.catRole': { 'zh-CN': '角色', 'zh-TW': '角色', en: 'Roles' },
  'mention.catTeam': { 'zh-CN': '团队', 'zh-TW': '團隊', en: 'Teams' },
  'mention.catDoc': { 'zh-CN': '文档', 'zh-TW': '文件', en: 'Docs' },
  'mention.catSkill': { 'zh-CN': '技能', 'zh-TW': '技能', en: 'Skills' },
  'mention.catConnector': { 'zh-CN': '连接器', 'zh-TW': '連接器', en: 'Connectors' },
  'mention.selected': { 'zh-CN': '已选 {n}', 'zh-TW': '已選 {n}', en: '{n} selected' },
  'mention.teamMembers': { 'zh-CN': '{n} 位成员', 'zh-TW': '{n} 位成員', en: '{n} members' },
  'mention.disabled': { 'zh-CN': '已停用', 'zh-TW': '已停用', en: 'Disabled' },
  'mention.notConnected': { 'zh-CN': '未连接', 'zh-TW': '未連接', en: 'Not connected' },
  'mention.loading': { 'zh-CN': '加载中…', 'zh-TW': '載入中…', en: 'Loading…' },
  'mention.empty': { 'zh-CN': '暂无可引用的内容', 'zh-TW': '暫無可引用的內容', en: 'Nothing to reference yet' },
  'mention.noMatch': { 'zh-CN': '没有匹配的内容', 'zh-TW': '沒有符合的內容', en: 'No matches' },
  'mention.hint': { 'zh-CN': '↑↓ 选择 · Enter 选中并返回，再按 Enter 完成 · 点击可多选 · Esc 关闭', 'zh-TW': '↑↓ 選擇 · Enter 選中並返回，再按 Enter 完成 · 點擊可多選 · Esc 關閉', en: '↑↓ select · Enter pick & return, Enter again to finish · click to multi-select · Esc close' },
  'mention.done': { 'zh-CN': '完成', 'zh-TW': '完成', en: 'Done' },
  'chat.viewSent': { 'zh-CN': '查看发送内容', 'zh-TW': '查看傳送內容', en: 'View sent content' },
  'chat.sentTitle': { 'zh-CN': '发送内容', 'zh-TW': '傳送內容', en: 'Sent content' },
  'chat.sentSubtitle': { 'zh-CN': '查看本次提问实际带上并发送给 AI 的引用内容', 'zh-TW': '查看本次提問實際帶上並傳送給 AI 的引用內容', en: 'See what was actually attached and sent to the AI with this question' },
  'chat.sentQuestion': { 'zh-CN': '你的提问', 'zh-TW': '你的提問', en: 'Your question' },
  'chat.sentEmpty': { 'zh-CN': '（无文字内容）', 'zh-TW': '（無文字內容）', en: '(no text)' },
  'chat.sentDocs': { 'zh-CN': '引用文档', 'zh-TW': '引用文件', en: 'Referenced docs' },
  'chat.sentOthers': { 'zh-CN': '其他引用', 'zh-TW': '其他引用', en: 'Other references' },
  'chat.sentDocEmpty': { 'zh-CN': '（该文档暂无文本内容）', 'zh-TW': '（該文件暫無文字內容）', en: '(this doc has no text content)' },
  'chat.sentDocError': { 'zh-CN': '引用内容加载失败', 'zh-TW': '引用內容載入失敗', en: 'Failed to load reference' },
  'chat.sentExpand': { 'zh-CN': '展开全文', 'zh-TW': '展開全文', en: 'Expand' },
  'chat.sentCollapse': { 'zh-CN': '收起', 'zh-TW': '收合', en: 'Collapse' },
  'chat.sentRawShow': { 'zh-CN': '查看原始引用提示词', 'zh-TW': '查看原始引用提示詞', en: 'Show raw reference prompt' },
  'chat.sentRawHide': { 'zh-CN': '收起原始引用提示词', 'zh-TW': '收合原始引用提示詞', en: 'Hide raw reference prompt' },
  'chat.sentRawHead': { 'zh-CN': '# 用户显式引用的资料', 'zh-TW': '# 使用者顯式引用的資料', en: '# Explicitly referenced material' },
  'chat.sentRawNote': { 'zh-CN': '以下资料由用户在提问时显式引用；回答时优先据此作答，并注明来源。', 'zh-TW': '以下資料由使用者在提問時顯式引用；回答時優先據此作答，並註明來源。', en: 'The user explicitly referenced the following material. Prioritize it and cite the source.' },
  'chat.sentRefList': { 'zh-CN': '引用项', 'zh-TW': '引用項', en: 'References' },
  'chat.sentCopy': { 'zh-CN': '复制完整内容', 'zh-TW': '複製完整內容', en: 'Copy full content' },
  'chat.sentCopied': { 'zh-CN': '已复制', 'zh-TW': '已複製', en: 'Copied' },
  'chat.mentionFallbackRole': { 'zh-CN': '模型判断：{reason}，改用「{role}」执行', 'zh-TW': '模型判斷：{reason}，改用「{role}」執行', en: 'Model decided: {reason}. Running with "{role}".' },
  'roles.selectedTeams': { 'zh-CN': '已选专家团', 'zh-TW': '已選專家團', en: 'Selected expert teams', ja: '選択したエキスパートチーム', de: 'Ausgewählte Expertenteams', ko: '선택한 전문가 팀', fr: "Équipes d'experts sélectionnées", es: 'Equipos de expertos seleccionados', 'pt-BR': 'Equipes de especialistas selecionadas', it: 'Squadre di esperti selezionate', pl: 'Wybrane zespoły ekspertów' },
  'roles.selectTeam': { 'zh-CN': '选用', 'zh-TW': '選用', en: 'Select', ja: '選択', de: 'Auswählen', ko: '선택', fr: 'Sélectionner', es: 'Seleccionar', 'pt-BR': 'Selecionar', it: 'Seleziona', pl: 'Wybierz' },
  'roles.selectedTag': { 'zh-CN': '已选', 'zh-TW': '已選', en: 'Selected', ja: '選択済み', de: 'Ausgewählt', ko: '선택됨', fr: 'Sélectionné', es: 'Seleccionado', 'pt-BR': 'Selecionado', it: 'Selezionato', pl: 'Wybrano' },
  'roles.clearSelected': { 'zh-CN': '清空', 'zh-TW': '清空', en: 'Clear', ja: 'クリア', de: 'Leeren', ko: '비우기', fr: 'Vider', es: 'Vaciar', 'pt-BR': 'Limpar', it: 'Svuota', pl: 'Wyczyść' },
  'roles.selectedAll': { 'zh-CN': '全部', 'zh-TW': '全部', en: 'All', ja: 'すべて', de: 'Alle', ko: '전체', fr: 'Toutes', es: 'Todos', 'pt-BR': 'Todos', it: 'Tutte', pl: 'Wszystkie' },
  'roles.selectedSaved': { 'zh-CN': '已更新选用专家团', 'zh-TW': '已更新選用專家團', en: 'Selected expert teams updated', ja: '選択したエキスパートチームを更新しました', de: 'Auswahl der Expertenteams aktualisiert', ko: '선택한 전문가 팀을 업데이트했습니다', fr: "Équipes d'experts mises à jour", es: 'Equipos de expertos actualizados', 'pt-BR': 'Equipes de especialistas atualizadas', it: 'Squadre di esperti aggiornate', pl: 'Zaktualizowano zespoły ekspertów' },
  'roles.selectedCleared': { 'zh-CN': '已清空选用专家团', 'zh-TW': '已清空選用專家團', en: 'Selected expert teams cleared', ja: '選択したエキスパートチームをクリアしました', de: 'Auswahl der Expertenteams geleert', ko: '선택한 전문가 팀을 비웠습니다', fr: "Équipes d'experts effacées", es: 'Equipos de expertos vaciados', 'pt-BR': 'Equipes de especialistas limpas', it: 'Squadre di esperti svuotate', pl: 'Wyczyszczono zespoły ekspertów' },
  'settings.updateRunning': { 'zh-CN': '正在更新', 'zh-TW': '正在更新', en: 'Updating' },
  'settings.updateStepPrepare': { 'zh-CN': '准备更新', 'zh-TW': '準備更新', en: 'Preparing' },
  'settings.updateStepSource': { 'zh-CN': '获取更新', 'zh-TW': '取得更新', en: 'Fetching update' },
  'settings.updateStepDeps': { 'zh-CN': '安装依赖', 'zh-TW': '安裝相依套件', en: 'Installing dependencies' },
  'settings.updateStepBuild': { 'zh-CN': '构建前端', 'zh-TW': '建置前端', en: 'Building frontend' },
  'settings.updateStepRestart': { 'zh-CN': '重启服务', 'zh-TW': '重新啟動服務', en: 'Restarting service' },
  'settings.updateStepDone': { 'zh-CN': '完成', 'zh-TW': '完成', en: 'Done' },
  'settings.updateFailed': { 'zh-CN': '更新失败', 'zh-TW': '更新失敗', en: 'Update failed' },
  'settings.updateFailedAt': { 'zh-CN': '在「{step}」阶段失败', 'zh-TW': '在「{step}」階段失敗', en: 'Failed at “{step}”' },
  'settings.updateSuccess': { 'zh-CN': '已更新到 v{version}', 'zh-TW': '已更新至 v{version}', en: 'Updated to v{version}' },
  'settings.updateRetry': { 'zh-CN': '重试更新', 'zh-TW': '重試更新', en: 'Retry' },
  'settings.updateShowLogs': { 'zh-CN': '查看更新日志', 'zh-TW': '檢視更新日誌', en: 'Show logs' },
  'settings.updateHideLogs': { 'zh-CN': '收起日志', 'zh-TW': '收合日誌', en: 'Hide logs' },
  'settings.updateLogEmpty': { 'zh-CN': '暂无日志', 'zh-TW': '尚無日誌', en: 'No logs yet' },
  'settings.updateRestartWait': { 'zh-CN': '服务重启中，请稍候…', 'zh-TW': '服務重新啟動中，請稍候…', en: 'Service restarting, please wait…' },
  'delivery.title': { 'zh-CN': '交付与运行', 'zh-TW': '交付與運行', en: 'Delivery & runtime' },
  'delivery.accessUrl': { 'zh-CN': '访问链接', 'zh-TW': '存取連結', en: 'Access URL' },
  'delivery.previews': { 'zh-CN': '预览链接', 'zh-TW': '預覽連結', en: 'Preview URLs' },
  'delivery.previewOnly': { 'zh-CN': '仅预览地址', 'zh-TW': '僅預覽位址', en: 'Preview only' },
  'delivery.noDeployUrl': { 'zh-CN': '未检测到 deploy-info.json / runtime.json 主部署记录，以下为审计预览地址：', 'zh-TW': '未偵測到 deploy-info.json / runtime.json 主部署記錄，以下為稽核預覽位址：', en: 'No deploy-info.json / runtime.json record found; these are audit preview URLs only:' },
  'delivery.noService': { 'zh-CN': '未检测到可验证的部署服务（无 deploy-info.json / runtime.json / 服务端口）。', 'zh-TW': '未偵測到可驗證的部署服務（無 deploy-info.json / runtime.json / 服務埠）。', en: 'No verifiable deployed service found (no deploy-info.json / runtime.json / service port).' },
  'delivery.startCommand': { 'zh-CN': '启动命令', 'zh-TW': '啟動命令', en: 'Start command' },
  'delivery.manifest': { 'zh-CN': '交付清单', 'zh-TW': '交付清單', en: 'Delivery manifest' },
  'delivery.unverified': { 'zh-CN': '未验证项', 'zh-TW': '未驗證項', en: 'Unverified' },
  'delivery.stateRunning': { 'zh-CN': '运行中', 'zh-TW': '運行中', en: 'Running' },
  'delivery.stateStopped': { 'zh-CN': '已停止', 'zh-TW': '已停止', en: 'Stopped' },
  'delivery.stateUnhealthy': { 'zh-CN': '响应异常', 'zh-TW': '回應異常', en: 'Unhealthy' },
  'delivery.stateUnverified': { 'zh-CN': '未验证', 'zh-TW': '未驗證', en: 'Unverified' },
  'delivery.stateNone': { 'zh-CN': '未部署', 'zh-TW': '未部署', en: 'Not deployed' },
  'delivery.source': { 'zh-CN': '来源 {source}', 'zh-TW': '來源 {source}', en: 'Source {source}' },
  'delivery.copied': { 'zh-CN': '已复制', 'zh-TW': '已複製', en: 'Copied' },
  'delivery.copyFailed': { 'zh-CN': '复制失败', 'zh-TW': '複製失敗', en: 'Copy failed' },
  'evolution.pageInfo': { 'zh-CN': '第 {page} / {pages} 页 · 共 {total} 条', 'zh-TW': '第 {page} / {pages} 頁 · 共 {total} 條', en: 'Page {page} / {pages} · {total} total' },
  'evolution.perPage': { 'zh-CN': '{n} 条/页', 'zh-TW': '{n} 條/頁', en: '{n} / page' },
  'evolution.prevPage': { 'zh-CN': '上一页', 'zh-TW': '上一頁', en: 'Previous' },
  'evolution.nextPage': { 'zh-CN': '下一页', 'zh-TW': '下一頁', en: 'Next' }
}

export function t(key, params = {}, fallback = null) {
  const table = messages[i18n.locale] || messages.en || messages[DEFAULT_LOCALE] || {}
  let value = table[key]
  if (value === undefined) value = messages.en?.[key]
  if (value === undefined) value = messages[DEFAULT_LOCALE]?.[key]
  if (value === undefined) value = connectorMessages[i18n.locale]?.[key]
  if (value === undefined) value = connectorMessages.en?.[key]
  if (value === undefined) value = EXTRA_I18N[key]?.[i18n.locale]
  if (value === undefined) value = EXTRA_I18N[key]?.en
  if (value === undefined) return fallback === null ? key : fallback
  return value.replace(/\{(\w+)\}/g, (_, name) => (params[name] !== undefined ? params[name] : `{${name}}`))
}

export function te(key) {
  return messages[i18n.locale]?.[key] !== undefined
    || messages.en?.[key] !== undefined
    || messages[DEFAULT_LOCALE]?.[key] !== undefined
}

export function tr(key, fallback, params = {}) {
  return t(key, params, fallback)
}

const DEFAULT_SESSION_TITLES = new Set([
  '',
  'New task',
  'New coding task',
  'New plan',
  'New storyboard',
  'Robot task',
  'New conversation',
  'Untitled',
  '新建任务',
  '新任务',
  '新对话',
  '新会话',
  '新建会话',
  '未命名会话',
  '新方案',
  '新分镜',
  '机器人任务'
])

export function isDefaultSessionTitle(title) {
  return DEFAULT_SESSION_TITLES.has(String(title || '').trim())
}

export function summarizeSessionTitle(text) {
  let value = String(text || '').replace(/```[\s\S]*?```/g, ' ').replace(/\s+/g, ' ').trim()
  if (!value) return ''
  value = value.replace(/^(?:你好|您好|嗨|哈喽|hi|hello|hey)[，,。.!！?？\s]*/i, '')
  value = value.replace(/^(?:请|麻烦|帮我|帮忙|给我|please|can you|could you|help me)\s*/i, '')
  value = value.replace(/^[\s"'`“”‘’#*\-]+|[\s"'`“”‘’#*\-]+$/g, '').trim()
  if (!value) return ''
  const limit = /[\u4e00-\u9fff]/.test(value) ? 24 : 56
  return value.length > limit ? `${value.slice(0, limit).trimEnd()}…` : value
}

export function sessionTitle(session) {
  if (!session) return t('session.untitled')
  const raw = String(session.title || '').trim()
  if (raw && !isDefaultSessionTitle(raw)) return raw
  return summarizeSessionTitle(session.first_question || '') || t('session.untitled')
}

export function kindLabel(kind) {
  return t(`kind.${kind || 'auto'}`, {}, kind || 'auto')
}

export function statusLabel(status) {
  const map = {
    waiting_input: 'status.approval',
    cancelled: 'status.stopped',
    stale: 'status.stalled',
    ok: 'status.healthy'
  }
  return t(map[status] || `status.${status}`, {}, status)
}

export function pluginDescription(name, fallback) {
  return t(`plugin.desc.${name}`, {}, fallback || '')
}

export function skillTitle(skill) {
  if (!skill) return ''
  return t(`skill.${skill.name}.title`, {}, skill.title || skill.name)
}

export function skillDescription(skill) {
  if (!skill) return ''
  return t(`skill.${skill.name}.desc`, {}, skill.description || '')
}

export function formatRelativeTime(value) {
  if (!value) return ''
  const date = new Date(String(value).replace(' ', 'T'))
  if (Number.isNaN(date.getTime())) return ''
  const diff = Date.now() - date.getTime()
  if (diff < 60000) return t('time.now')
  if (diff < 3600000) return t('time.minutesShort', { n: Math.floor(diff / 60000) })
  if (diff < 86400000) return t('time.hoursShort', { n: Math.floor(diff / 3600000) })
  return `${date.getMonth() + 1}/${date.getDate()}`
}
